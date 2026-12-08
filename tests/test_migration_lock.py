"""Le migrazioni su Postgres prendono un advisory lock: due upgrade insieme non si sovrappongono.

Gira solo con TEST_DATABASE_URL=postgresql://… (in CI c'è il servizio Postgres); su SQLite il lock non serve.
"""

from __future__ import annotations

import os
import threading
import time

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from cardbot.db import normalize_url
from cardbot.schema import MIGRATION_LOCK_KEY
from tests.test_fase2 import _alembic

URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL.startswith("postgres"), reason="serve TEST_DATABASE_URL su Postgres")


def test_upgrade_waits_for_the_migration_lock_and_releases_it():
    cfg = _alembic(URL)
    command.downgrade(cfg, "base")
    engine = create_engine(normalize_url(URL))
    holder = engine.connect()
    holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
    holder.commit()
    done = threading.Event()
    worker = threading.Thread(target=lambda: (command.upgrade(cfg, "head"), done.set()))
    worker.start()
    time.sleep(1.5)
    assert not done.is_set()                     # aspetta: qualcun altro sta migrando
    holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK_KEY})
    holder.commit()
    worker.join(30)
    assert done.is_set()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")).scalar() == 0
    holder.close()
    command.upgrade(cfg, "head")                 # di nuovo: niente da fare, nessun errore
