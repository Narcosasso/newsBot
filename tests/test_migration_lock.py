"""Le migrazioni su Postgres prendono un advisory lock di transazione: due upgrade insieme non si sovrappongono.

Gira solo con TEST_DATABASE_URL=postgresql://… (in CI passa da un PgBouncer in transaction mode davanti a Postgres,
come il pooler di Neon in produzione); su SQLite il lock non serve.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text

from cardbot.db import Base, normalize_url
from cardbot.schema import MIGRATION_LOCK_KEY
from tests.test_fase2 import _alembic

URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL.startswith("postgres"), reason="serve TEST_DATABASE_URL su Postgres")


ROOT = Path(__file__).resolve().parent.parent


def _start_upgrade() -> subprocess.Popen:
    """`alembic upgrade head` in un processo a sé, come il job di Cloud Run (il context di Alembic è globale)."""
    env = {**os.environ, "DATABASE_URL": URL}
    return subprocess.Popen([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _finished(proc: subprocess.Popen) -> None:
    try:
        out, _ = proc.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        pytest.fail("la migrazione è rimasta ferma ad aspettare il lock: è rimasto preso da qualche parte")
    assert proc.returncode == 0, out


def _hold_lock(engine):
    """Simula chi sta migrando: una transazione aperta che tiene il lock (con PgBouncer resta sulla sua connessione)."""
    holder = engine.connect()
    holder.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
    return holder


class _Traffic:
    """Transazioni brevi di altri client nel frattempo, come l'app in produzione: dietro PgBouncer in transaction mode
    si prendono a turno le connessioni al server, e un lock di sessione finirebbe su una connessione che poi usa altri."""

    def __init__(self, engine, clients: int = 4):
        self.stop = threading.Event()
        self.threads = [threading.Thread(target=self._run, args=(engine,)) for _ in range(clients)]

    def _run(self, engine) -> None:
        with engine.connect() as conn:
            while not self.stop.is_set():
                conn.execute(text("SELECT 1"))
                conn.commit()

    def __enter__(self):
        for t in self.threads:
            t.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        for t in self.threads:
            t.join()


def _advisory_locks(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")).scalar()


def _version(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


@pytest.fixture
def setup():
    """Database di prova vuoto: anche se altri test (test_outbox) ci hanno creato le tabelle senza Alembic."""
    cfg = _alembic(URL)
    engine = create_engine(normalize_url(URL))
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield cfg, engine
    engine.dispose()


def test_upgrade_waits_for_the_migration_lock_and_leaves_no_lock_behind(setup):
    cfg, engine = setup
    holder = _hold_lock(engine)
    proc = _start_upgrade()
    time.sleep(3)
    assert proc.poll() is None                    # aspetta: qualcun altro sta migrando
    holder.commit()                               # il lock di transazione si libera al commit
    holder.close()
    _finished(proc)
    # Nessun lock rimasto su una connessione del pooler (con un lock di sessione dietro PgBouncer succedeva).
    assert _advisory_locks(engine) == 0
    command.upgrade(cfg, "head")                  # di nuovo: niente da fare, nessun errore
    assert _advisory_locks(engine) == 0


def test_upgrades_started_together_run_one_after_the_other(setup):
    """Chi aspettava legge la versione dello schema dopo aver preso il lock: trova tutto già fatto e non rifà nulla."""
    cfg, engine = setup
    holder = _hold_lock(engine)
    with _Traffic(engine):
        procs = [_start_upgrade() for _ in range(3)]
        time.sleep(3)
        assert all(p.poll() is None for p in procs)
        holder.rollback()                         # anche il rollback libera il lock
        holder.close()
        for proc in procs:
            _finished(proc)
    assert _version(engine) == ScriptDirectory.from_config(cfg).get_current_head()
    assert _advisory_locks(engine) == 0
