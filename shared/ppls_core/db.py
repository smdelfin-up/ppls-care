"""Shared async SQLAlchemy engine + session factory for PPLS-CARE services.

Each service connects to the single Azure Database for PostgreSQL with its own
schema-scoped role. Pool configuration: pool_size=10, max_overflow=20.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

DEFAULT_POOL_SIZE = 10
DEFAULT_MAX_OVERFLOW = 20


def create_engine(url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine with the shared pool configuration.

    Args:
        url: async DSN, e.g. ``postgresql+asyncpg://user:pass@host:5432/db``.
    """
    return create_async_engine(
        url,
        pool_size=DEFAULT_POOL_SIZE,
        max_overflow=DEFAULT_MAX_OVERFLOW,
        pool_pre_ping=True,
        echo=False,
    )


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to ``engine``."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db(engine: AsyncEngine) -> None:
    """Verify database connectivity by pinging the connection."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an ``AsyncSession`` for the request.

    The session factory is created in the service ``lifespan`` and stored on
    ``app.state.db_session_factory``. The session is closed when the request
    completes; committing or rolling back is the endpoint's responsibility.
    """
    factory: async_sessionmaker[AsyncSession] = request.app.state.db_session_factory
    async with factory() as session:
        yield session
