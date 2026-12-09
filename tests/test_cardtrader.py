"""CardTrader: client in sola lettura con limiti di richieste, mappa carta -> blueprint, carte senza corrispondenza.

Fixture: risposte reali ridotte (30th Celebration, id 4679), senza i dati dei venditori.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import respx
from alembic import command
from sqlalchemy import create_engine, text

from cardbot.db import (
    Base, Collection, CollectionItem, CtBlueprint, CtExpansion, Tracking, TrackingTarget, User, make_engine,
    make_session_factory, utcnow,
)
from cardbot.prices.cardtrader import BASE, CardTraderClient, CardTraderError, RateLimiter
from cardbot.prices.ct_catalog import blueprint_rows, sync_catalog, unmatched_cards
from tests.test_app_api import PIN, make_client  # noqa: F401 (fixture)
from tests.test_fase2 import _alembic

FIX = Path(__file__).parent / "fixtures" / "cardtrader"


def fixture(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def client_with(clock: FakeClock) -> CardTraderClient:
    return CardTraderClient("tok", limiter=RateLimiter(clock=clock, sleep=clock.sleep), sleep=clock.sleep)


# --- client ------------------------------------------------------------------------------------------------------

@respx.mock
async def test_client_only_gets_with_token_and_filters_pokemon():
    route = respx.get(f"{BASE}/expansions").mock(return_value=httpx.Response(200, json=fixture("expansions.json")))
    exps = await client_with(FakeClock()).expansions()
    assert {e["game_id"] for e in exps} == {5} and 4679 in {e["id"] for e in exps}
    req = route.calls.last.request
    assert req.method == "GET" and req.headers["Authorization"] == "Bearer tok"


def test_client_has_no_write_methods():
    """Il token può comprare e vendere: il client non deve nemmeno saperlo fare."""
    public = {n for n in dir(CardTraderClient) if not n.startswith("_")}
    assert public == {"enabled", "expansions", "blueprints", "products"}
    source = (Path(__file__).parents[1] / "cardbot" / "prices" / "cardtrader.py").read_text()
    assert not any(f".{m}(" in source for m in ("post", "put", "patch", "delete", "request"))


@respx.mock
async def test_marketplace_calls_are_one_per_second():
    clock = FakeClock()
    respx.get(f"{BASE}/marketplace/products").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{BASE}/blueprints/export").mock(return_value=httpx.Response(200, json=[]))
    client = client_with(clock)
    start = clock.t
    await client.products(4679, "it")
    await client.blueprints(4679)        # gli altri endpoint non aspettano il marketplace
    await client.products(4679, "en")
    await client.products(4678, "jp")
    assert clock.t - start >= 2 * 1.0
    assert respx.calls.call_count == 4 and all(c.request.method == "GET" for c in respx.calls)
    assert respx.calls[0].request.url.params["language"] == "it"


async def test_global_window_200_requests_every_10_seconds():
    clock = FakeClock()
    limiter = RateLimiter(clock=clock, sleep=clock.sleep)
    for _ in range(200):
        await limiter.wait(False)
    assert clock.slept == []
    await limiter.wait(False)              # la 201ª aspetta che la prima esca dalla finestra
    assert clock.t - 1000.0 >= 10.0


@respx.mock
async def test_429_is_retried_with_backoff():
    clock = FakeClock()
    respx.get(f"{BASE}/expansions").mock(side_effect=[
        httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(429),
        httpx.Response(200, json=fixture("expansions.json"))])
    assert await client_with(clock).expansions()
    assert 3.0 in clock.slept and 2.0 in clock.slept


@respx.mock
async def test_errors_are_raised():
    respx.get(f"{BASE}/expansions").mock(return_value=httpx.Response(401))
    with pytest.raises(CardTraderError):
        await client_with(FakeClock()).expansions()


# --- mappa carta -> blueprint ------------------------------------------------------------------------------------

def test_blueprint_rows_use_card_market_ids():
    rows = blueprint_rows(4679, fixture("blueprints_4679.json"))
    got = {(r.blueprint_id, r.id_product, r.number) for r in rows}
    assert (406751, 907697, "090") in got           # Gengar ex 090/128 = TCGdex 30th-090 = Cardmarket 907697
    assert all(r.id_product for r in rows) and 399278 not in {r.blueprint_id for r in rows}   # divisore: niente id


class FakeCT:
    def __init__(self, fail: set[int] | None = None):
        self.fail = fail or set()
        self.exported: list[int] = []

    async def expansions(self):
        return [e for e in fixture("expansions.json") if e["game_id"] == 5]

    async def blueprints(self, expansion_id):
        self.exported.append(expansion_id)
        if expansion_id in self.fail:
            raise CardTraderError("CardTrader 500", 500)
        if expansion_id == 2310:
            raise CardTraderError("CardTrader 404", 404)   # espansione senza carte esportabili
        return fixture("blueprints_4679.json") if expansion_id == 4679 else []


@pytest.fixture
def sessions():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return make_session_factory(engine)


async def test_sync_exports_new_expansions_newest_first_in_blocks(sessions):
    ct = FakeCT()
    with sessions() as s:
        r = await sync_catalog(s, ct, limit=2)
        assert ct.exported == [4680, 4679] and r.pending == 2 and not r.complete
        assert s.query(CtBlueprint).filter_by(id_product=907697).one().blueprint_id == 406751
        r = await sync_catalog(s, ct, limit=10)
        assert ct.exported[2:] == [4678, 2310] and r.complete
        # Giro dopo: niente da rifare (le recenti si rileggono solo dopo 20 ore).
        ct.exported.clear()
        await sync_catalog(s, ct)
        assert ct.exported == []
        await sync_catalog(s, ct, now=utcnow() + timedelta(hours=21))
        assert sorted(ct.exported) == [2310, 4678, 4679, 4680]
        assert s.query(CtBlueprint).filter_by(expansion_id=4679).count() == 3   # sostituite, non duplicate


async def test_sync_error_on_one_expansion_does_not_stop_the_others(sessions):
    with sessions() as s:
        r = await sync_catalog(s, FakeCT(fail={4680}))
        assert r.errors and "4679" not in str(r.errors) and r.pending == 1
        assert s.get(CtExpansion, 4680).synced_at is None and s.get(CtExpansion, 4679).synced_at is not None
        assert s.get(CtExpansion, 2310).synced_at is not None and s.get(CtExpansion, 2310).blueprints == 0


async def test_unmatched_cards_are_listed(sessions):
    with sessions() as s:
        await sync_catalog(s, FakeCT())
        user = User(wa_id="393330000000")
        s.add(user)
        s.flush()
        col, wish = Collection(user_id=user.id, name="Mia"), Collection(user_id=user.id, name="Desideri",
                                                                          kind="wishlist")
        s.add_all([col, wish])
        s.flush()
        base = {"catalog_lang": "en", "variant": "holo", "lang": "it"}
        s.add_all([
            CollectionItem(collection_id=col.id, card_id="30th-090", name="Gengar ex", id_product=907697, **base),
            CollectionItem(collection_id=col.id, card_id="sv03.5-006", name="Charizard ex", set_name="151",
                           number_label="006/165", id_product=733601, **base),
            CollectionItem(collection_id=wish.id, card_id="xy-1", name="Senza prodotto", id_product=None, **base),
        ])
        tr = Tracking(user_id=user.id, card_id="30th-154", catalog_lang="en", variant="holo",
                      label="Gengar ex · 30th Celebration 154/128", langs="it")
        s.add(tr)
        s.flush()
        s.add(TrackingTarget(tracking_id=tr.id, langs="it", card_id="30th-154", catalog_lang="en", id_product=908355,
                             variant="holo"))
        s.commit()
        got = {(u.card_id, u.where, u.reason) for u in unmatched_cards(s)}
    assert got == {
        ("sv03.5-006", "collezione", "nessun blueprint CardTrader per questo prodotto"),
        ("xy-1", "lista desideri", "nessun prodotto Cardmarket noto"),
        ("30th-154", "carta seguita", "nessun blueprint CardTrader per questo prodotto"),
    }


# --- migrazione 0010 ---------------------------------------------------------------------------------------------

def test_migration_0010_is_additive_and_reversible(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0009")
    with create_engine(url).begin() as conn:
        conn.execute(text("INSERT INTO users (id, wa_id, created_at) VALUES (1, '393330000000', '2026-11-01')"))
        conn.execute(text("INSERT INTO collections (id, user_id, name, created_at) VALUES (1, 1, 'Mia', '2026-11-01')"))
        conn.execute(text(
            "INSERT INTO collection_items (id, collection_id, card_id, catalog_lang, variant, lang, quantity, name, "
            "unit_price, shared_product, needs_review, added_at, condition, grading_company, grade) VALUES "
            "(1, 1, '30th-090', 'en', 'holo', 'it', 2, 'Gengar ex', 1.5, 1, 0, '2026-11-02', 'NM', '', '')"))
    command.upgrade(cfg, "head")
    sessions = make_session_factory(create_engine(url))
    with sessions() as s:
        item = s.query(CollectionItem).one()
        assert (item.card_id, item.quantity, item.unit_price, item.collection.name) == ("30th-090", 2, 1.5, "Mia")
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex", number="090"))
        s.commit()
    sessions.kw["bind"].dispose()
    command.downgrade(cfg, "0009")
    with create_engine(url).connect() as conn:
        assert conn.execute(text("SELECT card_id, quantity FROM collection_items")).all() == [("30th-090", 2)]
        tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert not tables & {"ct_expansions", "ct_blueprints", "ct_prices"}


async def test_unmatched_report_text(sessions):
    from cardbot.jobs.cardtrader import unmatched_report
    assert "non ancora creata" in unmatched_report(sessions)
    with sessions() as s:
        await sync_catalog(s, FakeCT(), limit=2)
    text = unmatched_report(sessions)
    assert "2/4 espansioni" in text and "Tutte le carte hanno un blueprint" in text


# --- prezzi per lingua, condizione, reverse e Zero ---------------------------------------------------------------

from cardbot.db import CtPrice, JobState  # noqa: E402
from cardbot.prices.ct_prices import ROME as ROME_TZ, compact, summarize, take_snapshot, wanted  # noqa: E402


def test_summarize_separates_zero_condition_and_language():
    s = summarize(fixture("products_4679_it.json")["406751"], "it")
    assert s[("it", "NM", False, True)] == (1.06, 1.3, 13)      # CardTrader Zero
    assert s[("it", "NM", False, False)] == (0.11, 0.16, 15)    # altri venditori
    assert s[("it", "SP", False, True)][2] == 2
    # Escluse: l'offerta gradata e quelle in altre lingue (il filtro della richiesta non basta a fidarsi).
    assert sum(n for (_, _, n) in s.values()) == 30


class FakeMarket:
    def __init__(self):
        self.calls: list[tuple[int, str]] = []

    async def products(self, expansion_id, language):
        self.calls.append((expansion_id, language))
        return fixture("products_4679_it.json") if (expansion_id, language) == (4679, "it") else {}


def _owned(s, **item):
    user = s.query(User).first() or User(wa_id="393330000000")
    s.add(user)
    s.flush()
    col = s.query(Collection).filter_by(kind=item.pop("kind", "collection")).first()
    if col is None:
        col = Collection(user_id=user.id, name="Mia")
        s.add(col)
        s.flush()
    s.add(CollectionItem(collection_id=col.id, catalog_lang="en", variant="holo", name="x", **item))


@pytest.fixture
def mapped(sessions):
    with sessions() as s:
        s.add_all([CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex"),
                   CtBlueprint(blueprint_id=406742, expansion_id=4679, id_product=907688, name="Gimmighoul"),
                   CtBlueprint(blueprint_id=1, expansion_id=999, id_product=1, name="Altra")])
        _owned(s, card_id="30th-090", lang="it", id_product=907697)
        _owned(s, card_id="30th-090", lang="en", id_product=907697, condition="EX")
        s.commit()
    return sessions


def test_wanted_only_expansions_and_languages_of_my_cards(mapped):
    with mapped() as s:
        plan, bps = wanted(s)
    assert plan == {4679: {"it", "en"}} and bps == {406751}


async def test_snapshot_one_request_per_expansion_and_language(mapped):
    market = FakeMarket()
    r = await take_snapshot(mapped, market)
    assert market.calls == [(4679, "en"), (4679, "it")] and r.requests == 2 and r.blueprints == 1
    with mapped() as s:
        rows = s.query(CtPrice).all()
        assert {r.blueprint_id for r in rows} == {406751}       # Gimmighoul non è mia: non si salva
        zero = s.query(CtPrice).filter_by(lang="it", condition="NM", zero=True, reverse=False).one()
        assert (zero.low, zero.median, zero.offers, zero.period) == (1.06, 1.3, 13, "6h")
    # Rilancio subito dopo: nessuna richiesta (ultima lettura con meno di 5 ore).
    again = await take_snapshot(mapped, market)
    assert "salto" in again.status and len(market.calls) == 2
    await take_snapshot(mapped, market, now=utcnow() + timedelta(hours=6))
    assert len(market.calls) == 4


def test_compaction_after_7_days_one_row_per_day(sessions):
    from datetime import datetime
    from cardbot.prices.ct_prices import ROME
    day = datetime(2026, 11, 20, tzinfo=ROME)
    with sessions() as s:
        for h, (low, med, n) in zip((4, 10, 16, 22), ((1.0, 2.0, 10), (0.9, 2.2, 12), (1.1, 1.8, 8), (1.2, 2.1, 10))):
            s.add(CtPrice(blueprint_id=1, lang="it", condition="NM", reverse=False, zero=True, period="6h",
                          taken_at=day.replace(hour=h), low=low, median=med, offers=n))
        s.add(CtPrice(blueprint_id=1, lang="it", condition="NM", reverse=False, zero=True, period="6h",
                      taken_at=datetime(2026, 12, 8, 10, tzinfo=ROME), low=1, median=2, offers=5))
        assert compact(s, datetime(2026, 12, 9, 12, tzinfo=ROME)) == 4
        s.commit()
        rows = s.query(CtPrice).order_by(CtPrice.taken_at).all()
        assert [(r.period, r.low, r.median, r.offers) for r in rows] == [("day", 0.9, 2.05, 10), ("6h", 1, 2, 5)]
        assert compact(s, datetime(2026, 12, 9, 12, tzinfo=ROME)) == 0     # idempotente


def test_daily_values_older_than_400_days_are_deleted(sessions):
    from datetime import datetime
    from cardbot.prices.ct_prices import ROME, prune
    now = datetime(2026, 12, 9, 12, tzinfo=ROME)
    with sessions() as s:
        for days, period in ((401, "day"), (399, "day"), (401, "6h")):
            s.add(CtPrice(blueprint_id=1, lang="it", condition="NM", reverse=period == "6h", zero=True, period=period,
                          taken_at=now - timedelta(days=days), low=1, median=2, offers=3))
        s.flush()
        assert prune(s, now) == 1
        s.commit()
        assert sorted((r.period, r.reverse) for r in s.query(CtPrice)) == [("6h", True), ("day", False)]


async def test_job_runs_catalog_then_prices(sessions):
    from cardbot.jobs.cardtrader import run_all

    class Both(FakeCT, FakeMarket):
        def __init__(self):
            FakeCT.__init__(self)
            FakeMarket.__init__(self)

    with sessions() as s:
        _owned(s, card_id="30th-090", lang="it", id_product=907697)
        s.commit()
    text = await run_all(sessions, Both())
    assert "4 espansioni lette" in text and "1 richieste al marketplace" in text
    with sessions() as s:
        assert s.query(CtPrice).count() > 0 and s.get(JobState, "cardtrader_prices") is not None


# --- storico per la pagina carta ---------------------------------------------------------------------------------

def _reading(s, when, median, low=None, lang="it", zero=True, period="6h", condition="NM", offers=10):
    s.add(CtPrice(blueprint_id=406751, lang=lang, condition=condition, reverse=False, zero=zero, period=period,
                  taken_at=when, low=low if low is not None else median / 2, median=median, offers=offers))


def test_history_ranges_current_change_and_since(sessions):
    from cardbot.prices.ct_prices import history
    now = utcnow()
    with sessions() as s:
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex"))
        for days, med in ((20, 1.5), (10, 1.8)):
            _reading(s, now - timedelta(days=days), med, period="day")
        for hours, med in ((30, 1.9), (18, 2.1), (12, 2.0), (6, 2.2), (0, 2.4)):
            _reading(s, now - timedelta(hours=hours), med)
        _reading(s, now, 0.7, zero=False)
        _reading(s, now, 3.0, lang="en")
        s.commit()
        day = history(s, 907697, "it", range_key="1G", now=now)
        assert [p["value"] for p in day["points"]] == [2.1, 2.0, 2.2, 2.4] and not day["daily"]
        assert day["current"]["value"] == 2.4 and day["change"] == {"abs": 0.3, "pct": 14.3} and day["complete"]
        month = history(s, 907697, "it", range_key="1M", now=now)
        assert month["daily"] and month["points"][0]["value"] == 1.5 and not month["complete"]
        assert month["since"] == (now - timedelta(days=20)).astimezone(ROME_TZ).date().isoformat()
        low = history(s, 907697, "it", metric="low", range_key="1G", now=now)
        assert low["current"]["value"] == 1.2
        other = history(s, 907697, "it", zero=False, now=now)
        assert other["current"]["value"] == 0.7 and other["change"] is None
        assert set(month["langs"]) == {"it", "en"} and month["conditions"] == ["NM"]
        assert history(s, 1, "it")["available"] is False
        assert history(s, 907697, "ja", now=now)["points"] == []


def test_history_api(make_client):
    client, sessions = make_client()
    with sessions() as s:
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex"))
        _reading(s, utcnow(), 2.0)
        s.commit()
    assert client.get("/api/cardtrader/907697").status_code == 401
    assert client.post("/api/login", json={"pin": PIN}).status_code == 200
    d = client.get("/api/cardtrader/907697?lang=it&range=1S&metric=median&zero=true").json()
    assert d["available"] and d["current"]["value"] == 2.0 and d["range"] == "1S"


# --- migrazione 0011: via le tabelle dell'analisi «Tengo o vendo?» ------------------------------------------------

def test_migration_0011_drops_analysis_tables_and_keeps_collections(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0010")
    with create_engine(url).begin() as conn:
        conn.execute(text("INSERT INTO users (id, wa_id, created_at) VALUES (1, '393330000000', '2026-11-01')"))
        conn.execute(text("INSERT INTO collections (id, user_id, name, created_at) VALUES (1, 1, 'Mia', '2026-11-01')"))
        conn.execute(text(
            "INSERT INTO collection_items (id, collection_id, card_id, catalog_lang, variant, lang, quantity, name, "
            "unit_price, shared_product, needs_review, added_at, condition, grading_company, grade) VALUES "
            "(1, 1, '30th-090', 'en', 'holo', 'it', 2, 'Gengar ex', 1.5, 1, 0, '2026-11-02', 'NM', 'PSA', '10')"))
        conn.execute(text("INSERT INTO product_info (id_product, id_expansion, name) VALUES (907697, 6400, 'Gengar ex')"))
        conn.execute(text("INSERT INTO set_stats (id, id_expansion, day, cards, total_trend) "
                          "VALUES (1, 6400, '2026-11-30', 120, 900.0)"))
        conn.execute(text("INSERT INTO ct_prices (id, blueprint_id, lang, condition, reverse, zero, period, taken_at, "
                          "low, median, offers) VALUES (1, 406751, 'it', 'NM', 0, 1, '6h', '2026-12-09', 1, 2, 3)"))

    def tables():
        with create_engine(url).connect() as conn:
            return {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}

    command.upgrade(cfg, "head")
    assert not tables() & {"product_info", "set_stats"}
    sessions = make_session_factory(create_engine(url))
    with sessions() as s:
        item = s.query(CollectionItem).one()
        assert (item.card_id, item.quantity, item.grading_company, item.grade, item.collection.name) == (
            "30th-090", 2, "PSA", "10", "Mia")
        assert s.query(CtPrice).one().median == 2
    sessions.kw["bind"].dispose()
    command.downgrade(cfg, "0010")
    assert {"product_info", "set_stats"} <= tables()
    with create_engine(url).connect() as conn:
        assert conn.execute(text("SELECT card_id, quantity FROM collection_items")).all() == [("30th-090", 2)]
