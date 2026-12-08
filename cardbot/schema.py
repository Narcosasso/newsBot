"""Versione dello schema del database rispetto alle migrazioni del codice (usata da /health).

Il servizio non applica migrazioni all'avvio: le esegue il deploy (job con `alembic upgrade head`) prima di
spostare il traffico. /health risponde 503 finché il database non è alla stessa versione del codice, così una
revisione nuova su uno schema vecchio non viene mai considerata pronta.
"""

from __future__ import annotations

import logging
import time
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

MIGRATION_LOCK_KEY = 7210482911   # pg_advisory_xact_lock delle migrazioni (migrations/env.py)
OK_TTL = 300    # secondi: dopo un controllo riuscito non interroga il database a ogni /health
FAIL_TTL = 5    # secondi: anche l'esito negativo resta un attimo, così chiamate ripetute non martellano il database

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def head_revisions() -> frozenset[str]:
    """Le revisioni "head" delle migrazioni distribuite con il codice (alembic.ini accanto al pacchetto o in /app)."""
    for base in (Path.cwd(), Path(__file__).resolve().parents[1]):
        ini = base / "alembic.ini"
        if ini.exists():
            cfg = Config(str(ini))
            cfg.set_main_option("script_location", str(base / "migrations"))
            return frozenset(ScriptDirectory.from_config(cfg).get_heads())
    raise RuntimeError("migrazioni non trovate (alembic.ini)")


class SchemaCheck:
    def __init__(self, engine: Engine):
        self.engine = engine
        self._cached: tuple[bool, dict[str, str]] | None = None
        self._until = 0.0

    def status(self) -> tuple[bool, dict[str, str]]:
        """(pronto, dettagli). I dettagli (versioni, errore) vanno solo nei log, non nella risposta pubblica.
        L'esito resta in memoria OK_TTL secondi se positivo, FAIL_TTL se negativo."""
        now = time.monotonic()
        if self._cached is not None and now < self._until:
            return self._cached
        ok, detail = self._check()
        if not ok:
            log.warning("health: database non pronto %s", detail)
        self._cached, self._until = (ok, detail), now + (OK_TTL if ok else FAIL_TTL)
        return ok, detail

    def _check(self) -> tuple[bool, dict[str, str]]:
        """Su SQLite senza Alembic (sviluppo, test) le tabelle le crea l'app: sempre pronto."""
        try:
            heads = head_revisions()
            with self.engine.connect() as conn:
                if self.engine.dialect.name == "sqlite" and not inspect(conn).has_table("alembic_version"):
                    return True, {"schema": "create_all"}
                current = frozenset(MigrationContext.configure(conn).get_current_heads())
        except Exception as e:  # database irraggiungibile o migrazioni mancanti
            return False, {"schema": "errore", "detail": type(e).__name__}
        if current != heads:
            return False, {"schema": ",".join(sorted(current)) or "vuoto", "expected": ",".join(sorted(heads))}
        return True, {"schema": "head"}
