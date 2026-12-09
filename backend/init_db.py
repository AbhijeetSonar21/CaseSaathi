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

        # ── Multilingual + features columns (idempotent; added by the features work) ──
        for stmt in (
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS reading_language VARCHAR(10)",
            "ALTER TABLE handovers ADD COLUMN IF NOT EXISTS language VARCHAR(10)",
            "ALTER TABLE handovers ADD COLUMN IF NOT EXISTS released_package JSON",
            "ALTER TABLE handovers ADD COLUMN IF NOT EXISTS compiled JSON",
            "ALTER TABLE handovers ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ",
            "ALTER TABLE client_updates ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ",
            "ALTER TABLE client_updates ADD COLUMN IF NOT EXISTS sent_by UUID",
            "ALTER TABLE client_updates ADD COLUMN IF NOT EXISTS sent_via VARCHAR(20)",
            "ALTER TABLE documents ALTER COLUMN file_type TYPE VARCHAR(150)",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS ocr_status VARCHAR(20)",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS text_language VARCHAR(10)",
        ):
            await conn.execute(text(stmt))

    # ── Document engine columns on generated_documents (idempotent; documents work) ──
    async with engine.begin() as conn:
        for stmt in (
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS ir JSON",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS template_id UUID REFERENCES document_templates(id) ON DELETE SET NULL",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS language VARCHAR(10) DEFAULT 'en'",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS translated_from_id UUID REFERENCES generated_documents(id) ON DELETE SET NULL",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS finalized_by UUID REFERENCES users(id)",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS finalized_at TIMESTAMPTZ",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS generation_meta JSON",
            "ALTER TABLE generated_documents ADD COLUMN IF NOT EXISTS updated_by UUID REFERENCES users(id) ON DELETE SET NULL",
            "ALTER TABLE document_templates ADD COLUMN IF NOT EXISTS is_default BOOLEAN DEFAULT false",
            "ALTER TABLE document_templates ADD COLUMN IF NOT EXISTS default_court VARCHAR(255)",
            # at most one default format per (document type, court)
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_document_templates_default ON document_templates "
            "(doc_type, (lower(coalesce(default_court, '')))) WHERE is_default",
        ):
            await conn.execute(text(stmt))

    # ── Records & history: columns, audit guards, integrity indexes (idempotent; history work) ──
    from services.db_guards import apply_history_migrations

    async with engine.begin() as conn:
        await apply_history_migrations(conn)

    print("✓ Database tables created (pgvector enabled)")


async def seed_data() -> None:
    """Run idempotent seed data insertion."""
    from database import async_session_factory
    from seed import run_seed

    try:
        async with async_session_factory() as session:
            await run_seed(session)
    except Exception as exc:  # a bad sample row must not keep the whole service in a restart loop
        print(f"  ! Sample data not fully seeded: {type(exc).__name__}: {exc}")

    # Sample court formats (affidavit, legal notice, vakalatnama) so templates work out of the box.
    try:
        from seed_templates import run_seed_templates

        async with async_session_factory() as session:
            await run_seed_templates(session)
    except Exception as exc:  # never block startup on optional sample data
        print(f"  ! Sample court formats not seeded: {type(exc).__name__}: {exc}")

    # Sample change history (edits, a rejection with a reason, a restore) so history screens aren't empty.
    try:
        from seed_history import seed_history

        async with async_session_factory() as session:
            await seed_history(session)
    except Exception as exc:  # never block startup on optional sample data
        print(f"  ! Sample history not seeded: {type(exc).__name__}: {exc}")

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
    import os
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        log_level="info",
        access_log=True,
        # The standard asyncio loop: uvloop builds crashed the process intermittently (SIGSEGV)
        # under repeated case deletes. Set UVICORN_LOOP=uvloop to opt back in.
        loop=os.getenv("UVICORN_LOOP", "asyncio"),
    )
