"""Server-Timing su ogni risposta e log delle richieste lente (senza id veri né query string)."""

from __future__ import annotations

import logging
import re

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from cardbot.app import Container, create_app
from cardbot.config import Settings
from cardbot.db import make_session_factory
from tests.test_security_headers import _check


def _client(slow_ms: int) -> TestClient:
    engine = create_engine("sqlite://")
    settings = Settings(slow_request_ms=slow_ms)
    return TestClient(create_app(Container(settings, make_session_factory(engine), whatsapp=None, engine=None)))


def _slow(caplog):
    return [r.getMessage() for r in caplog.records if "lenta" in r.getMessage()]


def test_server_timing_su_ogni_risposta():
    c = _client(10_000)
    for path in ("/api/me", "/non-esiste"):
        r = c.get(path)
        assert re.fullmatch(r"app;dur=\d+(\.\d+)?", r.headers["Server-Timing"]), path
    _check(c.get("/api/me"))  # le intestazioni di sicurezza restano


def test_soglia_zero_logga_il_modello_del_percorso(caplog):
    c = _client(0)
    with caplog.at_level(logging.WARNING, logger="cardbot"):
        c.get("/api/cards/it/SEGRETO-123?token=abc")
    righe = _slow(caplog)
    assert len(righe) == 1
    assert "GET" in righe[0] and "/api/cards/{lang}/{card_id}" in righe[0]
    assert "SEGRETO-123" not in righe[0] and "token" not in righe[0] and "abc" not in righe[0]


def test_percorso_ignoto_e_health(caplog):
    c = _client(0)
    with caplog.at_level(logging.WARNING, logger="cardbot"):
        c.get("/health")
        assert _slow(caplog) == []
        c.get("/qualcosa/di/segreto")
    righe = _slow(caplog)
    assert len(righe) == 1 and " - " in righe[0] and "segreto" not in righe[0] and "404" in righe[0]


def test_soglia_alta_nessun_log(caplog):
    c = _client(10_000)
    with caplog.at_level(logging.WARNING, logger="cardbot"):
        c.get("/api/me")
    assert _slow(caplog) == []
