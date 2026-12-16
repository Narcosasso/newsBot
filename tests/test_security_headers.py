"""Intestazioni HTTP di sicurezza su tutte le risposte (API, file statici, errori)."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from cardbot.app import SECURITY_HEADERS, Container, create_app
from cardbot.config import Settings
from cardbot.db import CtImage, make_session_factory
from tests.test_app_api import logged, make_client  # noqa: F401  (fixture)

EXPECTED = {k.decode(): v.decode() for k, v in SECURITY_HEADERS}
WEB = Path(__file__).parents[1] / "web"


def _check(r) -> None:
    for k, v in EXPECTED.items():
        assert r.headers.get(k) == v, k


def test_policy_values():
    csp = EXPECTED["Content-Security-Policy"]
    assert "script-src 'self';" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert EXPECTED["X-Frame-Options"] == "DENY"
    assert EXPECTED["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_health_api_404_and_401_have_headers(make_client):
    client, _ = logged(make_client)
    _check(client.get("/health"))
    _check(client.get("/api/me"))
    r = client.get("/api/non-esiste")
    assert r.status_code == 404
    _check(r)
    client.cookies.clear()
    r = client.get("/api/ct-images/1/small")
    assert r.status_code == 401
    _check(r)


def test_image_endpoint_keeps_its_own_headers(make_client):
    client, sessions = logged(make_client)
    with sessions() as s:
        s.add(CtImage(blueprint_id=7, status="ok", small=b"\xff\xd8x", large=b"\xff\xd8y", content_type="image/jpeg"))
        s.commit()
    r = client.get("/api/ct-images/7/small")
    assert r.status_code == 200
    assert "max-age" in r.headers["cache-control"]
    assert r.headers.get_list("x-content-type-options") == ["nosniff"]      # presente e non duplicata
    _check(r)


def test_static_files_have_headers(tmp_path):
    (tmp_path / "index.html").write_text("<html></html>")
    (tmp_path / "theme-init.js").write_text("//")
    settings = Settings(database_url="sqlite://", web_dist=str(tmp_path))
    client = TestClient(create_app(Container(settings, make_session_factory(create_engine("sqlite://")),
                                             whatsapp=None, engine=None)))
    for path, status in (("/", 200), ("/theme-init.js", 200), ("/manca.png", 404)):
        r = client.get(path)
        assert r.status_code == status
        _check(r)


def test_index_html_has_no_inline_script():
    html = (WEB / "index.html").read_text()
    scripts = list(re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S))
    assert scripts
    for m in scripts:
        assert "src=" in m.group(1) and not m.group(2).strip(), m.group(0)
    assert (WEB / "public" / "theme-init.js").is_file()
