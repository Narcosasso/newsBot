"""Valutazione delle variazioni e outbox delle notifiche.

Idempotenza:
- uno snapshot per (serie, versione della fonte): rielaborare lo stesso file non crea dati nuovi;
- una notifica per (target, snapshot), garantita da un vincolo UNIQUE nel database;
- il valore di riferimento passa al nuovo prezzo nella stessa transazione in cui nasce la notifica;
- invio "al massimo una volta": la riga passa a "sending" (e viene salvata) PRIMA dell'invio della notifica push.
  Se il processo muore durante l'invio la riga resta "sending" e non viene ritentata. Le righe "failed" (nessun
  dispositivo l'ha ricevuta) vengono ritentate ai giri successivi, per al massimo 3 giorni;
- gli avvisi arrivano solo come notifica dell'app: se l'utente non l'ha attivata su nessun dispositivo, la riga passa
  a "skipped" (non è un errore del job e non viene ritentata).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from cardbot.alerts.rules import Change, effective_threshold, evaluate, metric
from cardbot.alerts.sources import PriceData
from cardbot.alerts.tracking import PSA10, target_tag
from cardbot.bot.format import money, pct, trend_icon
from cardbot.db import Notification, PriceSnapshot, Tracking, TrackingTarget, utcnow
from cardbot.prices.models import cardmarket_quote
from cardbot.variants import LABELS_IT

log = logging.getLogger(__name__)

MAX_FAILED_ATTEMPTS_AGE = timedelta(days=3)


def series_key(target: TrackingTarget) -> str:
    if target.source == PSA10:
        return f"ppt:psa10:{target.external_id}"
    return f"cm:{target.id_product}:{target.variant}:{'s' if target.shared_product else 'd'}"



def change_line(tracking: Tracking, target: TrackingTarget, change: Change) -> str:
    """Una riga per variazione: il riepilogo push le mette una sotto l'altra."""
    name, _, rest = tracking.label.partition(" · ")
    detail = f"{rest}, {LABELS_IT.get(tracking.variant, tracking.variant)}" if rest else \
        LABELS_IT.get(tracking.variant, tracking.variant)
    cur = target.currency or "EUR"
    return (f"{trend_icon(change.pct)} {name} ({detail}) {target_tag(target)} {money(change.old, cur)} → "
            f"{money(change.new, cur)} ({pct(change.pct)})")


@dataclass
class EvaluationReport:
    source: str
    version: str
    targets: int = 0
    snapshots_created: int = 0
    notifications: list[str] = field(default_factory=list)
    missing_products: list = field(default_factory=list)
    graded_checked: int = 0


def _graded_snapshot(session: Session, graded: dict, target: TrackingTarget, report: EvaluationReport,
                     cache: dict[str, PriceSnapshot]) -> PriceSnapshot | None:
    key = series_key(target)
    if key in cache:
        return cache[key]
    q = graded.get(target.external_id)
    if q is None or not q.has_sales:
        report.missing_products.append(f"PSA 10 {target.external_id}")
        return None
    snap = session.query(PriceSnapshot).filter_by(series=key, source_version=q.version).one_or_none()
    if snap is None:
        snap = PriceSnapshot(series=key, source="pokemonpricetracker", source_version=q.version,
                             source_updated_at=q.updated, trend=q.price, avg=q.median)
        session.add(snap)
        session.flush()
        report.snapshots_created += 1
    cache[key] = snap
    return snap


def _snapshot(session: Session, data: PriceData, target: TrackingTarget, report: EvaluationReport,
              cache: dict[str, PriceSnapshot]) -> PriceSnapshot | None:
    key = series_key(target)
    if key in cache:
        return cache[key]
    entry = data.entries.get(target.id_product)
    if entry is None:
        report.missing_products.append(target.id_product)
        return None
    snap = session.query(PriceSnapshot).filter_by(series=key, source_version=data.version).one_or_none()
    if snap is None:
        q = cardmarket_quote(entry, target.variant, target.shared_product)
        snap = PriceSnapshot(series=key, source=data.source, source_version=data.version,
                             source_updated_at=q.updated, low=q.low, trend=q.trend, avg=q.avg,
                             avg7=q.avg7, avg30=q.avg30)
        session.add(snap)
        session.flush()
        report.snapshots_created += 1
    cache[key] = snap
    return snap


def evaluate_targets(session: Session, data: PriceData | None, graded: dict | None = None) -> EvaluationReport:
    """Salva gli snapshot e crea le notifiche dovute. Non fa commit: lo decide il chiamante.

    data: price guide Cardmarket (None se invariato); graded: {id TCGplayer: GradedQuote} per le PSA 10.
    """
    report = EvaluationReport(source=data.source if data else "-", version=data.version if data else "-")
    cache: dict[str, PriceSnapshot] = {}
    targets = (session.query(TrackingTarget).join(Tracking)
               .filter(Tracking.active.is_(True), TrackingTarget.active.is_(True)).all())
    for target in targets:
        if target.source == PSA10:
            if graded is None:
                continue
            report.targets += 1
            report.graded_checked += 1
            snap = _graded_snapshot(session, graded, target, report, cache)
        else:
            if data is None:
                continue
            report.targets += 1
            snap = _snapshot(session, data, target, report, cache)
        if snap is None:
            continue
        current = metric(snap)  # stesso criterio usato per il valore di riferimento
        tracking, user = target.tracking, target.tracking.user
        if target.baseline is None:
            target.baseline, target.baseline_at = current, utcnow()
            continue
        change = evaluate(target.baseline, current, effective_threshold(user, tracking))
        if change is None:
            continue
        text = change_line(tracking, target, change)
        try:
            with session.begin_nested():
                session.add(Notification(user_id=user.id, target_id=target.id, snapshot_id=snap.id,
                                         old_value=change.old, new_value=change.new, text=text))
        except IntegrityError:
            continue  # notifica già creata per questa variazione
        target.baseline, target.baseline_at = change.new, utcnow()
        report.notifications.append(text)
    return report


@dataclass
class SendReport:
    pushed: int = 0          # dispositivi che hanno ricevuto un riepilogo
    messages: int = 0        # riepiloghi consegnati (uno per utente)
    notifications_sent: int = 0
    skipped: int = 0         # notifiche di utenti senza notifiche dell'app attive
    failed: int = 0


async def send_pending(sessions: sessionmaker[Session], push, now: datetime | None = None) -> SendReport:
    """Un riepilogo per utente, come notifica push dell'app su tutti i suoi dispositivi.

    "sent" se almeno un dispositivo l'ha ricevuta; "failed" (ritentata al giro dopo) se nessuno l'ha ricevuta;
    "skipped" se l'utente non ha attivato le notifiche su nessun dispositivo.
    """
    now = now or utcnow()
    report = SendReport()
    with sessions() as session:
        rows = (session.query(Notification)
                .filter(Notification.status.in_(["pending", "failed"]),
                        Notification.created_at >= now - MAX_FAILED_ATTEMPTS_AGE)
                .order_by(Notification.user_id, Notification.id).all())
        by_user: dict[int, list[Notification]] = {}
        for n in rows:
            by_user.setdefault(n.user_id, []).append(n)
        for user_id, notes in by_user.items():
            if not push.has_subscriptions(user_id):
                for n in notes:
                    n.status, n.error = "skipped", "notifiche dell'app non attive"
                report.skipped += len(notes)
                session.commit()
                continue
            for n in notes:
                n.status = "sending"
            session.commit()  # rivendicate: da qui in poi non verranno mai reinviate in automatico
            lines = [n.text for n in notes]
            pushed, error = 0, None
            try:
                pushed = await push.send_to_user(user_id, push_title(lines), push_body(lines), url="/#/novita")
            except Exception as exc:
                log.error("Notifica push fallita per l'utente %s: %s", user_id, exc)
                error = exc
            if pushed > 0:
                for n in notes:
                    n.status, n.wamid, n.sent_at, n.error = "sent", "push", now, None
                report.messages += 1
                report.notifications_sent += len(notes)
                report.pushed += pushed
            else:
                for n in notes:
                    n.status, n.error = "failed", str(error or "nessun dispositivo l'ha ricevuta")[:500]
                report.failed += len(notes)
            session.commit()
    return report


def _plain(text: str) -> str:
    return text.replace("*", "").replace("_", "")


def push_title(lines: list[str]) -> str:
    return "PokeVault · prezzi cambiati" if len(lines) > 1 else "PokeVault · prezzo cambiato"


def push_body(lines: list[str]) -> str:
    body = "\n".join(_plain(x) for x in lines[:4])
    return body + (f"\n…e altre {len(lines) - 4}" if len(lines) > 4 else "")

