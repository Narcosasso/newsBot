"""/health risponde 503 finché il database non è alla versione "head" delle migrazioni del codice."""

from __future__ import annotations

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from cardbot.app import Container, create_app
from cardbot.config import Settings
from cardbot.db import make_engine, make_session_factory
from cardbot.schema import head_revisions
from tests.test_fase2 import _alembic


def _client(url: str, engine=None) -> TestClient:
    engine = engine or create_engine(url)
    settings = Settings(database_url=url, web_dist="/nonexistent")
    return TestClient(create_app(Container(settings, make_session_factory(engine), whatsapp=None, engine=None)))


def test_health_is_503_until_the_schema_is_at_head(tmp_path):
    url = f"sqlite:///{tmp_path / 'h.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0007")
    client = _client(url)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["schema"] == "0007" and r.json()["expected"] in head_revisions()

    command.upgrade(cfg, "head")          # il deploy esegue la migrazione: la stessa revisione diventa pronta
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "schema": "head"}


def test_health_is_503_on_an_empty_database(tmp_path):
    url = f"sqlite:///{tmp_path / 'e.db'}"
    command.upgrade(_alembic(url), "base")    # crea solo alembic_version, vuota
    assert _client(url).get("/health").status_code == 503


def test_health_is_ok_with_tables_created_by_the_app(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    r = _client(url, make_engine(url)).get("/health")    # sviluppo e test: SQLite senza Alembic
    assert r.status_code == 200 and r.json()["schema"] == "create_all"


def test_health_is_503_when_the_database_is_unreachable(tmp_path):
    url = f"sqlite:///{tmp_path / 'missing' / 'x.db'}"     # cartella inesistente: connessione impossibile
    r = _client(url).get("/health")
    assert r.status_code == 503 and r.json()["schema"] == "errore"
