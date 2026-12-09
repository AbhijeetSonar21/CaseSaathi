"""
Sample change history for the demo cases.

Without this the history screens of a fresh install are empty. It adds a realistic trail to records that
are already seeded (their current wording is left exactly as it is) plus two extra facts on the first case:

  * facts edited by a junior advocate, then verified by the senior advocate;
  * a fact whose year was mis-heard, corrected by dictation, then verified;
  * one fact rejected with a reason, one restored to its earlier wording (and so needing verification again);
  * the consultation summary: first draft -> dictated addition -> confirmed;
  * tasks whose due dates were moved.

Safe to run any number of times: every row carries meta.seed = SEED and a second run does nothing.
Records that already have history (a real database) are never touched.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    AuditLog,
    Brief,
    Case,
    CaseFact,
    ConfidenceLevel,
    Consultation,
    FactCategory,
    RecordVersion,
    Task,
    User,
    VerificationStatus,
)
from services import dates as dates_svc
from services.versioning import (
    FACT_FIELDS,
    SUMMARY_FIELDS,
    TASK_FIELDS,
    record_version,
    snapshot,
)

logger = logging.getLogger("casesaathi.seed_history")

SEED = "history_v1"

CASE_PATIL_ID = uuid.UUID("c0000000-0000-0000-0000-000000000001")
CASE_REDDY_ID = uuid.UUID("c0000000-0000-0000-0000-000000000002")
CASE_JOSHI_ID = uuid.UUID("c0000000-0000-0000-0000-000000000003")
USER_SHARMA_ID = uuid.UUID("a0000000-0000-0000-0000-000000000001")
USER_VERMA_ID = uuid.UUID("a0000000-0000-0000-0000-000000000002")
USER_NAIR_ID = uuid.UUID("a0000000-0000-0000-0000-000000000003")
BRIEF_PATIL_ID = uuid.UUID("e0000000-0000-0000-0000-000000000001")

NEW_FACT_REJECTED_ID = uuid.uuid5(uuid.NAMESPACE_URL, "casesaathi/seed-history/fact-rejected")
NEW_FACT_RESTORED_ID = uuid.uuid5(uuid.NAMESPACE_URL, "casesaathi/seed-history/fact-restored")


class _Seeder:
    def __init__(self, session: AsyncSession, users: dict[uuid.UUID, User]):
        self.session = session
        self.users = users

    def user(self, user_id: uuid.UUID) -> Optional[User]:
        return self.users.get(user_id)

    async def has_history(self, entity_type: str, entity_id: uuid.UUID) -> bool:
        n = (
            await self.session.execute(
                select(func.count())
                .select_from(RecordVersion)
                .where(RecordVersion.entity_type == entity_type, RecordVersion.entity_id == entity_id)
            )
        ).scalar_one()
        return bool(n)

    async def chain(
        self,
        *,
        case_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
        steps: list[dict[str, Any]],
        meta: Optional[dict] = None,
        audit: Optional[list[Optional[dict]]] = None,
    ) -> None:
        """Write an ordered list of versions. steps[i] = {action, actor, source, note, data, at, meta?}.

        `audit[i]` (optional) = {"action": ..., "details": {...}} is written with the same time, so the
        firm-wide audit trail shows the same story as the version history."""
        for i, step in enumerate(steps):
            actor = self.user(step["actor"]) if step.get("actor") else None
            await record_version(
                self.session,
                case_id=case_id,
                entity_type=entity_type,
                entity_id=entity_id,
                data=step["data"],
                action=step["action"],
                actor=actor,
                source=step.get("source", "manual"),
                note=step.get("note"),
                skip_if_unchanged=False,
                meta={**(meta or {}), **(step.get("meta") or {}), "seed": SEED},
                created_at=step["at"],
            )
            entry = audit[i] if audit and i < len(audit) else None
            if entry and actor is not None:
                self.session.add(
                    AuditLog(
                        user_id=actor.id,
                        case_id=case_id,
                        action=entry["action"],
                        details={**entry.get("details", {}), "entity_id": str(entity_id), "seed": SEED},
                        created_at=step["at"],
                    )
                )


def _consult_meta(consult: Optional[Consultation]) -> dict:
    if consult is None or consult.started_at is None:
        return {}
    return {
        "consultation_id": str(consult.id),
        "consultation_date": dates_svc.to_ist(consult.started_at).date().isoformat(),
    }


async def _fact_by_prefix(session: AsyncSession, case_id: uuid.UUID, prefix: str) -> Optional[CaseFact]:
    res = await session.execute(
        select(CaseFact).where(CaseFact.case_id == case_id, CaseFact.statement.like(f"{prefix}%")).limit(1)
    )
    return res.scalars().first()


def _fact_state(fact: CaseFact, **overrides: Any) -> dict:
    data = snapshot(fact, FACT_FIELDS)
    data.update(overrides)
    return data


async def _seed_fact_chain(
    sd: _Seeder,
    *,
    case_id: uuid.UUID,
    prefix: str,
    earlier_statement: str,
    editor: uuid.UUID,
    edit_source: str,
    edit_note: Optional[str],
    verifier: Optional[uuid.UUID],
    consult: Optional[Consultation],
) -> bool:
    fact = await _fact_by_prefix(sd.session, case_id, prefix)
    if fact is None or await sd.has_history("fact", fact.id):
        return False
    base = consult.ended_at if consult and consult.ended_at else datetime.now(timezone.utc) - timedelta(days=12)
    current = _fact_state(fact)
    verified = current.get("verification_status") == VerificationStatus.VERIFIED.value
    t1 = base + timedelta(minutes=6)
    if verified and fact.verified_at and fact.verified_at > t1 + timedelta(minutes=2):
        t3 = fact.verified_at
        t2 = t1 + (t3 - t1) / 2
    else:
        t3 = base + timedelta(days=1, hours=4)
        t2 = base + timedelta(days=1, hours=2)
    steps: list[dict[str, Any]] = [
        {
            "action": "created",
            "actor": None,
            "source": "ai",
            "data": _fact_state(fact, statement=earlier_statement, verification_status="unverified"),
            "at": t1,
        },
        {
            "action": "edited",
            "actor": editor,
            "source": edit_source,
            "note": edit_note,
            "data": _fact_state(fact, verification_status="unverified"),
            "at": t2,
        },
    ]
    audit: list[Optional[dict]] = [None, {"action": "fact_edited", "details": {"fact_id": str(fact.id)}}]
    if verified and verifier:
        steps.append(
            {
                "action": "verified",
                "actor": verifier,
                "source": "manual",
                "data": current,
                "at": t3,
            }
        )
        audit.append({"action": "fact_verified", "details": {"fact_id": str(fact.id)}})
    await sd.chain(
        case_id=case_id,
        entity_type="fact",
        entity_id=fact.id,
        steps=steps,
        meta=_consult_meta(consult),
        audit=audit,
    )
    return True


async def _seed_new_facts(sd: _Seeder, case: Case) -> int:
    """Two facts typed in by the team: one rejected with a reason, one restored to its earlier wording."""
    now = datetime.now(timezone.utc)
    added = 0

    # 1. Suggested by the paralegal after a phone call, rejected by the senior advocate.
    if await sd.session.get(CaseFact, NEW_FACT_REJECTED_ID) is None:
        statement = "Deshmukh paid Rs. 2,00,000 to Patil as an advance for the disputed strip"
        fact = CaseFact(
            id=NEW_FACT_REJECTED_ID,
            case_id=case.id,
            category=FactCategory.FACT,
            statement=statement,
            confidence=ConfidenceLevel.LOW,
            source_basis="missing_needs_confirmation",
            needs_verification=True,
            verification_status=VerificationStatus.REJECTED,
            verified_by=USER_SHARMA_ID,
            verified_at=now - timedelta(days=5, hours=2),
        )
        sd.session.add(fact)
        await sd.session.flush()
        base = _fact_state(fact)
        await sd.chain(
            case_id=case.id,
            entity_type="fact",
            entity_id=fact.id,
            steps=[
                {
                    "action": "created",
                    "actor": USER_NAIR_ID,
                    "source": "voice",
                    "note": "Noted from a phone call with the client's brother",
                    "data": {**base, "verification_status": "unverified"},
                    "at": now - timedelta(days=6, hours=1),
                },
                {
                    "action": "rejected",
                    "actor": USER_SHARMA_ID,
                    "source": "manual",
                    "note": "Client confirms no money was ever paid. The Rs. 2,00,000 was the price in the 2015 sale deed.",
                    "data": base,
                    "at": now - timedelta(days=5, hours=2),
                },
            ],
            audit=[
                {"action": "fact_created", "details": {"fact_id": str(fact.id)}},
                {
                    "action": "fact_rejected",
                    "details": {
                        "fact_id": str(fact.id),
                        "reason": "Client confirms no money was ever paid. The Rs. 2,00,000 was the price in the 2015 sale deed.",
                    },
                },
            ],
        )
        added += 1

    # 2. Typed by the junior advocate, mis-edited, then restored by the senior advocate.
    if await sd.session.get(CaseFact, NEW_FACT_RESTORED_ID) is None:
        original = "The boundary wall between the two plots was built in 2012"
        fact = CaseFact(
            id=NEW_FACT_RESTORED_ID,
            case_id=case.id,
            category=FactCategory.FACT,
            statement=original,
            confidence=ConfidenceLevel.MEDIUM,
            source_basis="missing_needs_confirmation",
            needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        sd.session.add(fact)
        await sd.session.flush()
        base = _fact_state(fact)
        await sd.chain(
            case_id=case.id,
            entity_type="fact",
            entity_id=fact.id,
            steps=[
                {
                    "action": "created",
                    "actor": USER_VERMA_ID,
                    "source": "manual",
                    "data": base,
                    "at": now - timedelta(days=4, hours=3),
                },
                {
                    "action": "edited",
                    "actor": USER_VERMA_ID,
                    "source": "manual",
                    "note": "Thought the property card said 2002",
                    "data": {**base, "statement": "The boundary wall between the two plots was built in 2002"},
                    "at": now - timedelta(days=3, hours=5),
                },
                {
                    "action": "restored",
                    "actor": USER_SHARMA_ID,
                    "source": "restore",
                    "note": "The property card says 2012; restored the original wording",
                    "data": base,
                    "at": now - timedelta(days=2, hours=4),
                    "meta": {"restored_from_version": 1},
                },
            ],
            audit=[
                {"action": "fact_created", "details": {"fact_id": str(fact.id)}},
                {"action": "fact_edited", "details": {"fact_id": str(fact.id)}},
                {"action": "record_restored", "details": {"entity_type": "fact", "restored_version": 1}},
            ],
        )
        added += 1
    return added


async def _seed_summary(sd: _Seeder, brief_id: uuid.UUID) -> bool:
    brief = await sd.session.get(Brief, brief_id)
    if brief is None or await sd.has_history("consultation_summary", brief.id):
        return False
    consult = await sd.session.get(Consultation, brief.consultation_id)
    text = (brief.summary or "").strip()
    if len(text) < 80:
        return False
    # The first draft stopped before the last sentence; the advocate dictated it, then confirmed.
    cut = max(text.rfind(". ", 0, len(text) - 2), -1)
    draft_text = text[: cut + 1] if cut > 40 else text[: int(len(text) * 0.8)].rstrip()
    ended = consult.ended_at if consult and consult.ended_at else datetime.now(timezone.utc) - timedelta(days=14)
    first_draft_at = ended + timedelta(minutes=6)
    confirmed_at = brief.confirmed_at if brief.confirmed_at and brief.confirmed_at > first_draft_at + timedelta(minutes=2) else ended + timedelta(hours=1)
    edited_at = first_draft_at + (confirmed_at - first_draft_at) / 2
    final = snapshot(brief, SUMMARY_FIELDS)
    await sd.chain(
        case_id=brief.case_id,
        entity_type="consultation_summary",
        entity_id=brief.id,
        steps=[
            {
                "action": "created",
                "actor": None,
                "source": "ai",
                "data": {"summary": draft_text, "summary_status": "draft"},
                "at": first_draft_at,
            },
            {
                "action": "edited",
                "actor": USER_SHARMA_ID,
                "source": "voice",
                "note": "Dictated the closing sentence",
                "data": {**final, "summary_status": "draft"},
                "at": edited_at,
            },
            {
                "action": "confirmed",
                "actor": USER_SHARMA_ID,
                "source": "manual",
                "data": final,
                "at": confirmed_at,
            },
        ],
        meta=_consult_meta(consult),
        audit=[
            None,
            {"action": "summary_edited", "details": {"brief_id": str(brief.id), "source": "voice"}},
            {"action": "summary_confirmed_snapshot_extracted", "details": {"brief_id": str(brief.id)}},
        ],
    )
    return True


async def _task_by_prefix(session: AsyncSession, case_id: uuid.UUID, prefix: str) -> Optional[Task]:
    res = await session.execute(
        select(Task).where(Task.case_id == case_id, Task.title.like(f"{prefix}%")).limit(1)
    )
    return res.scalars().first()


async def _seed_task_chain(
    sd: _Seeder,
    *,
    case_id: uuid.UUID,
    prefix: str,
    earlier_due_days: int,
    editor: uuid.UUID,
    note: str,
    consult: Optional[Consultation],
    status_actor: Optional[uuid.UUID] = None,
) -> bool:
    task = await _task_by_prefix(sd.session, case_id, prefix)
    if task is None or await sd.has_history("task", task.id):
        return False
    now = datetime.now(timezone.utc)
    current = snapshot(task, TASK_FIELDS)
    if not current.get("due_date"):
        return False
    due_now = datetime.fromisoformat(str(current["due_date"])[:10])
    earlier_due = (due_now + timedelta(days=earlier_due_days)).date().isoformat()
    was_in_progress = current.get("status") == "in_progress"
    base = {**current, "due_date": earlier_due, "status": "pending"}
    steps: list[dict[str, Any]] = [
        {"action": "created", "actor": None, "source": "ai", "data": base, "at": now - timedelta(days=12)},
        {
            "action": "edited",
            "actor": editor,
            "source": "manual",
            "note": note,
            "data": {**base, "due_date": current["due_date"]},
            "at": now - timedelta(days=6, hours=2),
        },
    ]
    audit: list[Optional[dict]] = [None, {"action": "task_updated", "details": {"task_id": str(task.id)}}]
    if was_in_progress and status_actor:
        steps.append(
            {
                "action": "status_changed",
                "actor": status_actor,
                "source": "manual",
                "data": current,
                "at": now - timedelta(days=3, hours=1),
            }
        )
        audit.append({"action": "task_updated", "details": {"task_id": str(task.id)}})
    await sd.chain(
        case_id=case_id,
        entity_type="task",
        entity_id=task.id,
        steps=steps,
        meta=_consult_meta(consult),
        audit=audit,
    )
    return True


async def seed_history(session: AsyncSession) -> dict[str, int]:
    """Add the sample trail. Returns what was added (all zero when it had been done before)."""
    already = (
        await session.execute(
            select(func.count())
            .select_from(RecordVersion)
            .where(RecordVersion.meta["seed"].as_string() == SEED)
        )
    ).scalar_one()
    if already:
        return {"skipped": 1}

    case1 = await session.get(Case, CASE_PATIL_ID)
    if case1 is None:
        return {"skipped": 1}

    users = {
        u.id: u
        for u in (
            await session.execute(select(User).where(User.id.in_([USER_SHARMA_ID, USER_VERMA_ID, USER_NAIR_ID])))
        ).scalars().all()
    }
    if USER_SHARMA_ID not in users:
        return {"skipped": 1}
    sd = _Seeder(session, users)

    brief1 = await session.get(Brief, BRIEF_PATIL_ID)
    consult1 = await session.get(Consultation, brief1.consultation_id) if brief1 else None
    reddy_brief = (
        await session.execute(select(Brief).where(Brief.case_id == CASE_REDDY_ID).limit(1))
    ).scalars().first()
    consult2 = await session.get(Consultation, reddy_brief.consultation_id) if reddy_brief else None
    joshi_brief = (
        await session.execute(select(Brief).where(Brief.case_id == CASE_JOSHI_ID).limit(1))
    ).scalars().first()
    consult3 = await session.get(Consultation, joshi_brief.consultation_id) if joshi_brief else None

    added = {"fact_histories": 0, "new_facts": 0, "summaries": 0, "task_histories": 0}

    if await _seed_fact_chain(
        sd,
        case_id=CASE_PATIL_ID,
        prefix="Encroachment occurred in 2021",
        earlier_statement="Deshmukh broke the boundary wall around 2020",
        editor=USER_VERMA_ID,
        edit_source="manual",
        edit_note="Year corrected after checking the FIR",
        verifier=USER_SHARMA_ID,
        consult=consult1,
    ):
        added["fact_histories"] += 1
    if await _seed_fact_chain(
        sd,
        case_id=CASE_PATIL_ID,
        prefix="FIR number 234/2021",
        earlier_statement="FIR number 243/2021 filed at Kothrud police station",
        editor=USER_SHARMA_ID,
        edit_source="voice",
        edit_note="Number checked against the FIR copy",
        verifier=USER_SHARMA_ID,
        consult=consult1,
    ):
        added["fact_histories"] += 1
    if await _seed_fact_chain(
        sd,
        case_id=CASE_PATIL_ID,
        prefix="Sale deed from 2015",
        earlier_statement="Sale deed of 2015 in the name of Ramesh Patil",
        editor=USER_VERMA_ID,
        edit_source="voice",
        edit_note="Added the area from the sale deed",
        verifier=None,
        consult=consult1,
    ):
        added["fact_histories"] += 1
    if await _seed_fact_chain(
        sd,
        case_id=CASE_REDDY_ID,
        prefix="Rent unpaid for last 18 months",
        earlier_statement="Rent unpaid for the last 16 months, total outstanding about Rs. 8,00,000",
        editor=USER_VERMA_ID,
        edit_source="manual",
        edit_note="Corrected from the rent ledger",
        verifier=None,
        consult=consult2,
    ):
        added["fact_histories"] += 1

    added["new_facts"] = await _seed_new_facts(sd, case1)
    if await _seed_summary(sd, BRIEF_PATIL_ID):
        added["summaries"] += 1

    if await _seed_task_chain(
        sd,
        case_id=CASE_PATIL_ID,
        prefix="Obtain 7/12 extract",
        earlier_due_days=3,
        editor=USER_VERMA_ID,
        note="Moved earlier, the extract is needed before the hearing",
        consult=consult1,
    ):
        added["task_histories"] += 1
    if await _seed_task_chain(
        sd,
        case_id=CASE_PATIL_ID,
        prefix="File application for stay order",
        earlier_due_days=-3,
        editor=USER_SHARMA_ID,
        note="Pushed by three days to wait for the surveyor's report",
        consult=consult1,
        status_actor=USER_VERMA_ID,
    ):
        added["task_histories"] += 1
    if await _seed_task_chain(
        sd,
        case_id=CASE_JOSHI_ID,
        prefix="Collect certified copy of FIR",
        earlier_due_days=-5,
        editor=USER_NAIR_ID,
        note="Police station asked us to come after the 18th",
        consult=consult3,
        status_actor=USER_NAIR_ID,
    ):
        added["task_histories"] += 1

    await session.commit()
    logger.info("Sample history added: %s", added)
    return added
