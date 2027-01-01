"""Alembic-Umgebung für Kern und Module.

Module bringen eigene Migrationszweige mit (branch_label = Modul-ID). Die Ordner sammelt
`auvo_erp.migrations.alembic_config()`; deshalb immer `auvo-erp migrate` aufrufen.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from auvo_erp.config import get_settings
from auvo_erp.db import Base
from auvo_erp.models import load_all_models

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

load_all_models()
target_metadata = Base.metadata
# Migrationen laufen als Eigentümerin der Tabellen, nicht als Laufzeit-Rolle der App.
# Tests geben eine eigene Verbindung oder URL mit.
CONNECTION = config.attributes.get("connection")
DATABASE_URL = config.attributes.get("url") or (
    None if CONNECTION is not None else get_settings().owner_database_url
)


def run_migrations_offline() -> None:
    context.configure(url=DATABASE_URL, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    if CONNECTION is not None:
        context.configure(connection=CONNECTION, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    # psycopg 3 kann synchron und asynchron.
    engine = create_engine(DATABASE_URL, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
