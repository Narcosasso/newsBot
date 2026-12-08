"""Ambiente Alembic: usa DATABASE_URL (o l'URL passato da codice) e i modelli di cardbot.db."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

from cardbot.config import get_settings
from cardbot.db import Base, normalize_url
from cardbot.schema import MIGRATION_LOCK_KEY

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    return normalize_url(config.attributes.get("url") or get_settings().database_url)


def run_migrations_offline() -> None:
    url = _url()
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=url.startswith("sqlite"))
    with context.begin_transaction():
        context.run_migrations()


# Lock (cardbot.schema.MIGRATION_LOCK_KEY): due migrazioni partite insieme (deploy e job notturno, due deploy) non
# si sovrappongono, la seconda aspetta la fine della prima e poi trova lo schema già aggiornato.
#
# È un lock di *transazione* (pg_advisory_xact_lock), non di sessione: in produzione DATABASE_URL passa dal pooler di
# Neon (PgBouncer in transaction mode), che a ogni transazione può dare una connessione al server diversa. Un lock di
# sessione resterebbe preso su una connessione del pooler; questo invece si libera da solo al commit o al rollback.
# Perché protegga davvero:
# - tutte le migrazioni girano in un'unica transazione (transaction_per_migration=False, nessun autocommit_block
#   nelle migrazioni): il lock dura fino alla fine dell'ultima;
# - il lock si prende come prima istruzione della transazione, prima di run_migrations(), che legge la versione
#   dello schema (alembic_version) solo dopo: chi aspettava vede la versione lasciata da chi ha appena finito.


def run_migrations_online() -> None:
    url = _url()
    connectable = create_engine(url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          transaction_per_migration=False,
                          render_as_batch=url.startswith("sqlite"))  # ALTER TABLE su SQLite
        with context.begin_transaction():
            if connection.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
