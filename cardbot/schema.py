"""Versione dello schema del database rispetto alle migrazioni del codice (usata da /health).

Il servizio non applica migrazioni all'avvio: le esegue il deploy (job con `alembic upgrade head`) prima di
spostare il traffico. /health risponde 503 finché il database non è alla stessa versione del codice, così una
revisione nuova su uno schema vecchio non viene mai considerata pronta.
"""

from __future__ import annotations

import time
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

OK_TTL = 300   # secondi: dopo un controllo riuscito non interroga il database a ogni /health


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
        self._ok_until = 0.0

    def status(self) -> tuple[bool, dict[str, str]]:
        """(pronto, dettagli). Su SQLite senza Alembic (sviluppo, test) le tabelle le crea l'app: sempre pronto."""
        if time.monotonic() < self._ok_until:
            return True, {"schema": "head"}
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
        self._ok_until = time.monotonic() + OK_TTL
        return True, {"schema": "head"}
