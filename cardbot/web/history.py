"""Storico giornaliero dei prezzi Cardmarket salvato dal job (carte in collezione e seguite)."""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from cardbot.db import PriceHistory


def cardmarket_history(session: Session, pid: int, price: float) -> list[tuple[date, float]]:
    """Storico giornaliero del prodotto; tra campi base e "-holo" quello che corrisponde al prezzo attuale."""
    best: list[tuple[date, float]] = []
    for fields in ("base", "holo"):
        rows = (session.query(PriceHistory).filter_by(id_product=pid, fields=fields)
                .order_by(PriceHistory.day).all())
        points = [(r.day, r.trend) for r in rows if r.trend]
        if points and (not best or abs(points[-1][1] - price) < abs(best[-1][1] - price)):
            best = points
    return best
