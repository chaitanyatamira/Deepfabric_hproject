"""Alembic environment.

Migrations are hand-written (no autogenerate) so the DDL reads like a spec.
Every connection runs with time_zone = UTC: all DATETIME columns hold UTC, and
CURRENT_TIMESTAMP defaults depend on the session time zone.
"""
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

DATABASE_URL = os.environ.get("DATABASE_URL") or config.get_main_option("sqlalchemy.url")
target_metadata = None


def run_migrations_offline() -> None:
    """Render SQL without a database: `alembic upgrade head --sql`."""
    context.configure(
        url=DATABASE_URL,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        DATABASE_URL,
        poolclass=pool.NullPool,
        connect_args={"init_command": "SET time_zone = '+00:00'"},
    )
    with engine.connect() as connection:
        # MySQL DDL auto-commits, so a failed migration cannot roll back.
        # One transaction per revision keeps alembic_version accurate.
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
