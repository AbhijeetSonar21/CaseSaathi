"""
CaseSaathi Database Initialization & Server Startup.

This script runs as the Docker container entrypoint:
  1. Waits for PostgreSQL to be ready
  2. Creates the pgvector extension
  3. Creates all database tables
  4. Seeds demo data idempotently
  5. Starts the FastAPI server via uvicorn
"""

import asyncio
import sys
import time


async def wait_for_db(max_attempts: int = 30, delay: float = 2.0) -> None:
    """Block until PostgreSQL accepts connections."""
    from sqlalchemy import text
    from database import engine

    for attempt in range(1, max_attempts + 1):
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            print(f"✓ Database is ready (attempt {attempt})")
            return
        except Exception as e:
            print(f"  Waiting for database... ({attempt}/{max_attempts}): {type(e).__name__}")
            await asyncio.sleep(delay)

    print("✗ Could not connect to database after all attempts")
    sys.exit(1)


async def create_tables() -> None:
    """Create pgvector extension and all SQLAlchemy tables."""
    from sqlalchemy import text
    from database import engine, Base

    # Import all models so they register with Base.metadata
    import models  # noqa: F401

    async with engine.begin() as conn:
        # Enable pgvector extension
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # Create all tables
        await conn.run_sync(Base.metadata.create_all)
        # Idempotent column migration for existing volumes
        await conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(20)")
        )
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone "
                "ON users (phone) WHERE phone IS NOT NULL"
            )
        )
        await conn.execute(
            text("ALTER TABLE cases ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
        )
        await conn.execute(
            text("ALTER TABLE briefs ADD COLUMN IF NOT EXISTS summary_status VARCHAR(30) DEFAULT 'confirmed'")
        )
        await conn.execute(
            text("ALTER TABLE briefs ADD COLUMN IF NOT EXISTS structured_snapshot JSONB")
        )
        await conn.execute(
            text("ALTER TABLE briefs ADD COLUMN IF NOT EXISTS confirmed_by UUID")
        )
        await conn.execute(
            text("ALTER TABLE briefs ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ")
        )
        await conn.execute(
            text(
                "ALTER TABLE case_facts ADD COLUMN IF NOT EXISTS source_basis VARCHAR(40) DEFAULT 'explicitly_mentioned'"
            )
        )

    print("✓ Database tables created (pgvector enabled)")


async def seed_data() -> None:
    """Run idempotent seed data insertion."""
    from database import async_session_factory
    from seed import run_seed

    async with async_session_factory() as session:
        await run_seed(session)

    print("✓ Seed data loaded")


async def init() -> None:
    """Full initialization pipeline."""
    from database import engine

    print("=" * 50)
    print("  CaseSaathi — Database Initialization")
    print("=" * 50)

    await wait_for_db()
    await create_tables()
    await seed_data()
    await engine.dispose()

    print("=" * 50)
    print("  ✓ Initialization complete — starting server")
    print("=" * 50)


if __name__ == "__main__":
    # Phase 1: Initialize the database
    asyncio.run(init())

    # Phase 2: Start the FastAPI server
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        log_level="info",
        access_log=True,
    )
