"""Pagina Novità: gli avvisi restano consultabili nell'app anche se la notifica non arriva."""

from cardbot.db import User
from tests.news_seed import seed_news
from tests.test_app_api import logged, make_client  # noqa: F401 (fixture)


def test_news_lists_price_and_wishlist_alerts_newest_first(make_client):
    client, sessions = logged(make_client)
    with sessions() as s:
        seed_news(s, s.query(User).one())
    body = client.get("/api/news").json()
    assert body["days"] == 60
    items = body["items"]
    assert [(i["kind"], i["name"]) for i in items] == [
        ("price", "Charizard ex"), ("wish", "Pikachu"), ("price", "Charizard ex")]
    latest = items[0]
    assert latest["where"] == "151 006/165" and latest["old"] == 4.0 and latest["new"] == 3.2
    assert latest["pct"] == -20.0 and latest["tag"] == "🇮🇹" and latest["langs"] == ["it"] and latest["graded"] is None
    assert latest["delivered"] is False and latest["delivery"] == "notifica non arrivata"
    assert items[2]["delivered"] is True and items[2]["delivery"] == "notifica inviata"
    wish = items[1]
    assert wish["new"] == 1.8 and wish["target"] == 2.0 and wish["where"] == "151 025/165"


def test_news_is_private_and_requires_login(make_client):
    client, _ = make_client()
    assert client.get("/api/news").status_code == 401
    client, _ = logged(make_client)
    assert client.get("/api/news").json()["items"] == []
