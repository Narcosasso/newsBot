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


def run_migrations_online() -> None:
    url = _url()
    connectable = create_engine(url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        postgres = connection.dialect.name == "postgresql"
        if postgres:
            # Lock di sessione: resta fino allo sblocco (o alla chiusura della connessione), anche dopo il commit.
            connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
            connection.commit()
        try:
            context.configure(connection=connection, target_metadata=target_metadata,
                              render_as_batch=url.startswith("sqlite"))  # ALTER TABLE su SQLite
            with context.begin_transaction():
                context.run_migrations()
            connection.commit()
        finally:
            if postgres:
                connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK_KEY})
                connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
