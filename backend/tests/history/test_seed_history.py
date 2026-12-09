"""The sample history added to the demo data: present, truthful, and safe to run twice."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from database import async_session_factory
from models import Brief, CaseFact, RecordVersion, Task
from seed_history import (
    BRIEF_PATIL_ID,
    CASE_PATIL_ID,
    NEW_FACT_REJECTED_ID,
    NEW_FACT_RESTORED_ID,
    seed_history,
)
from services.versioning import FACT_FIELDS, snapshot

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_seed_history_adds_a_believable_trail_and_is_repeatable(ctx):
    """Runs inside one transaction that is rolled back, so the demo data used by other tests is untouched."""
    async with async_session_factory() as s:
        s.commit = s.flush  # keep everything in this transaction
        try:
            facts_before = {f.id: f.statement for f in (await s.execute(select(CaseFact))).scalars().all()}
            summary_before = (await s.get(Brief, BRIEF_PATIL_ID)).summary
            tasks_before = {t.id: (t.title, t.due_date, t.status) for t in (await s.execute(select(Task))).scalars().all()}

            added = await seed_history(s)
            assert added["new_facts"] == 2 and added["summaries"] == 1 and added["fact_histories"] >= 3 and added["task_histories"] >= 2
            assert await seed_history(s) == {"skipped": 1}, "running it again changes nothing"

            # the wording currently on file is exactly what it was before
            for fid, statement in facts_before.items():
                f = await s.get(CaseFact, fid)
                assert f.statement == statement
            assert (await s.get(Brief, BRIEF_PATIL_ID)).summary == summary_before
            for tid, (title, due, status) in tasks_before.items():
                t = await s.get(Task, tid)
                assert (t.title, t.due_date, t.status) == (title, due, status)

            # every chain ends in the record's current state
            versions = (await s.execute(select(RecordVersion).where(RecordVersion.meta["seed"].as_string() == "history_v1"))).scalars().all()
            by_entity: dict = {}
            for v in versions:
                by_entity.setdefault((v.entity_type, v.entity_id), []).append(v)
            for (etype, eid), chain in by_entity.items():
                chain.sort(key=lambda v: v.version)
                assert [v.version for v in chain] == list(range(1, len(chain) + 1))
                assert chain[0].action == "created"
                times = [v.created_at for v in chain]
                assert times == sorted(times), "each change happens after the one before"
                if etype == "fact":
                    f = await s.get(CaseFact, eid)
                    assert f is not None and chain[-1].data["statement"] == f.statement
                    assert chain[-1].data["verification_status"] == snapshot(f, FACT_FIELDS)["verification_status"]

            # the rejected fact carries its reason, the restored one shows the restore
            rejected = sorted((v for v in versions if v.entity_id == NEW_FACT_REJECTED_ID), key=lambda v: v.version)
            assert rejected[-1].action == "rejected" and rejected[-1].note and rejected[-1].actor_name == "Adv. Priya Sharma"
            assert (await s.get(CaseFact, NEW_FACT_REJECTED_ID)).verification_status.value == "rejected"
            restored = sorted((v for v in versions if v.entity_id == NEW_FACT_RESTORED_ID), key=lambda v: v.version)
            assert [v.action for v in restored] == ["created", "edited", "restored"]
            assert restored[-1].meta["restored_from_version"] == 1 and restored[-1].data["statement"] == restored[0].data["statement"]
            assert (await s.get(CaseFact, NEW_FACT_RESTORED_ID)).verification_status.value == "unverified"

            # the summary: AI draft, dictated edit, confirmation
            summary_chain = sorted((v for v in versions if v.entity_type == "consultation_summary"), key=lambda v: v.version)
            assert [(v.action, v.source) for v in summary_chain] == [("created", "ai"), ("edited", "voice"), ("confirmed", "manual")]
            assert summary_chain[0].data["summary"] != summary_chain[-1].data["summary"]
        finally:
            await s.rollback()


async def test_the_sample_facts_stay_out_of_search(ctx):
    """Search only uses verified facts; a rejected fact and an unverified restored one must not reach it."""
    async with async_session_factory() as s:
        s.commit = s.flush
        try:
            await seed_history(s)
            for fid in (NEW_FACT_REJECTED_ID, NEW_FACT_RESTORED_ID):
                assert (await s.get(CaseFact, fid)).verification_status.value != "verified"
        finally:
            await s.rollback()
