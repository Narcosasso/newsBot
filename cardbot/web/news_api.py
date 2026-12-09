"""Pagina «Novità» dell'app: gli ultimi avvisi (prezzi cambiati delle carte seguite e lista desideri).

Gli avvisi restano qui anche se la notifica push non è arrivata (telefono spento, notifiche non attive).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from cardbot.alerts.tracking import PSA10, target_tag
from cardbot.db import Collection, CollectionItem, Notification, TrackingTarget, User, utcnow

DAYS = 60
LIMIT = 200
DELIVERY = {"sent": "notifica inviata", "failed": "notifica non arrivata", "skipped": "notifiche dell'app non attive",
            "pending": "notifica in invio", "sending": "notifica in invio"}


def _iso(dt: datetime) -> str:
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def news_for(session: Session, user: User, days: int = DAYS) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=days)
    out: list[dict[str, Any]] = []
    rows = (session.query(Notification, TrackingTarget).join(TrackingTarget, Notification.target_id == TrackingTarget.id)
            .filter(Notification.user_id == user.id, Notification.created_at >= since)
            .order_by(Notification.created_at.desc()).limit(LIMIT).all())
    for n, t in rows:
        tracking = t.tracking
        name, _, where = tracking.label.partition(" · ")
        out.append({
            "kind": "price", "id": f"n{n.id}", "at": _iso(n.created_at), "name": name, "where": where,
            "card_id": tracking.card_id, "catalog_lang": tracking.catalog_lang, "variant": tracking.variant,
            "tag": target_tag(t), "langs": [x for x in (t.langs or "").split(",") if x],
            "graded": "PSA 10" if t.source == PSA10 else None,
            "currency": t.currency or "EUR", "old": n.old_value, "new": n.new_value,
            "pct": round((n.new_value - n.old_value) / n.old_value * 100, 1) if n.old_value else None,
            "delivery": DELIVERY.get(n.status, n.status), "delivered": n.status == "sent",
        })
    wishes = (session.query(CollectionItem).join(Collection)
              .filter(Collection.user_id == user.id, Collection.kind == "wishlist",
                      CollectionItem.target_notified_at.isnot(None), CollectionItem.target_notified_at >= since).all())
    for i in wishes:
        out.append({
            "kind": "wish", "id": f"w{i.id}", "at": _iso(i.target_notified_at), "name": i.name,
            "where": " ".join(x for x in (i.set_name, i.number_label) if x), "card_id": i.card_id,
            "catalog_lang": i.catalog_lang, "variant": i.variant, "currency": "EUR", "new": i.unit_price,
            "target": i.target_price,
        })
    out.sort(key=lambda x: x["at"], reverse=True)
    return out[:LIMIT]


def add_news_routes(router: APIRouter, current_user: Callable, db: Callable) -> None:

    @router.get("/news")
    def news(user: User = Depends(current_user), session: Session = Depends(db)) -> dict[str, Any]:
        return {"days": DAYS, "items": news_for(session, user)}
