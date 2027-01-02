import os
import sys
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import make_url

from alembic import context

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from env_loader import load_backend_env

load_backend_env()

import models  # noqa: F401  (populates models.Base.metadata via package import)
from database import Base, DATABASE_URL, engine as app_engine

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Drive the connection URL from the same env var / fallback logic the app
# itself uses (database.DATABASE_URL), so dev (sqlite) and prod (postgres)
# both resolve correctly without editing alembic.ini per environment.
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))

target_metadata = Base.metadata

_is_sqlite = make_url(DATABASE_URL).get_backend_name() == "sqlite"

# Tables created with raw SQL by runtime helpers and migrations, with no ORM model.
# Without this list, `alembic revision --autogenerate` proposes dropping them.
UNMODELED_TABLES = frozenset({"embeddings", "user_activity_log", "api_key_pool_usage"})


def _sqlite_fk_matches_database(connection, fk) -> bool:
    """SQLite reflection drops ON DELETE from foreign keys declared inline, so compare with PRAGMA."""
    table = fk.table.name
    columns = tuple(fk.column_keys)
    model_fk = next(
        (c for c in target_metadata.tables[table].foreign_key_constraints if tuple(c.column_keys) == columns),
        None,
    ) if table in target_metadata.tables else None
    if model_fk is None:
        return False
    rows = connection.exec_driver_sql(f'PRAGMA foreign_key_list("{table}")').fetchall()
    by_id = {}
    for row in rows:  # id, seq, table, from, to, on_update, on_delete, match
        by_id.setdefault(row[0], []).append(row)
    for group in by_id.values():
        if tuple(r[3] for r in sorted(group, key=lambda r: r[1])) != columns:
            continue
        on_delete = (group[0][6] or "NO ACTION").upper()
        return group[0][2] == model_fk.referred_table.name and on_delete == (model_fk.ondelete or "NO ACTION").upper()
    return False


def make_include_object(connection):
    def include_object(obj, name, type_, reflected, compare_to):
        if type_ == "table" and name in UNMODELED_TABLES:
            return False
        table_name = getattr(getattr(obj, "table", None), "name", None)
        if table_name in UNMODELED_TABLES:
            return False
        # Indexes that migrations created for performance but the models don't declare.
        # Skipping them stops autogenerate from dropping them; new model indexes still show up.
        if type_ == "index" and reflected and compare_to is None:
            return False
        if type_ == "foreign_key_constraint" and _is_sqlite and _sqlite_fk_matches_database(connection, obj):
            return False
        return True

    return include_object


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=_is_sqlite,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    Reuses the app's own engine (database.engine) so pooling/connect_args
    (e.g. SQLite WAL pragmas, Postgres keepalives) match production exactly.
    """
    with app_engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=_is_sqlite,
            include_object=make_include_object(connection),
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
