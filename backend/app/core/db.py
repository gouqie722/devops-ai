"""Async SQLAlchemy engine and session factory (MySQL 8 via asyncmy)."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        # MySQL closes idle connections after wait_timeout; recycle well before that.
        pool_recycle=1800,
        # Business rules (e.g. last-admin protection) rely on locking reads and fresh
        # snapshots per statement; InnoDB defaults to REPEATABLE READ.
        isolation_level="READ COMMITTED",
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
