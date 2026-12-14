"""Scadenza delle sessioni dell'app: inattività e durata massima dalla creazione."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from cardbot.db import AppSession, utcnow

SESSION_DAYS = 400        # durata massima dalla creazione (i browser limitano i cookie a circa 400 giorni)
SESSION_IDLE_DAYS = 90    # inattività massima


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def is_expired(row: AppSession, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return (now - _aware(row.last_seen_at) > timedelta(days=SESSION_IDLE_DAYS)
            or now - _aware(row.created_at) > timedelta(days=SESSION_DAYS))


def purge_expired_sessions(session: Session, now: datetime | None = None) -> int:
    """Cancella le sessioni scadute (stesso criterio di `is_expired`); ritorna quante righe."""
    now = now or utcnow()
    n = (session.query(AppSession)
         .filter(or_(AppSession.last_seen_at < now - timedelta(days=SESSION_IDLE_DAYS),
                     AppSession.created_at < now - timedelta(days=SESSION_DAYS)))
         .delete(synchronize_session=False))
    session.commit()
    return n
