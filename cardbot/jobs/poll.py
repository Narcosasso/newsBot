"""Job giornaliero: aggiorna i prezzi delle carte tracciate e invia gli avvisi come notifiche dell'app.

  python -m cardbot.jobs.poll             # esecuzione normale
  python -m cardbot.jobs.poll --dry-run   # mostra cosa notificherebbe, senza salvare né inviare
  python -m cardbot.jobs.poll --force     # rielabora anche se la fonte non è cambiata (resta idempotente)

È schedulato ogni 6 ore (04, 10, 16 e 22 ora italiana): il giro delle 04:00 legge il price guide Cardmarket del giorno,
tutti i giri leggono i prezzi CardTrader (se c'è CARDTRADER_TOKEN). Eseguirlo più spesso non fa danni: con l'ETag
invariato Cardmarket risponde 304, i PSA 10 si controllano al massimo una volta ogni 20 ore e CardTrader non rilegge
se l'ultima lettura ha meno di 5 ore.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from cardbot.alerts.outbox import EvaluationReport, SendReport, evaluate_targets, send_pending
from cardbot.alerts.sources import CardmarketPriceGuide, PriceData, TCGdexPrices
from cardbot.alerts.tracking import PSA10
from cardbot.collections.service import (
    ROME, repair_missing_images, repair_scrydex_images, today, update_from_price_guide, wishlist_alerts,
)
from cardbot.db import CollectionItem, JobState, Tracking, TrackingTarget, utcnow

log = logging.getLogger("cardbot.poll")
FAILURE_TITLE = "PokeVault · job dei prezzi fallito"
STATE_KEY = "price_guide"
GRADED_KEY = "graded_check"
GRADED_INTERVAL = timedelta(hours=20)   # PSA 10 una volta al giorno anche con il job ogni 6 ore


@dataclass
class PollReport:
    status: str
    evaluation: EvaluationReport | None = None
    sending: SendReport | None = None
    collections: dict | None = None

    def summary(self) -> str:
        lines = [f"Esito: {self.status}"]
        if self.evaluation:
            e = self.evaluation
            lines.append(f"Fonte {e.source} versione {e.version}: {e.targets} prezzi sorvegliati "
                         f"(di cui {e.graded_checked} PSA 10), {e.snapshots_created} snapshot nuovi, "
                         f"{len(e.notifications)} notifiche")
            lines += [f"  • {n}" for n in e.notifications]
            if e.missing_products:
                lines.append(f"  prodotti assenti dalla fonte: {sorted(set(e.missing_products))}")
        if self.collections:
            c = self.collections
            lines.append(f"Collezioni: {c['items_priced']} carte con prezzo aggiornato, "
                         f"{c['history_rows']} righe di storico")
        if self.sending:
            s = self.sending
            lines.append(f"Notifiche dell'app: {s.messages} riepiloghi ({s.notifications_sent} avvisi, "
                         f"{s.pushed} dispositivi), {s.failed} non consegnati, "
                         f"{s.skipped} saltati (notifiche non attive)")
        return "\n".join(lines)


async def _load_data(session: Session, guide: CardmarketPriceGuide, fallback: TCGdexPrices | None,
                     force: bool) -> tuple[PriceData | None, str]:
    state = session.get(JobState, STATE_KEY) or JobState(key=STATE_KEY, value={})
    etag = None if force else (state.value or {}).get("etag")
    try:
        data = await guide.fetch(etag=etag)
    except Exception as exc:
        log.warning("Price guide non disponibile (%s): uso TCGdex", exc)
        if fallback is None:
            raise
        targets = (session.query(TrackingTarget).join(Tracking)
                   .filter(Tracking.active.is_(True), TrackingTarget.active.is_(True),
                           TrackingTarget.source != PSA10).all())
        wanted = [(t.catalog_lang, t.card_id, t.variant) for t in targets]
        wanted += [(i.catalog_lang, i.card_id, i.variant) for i in session.query(CollectionItem).all()]
        return await fallback.fetch_for(wanted), "fallback"
    if data is None:
        return None, "invariato (304)"
    if not force and (state.value or {}).get("version") == data.version:
        return None, "versione già elaborata"
    return data, "nuova versione"


async def _load_graded(session: Session, graded, interval: timedelta | None = None) -> dict | None:
    """Prezzi PSA 10 delle carte seguite: una richiesta (2 crediti) per carta distinta.

    interval: al massimo un controllo ogni tanto (il job gira ogni 6 ore, i crediti gratuiti sono 100 al giorno).
    """
    if graded is None or not graded.enabled:
        return None
    if interval is not None:
        state = session.get(JobState, GRADED_KEY) or JobState(key=GRADED_KEY, value={})
        last = (state.value or {}).get("last")
        now = utcnow()
        if last and now - datetime.fromisoformat(last) < interval:
            return None
        state.value = {"last": now.isoformat()}
        session.merge(state)
    targets = (session.query(TrackingTarget).join(Tracking)
               .filter(Tracking.active.is_(True), TrackingTarget.active.is_(True),
                       TrackingTarget.source == PSA10).all())
    out: dict = {}
    for t in targets:
        if t.external_id in out:
            continue
        language = "japanese" if t.catalog_lang == "ja" else "english"
        try:
            out[t.external_id] = await graded.by_id(t.external_id, language)
        except Exception as exc:
            log.warning("PSA 10 non disponibile per %s: %s", t.external_id, exc)
    return out


async def run_poll(sessions: sessionmaker[Session], guide: CardmarketPriceGuide,
                   fallback: TCGdexPrices | None = None,
                   dry_run: bool = False, force: bool = False, graded=None,
                   push=None, graded_interval: timedelta | None = None) -> PollReport:
    collections = None
    wishes: list[tuple[int, str]] = []
    with sessions() as session:
        data, status = await _load_data(session, guide, fallback, force)
        graded_quotes = await _load_graded(session, graded, None if dry_run else graded_interval)
        evaluation = None
        if data is not None or graded_quotes:
            evaluation = evaluate_targets(session, data, graded_quotes)
            if data is not None:
                tracked = {pid for (pid,) in session.query(TrackingTarget.id_product)
                           .filter(TrackingTarget.id_product.isnot(None)).all()}
                collections = update_from_price_guide(session, data.entries, _data_day(data), tracked)
                wishes = wishlist_alerts(session)
                collections["wishlist_alerts"] = len(wishes)
            if dry_run:
                session.rollback()
                return PollReport(status=f"{status} (dry-run: nulla salvato né inviato)", evaluation=evaluation,
                                  collections=collections)
            if data is not None and data.source == guide.name:
                state = session.get(JobState, STATE_KEY) or JobState(key=STATE_KEY)
                state.value = {"version": data.version, "etag": data.etag}
                session.merge(state)
            session.commit()
        elif dry_run:
            return PollReport(status=f"{status} (dry-run)")
    sending = None
    if push is not None and not dry_run:  # lista desideri: prezzo sotto l'obiettivo
        for user_id, text in wishes:
            try:
                await push.send_to_user(user_id, "PokeVault · lista desideri", text, url="/#/novita", tag="desideri")
            except Exception as exc:
                log.warning("Avviso lista desideri non inviato: %s", exc)
    if push is not None and not dry_run:
        sending = await send_pending(sessions, push)
    return PollReport(status=status, evaluation=evaluation, sending=sending, collections=collections)


def _data_day(data: PriceData):
    """Giorno a cui si riferiscono i prezzi (createdAt del price guide), altrimenti oggi."""
    try:
        return datetime.fromisoformat(data.version.replace("Z", "+00:00")).astimezone(ROME).date()
    except (ValueError, AttributeError):
        return today()


def main(argv: list[str] | None = None) -> int:
    from cardbot.config import get_settings
    from cardbot.db import make_engine, make_session_factory
    from cardbot.push import PushSender

    parser = argparse.ArgumentParser(prog="cardbot.jobs.poll")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    from cardbot.logs import setup_logging
    setup_logging(logging.INFO)

    s = get_settings()
    sessions = make_session_factory(make_engine(s.database_url))
    from cardbot.prices import ct_images
    ct_images.index.bind(sessions)   # foto CardTrader salvate, nella catena delle foto

    push = PushSender(sessions, s.vapid_subject, s.vapid_public_key, s.vapid_private_key)
    try:
        return _run(args, s, sessions, push)
    except Exception as exc:
        if not args.dry_run:
            _notify_failure(sessions, push, exc)
        raise


def _notify_failure(sessions: sessionmaker[Session], push, exc: Exception) -> None:
    """Push generica al proprietario: solo il nome della classe dell'eccezione, mai messaggio o dati."""
    from cardbot.jobs.notify import owner_id
    try:
        uid = owner_id(sessions)
        if uid is None:
            log.warning("Job dei prezzi fallito: nessun proprietario a cui mandare la push")
            return
        asyncio.run(push.send_to_user(uid, FAILURE_TITLE, f"Errore: {type(exc).__name__}", url="/", tag="job"))
    except Exception as push_exc:
        log.warning("Push di errore del job non inviata (%s)", type(push_exc).__name__)


def _run(args, s, sessions: sessionmaker[Session], push) -> int:
    from cardbot.catalog.tcgdex import TCGdexCatalog
    from cardbot.prices.graded import GradedPrices

    report = asyncio.run(run_poll(
        sessions, CardmarketPriceGuide(s.cardmarket_price_guide_url),
        fallback=TCGdexPrices(TCGdexCatalog(s.tcgdex_base_url, s.tcgdex_max_rps)),
        dry_run=args.dry_run, force=args.force,
        graded=GradedPrices(s.pokemonpricetracker_api_key) if s.pokemonpricetracker_api_key else None,
        push=push,
        graded_interval=GRADED_INTERVAL,
    ))
    print(report.summary())
    if not args.dry_run and s.cardtrader_token:
        try:  # prezzi CardTrader per lingua e condizione: non devono far fallire il job dei prezzi
            from cardbot.jobs.cardtrader import run_all
            from cardbot.prices.cardtrader import CardTraderClient
            print(asyncio.run(run_all(sessions, CardTraderClient(s.cardtrader_token), force=args.force)))
        except Exception as exc:
            log.warning("Prezzi CardTrader non aggiornati: %s", exc)
    if not args.dry_run:
        try:
            fixed = asyncio.run(repair_scrydex_images(sessions))
            if fixed:
                print(f"Foto di riserva non valide tolte: {fixed}")
            found = asyncio.run(repair_missing_images(sessions, TCGdexCatalog(s.tcgdex_base_url, s.tcgdex_max_rps)))
            if found:
                print(f"Foto ritrovate per carte che non l'avevano: {found}")
        except Exception as exc:  # non deve far fallire il job dei prezzi
            log.warning("Controllo delle foto non riuscito: %s", exc)
        try:
            from cardbot.web.browse import warm_series
            warmed = asyncio.run(warm_series(sessions, TCGdexCatalog(s.tcgdex_base_url, s.tcgdex_max_rps)))
            print(f"Elenco espansioni salvato per {warmed} cataloghi")
        except Exception as exc:  # non deve far fallire il job dei prezzi
            log.warning("Elenco espansioni non salvato: %s", exc)
        try:
            from cardbot.session_expiry import purge_expired_sessions
            with sessions() as session:
                print(f"Sessioni scadute cancellate: {purge_expired_sessions(session)}")
        except Exception as exc:  # non deve far fallire il job dei prezzi
            log.warning("Pulizia delle sessioni non riuscita: %s", exc)
    return 1 if report.sending and report.sending.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
