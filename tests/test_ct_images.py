"""Foto CardTrader: ultima riserva della catena, scaricate e servite da noi in due formati."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
import respx
from alembic import command
from sqlalchemy import create_engine, text

from cardbot import images
from cardbot.db import (Base, Collection, CollectionItem, CtBlueprint, CtImage, User, make_engine,
                        make_session_factory, utcnow)
from cardbot.prices import ct_images
from cardbot.prices.ct_images import (ct_sized, download_images, due_blueprints, product_ids, variant_urls,
                                      wanted_products)
from cardbot.web.search import image_url
from tests.test_app_api import logged, make_client  # noqa: F401 (fixture)
from tests.test_cardtrader import FakeCT, fixture
from tests.test_fase2 import _alembic

JPEG_S = b"\xff\xd8\xff\xe0" + b"s" * 200
JPEG_L = b"\xff\xd8\xff\xe0" + b"L" * 900
GENGAR = "https://www.cardtrader.com/uploads/blueprints/image/406751/"


@pytest.fixture
def sessions():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return make_session_factory(engine)


def add_item(s, pid: int | None, image: str | None = None, kind: str = "collection", name: str = "Gengar ex"):
    user = s.query(User).first() or User(wa_id="393330000000")
    s.add(user)
    s.flush()
    col = s.query(Collection).filter_by(user_id=user.id, kind=kind).first()
    if col is None:
        col = Collection(user_id=user.id, name=kind, kind=kind)
        s.add(col)
        s.flush()
    item = CollectionItem(collection_id=col.id, card_id=f"30th-{pid}", catalog_lang="en", variant="holo", lang="it",
                          quantity=1, name=name, id_product=pid, image=image)
    s.add(item)
    s.flush()
    return item


# --- indirizzi e formati ----------------------------------------------------------------------------------------

def test_variant_urls_small_and_large_from_the_preview():
    small, large = variant_urls("https://cardtrader.com/uploads/blueprints/image/406751/"
                                "preview_406751-gengar-ex-090-128.jpg")
    assert small == GENGAR + "preview_406751-gengar-ex-090-128.jpg"
    assert large == GENGAR + "show_406751-gengar-ex-090-128.jpg"
    assert variant_urls(GENGAR + "show_x.jpg") == (GENGAR + "preview_x.jpg", GENGAR + "show_x.jpg")


def test_our_urls_have_two_sizes():
    assert ct_sized("/api/ct-images/406751", "low") == "/api/ct-images/406751/small"
    assert ct_sized("/api/ct-images/406751/small", "high") == "/api/ct-images/406751/large"
    assert image_url("/api/ct-images/406751") == "/api/ct-images/406751/small"
    assert image_url("/api/ct-images/406751/small", "high") == "/api/ct-images/406751/large"


def test_product_ids_from_card_and_variants():
    card = {"pricing": {"cardmarket": {"idProduct": 907697}},
            "variants_detailed": [{"type": "reverse", "pricing": {"cardmarket": {"idProduct": 907698}}}],
            "set": {"cardmarket": {"idProduct": 1}}}   # fuori dai prezzi: ignorato
    assert product_ids(card) == [907697, 907698]
    assert product_ids({}) == []


# --- quali foto scaricare ---------------------------------------------------------------------------------------

def test_only_cards_without_a_photo_are_wanted(sessions):
    with sessions() as s:
        add_item(s, 907697)                                        # senza foto: serve
        add_item(s, 907685, image="https://assets.tcgdex.net/x")   # ha già una foto
        add_item(s, 907688, kind="wishlist")                       # nei desideri, senza foto: serve
        add_item(s, None)                                          # senza prodotto Cardmarket: non collegabile
        s.commit()
        assert wanted_products(s) == {907697, 907688}


def test_missing_photos_are_retried_after_30_days(sessions):
    now = utcnow()
    with sessions() as s:
        s.add(CtBlueprint(blueprint_id=1, expansion_id=4679, id_product=10, name="A"))
        s.add(CtBlueprint(blueprint_id=2, expansion_id=4679, id_product=20, name="B"))
        s.add(CtImage(blueprint_id=1, status="missing", fetched_at=now - timedelta(days=31)))
        s.add(CtImage(blueprint_id=2, status="missing", fetched_at=now - timedelta(days=2)))
        s.commit()
        assert [b.blueprint_id for b in due_blueprints(s, {10, 20}, now)] == [1]


# --- download --------------------------------------------------------------------------------------------------

@respx.mock
async def test_download_reads_the_export_once_then_saves_both_sizes(sessions):
    with sessions() as s:
        add_item(s, 907697)
        add_item(s, 907685, name="Cosmog")
        # catalogo salvato prima della colonna image_url: l'indirizzo si recupera dall'export
        for bp in fixture("blueprints_4679.json"):
            for pid in bp["card_market_ids"]:
                s.add(CtBlueprint(blueprint_id=bp["id"], expansion_id=4679, id_product=pid, name=bp["name"]))
        s.commit()
    gengar_s = respx.get(url__regex=r".*/406751/preview_.*").mock(return_value=httpx.Response(200, content=JPEG_S))
    gengar_l = respx.get(url__regex=r".*/406751/show_.*").mock(return_value=httpx.Response(200, content=JPEG_L))
    respx.get(url__regex=r".*/406739/.*").mock(return_value=httpx.Response(404))   # Cosmog: nessuna foto
    ct = FakeCT()
    report = await download_images(sessions, ct, http=httpx.AsyncClient(), pause=0)
    assert (report.downloaded, report.missing, report.exports) == (1, 1, 1) and ct.exported == [4679]
    assert gengar_s.called and gengar_l.called
    assert str(gengar_s.calls.last.request.url).startswith("https://www.cardtrader.com/")
    with sessions() as s:
        gengar = s.get(CtImage, 406751)
        assert (gengar.status, gengar.small, gengar.large, gengar.content_type) == ("ok", JPEG_S, JPEG_L,
                                                                                   "image/jpeg")
        assert s.get(CtImage, 406739).status == "missing"
        assert s.query(CtBlueprint).filter_by(blueprint_id=406751).one().image_url.endswith(".jpg")
    # Secondo giro: niente da rifare, nessuna richiesta.
    again = await download_images(sessions, ct, http=httpx.AsyncClient(), pause=0)
    assert (again.downloaded, again.missing, again.exports) == (0, 0, 0) and gengar_s.call_count == 1


@respx.mock
async def test_network_errors_are_not_saved_as_missing(sessions):
    with sessions() as s:
        add_item(s, 907697)
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex",
                          image_url=GENGAR + "preview_g.jpg"))
        s.commit()
    respx.get(url__regex=r".*/406751/.*").mock(return_value=httpx.Response(503))
    report = await download_images(sessions, FakeCT(), http=httpx.AsyncClient(), pause=0)
    assert report.downloaded == report.missing == 0 and report.errors
    with sessions() as s:
        assert s.get(CtImage, 406751) is None   # si riprova al prossimo giro


@respx.mock
async def test_html_instead_of_an_image_is_not_saved(sessions):
    with sessions() as s:
        add_item(s, 907697)
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex",
                          image_url=GENGAR + "preview_g.jpg"))
        s.commit()
    respx.get(url__regex=r".*/406751/.*").mock(return_value=httpx.Response(200, content=b"<html>login</html>"))
    report = await download_images(sessions, FakeCT(), http=httpx.AsyncClient(), pause=0)
    assert report.missing == 1
    with sessions() as s:
        assert s.get(CtImage, 406751).small is None


# --- nella catena delle foto e nell'app ---------------------------------------------------------------------------

class NoPhotoCatalog:
    """Carta senza foto su TCGdex (in nessuna lingua), con il prodotto Cardmarket 907697."""

    async def get_card(self, lang, card_id):
        return {"id": card_id, "name": "Gengar ex", "localId": "090", "image": None,
                "set": {"id": "30th", "cardCount": {"official": 128}},
                "pricing": {"cardmarket": {"idProduct": 907697}}}


async def test_chain_uses_cardtrader_after_the_other_sources(sessions, monkeypatch):
    from cardbot.web.cards import card_image

    class Nothing:
        async def card(self, *a):
            return None

        async def pokemontcg(self, *a):
            return None

    monkeypatch.setattr(images, "resolver", Nothing())
    monkeypatch.setattr(ct_images.time, "monotonic", lambda: 5.0)   # macchina accesa da pochi secondi (come in CI)
    monkeypatch.setattr(ct_images, "index", ct_images.CtImageIndex())
    ct_images.index.bind(sessions)
    catalog = NoPhotoCatalog()
    card = await catalog.get_card("en", "30th-090")
    assert await card_image(catalog, "en", card) is None            # nessuna foto: segnaposto
    with sessions() as s:
        s.add(CtBlueprint(blueprint_id=406751, expansion_id=4679, id_product=907697, name="Gengar ex"))
        s.add(CtImage(blueprint_id=406751, status="ok", small=JPEG_S, large=JPEG_L, content_type="image/jpeg"))
        s.commit()
    ct_images.index.invalidate()
    assert await card_image(catalog, "en", card) == "/api/ct-images/406751"


def test_route_serves_both_sizes_only_after_login(make_client):
    client, sessions = logged(make_client)
    with sessions() as s:
        s.add(CtImage(blueprint_id=406751, status="ok", small=JPEG_S, large=JPEG_L, content_type="image/jpeg"))
        s.add(CtImage(blueprint_id=406739, status="missing"))
        s.commit()
    small = client.get("/api/ct-images/406751/small")
    assert small.status_code == 200 and small.content == JPEG_S and small.headers["content-type"] == "image/jpeg"
    assert "max-age" in small.headers["cache-control"]
    assert client.get("/api/ct-images/406751/large").content == JPEG_L
    assert client.get("/api/ct-images/406739/small").status_code == 404
    assert client.get("/api/ct-images/406751/huge").status_code == 404
    client.cookies.clear()
    assert client.get("/api/ct-images/406751/small").status_code == 401


# --- migrazione 0011 ----------------------------------------------------------------------------------------------

def test_migration_0011_is_additive_and_reversible(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0010")
    with create_engine(url).begin() as conn:
        conn.execute(text("INSERT INTO ct_blueprints (id, blueprint_id, expansion_id, id_product, name) "
                          "VALUES (1, 406751, 4679, 907697, 'Gengar ex')"))
    command.upgrade(cfg, "head")
    with create_engine(url).begin() as conn:
        assert conn.execute(text("SELECT blueprint_id, image_url FROM ct_blueprints")).all() == [(406751, None)]
        conn.execute(text("INSERT INTO ct_images (blueprint_id, status, fetched_at) VALUES (406751, 'ok', "
                          "'2026-12-09')"))
    command.downgrade(cfg, "0010")
    with create_engine(url).connect() as conn:
        assert conn.execute(text("SELECT blueprint_id, name FROM ct_blueprints")).all() == [(406751, "Gengar ex")]
        tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "ct_images" not in tables
