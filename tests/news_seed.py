"""Avvisi finti per la pagina Novità (test dell'API e prova nel browser)."""

from datetime import timedelta

from cardbot.accounts import wishlist_of
from cardbot.db import CollectionItem, Notification, PriceSnapshot, Tracking, TrackingTarget, User, utcnow


def seed_news(s, user: User) -> None:
    now = utcnow()
    tr = Tracking(user_id=user.id, card_id="sv03.5-006", catalog_lang="en", variant="holo",
                  label="Charizard ex · 151 006/165", langs="it")
    s.add(tr)
    s.flush()
    tg = TrackingTarget(tracking_id=tr.id, langs="it", card_id="sv03.5-006", catalog_lang="en", id_product=2,
                        variant="holo", baseline=4.0)
    s.add(tg)
    s.flush()
    for days_ago, old, new, status in ((3, 3.5, 4.0, "sent"), (0, 4.0, 3.2, "failed")):
        snap = PriceSnapshot(series=f"cm:2:holo:{days_ago}", source="cardmarket", source_version=str(days_ago),
                             trend=new, fetched_at=now - timedelta(days=days_ago))
        s.add(snap)
        s.flush()
        s.add(Notification(user_id=user.id, target_id=tg.id, snapshot_id=snap.id, old_value=old, new_value=new,
                           text="", status=status, created_at=now - timedelta(days=days_ago, minutes=5)))
    wl = wishlist_of(s, user)
    s.flush()
    s.add(CollectionItem(collection_id=wl.id, card_id="sv03.5-025", catalog_lang="en", variant="normal", lang="it",
                         quantity=1, name="Pikachu", set_name="151", number_label="025/165", unit_price=1.8,
                         target_price=2.0, target_notified_at=now - timedelta(days=1)))
    # un avviso vecchio (oltre i 60 giorni) che non deve comparire
    s.add(CollectionItem(collection_id=wl.id, card_id="sv03.5-001", catalog_lang="en", variant="normal", lang="it",
                         quantity=1, name="Bulbasaur", unit_price=0.2, target_price=0.5,
                         target_notified_at=now - timedelta(days=90)))
    s.commit()
