"""Fixtures shared by the feature tests."""

from __future__ import annotations

import pytest_asyncio
from sqlalchemy import select


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def leave_the_seed_as_found(ctx):
    """The database is shared by the whole test session. Approved client updates and released handovers are searchable,
    so the ones a module creates are removed when it is done and the search index is refreshed. Use with
    `pytestmark = pytest.mark.usefixtures("leave_the_seed_as_found")`."""
    from sqlalchemy import delete

    from database import async_session_factory
    from models import ClientUpdate, Handover, RecordVersion

    async with async_session_factory() as s:
        had = {m: set((await s.execute(select(m.id))).scalars().all()) for m in (ClientUpdate, Handover)}
    yield
    async with async_session_factory() as s:
        touched, gone = set(), []
        for model in (ClientUpdate, Handover):
            for row in (await s.execute(select(model))).scalars().all():
                if row.id not in had[model]:
                    touched.add(row.case_id)
                    gone.append(row.id)
                    await s.delete(row)
        if gone:
            await s.execute(delete(RecordVersion).where(RecordVersion.entity_id.in_(gone)))
        await s.commit()
    try:
        from services import retrieval

        for case_id in touched:
            async with async_session_factory() as s:
                await retrieval.sync_case(s, case_id)
    except ImportError:
        pass
