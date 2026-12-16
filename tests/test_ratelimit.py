"""Limite di frequenza: limitatore unitario (orologio finto) e API di scansione, ricerca e inviti."""

import pytest
from fastapi import HTTPException

from cardbot.web import ratelimit as rl
from cardbot.web.ratelimit import MAX_TRACKED_KEYS, WINDOW_SECONDS, RateLimiter
from tests.test_app_api import PIN, logged, make_client  # noqa: F401 (fixture)


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rl.time, "monotonic", lambda: now[0])
    return now


def test_limiter_blocks_over_limit_and_resets(clock):
    lim = RateLimiter(3)
    for _ in range(3):
        lim.check("a")
    with pytest.raises(HTTPException) as e:
        lim.check("a")
    assert e.value.status_code == 429
    lim.check("b")                       # un'altra chiave è libera
    clock[0] += WINDOW_SECONDS + 1
    lim.check("a")


def test_limiter_window_slides(clock):
    lim = RateLimiter(2)
    lim.check("a")
    clock[0] += 40
    lim.check("a")
    clock[0] += 30                       # la prima è uscita dalla finestra, la seconda no
    lim.check("a")
    with pytest.raises(HTTPException):
        lim.check("a")


def test_limiter_memory_is_bounded(clock):
    lim = RateLimiter(1)
    for i in range(MAX_TRACKED_KEYS * 2):
        lim.check(i)
        clock[0] += 0.001
    assert len(lim.hits) <= MAX_TRACKED_KEYS


def test_scan_limit_per_user(make_client, clock):
    client, _ = logged(make_client)
    for _ in range(10):
        assert client.post("/api/scan", content=b"x").status_code == 200
    r = client.post("/api/scan", content=b"x")
    assert r.status_code == 429 and "scansioni" in r.json()["detail"]
    clock[0] += WINDOW_SECONDS + 1
    assert client.post("/api/scan", content=b"x").status_code == 200


def test_search_limit(make_client, clock):
    client, _ = logged(make_client)
    for _ in range(60):
        assert client.get("/api/search?q=pika").status_code == 200
    assert client.get("/api/search?q=pika").status_code == 429
    clock[0] += WINDOW_SECONDS + 1
    assert client.get("/api/search?q=pika").status_code == 200


def test_invite_limit_per_ip(make_client, clock):
    client, _ = logged(make_client)
    code = client.post("/api/invites").json()["code"]
    h1, h2 = {"X-Forwarded-For": "1.1.1.1"}, {"X-Forwarded-For": "2.2.2.2"}
    for _ in range(10):
        assert client.get(f"/api/invites/{code}", headers=h1).status_code == 200
    assert client.get(f"/api/invites/{code}", headers=h1).status_code == 429
    assert client.post(f"/api/invites/{code}/accept", json={"name": "Marco", "pin": "246810"},
                       headers=h1).status_code == 429
    assert client.get(f"/api/invites/{code}", headers=h2).status_code == 200
