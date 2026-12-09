"""CardTrader: mappa carta -> blueprint e prezzi del marketplace (li esegue anche il job dei prezzi, ogni 6 ore).

  python -m cardbot.jobs.cardtrader            # aggiorna la mappa (a blocchi), legge i prezzi, elenca le carte senza
                                               # corrispondenza
  python -m cardbot.jobs.cardtrader --force    # legge i prezzi anche se l'ultima lettura ha meno di 5 ore
  python -m cardbot.jobs.cardtrader --report   # solo l'elenco delle carte senza corrispondenza, nessuna richiesta

Solo chiamate GET: il token dà accesso completo all'account.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from sqlalchemy.orm import Session, sessionmaker

from cardbot.db import CtExpansion
from cardbot.prices.cardtrader import CardTraderClient
from cardbot.prices.ct_catalog import CatalogReport, sync_catalog, unmatched_cards
from cardbot.prices.ct_images import download_images
from cardbot.prices.ct_prices import SnapshotReport, take_snapshot

log = logging.getLogger("cardbot.cardtrader")


def unmatched_report(sessions: sessionmaker[Session]) -> str:
    with sessions() as session:
        total = session.query(CtExpansion).count()
        pending = session.query(CtExpansion).filter(CtExpansion.synced_at.is_(None)).count()
        missing = unmatched_cards(session)
    lines = []
    if total == 0:
        lines.append("Mappa CardTrader non ancora creata: l'elenco qui sotto non è significativo.")
    elif pending:
        lines.append(f"Mappa CardTrader in costruzione: {total - pending}/{total} espansioni lette. "
                     "Alcune carte potrebbero trovare corrispondenza ai prossimi giri.")
    if not missing:
        lines.append("Tutte le carte hanno un blueprint CardTrader.")
        return "\n".join(lines)
    lines.append(f"Carte senza corrispondenza su CardTrader: {len(missing)}")
    for u in missing:
        pid = f"Cardmarket {u.id_product}" if u.id_product else "senza prodotto Cardmarket"
        lines.append(f"  • [{u.where}] {u.name} ({u.catalog_lang}/{u.card_id}, {pid}): {u.reason}")
    return "\n".join(lines)


def catalog_summary(r: CatalogReport) -> str:
    text = (f"CardTrader: {len(r.synced)} espansioni lette ({r.blueprints} carte collegate a Cardmarket), "
            f"{r.pending} ancora da leggere su {r.expansions}")
    return text + (f", errori: {'; '.join(r.errors)}" if r.errors else "")


def snapshot_summary(r: SnapshotReport) -> str:
    if r.requests == 0 and not r.errors:
        return f"Prezzi CardTrader: {r.status}"
    text = (f"Prezzi CardTrader: {r.requests} richieste al marketplace, {r.blueprints} carte, {r.rows} righe salvate"
            f", {r.compacted} letture accorpate per giorno, {r.pruned} valori oltre 400 giorni cancellati")
    return text + (f", errori: {'; '.join(r.errors)}" if r.errors else "")


async def run_catalog(sessions: sessionmaker[Session], client: CardTraderClient) -> CatalogReport:
    with sessions() as session:
        return await sync_catalog(session, client)


async def run_all(sessions: sessionmaker[Session], client: CardTraderClient, force: bool = False) -> str:
    """Mappa (a blocchi) e poi prezzi: un errore della mappa non impedisce di leggere i prezzi già collegabili."""
    lines = []
    try:
        lines.append(catalog_summary(await run_catalog(sessions, client)))
    except Exception as exc:
        log.warning("Mappa CardTrader non aggiornata: %s", exc)
        lines.append(f"CardTrader: mappa non aggiornata ({exc})")
    lines.append(snapshot_summary(await take_snapshot(sessions, client, force=force)))
    try:  # foto per le carte che non ne hanno da altre fonti (le usa il controllo delle foto che segue nel job)
        lines.append((await download_images(sessions, client)).summary())
    except Exception as exc:
        log.warning("Foto CardTrader non scaricate: %s", exc)
        lines.append(f"Foto CardTrader: non scaricate ({exc})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from cardbot.config import get_settings
    from cardbot.db import make_engine, make_session_factory

    parser = argparse.ArgumentParser(prog="cardbot.jobs.cardtrader")
    parser.add_argument("--report", action="store_true", help="solo l'elenco delle carte senza corrispondenza")
    parser.add_argument("--force", action="store_true", help="legge i prezzi anche se la lettura è recente")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = get_settings()
    sessions = make_session_factory(make_engine(s.database_url))
    from cardbot.prices import ct_images
    ct_images.index.bind(sessions)   # foto CardTrader salvate, nella catena delle foto
    if not args.report:
        if not s.cardtrader_token:
            print("CARDTRADER_TOKEN mancante: niente da fare.")
            return 1
        print(asyncio.run(run_all(sessions, CardTraderClient(s.cardtrader_token), force=args.force)))
    print(unmatched_report(sessions))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
