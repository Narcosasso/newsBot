"""Server per i test smoke dell'interfaccia (web/e2e): l'app vera con il catalogo finto delle fixture.

Nessuna richiesta esterna: catalogo dai file in tests/fixtures/tcgdex, niente Scrydex né pokemontcg.io, cambio e PSA finti.
Database SQLite in un file temporaneo con una piccola collezione: carte con e senza foto, con e senza prezzo, nome accentato.

    python -m tests.e2e_server            # porta 8765 (E2E_PORT per cambiarla), serve web/dist
"""

from __future__ import annotations

import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

import uvicorn

from cardbot import images
from cardbot.app import Container, create_app
from cardbot.collections.service import get_or_create_collection, today, upsert_item
from cardbot.config import Settings
from cardbot.db import PriceHistory, get_or_create_user, make_engine, make_session_factory, utcnow
from cardbot.prices.service import PriceService
from cardbot.push import PushSender
from cardbot.recognition.matcher import CardMatcher
from tests.conftest import CHARIZARD_FILTERS, FakeCatalog
from tests.test_app_api import FakeFx, FakeReader
from tests.test_graded import FakeGraded

PIN = "482915"
OWNER = "393330000000"
WEB_DIST = Path(__file__).parents[1] / "web" / "dist"
TCGDEX = "https://assets.tcgdex.net/en/sv/sv03.5"

# (card_id, nome, set, numero, quantità, prezzo, id_product, foto)
CARDS = [
    ("sv03.5-199", "Charizard ex", "151", "199/165", 1, 305.81, 1, f"{TCGDEX}/199/low.webp"),
    ("sv03.5-006", "Charizard ex", "151", "006/165", 2, 3.50, 2, f"{TCGDEX}/006/low.webp"),
    ("30th-c-022", "Palkia", "30th Classic Collection", "022/30", 1, 12.53, None, None),
    ("xy-flabebe", "Flabébé", "Fiamme Fantasma", "154/128", 1, None, None, None),
]

RARITY = {"sv03.5-199": "Special illustration rare", "sv03.5-006": "Double rare", "30th-c-022": "Rare"}
# Dettagli della copia: una gradata comprata, una giocata comprata, le altre NM senza acquisto.
DETAILS = {
    "sv03.5-199": {"grading_company": "PSA", "grade": "10", "purchase_price": 250.0, "purchase_date": date(2026, 10, 3)},
    "sv03.5-006": {"condition": "EX", "purchase_price": 2.0},
}


async def _no_scrydex(base: str) -> bool:
    return False


async def _no_ptcg(*args) -> None:
    return None


def seed(sessions) -> None:
    with sessions() as s:
        user, _ = get_or_create_user(s, OWNER)
        user.display_name = "Test"
        col = get_or_create_collection(s, user, "Le mie carte")
        for card_id, name, set_name, number, qty, price, pid, image in CARDS:
            item = upsert_item(s, col, card_id=card_id, catalog_lang="en", variant="holo", lang="it", quantity=qty,
                               name=name, set_id=card_id.rsplit("-", 1)[0], set_name=set_name, image=image)
            item.number_label, item.unit_price, item.id_product = number, price, pid
            item.price_updated_at = utcnow()
            item.rarity = RARITY.get(card_id)
            for field, value in DETAILS.get(card_id, {}).items():
                setattr(item, field, value)
        for days_ago in (3, 2, 1):      # storico: il Charizard 199 sale, il 006 resta fermo
            day = today() - timedelta(days=days_ago)
            s.add(PriceHistory(id_product=1, fields="base", day=day, trend=300.0 - days_ago * 2))
            s.add(PriceHistory(id_product=2, fields="base", day=day, trend=3.5))
        s.commit()


def build_app():
    # File temporaneo, non ":memory:": con il database in memoria tutte le richieste parallele dei test condividono
    # un'unica connessione SQLite, che sotto carico dà errori ("bad parameter or other API misuse").
    url = f"sqlite:///{tempfile.mkdtemp(prefix='pokevault-e2e-')}/e2e.db"
    settings = Settings(app_pin=PIN, allowed_wa_ids=OWNER, database_url=url, web_dist=str(WEB_DIST))
    sessions = make_session_factory(make_engine(url))
    seed(sessions)
    images.resolver.check = _no_scrydex
    images.resolver.pokemontcg = _no_ptcg
    catalog = FakeCatalog(searches={
        ("en", CHARIZARD_FILTERS): "search_en_charizard.json",
        ("en", frozenset({"name": "Charizard ex"}.items())): "search_en_name_charizard_ex.json",
    })
    c = Container(settings, sessions, whatsapp=None, engine=None, catalog=catalog,
                  prices=PriceService(catalog, graded=FakeGraded()), matcher=CardMatcher(catalog),
                  reader=FakeReader(), fx=FakeFx(), push=PushSender(sessions))
    return create_app(c)


if __name__ == "__main__":
    if not (WEB_DIST / "index.html").exists():
        raise SystemExit("Manca web/dist: lancia prima 'npm run build' in web/")
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ.get("E2E_PORT", "8765")), log_level="warning")
