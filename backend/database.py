"""
CaseSaathi Database — Async SQLAlchemy 2.0 engine, session factory, and Base.
"""

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from config import settings


engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Declarative base for all CaseSaathi models."""
    pass


async def get_session():
    """FastAPI dependency — yields an AsyncSession and auto-closes it."""
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()
