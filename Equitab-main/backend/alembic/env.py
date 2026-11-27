"""Alembic environment.

The database URL comes from application settings so that it is defined in
exactly one place and never committed.

EQUITAB_ALEMBIC_URL overrides it. That exists so the migration chain can be
APPLIED and verified on a machine with no PostgreSQL -- pointing it at a
throwaway SQLite file proves the revisions run in order and that the schema
they build matches the models. It is a verification aid only; the application
and the workers always use settings.database_url.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.db.base import Base
from app.db import models  # noqa: F401  - registers the tables on Base.metadata

config = context.config
config.set_main_option(
    "sqlalchemy.url", os.environ.get("EQUITAB_ALEMBIC_URL") or settings.database_url
)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
