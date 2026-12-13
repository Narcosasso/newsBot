"""Blocco dei tentativi di PIN: per IP, con blocco globale come ultima difesa."""

from fastapi.testclient import TestClient

from cardbot.web import api as api_mod
from cardbot.web.api import LOCK_SECONDS, MAX_GLOBAL_FAILURES, MAX_TRACKED_IPS, LoginGuard
from tests.test_app_api import PIN, logged, make_client  # noqa: F401 (fixture)

FRIEND_PIN = "246810"


def _login(client, pin, ip):
    return client.post("/api/login", json={"pin": pin}, headers={"X-Forwarded-For": ip})


def _fail(client, n, ip):
    for _ in range(n):
        assert _login(client, "000000", ip).status_code == 401


def test_lock_is_per_ip(make_client):
    client, _ = make_client()
    _fail(client, 5, "1.1.1.1")
    assert _login(client, PIN, "1.1.1.1").status_code == 429
    assert _login(client, PIN, "2.2.2.2").status_code == 200


def test_last_forwarded_value_counts(make_client):
    client, _ = make_client()
    for i in range(5):
        assert _login(client, "000000", "falso%d, 3.3.3.3" % i).status_code == 401
    assert _login(client, PIN, "altro, 3.3.3.3").status_code == 429
    assert _login(client, PIN, "falso0, 4.4.4.4").status_code == 200


def test_falls_back_to_connection_host(make_client):
    client, _ = make_client()
    for _ in range(5):
        assert client.post("/api/login", json={"pin": "000000"}).status_code == 401
    assert client.post("/api/login", json={"pin": PIN}).status_code == 429
    assert _login(client, PIN, "5.5.5.5").status_code == 200


def test_ip_is_free_after_lock_seconds(make_client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(api_mod.time, "monotonic", lambda: now[0])
    client, _ = make_client()
    _fail(client, 5, "1.1.1.1")
    assert _login(client, PIN, "1.1.1.1").status_code == 429
    now[0] += LOCK_SECONDS + 1
    assert _login(client, PIN, "1.1.1.1").status_code == 200


def test_global_lock_blocks_everyone(make_client):
    client, _ = make_client()
    for i in range(MAX_GLOBAL_FAILURES):  # mai 5 errori dallo stesso IP
        assert _login(client, "000000", "10.0.%d.%d" % (i // 4, i % 4)).status_code == 401
    assert _login(client, PIN, "9.9.9.9").status_code == 429


def test_invite_failures_count_for_the_ip(make_client):
    owner, _ = logged(make_client)
    code = owner.post("/api/invites").json()["code"]
    other = TestClient(owner.app)
    h = {"X-Forwarded-For": "7.7.7.7"}
    for _ in range(4):
        r = other.post(f"/api/invites/{code}/accept", json={"name": "Luca", "pin": PIN}, headers=h)
        assert r.status_code == 422
    assert _login(other, "000000", "7.7.7.7").status_code == 401   # quinto errore, dal login
    r = other.post(f"/api/invites/{code}/accept", json={"name": "Luca", "pin": FRIEND_PIN}, headers=h)
    assert r.status_code == 429
    assert _login(other, PIN, "8.8.8.8").status_code == 200


def test_memory_is_bounded():
    g = LoginGuard()
    g.global_locked_until = 0.0
    for i in range(MAX_TRACKED_IPS + 10):
        g.fail("ip%d" % i)
        g.global_failures.clear()  # la soglia globale qui non interessa
    assert len(g.failures) <= MAX_TRACKED_IPS


def test_expired_entries_are_pruned(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(api_mod.time, "monotonic", lambda: now[0])
    g = LoginGuard()
    for i in range(MAX_TRACKED_IPS):
        g.fail("ip%d" % i)
        g.global_failures.clear()
    now[0] += LOCK_SECONDS + 1
    g.fail("nuovo")
    assert len(g.failures) == 1
