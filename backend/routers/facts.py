"""
CaseSaathi Facts & Timeline Router — Human-in-the-loop verification split-view & chronological timeline.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    Brief,
    CaseFact,
    Consultation,
    TimelineEvent,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL, _parse_approximate_date

router = APIRouter(tags=["Facts & Timeline"])


class VerifyFactRequest(BaseModel):
    action: Literal["approve", "edit_approve", "reject"]
    edited_statement: Optional[str] = None


def _serialize_fact(
    fact: CaseFact,
    seg_by_consult: dict[tuple[uuid.UUID, str], TranscriptSegment],
    seg_fallback: dict[str, TranscriptSegment],
    brief_consult_map: dict[uuid.UUID, uuid.UUID],
) -> dict:
    consult_id = brief_consult_map.get(fact.brief_id) if fact.brief_id else None
    seg = (
        seg_by_consult.get((consult_id, fact.source_segment_id))
        if consult_id
        else None
    ) or seg_fallback.get(fact.source_segment_id)
    return {
        "id": str(fact.id),
        "case_id": str(fact.case_id),
        "brief_id": str(fact.brief_id) if fact.brief_id else None,
        "category": fact.category.value,
        "statement": fact.statement,
        "source_segment_id": fact.source_segment_id,
        "start_time": fact.start_time,
        "end_time": fact.end_time,
        "confidence": fact.confidence.value,
        "source_basis": fact.source_basis,
        "needs_verification": fact.needs_verification,
        "verification_status": fact.verification_status.value,
        "verified_by": str(fact.verified_by) if fact.verified_by else None,
        "verified_at": fact.verified_at.isoformat() if fact.verified_at else None,
        "ai_label": AI_ASSISTED_LABEL,
        "source_quote": {
            "speaker": seg.speaker,
            "language": seg.language,
            "original_text": seg.original_text,
            "translated_text": seg.translated_text,
            "edited_text": seg.edited_text,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
        }
        if seg
        else None,
    }


@router.get("/api/cases/{case_id}/facts")
async def list_case_facts(
    case_id: uuid.UUID,
    status_filter: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List extracted facts for a case with linked source transcript quotes."""
    await verify_case_access(session, case_id, current_user)

    query = (
        select(CaseFact)
        .where(CaseFact.case_id == case_id)
        .order_by(CaseFact.created_at.desc(), CaseFact.start_time.asc())
    )
    if status_filter:
        query = query.where(CaseFact.verification_status == VerificationStatus(status_filter))

    facts_res = await session.execute(query)
    facts = list(facts_res.scalars().all())

    # Fetch transcript segments and briefs for exact source quote linking
    segs_res = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(Consultation.case_id == case_id)
    )
    all_segs = list(segs_res.scalars().all())
    seg_by_consult = {(s.consultation_id, s.source_segment_id): s for s in all_segs}
    seg_fallback = {s.source_segment_id: s for s in all_segs}

    briefs_res = await session.execute(
        select(Brief).where(Brief.case_id == case_id)
    )
    brief_consult_map = {b.id: b.consultation_id for b in briefs_res.scalars().all()}

    return [
        _serialize_fact(f, seg_by_consult, seg_fallback, brief_consult_map)
        for f in facts
    ]


@router.post("/api/facts/{fact_id}/verify")
async def verify_or_reject_fact(
    fact_id: uuid.UUID,
    payload: VerifyFactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Advocate verifies, edits & approves, or rejects an AI-extracted fact.
    Approved facts promote linked candidate timeline events onto the verified Timeline tab.
    """
    res = await session.execute(select(CaseFact).where(CaseFact.id == fact_id))
    fact = res.scalar_one_or_none()
    if fact is None:
        raise HTTPException(status_code=404, detail="Fact not found")

    await verify_case_access(session, fact.case_id, current_user)

    now_utc = datetime.now(timezone.utc)
    if payload.action in ("approve", "edit_approve"):
        if payload.action == "edit_approve" and payload.edited_statement:
            fact.statement = payload.edited_statement.strip()
        fact.verification_status = VerificationStatus.VERIFIED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc

        # Promote any candidate timeline events sharing the same source_segment_id
        cand_res = await session.execute(
            select(TimelineEvent).where(
                TimelineEvent.case_id == fact.case_id,
                TimelineEvent.source_segment_id == fact.source_segment_id,
                TimelineEvent.source_type == "candidate",
            )
        )
        promoted = False
        for cand in cand_res.scalars().all():
            cand.source_type = "consultation"
            promoted = True

        # If statement references a date and no timeline event exists for that segment, create one
        if not promoted:
            existing_ev = await session.execute(
                select(TimelineEvent).where(
                    TimelineEvent.case_id == fact.case_id,
                    TimelineEvent.source_segment_id == fact.source_segment_id,
                    TimelineEvent.description == fact.statement,
                )
            )
            if existing_ev.scalar_one_or_none() is None:
                parsed_d = _parse_approximate_date(fact.statement)
                if parsed_d is not None:
                    session.add(
                        TimelineEvent(
                            case_id=fact.case_id,
                            date_text=str(parsed_d.year),
                            event_date=parsed_d,
                            description=fact.statement,
                            is_approximate=True,
                            source_segment_id=fact.source_segment_id,
                            source_type="consultation",
                        )
                    )

        audit_action = "fact_verified"
    else:
        fact.verification_status = VerificationStatus.REJECTED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc
        audit_action = "fact_rejected"

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=fact.case_id,
        action=audit_action,
        details={
            "fact_id": str(fact.id),
            "action": payload.action,
            "statement": fact.statement,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(fact)

    segs_res = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(Consultation.case_id == fact.case_id)
    )
    all_segs = list(segs_res.scalars().all())
    seg_by_consult = {(s.consultation_id, s.source_segment_id): s for s in all_segs}
    seg_fallback = {s.source_segment_id: s for s in all_segs}

    briefs_res = await session.execute(
        select(Brief).where(Brief.case_id == fact.case_id)
    )
    brief_consult_map = {b.id: b.consultation_id for b in briefs_res.scalars().all()}

    return _serialize_fact(fact, seg_by_consult, seg_fallback, brief_consult_map)


@router.delete("/api/cases/{case_id}/facts/clear-noise")
async def clear_noise_facts(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Remove unverified '(no speech detected)' or short conversational filler facts from older runs."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(CaseFact).where(
            CaseFact.case_id == case_id,
            CaseFact.verification_status == VerificationStatus.UNVERIFIED,
        )
    )
    removed = 0
    for fact in res.scalars().all():
        stmt = (fact.statement or "").strip()
        words = stmt.split()
        if stmt.lower() == "(no speech detected)" or len(words) < 5:
            await session.delete(fact)
            removed += 1
    await session.commit()
    return {"removed": removed}


class BulkVerifyRequest(BaseModel):
    action: Literal["approve_all_unverified", "approve_high_conf"]


@router.post("/api/cases/{case_id}/facts/bulk-verify")
async def bulk_verify_facts(
    case_id: uuid.UUID,
    payload: BulkVerifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Batch-approve unverified facts (all unverified or high-confidence only) to reduce click fatigue."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(CaseFact).where(
            CaseFact.case_id == case_id,
            CaseFact.verification_status == VerificationStatus.UNVERIFIED,
        )
    )
    now_utc = datetime.now(timezone.utc)
    approved_count = 0
    for fact in res.scalars().all():
        if payload.action == "approve_high_conf" and fact.confidence.value != "high":
            continue
        fact.verification_status = VerificationStatus.VERIFIED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc
        approved_count += 1

        cand_res = await session.execute(
            select(TimelineEvent).where(
                TimelineEvent.case_id == fact.case_id,
                TimelineEvent.source_segment_id == fact.source_segment_id,
                TimelineEvent.source_type == "candidate",
            )
        )
        for cand in cand_res.scalars().all():
            cand.source_type = "consultation"

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="facts_bulk_verified",
        details={"action": payload.action, "approved_count": approved_count},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return {"approved_count": approved_count}


@router.get("/api/cases/{case_id}/timeline")
async def get_case_timeline(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Return chronological verified timeline events for the Timeline tab.
    Excludes unverified candidate events until an advocate verifies the corresponding fact.
    """
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(TimelineEvent)
        .where(
            TimelineEvent.case_id == case_id,
            TimelineEvent.source_type != "candidate",
        )
        .order_by(TimelineEvent.event_date.asc().nullslast(), TimelineEvent.created_at.asc())
    )
    events = res.scalars().all()
    return [
        {
            "id": str(e.id),
            "date_text": e.date_text,
            "event_date": e.event_date.isoformat() if e.event_date else None,
            "description": e.description,
            "is_approximate": e.is_approximate,
            "source_segment_id": e.source_segment_id,
            "source_type": e.source_type,
        }
        for e in events
    ]
