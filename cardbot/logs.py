"""Configurazione dei log: mai chiavi, token o segreti nei log di Cloud Run.

- httpx e httpcore scrivono a livello INFO l'indirizzo completo di ogni richiesta: si alzano a WARNING.
- Un filtro maschera comunque, in ogni messaggio, i valori di parametri e intestazioni che portano segreti
  (key=, token=, access_token=, hub.verify_token=, Authorization: Bearer …), anche se arrivano da altre librerie.
"""

from __future__ import annotations

import logging
import re

FORMAT = "%(levelname)s %(name)s: %(message)s"
MASK = "***"

_PATTERNS = [
    # parametri negli indirizzi: ?key=…, &access_token=…, hub.verify_token=…, api_key=…
    re.compile(r"(?i)((?:[?&;]|\b)(?:key|api_?key|access_token|token|hub\.verify_token|client_secret|secret|"
               r"password|sig|signature)=)[^&\s\"'<>]+"),
    # intestazioni: Authorization: Bearer …, x-goog-api-key: …
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)((?:x-goog-api-key|x-api-key|api-key)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"),
]
_QUIET = ("httpx", "httpcore")


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub(lambda m: m.group(1) + MASK, text)
    return text


def _clean(value):
    if isinstance(value, (int, float)) or value is None:
        return value
    text = str(value)
    clean = redact(text)
    return clean if (isinstance(value, str) or clean != text) else value


class RedactingFilter(logging.Filter):
    """Maschera i segreti nel messaggio già formattato (argomenti compresi) prima che arrivi all'output."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Si mascherano messaggio e argomenti uno per uno, mantenendo la forma: alcuni formatter (es. gli accessi
        # di uvicorn) leggono record.args. Un argomento non testuale viene sostituito solo se contiene un segreto.
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_clean(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _clean(v) for k, v in record.args.items()}
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def setup_logging(level: int = logging.INFO) -> None:
    """Da chiamare all'avvio di servizio e job. Idempotente."""
    logging.basicConfig(level=level, format=FORMAT)
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
    # uvicorn ha i suoi handler (accessi e errori): stesso filtro, così ?hub.verify_token=… non finisce nei log
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            if not any(isinstance(f, RedactingFilter) for f in handler.filters):
                handler.addFilter(RedactingFilter())
