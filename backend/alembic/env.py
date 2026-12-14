import asyncio
from logging.config import fileConfig
from typing import Any

from sqlalchemy import inspect, pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.core.config import get_settings
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# The database may be shared with other systems: keep our own version table name and only
# let autogenerate/check look at tables defined by this platform.
VERSION_TABLE = "devops_ai_alembic_version"


def _include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    if type_ == "table":
        return name in target_metadata.tables
    return True


_CONFIGURE_OPTS: dict[str, Any] = {
    "target_metadata": target_metadata,
    "version_table": VERSION_TABLE,
    "include_name": _include_name,
    "compare_type": True,
}


def _database_url() -> str:
    override = config.attributes.get("database_url")
    if isinstance(override, str) and override:
        return override
    return get_settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_CONFIGURE_OPTS,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    names = set(inspect(connection).get_table_names())
    collisions = names.intersection(target_metadata.tables)
    if collisions and (
        VERSION_TABLE not in names
        or not connection.execute(text("SELECT version_num FROM devops_ai_alembic_version")).first()
    ):
        raise RuntimeError(f"缺少平台 Alembic 版本记录，停止操作同名表: {sorted(collisions)}")
    # Inspection may start an implicit transaction. Alembic manages its own transaction below.
    connection.rollback()
    context.configure(connection=connection, **_CONFIGURE_OPTS)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_database_url(), poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_do_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
