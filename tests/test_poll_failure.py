"""Se il job dei prezzi solleva un'eccezione, il proprietario riceve una push generica e l'eccezione viene rilanciata."""

from __future__ import annotations

import pytest

from cardbot.config import Settings
from cardbot.db import Base, User, make_engine, make_session_factory
from cardbot.jobs import poll

SECRET = "https://segreto.example/prezzi?token=abc123 Mario Rossi"


class FakePush:
    def __init__(self, fail: bool = False):
        self.sent: list[tuple] = []
        self.fail = fail

    async def send_to_user(self, user_id, title, body, url="/", tag="prezzi"):
        if self.fail:
            raise OSError("rete assente")
        self.sent.append((user_id, title, body, tag))
        return 1


@pytest.fixture
def setup(monkeypatch):
    engine = make_engine("sqlite://", create_tables=False)
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as s:
        s.add(User(wa_id="app:owner"))
        s.commit()
    push = FakePush()
    monkeypatch.setattr("cardbot.config.get_settings", lambda: Settings())
    monkeypatch.setattr("cardbot.db.make_engine", lambda *a, **k: engine)
    monkeypatch.setattr("cardbot.db.make_session_factory", lambda e: sessions)
    monkeypatch.setattr("cardbot.push.PushSender", lambda *a, **k: push)
    monkeypatch.setattr("cardbot.prices.ct_images.index.bind", lambda s: None)
    return push, sessions


def _boom(*a, **k):
    raise TimeoutError(SECRET)


def test_failure_sends_one_generic_push_and_reraises(setup, monkeypatch):
    push, _ = setup
    monkeypatch.setattr(poll, "run_poll", _boom)
    with pytest.raises(TimeoutError) as err:
        poll.main([])
    assert str(err.value) == SECRET
    assert len(push.sent) == 1
    _, title, body, tag = push.sent[0]
    assert title == "PokeVault · job dei prezzi fallito"
    assert "TimeoutError" in body
    assert "segreto" not in body and "Mario" not in body and "abc123" not in body
    assert tag == "job"


def test_failing_push_still_reraises_original(setup, monkeypatch):
    push, _ = setup
    push.fail = True
    monkeypatch.setattr(poll, "run_poll", _boom)
    with pytest.raises(TimeoutError):
        poll.main([])


def test_no_owner_still_reraises(setup, monkeypatch):
    push, sessions = setup
    with sessions() as s:
        s.query(User).delete()
        s.commit()
    monkeypatch.setattr(poll, "run_poll", _boom)
    with pytest.raises(TimeoutError):
        poll.main([])
    assert push.sent == []


def test_dry_run_sends_no_push(setup, monkeypatch):
    push, _ = setup
    monkeypatch.setattr(poll, "run_poll", _boom)
    with pytest.raises(TimeoutError):
        poll.main(["--dry-run"])
    assert push.sent == []


def test_success_sends_no_failure_push(setup, monkeypatch):
    push, _ = setup

    async def ok(*a, **k):
        return poll.PollReport(status="ok")

    monkeypatch.setattr(poll, "run_poll", ok)
    assert poll.main(["--dry-run"]) == 0
    assert push.sent == []
