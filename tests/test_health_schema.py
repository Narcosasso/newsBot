"""/health risponde 503 finché il database non è alla versione "head" delle migrazioni del codice.

La risposta pubblica dice solo ok/errore; versioni e motivo finiscono nei log.
"""

from __future__ import annotations

import logging

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from cardbot import schema
from cardbot.app import Container, create_app
from cardbot.config import Settings
from cardbot.db import make_engine, make_session_factory
from cardbot.schema import SchemaCheck, head_revisions
from tests.test_fase2 import _alembic

OK, ERR = {"status": "ok"}, {"status": "errore"}


def _client(url: str, engine=None) -> TestClient:
    engine = engine or create_engine(url)
    settings = Settings(database_url=url, web_dist="/nonexistent")
    return TestClient(create_app(Container(settings, make_session_factory(engine), whatsapp=None, engine=None)))


def test_health_is_503_until_the_schema_is_at_head(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(schema, "FAIL_TTL", 0)
    url = f"sqlite:///{tmp_path / 'h.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0007")
    client = _client(url)
    with caplog.at_level(logging.WARNING, logger="cardbot.schema"):
        r = client.get("/health")
    assert (r.status_code, r.json()) == (503, ERR)            # nessuna versione nella risposta pubblica
    assert "0007" in caplog.text and any(h in caplog.text for h in head_revisions())   # ma nei log sì

    command.upgrade(cfg, "head")          # il deploy esegue la migrazione: la stessa revisione diventa pronta
    r = client.get("/health")
    assert (r.status_code, r.json()) == (200, OK)


def test_negative_result_is_cached_briefly(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0007")
    check = SchemaCheck(create_engine(url))
    clock = [100.0]
    monkeypatch.setattr(schema.time, "monotonic", lambda: clock[0])
    calls = []
    real = check._check
    monkeypatch.setattr(check, "_check", lambda: calls.append(1) or real())
    assert check.status()[0] is False and check.status()[0] is False
    assert len(calls) == 1                                    # la seconda chiamata non tocca il database
    command.upgrade(cfg, "head")
    clock[0] += schema.FAIL_TTL + 0.1                          # scaduto l'esito negativo: ricontrolla
    assert check.status()[0] is True and len(calls) == 2
    clock[0] += schema.OK_TTL - 1                              # l'esito positivo dura di più
    assert check.status()[0] is True and len(calls) == 2


def test_health_is_503_on_an_empty_database(tmp_path):
    url = f"sqlite:///{tmp_path / 'e.db'}"
    command.upgrade(_alembic(url), "base")    # crea solo alembic_version, vuota
    r = _client(url).get("/health")
    assert (r.status_code, r.json()) == (503, ERR)


def test_health_is_ok_with_tables_created_by_the_app(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    r = _client(url, make_engine(url)).get("/health")    # sviluppo e test: SQLite senza Alembic
    assert (r.status_code, r.json()) == (200, OK)


def test_health_is_503_when_the_database_is_unreachable(tmp_path):
    url = f"sqlite:///{tmp_path / 'missing' / 'x.db'}"     # cartella inesistente: connessione impossibile
    r = _client(url).get("/health")
    assert (r.status_code, r.json()) == (503, ERR)
