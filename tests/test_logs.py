"""Nessun segreto nei log: chiavi negli indirizzi, token nelle intestazioni, verify token del webhook."""

import logging

import httpx
import respx

from cardbot.logs import RedactingFilter, redact, setup_logging
from cardbot.recognition.ocr import ANNOTATE_URL, GoogleVisionReader


def test_redact_masks_query_params_and_headers():
    assert redact("POST https://vision.googleapis.com/v1/images:annotate?key=AIzaSECRET \"HTTP/1.1 200\"") == \
        "POST https://vision.googleapis.com/v1/images:annotate?key=*** \"HTTP/1.1 200\""
    assert redact("GET /webhook?hub.mode=subscribe&hub.verify_token=s3cret&hub.challenge=42") == \
        "GET /webhook?hub.mode=subscribe&hub.verify_token=***&hub.challenge=42"
    assert redact("Authorization: Bearer eyJabc.def-ghi") == "Authorization: Bearer ***"
    assert redact("{'x-goog-api-key': 'AIzaXYZ'}") == "{'x-goog-api-key': '***'}"
    assert redact("access_token=abc&expires=3") == "access_token=***&expires=3"
    assert redact("Gengar ex 154/128: 12,50 €") == "Gengar ex 154/128: 12,50 €"     # testo normale intatto


def test_filter_masks_arguments_and_tracebacks(caplog):
    logger = logging.getLogger("cardbot.test")
    caplog.handler.addFilter(RedactingFilter())
    logger.warning("chiamata %s fallita", "https://x.example/api?api_key=SEGRETO")
    try:
        raise RuntimeError("401 per https://x.example/?token=SEGRETO")
    except RuntimeError:
        logger.exception("errore")
    assert "SEGRETO" not in caplog.text and "api_key=***" in caplog.text


def test_setup_quiets_httpx_and_filters_root_handlers():
    setup_logging()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert all(any(isinstance(f, RedactingFilter) for f in h.filters) for h in logging.getLogger().handlers)
    setup_logging()   # idempotente: un solo filtro per handler
    assert all(sum(isinstance(f, RedactingFilter) for f in h.filters) == 1 for h in logging.getLogger().handlers)


@respx.mock
async def test_vision_key_never_in_the_url(caplog):
    caplog.set_level(logging.DEBUG)
    respx.post(ANNOTATE_URL).mock(return_value=httpx.Response(200, json={"responses": [{}]}))
    try:
        await GoogleVisionReader(api_key="AIzaSEGRETA").read_card(b"x")
    except Exception:
        pass
    assert "AIzaSEGRETA" not in str(respx.calls.last.request.url)
    assert "AIzaSEGRETA" not in caplog.text
