"""Job giornaliero e outbox: idempotenza, notifiche dell'app, errori di invio."""

import os
from datetime import timedelta

import pytest

from cardbot.alerts.outbox import SendReport, send_pending
from cardbot.alerts.sources import PriceData
from cardbot.db import Base, Notification, PriceSnapshot, Tracking, TrackingTarget, User, make_engine, \
    make_session_factory, utcnow
from cardbot.jobs.poll import PollReport, run_poll

WA = "393330000000"


def entry(pid: int, trend: float, **extra) -> dict:
    return {"idProduct": pid, "avg": trend, "low": trend * 0.6, "trend": trend, "avg1": trend,
            "avg7": trend, "avg30": trend, **extra}


class FakeGuide:
    name = "cardmarket_price_guide"

    def __init__(self):
        self.data: PriceData | None = None
        self.calls: list[str | None] = []

    def publish(self, version: str, *entries: dict) -> None:
        self.data = PriceData(source=self.name, version=version, etag=f'"{version}"',
                              entries={e["idProduct"]: e for e in entries})

    async def fetch(self, etag=None):
        self.calls.append(etag)
        if self.data and etag == self.data.etag:
            return None  # 304 Not Modified
        return self.data


class FakePush:
    """Notifiche dell'app: subscribed=False simula un utente che non le ha attivate."""

    def __init__(self, delivered: int = 1, subscribed: bool = True, fail: bool = False):
        self.delivered, self.subscribed, self.fail = delivered, subscribed, fail
        self.sent: list[tuple[int, str, str]] = []

    def has_subscriptions(self, user_id):
        return self.subscribed

    async def send_to_user(self, user_id, title, body, url="/#/collection", tag="prezzi"):
        if self.fail:
            raise RuntimeError("push service 500")
        self.sent.append((user_id, title, body))
        return self.delivered

    @property
    def bodies(self) -> list[str]:
        return [body for _, _, body in self.sent]


@pytest.fixture
def db():
    # TEST_DATABASE_URL=postgresql://… esegue questi test anche su Postgres (vincoli UNIQUE e savepoint reali).
    url = os.environ.get("TEST_DATABASE_URL", "sqlite://")
    engine = make_engine(url, create_tables=False)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as s:
        user = User(wa_id=WA, last_inbound_at=utcnow())
        s.add(user)
        s.flush()
        tr = Tracking(user_id=user.id, card_id="sv03.5-006", catalog_lang="en", variant="holo",
                      label="Charizard ex · 151 006/165", langs="it,ja")
        s.add(tr)
        s.flush()
        tr.targets.append(TrackingTarget(langs="it", card_id="sv03.5-006", catalog_lang="en", id_product=733601,
                                         variant="holo", shared_product=False, aggregated=True, baseline=8.0,
                                         baseline_at=utcnow()))
        tr.targets.append(TrackingTarget(langs="ja", card_id="SV2a-006", catalog_lang="ja", id_product=719448,
                                         variant="holo", shared_product=False, baseline=3.0, baseline_at=utcnow()))
        s.commit()
    return sessions


async def poll(db, guide, push, **kw):
    return await run_poll(db, guide, push=push, **kw)


def count(db, model, **filters):
    with db() as s:
        return s.query(model).filter_by(**filters).count()


async def test_change_above_threshold_notifies_once(db):
    guide, push = FakeGuide(), FakePush()
    guide.publish("2026-11-12T02:51", entry(733601, 9.5), entry(719448, 3.1))  # ITA +18,75%; JAP +3%
    report = await poll(db, guide, push)
    assert len(report.evaluation.notifications) == 1 and "🇮🇹" in report.evaluation.notifications[0]
    assert len(push.bodies) == 1 and "8,00 € → 9,50 €" in push.bodies[0]

    # Stesso file: la seconda richiesta è condizionale (304) e non succede nulla.
    report = await poll(db, guide, push)
    assert report.status == "invariato (304)" and guide.calls[-1] == '"2026-11-12T02:51"'
    # Anche forzando la rielaborazione della stessa versione: nessun doppione.
    report = await poll(db, guide, push, force=True)
    assert report.evaluation.notifications == []
    assert len(push.bodies) == 1 and count(db, Notification) == 1 and count(db, PriceSnapshot) == 2


async def test_baseline_moves_to_notified_value(db):
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 9.5), entry(719448, 3.0))
    await poll(db, guide, push)
    guide.publish("v2", entry(733601, 9.9), entry(719448, 3.0))   # +4% rispetto a 9,50: niente
    await poll(db, guide, push)
    guide.publish("v3", entry(733601, 11.0), entry(719448, 3.0))  # +15,8% rispetto a 9,50
    await poll(db, guide, push)
    assert len(push.bodies) == 2 and "9,50 € → 11,00 €" in push.bodies[1]
    with db() as s:
        assert s.query(TrackingTarget).filter_by(langs="it").one().baseline == 11.0


async def test_digest_groups_changes_of_the_same_user(db):
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 5.0))
    await poll(db, guide, push)
    assert len(push.sent) == 1
    _, title, body = push.sent[0]
    assert "🇮🇹" in body and "🇯🇵" in body and title == "PokeVault · prezzi cambiati"


async def test_old_whatsapp_users_get_push_too(db):
    """L'ultimo messaggio in chat non conta più: niente finestra di 24 ore, niente template."""
    with db() as s:
        s.query(User).one().last_inbound_at = utcnow() - timedelta(days=30)
        s.commit()
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, push)
    assert report.sending.notifications_sent == 1 and "8,00 € → 12,00 €" in push.bodies[0]


async def test_failed_send_is_retried_next_run(db):
    guide = FakeGuide()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, FakePush(fail=True))
    assert report.sending.failed == 1 and count(db, Notification, status="failed") == 1
    ok = FakePush()
    await poll(db, guide, ok)  # file invariato (304), ma l'invio fallito viene ritentato
    assert len(ok.sent) == 1 and count(db, Notification, status="sent") == 1


async def test_rows_left_in_sending_are_never_resent(db):
    """Crash durante l'invio: meglio perdere l'avviso che mandarlo due volte."""
    guide = FakeGuide()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    await poll(db, guide, None)  # nessun canale: la notifica resta pending
    with db() as s:
        s.query(Notification).one().status = "sending"
        s.commit()
    push = FakePush()
    await send_pending(db, push)
    assert push.sent == []


async def test_dry_run_saves_nothing(db):
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, push, dry_run=True)
    assert len(report.evaluation.notifications) == 1 and "dry-run" in report.status
    assert push.bodies == [] and count(db, Notification) == 0 and count(db, PriceSnapshot) == 0
    with db() as s:
        assert s.query(TrackingTarget).filter_by(langs="it").one().baseline == 8.0


async def test_inactive_tracking_is_ignored(db):
    with db() as s:
        s.query(Tracking).one().active = False
        s.commit()
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 50.0), entry(719448, 50.0))
    report = await poll(db, guide, push)
    assert report.evaluation.targets == 0 and push.bodies == []


async def test_reverse_uses_holo_fields_of_shared_product(db):
    with db() as s:
        t = s.query(TrackingTarget).filter_by(langs="it").one()
        t.variant, t.shared_product, t.baseline = "reverse", True, 0.36
        s.commit()
    guide, push = FakeGuide(), FakePush()
    # La normale sale moltissimo, la reverse (campi -holo) no: nessuna notifica per ITA.
    guide.publish("v1", entry(733601, 30.0, **{"trend-holo": 0.4, "avg-holo": 0.4, "avg7-holo": 0.4}),
                  entry(719448, 3.0))
    report = await poll(db, guide, push)
    assert report.evaluation.notifications == []


async def test_product_missing_from_source_is_reported(db):
    guide, push = FakeGuide(), FakePush()
    guide.publish("v1", entry(733601, 8.0))
    report = await poll(db, guide, push)
    assert report.evaluation.missing_products == [719448]


async def test_push_delivers_digest(db):
    guide, push = FakeGuide(), FakePush(delivered=2)
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, push)
    assert report.sending.pushed == 2 and report.sending.notifications_sent == 1
    _, title, body = push.sent[0]
    assert title == "PokeVault · prezzo cambiato" and "*" not in body and "8,00 € → 12,00 €" in body
    with db() as s:
        n = s.query(Notification).one()
        assert n.status == "sent" and n.wamid == "push" and n.sent_at is not None


async def test_no_device_received_it_means_failed(db):
    guide = FakeGuide()
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, FakePush(delivered=0))
    assert report.sending.failed == 1 and count(db, Notification, status="failed") == 1


async def test_user_without_app_notifications_is_skipped_not_failed(db):
    """Senza notifiche attive il job non fallisce ogni giorno: l'avviso è saltato e non viene ritentato."""
    guide, push = FakeGuide(), FakePush(subscribed=False)
    guide.publish("v1", entry(733601, 12.0), entry(719448, 3.0))
    report = await poll(db, guide, push)
    assert report.sending.failed == 0 and report.sending.skipped == 1 and push.sent == []
    assert count(db, Notification, status="skipped") == 1
    later = FakePush()
    await poll(db, guide, later)  # anche se le attiva dopo, il vecchio avviso non riparte
    assert later.sent == []


def test_summary_reports_push_counts():
    text = PollReport(status="ok", sending=SendReport(pushed=2, messages=1, notifications_sent=3, skipped=1)).summary()
    assert "2 dispositivi" in text and "1 saltati" in text and "WhatsApp" not in text
