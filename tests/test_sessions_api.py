"""Dispositivi: elenco delle sessioni, chiusura di una sessione, «esci da tutti i dispositivi»."""
from datetime import timedelta

from fastapi.testclient import TestClient

from cardbot.db import AppSession, utcnow
from tests.test_app_api import PIN, logged, make_client  # noqa: F401 (fixture)


def _second_login(client):
    other = TestClient(client.app)
    assert other.post("/api/login", json={"pin": PIN}, headers={"user-agent": "Altro/1.0"}).status_code == 200
    return other


def test_sessions_list_marks_current_and_hides_secrets(make_client):
    client, _ = logged(make_client)
    _second_login(client)
    r = client.get("/api/sessions")
    assert r.status_code == 200
    rows = r.json()["sessions"]
    assert len(rows) == 2 and sum(x["current"] for x in rows) == 1
    assert set(rows[0]) == {"id", "user_agent", "created_at", "last_seen_at", "current"}
    assert "token" not in r.text and "pv_session" not in r.text


def test_sessions_require_login(make_client):
    client, _ = make_client()
    assert client.get("/api/sessions").status_code == 401
    assert client.post("/api/sessions/logout-all").status_code == 401
    assert client.delete("/api/sessions/1").status_code == 401


def test_sessions_are_isolated_between_users(make_client):
    owner, _ = logged(make_client)
    code = owner.post("/api/invites").json()["code"]
    friend = TestClient(owner.app)
    assert friend.post(f"/api/invites/{code}/accept", json={"name": "Marco", "pin": "246810"}).status_code == 200
    mine = owner.get("/api/sessions").json()["sessions"]
    theirs = friend.get("/api/sessions").json()["sessions"]
    assert len(mine) == 1 and len(theirs) == 1 and mine[0]["id"] != theirs[0]["id"]
    assert friend.delete("/api/sessions/%d" % mine[0]["id"]).status_code == 404
    assert friend.delete("/api/sessions/99999").status_code == 404
    assert owner.get("/api/me").status_code == 200
    assert friend.post("/api/sessions/logout-all").status_code == 200
    assert owner.get("/api/me").status_code == 200
    assert friend.get("/api/me").status_code == 401


def test_delete_closes_another_session(make_client):
    client, _ = logged(make_client)
    other = _second_login(client)
    target = next(x for x in client.get("/api/sessions").json()["sessions"] if not x["current"])
    assert client.delete("/api/sessions/%d" % target["id"]).status_code == 200
    assert other.get("/api/me").status_code == 401
    assert client.get("/api/me").status_code == 200


def test_logout_all_keeping_current(make_client):
    client, _ = logged(make_client)
    other = _second_login(client)
    assert client.post("/api/sessions/logout-all?keep_current=true").json()["closed"] == 1
    assert other.get("/api/me").status_code == 401
    assert client.get("/api/me").status_code == 200


def test_logout_all_including_current(make_client):
    client, _ = logged(make_client)
    other = _second_login(client)
    assert client.post("/api/sessions/logout-all").json()["closed"] == 2
    assert other.get("/api/me").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_expired_sessions_are_not_listed(make_client):
    client, sessions = logged(make_client)
    _second_login(client)
    with sessions() as s:
        row = s.query(AppSession).order_by(AppSession.id.desc()).first()
        row.last_seen_at = utcnow() - timedelta(days=91)
        s.commit()
    rows = client.get("/api/sessions").json()["sessions"]
    assert len(rows) == 1 and rows[0]["current"]
