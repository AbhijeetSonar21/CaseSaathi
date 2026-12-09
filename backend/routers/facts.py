"""
CaseSaathi Facts & Timeline Router — human-in-the-loop verification, full change history and a chronological timeline.

Every change to a fact (create, edit, verify, reject, re-open, bulk verify, clear noise, restore) writes a
version row (services/versioning) in the same transaction, so "who changed what, when, how and why" is always
available through /api/cases/{id}/history.

Roles (PRD FR-17): senior and junior advocates verify, reject and re-open. Paralegals may add facts and edit
unverified facts (suggestions) but can never verify, reject or change a verified fact.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    Brief,
    CaseFact,
    ConfidenceLevel,
    Consultation,
    FactCategory,
    TimelineEvent,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from services import dates as dates_svc
from services.access import verify_case_access
from services.audit_trail import log_event
from services.categorizer import AI_ASSISTED_LABEL
from services.permissions import is_advocate, require_advocate
from services.versioning import (
    FACT_FIELDS,
    empty_badge,
    history_badges,
    record_version,
    snapshot,
)
from models import RecordVersion

router = APIRouter(tags=["Facts & Timeline"])

ChangeSource = Literal["manual", "voice", "selection_edit", "ai"]


# ═══════════════════════════════════════════════════════
#  Request models
# ═══════════════════════════════════════════════════════

class VerifyFactRequest(BaseModel):
    action: Literal["approve", "edit_approve", "reject", "reopen"]
    edited_statement: Optional[str] = Field(default=None, max_length=4000)
    reason: Optional[str] = Field(default=None, max_length=1000)  # why a fact is rejected
    note: Optional[str] = Field(default=None, max_length=1000)
    source: Optional[ChangeSource] = None  # how the edit was made (typed, dictated, quick rewrite)


class CreateFactRequest(BaseModel):
    statement: str = Field(min_length=1, max_length=4000)
    category: FactCategory = FactCategory.FACT
    consultation_id: Optional[uuid.UUID] = None
    source_segment_id: Optional[str] = Field(default=None, max_length=50)
    source: Optional[ChangeSource] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class EditFactRequest(BaseModel):
    statement: Optional[str] = Field(default=None, max_length=4000)
    category: Optional[FactCategory] = None
    source: Optional[ChangeSource] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class BulkVerifyRequest(BaseModel):
    action: Literal["approve_all_unverified", "approve_high_conf"]
    fact_ids: Optional[list[uuid.UUID]] = None  # restrict to what the user is looking at
    source: Optional[ChangeSource] = None


# ═══════════════════════════════════════════════════════
#  Serialisation (provenance is resolved per consultation, never across consultations)
# ═══════════════════════════════════════════════════════

@dataclass
class FactContext:
    by_key: dict = field(default_factory=dict)  # (consultation_id, source_segment_id) -> segment
    by_sid: dict = field(default_factory=dict)  # source_segment_id -> [segments]
    brief_consult: dict = field(default_factory=dict)  # brief_id -> consultation_id


async def load_fact_context(session: AsyncSession, case_id: uuid.UUID) -> FactContext:
    ctx = FactContext()
    segs = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(Consultation.case_id == case_id)
    )
    for s in segs.scalars().all():
        ctx.by_key[(s.consultation_id, s.source_segment_id)] = s
        ctx.by_sid.setdefault(s.source_segment_id, []).append(s)
    briefs = await session.execute(select(Brief.id, Brief.consultation_id).where(Brief.case_id == case_id))
    ctx.brief_consult = {bid: cid for bid, cid in briefs.all()}
    return ctx


def fact_consultation_id(fact: CaseFact, ctx: FactContext) -> Optional[uuid.UUID]:
    if fact.consultation_id:
        return fact.consultation_id
    return ctx.brief_consult.get(fact.brief_id) if fact.brief_id else None


def resolve_segment(fact: CaseFact, ctx: FactContext) -> Optional[TranscriptSegment]:
    """The one transcript line a fact points at, or None. Never borrows another consultation's line."""
    if not fact.source_segment_id:
        return None
    cid = fact_consultation_id(fact, ctx)
    if cid:
        return ctx.by_key.get((cid, fact.source_segment_id))
    candidates = ctx.by_sid.get(fact.source_segment_id, [])
    return candidates[0] if len(candidates) == 1 else None


def serialize_fact(
    fact: CaseFact,
    ctx: FactContext,
    badge: Optional[dict] = None,
    names: Optional[dict] = None,
    reject_note: Optional[str] = None,
) -> dict:
    seg = resolve_segment(fact, ctx)
    badge = badge or empty_badge()
    names = names or {}
    original = (badge.get("original") or {}).get("statement")
    return {
        "id": str(fact.id),
        "case_id": str(fact.case_id),
        "brief_id": str(fact.brief_id) if fact.brief_id else None,
        "consultation_id": str(fact_consultation_id(fact, ctx)) if fact_consultation_id(fact, ctx) else None,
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
        "verified_by_name": names.get(fact.verified_by) if fact.verified_by else None,
        "verified_at": fact.verified_at.isoformat() if fact.verified_at else None,
        "created_at": fact.created_at.isoformat() if fact.created_at else None,
        "ai_label": AI_ASSISTED_LABEL,
        "provenance": "linked" if seg else "missing",
        "rejection_reason": reject_note if fact.verification_status == VerificationStatus.REJECTED else None,
        "is_edited": bool(badge.get("edited")) or bool(original and original != fact.statement),
        "original_statement": original if original and original != fact.statement else None,
        "version_count": badge.get("version_count", 1),
        "last_changed_by": badge.get("last_changed_by"),
        "last_changed_at": badge.get("last_changed_at"),
        "last_change_source": badge.get("last_change_source"),
        "last_action": badge.get("last_action"),
        "source_quote": {
            "speaker": seg.speaker,
            "language": seg.language,
            "original_text": seg.original_text,
            "translated_text": seg.translated_text,
            "edited_text": seg.edited_text,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
            "source_segment_id": seg.source_segment_id,
            "consultation_id": str(seg.consultation_id),
        }
        if seg
        else None,
    }


async def serialize_facts(session: AsyncSession, facts: list[CaseFact], case_id: uuid.UUID) -> list[dict]:
    """Normal serialisation for a list of facts of one case (also used by restore)."""
    if not facts:
        return []
    ctx = await load_fact_context(session, case_id)
    ids = [f.id for f in facts]
    badges = await history_badges(session, "fact", ids)
    user_ids = {f.verified_by for f in facts if f.verified_by}
    names: dict = {}
    if user_ids:
        res = await session.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        names = {uid: nm for uid, nm in res.all()}
    rej: dict = {}
    rej_res = await session.execute(
        select(RecordVersion.entity_id, RecordVersion.note, RecordVersion.version)
        .where(
            RecordVersion.entity_type == "fact",
            RecordVersion.action == "rejected",
            RecordVersion.entity_id.in_(ids),
        )
        .order_by(RecordVersion.version)
    )
    for eid, note, _v in rej_res.all():
        rej[eid] = note
    return [serialize_fact(f, ctx, badges.get(str(f.id)), names, rej.get(f.id)) for f in facts]


async def serialize_fact_one(session: AsyncSession, fact: CaseFact) -> dict:
    return (await serialize_facts(session, [fact], fact.case_id))[0]


# ═══════════════════════════════════════════════════════
#  Timeline helpers
# ═══════════════════════════════════════════════════════

async def promote_events(session: AsyncSession, fact: CaseFact) -> bool:
    """Verifying a fact publishes the candidate timeline events of the same consultation + transcript line."""
    if not fact.source_segment_id:
        return False
    q = select(TimelineEvent).where(
        TimelineEvent.case_id == fact.case_id,
        TimelineEvent.source_segment_id == fact.source_segment_id,
        TimelineEvent.source_type == "candidate",
    )
    q = q.where(
        TimelineEvent.consultation_id == fact.consultation_id
        if fact.consultation_id
        else TimelineEvent.consultation_id.is_(None)
    )
    promoted = False
    for ev in (await session.execute(q)).scalars().all():
        ev.source_type = "consultation"
        promoted = True
    return promoted


async def ensure_event_from_statement(session: AsyncSession, fact: CaseFact) -> None:
    """Create a timeline event when the verified statement contains a real date (never from case numbers)."""
    existing = await session.execute(
        select(TimelineEvent.id).where(
            TimelineEvent.case_id == fact.case_id,
            TimelineEvent.description == fact.statement,
        )
    )
    if existing.first() is not None:
        return
    hits = dates_svc.extract_dates(fact.statement)
    if not hits:
        return
    best = max(hits, key=lambda h: (h.priority, -h.start))
    session.add(
        TimelineEvent(
            case_id=fact.case_id,
            date_text=best.text[:100],
            event_date=best.date,
            description=fact.statement,
            is_approximate=best.approximate or best.precision != "day",
            source_segment_id=fact.source_segment_id,
            consultation_id=fact.consultation_id,
            source_type="consultation",
        )
    )


async def demote_events(session: AsyncSession, fact: CaseFact, old_statement: Optional[str] = None) -> None:
    """A fact that is no longer verified must not keep publishing timeline events it published.

    Only events that this system created from verification are touched (same consultation + line, or an
    event whose text is the fact's old statement). Seeded, hearing and hand-made events are left alone.
    """
    if fact.source_segment_id and fact.consultation_id:
        others = await session.execute(
            select(func.count())
            .select_from(CaseFact)
            .where(
                CaseFact.case_id == fact.case_id,
                CaseFact.id != fact.id,
                CaseFact.consultation_id == fact.consultation_id,
                CaseFact.source_segment_id == fact.source_segment_id,
                CaseFact.verification_status == VerificationStatus.VERIFIED,
            )
        )
        if others.scalar_one() == 0:
            evs = await session.execute(
                select(TimelineEvent).where(
                    TimelineEvent.case_id == fact.case_id,
                    TimelineEvent.consultation_id == fact.consultation_id,
                    TimelineEvent.source_segment_id == fact.source_segment_id,
                    TimelineEvent.source_type == "consultation",
                )
            )
            for ev in evs.scalars().all():
                ev.source_type = "candidate"
    if old_statement:
        evs = await session.execute(
            select(TimelineEvent).where(
                TimelineEvent.case_id == fact.case_id,
                TimelineEvent.description == old_statement,
                TimelineEvent.source_type == "consultation",
                TimelineEvent.consultation_id.is_not(None),
            )
        )
        for ev in evs.scalars().all():
            ev.source_type = "candidate"


# ═══════════════════════════════════════════════════════
#  Shared helpers
# ═══════════════════════════════════════════════════════

async def _load_fact(session: AsyncSession, fact_id: uuid.UUID) -> CaseFact:
    res = await session.execute(select(CaseFact).where(CaseFact.id == fact_id))
    fact = res.scalar_one_or_none()
    if fact is None:
        raise HTTPException(status_code=404, detail="Fact not found")
    return fact


def can_edit_fact(user: User, fact: CaseFact) -> bool:
    """Advocates can edit any fact; paralegals only unverified ones (their edits are suggestions)."""
    if is_advocate(user):
        return True
    return fact.verification_status != VerificationStatus.VERIFIED


def _audit_snippet(fact: CaseFact) -> str:
    s = fact.statement or ""
    return s if len(s) <= 160 else s[:157] + "…"


# ═══════════════════════════════════════════════════════
#  Endpoints
# ═══════════════════════════════════════════════════════

@router.get("/api/cases/{case_id}/facts")
async def list_case_facts(
    case_id: uuid.UUID,
    status_filter: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List facts of a case with their source quote and a change-history summary (version count, last editor)."""
    await verify_case_access(session, case_id, current_user)

    query = (
        select(CaseFact)
        .where(CaseFact.case_id == case_id)
        .order_by(CaseFact.created_at.desc(), CaseFact.start_time.asc().nullslast())
    )
    if status_filter:
        try:
            query = query.where(CaseFact.verification_status == VerificationStatus(status_filter.lower()))
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="status_filter must be one of: unverified, verified, rejected",
            )
    facts = list((await session.execute(query)).scalars().all())
    return await serialize_facts(session, facts, case_id)


@router.get("/api/facts/{fact_id}")
async def get_fact(
    fact_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    fact = await _load_fact(session, fact_id)
    await verify_case_access(session, fact.case_id, current_user)
    return await serialize_fact_one(session, fact)


@router.post("/api/cases/{case_id}/facts", status_code=status.HTTP_201_CREATED)
async def create_fact(
    case_id: uuid.UUID,
    payload: CreateFactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Add a fact by hand (typed or dictated). It starts unverified; only an advocate can verify it."""
    await verify_case_access(session, case_id, current_user)
    statement = payload.statement.strip()
    if not statement:
        raise HTTPException(status_code=400, detail="The statement cannot be empty")

    seg: Optional[TranscriptSegment] = None
    consult_id: Optional[uuid.UUID] = None
    if payload.source_segment_id:
        if not payload.consultation_id:
            raise HTTPException(status_code=400, detail="Say which consultation the transcript line belongs to")
        c = await session.execute(
            select(Consultation).where(Consultation.id == payload.consultation_id, Consultation.case_id == case_id)
        )
        if c.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Consultation not found on this case")
        s = await session.execute(
            select(TranscriptSegment).where(
                TranscriptSegment.consultation_id == payload.consultation_id,
                TranscriptSegment.source_segment_id == payload.source_segment_id,
            )
        )
        seg = s.scalars().first()
        if seg is None:
            raise HTTPException(status_code=404, detail="That transcript line does not exist in this consultation")
        consult_id = payload.consultation_id

    fact = CaseFact(
        case_id=case_id,
        consultation_id=consult_id,
        category=payload.category,
        statement=statement,
        source_segment_id=seg.source_segment_id if seg else None,
        start_time=seg.start_time if seg else None,
        end_time=seg.end_time if seg else None,
        confidence=ConfidenceLevel.MEDIUM,
        source_basis="explicitly_mentioned" if seg else "missing_needs_confirmation",
        needs_verification=True,
        verification_status=VerificationStatus.UNVERIFIED,
    )
    session.add(fact)
    await session.flush()
    await record_version(
        session,
        case_id=case_id,
        entity_type="fact",
        entity_id=fact.id,
        data=snapshot(fact, FACT_FIELDS),
        action="created",
        actor=current_user,
        source=payload.source or "manual",
        note=payload.note,
    )
    await log_event(
        session,
        user_id=current_user.id,
        action="fact_created",
        case_id=case_id,
        details={"fact_id": str(fact.id), "entity_id": str(fact.id), "statement": _audit_snippet(fact)},
        request=request,
    )
    await session.commit()
    await session.refresh(fact)
    return await serialize_fact_one(session, fact)


@router.patch("/api/facts/{fact_id}")
async def edit_fact(
    fact_id: uuid.UUID,
    payload: EditFactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit a fact's wording or category. Wording changes on a verified or rejected fact send it back to
    "unverified" so an advocate re-checks it; the earlier wording stays in the history."""
    fact = await _load_fact(session, fact_id)
    await verify_case_access(session, fact.case_id, current_user)
    if not can_edit_fact(current_user, fact):
        raise HTTPException(
            status_code=403,
            detail="Verified facts can only be changed by an advocate. Ask an advocate to edit it.",
        )
    if payload.statement is None and payload.category is None:
        raise HTTPException(status_code=400, detail="Nothing to change")

    before = snapshot(fact, FACT_FIELDS)
    old_statement = fact.statement
    status_reset = False
    if payload.statement is not None:
        new_text = payload.statement.strip()
        if not new_text:
            raise HTTPException(status_code=400, detail="The statement cannot be empty")
        if new_text != fact.statement:
            fact.statement = new_text
            if fact.verification_status != VerificationStatus.UNVERIFIED:
                status_reset = True
                fact.verification_status = VerificationStatus.UNVERIFIED
                fact.verified_by = None
                fact.verified_at = None
                await demote_events(session, fact, old_statement)
    if payload.category is not None:
        fact.category = payload.category

    meta = {"status_reset": True, "status_reset_reason": "Wording changed after review"} if status_reset else None
    row = await record_version(
        session,
        case_id=fact.case_id,
        entity_type="fact",
        entity_id=fact.id,
        data=snapshot(fact, FACT_FIELDS),
        previous=before,
        action="edited",
        actor=current_user,
        source=payload.source or "manual",
        note=payload.note,
        meta=meta,
    )
    if row is not None:
        await log_event(
            session,
            user_id=current_user.id,
            action="fact_edited",
            case_id=fact.case_id,
            details={
                "fact_id": str(fact.id),
                "entity_id": str(fact.id),
                "fields": row.changed_fields or [],
                "source": payload.source or "manual",
            },
            request=request,
        )
    await session.commit()
    await session.refresh(fact)
    out = await serialize_fact_one(session, fact)
    out["status_reset"] = status_reset
    out["change_notice"] = (
        "This fact needs verification again because its wording changed." if status_reset else None
    )
    return out


@router.post("/api/facts/{fact_id}/verify")
async def verify_or_reject_fact(
    fact_id: uuid.UUID,
    payload: VerifyFactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    An advocate verifies, edits & verifies, rejects (with a reason) or re-opens a fact.
    Verified facts publish their candidate timeline events; every action is recorded in the fact's history.
    """
    fact = await _load_fact(session, fact_id)
    await verify_case_access(session, fact.case_id, current_user)
    require_advocate(current_user, "verify, reject or re-open facts")

    before = snapshot(fact, FACT_FIELDS)
    old_statement = fact.statement
    now_utc = datetime.now(timezone.utc)
    src = payload.source or "manual"
    note = (payload.reason or payload.note or "").strip() or None

    if payload.action in ("approve", "edit_approve"):
        if payload.action == "edit_approve":
            edited = (payload.edited_statement or "").strip()
            if not edited:
                raise HTTPException(status_code=400, detail="Enter the corrected wording before saving")
            fact.statement = edited
        elif fact.verification_status == VerificationStatus.VERIFIED:
            return await serialize_fact_one(session, fact)  # already verified: nothing to record
        fact.verification_status = VerificationStatus.VERIFIED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc
        promoted = await promote_events(session, fact)
        if not promoted:
            await ensure_event_from_statement(session, fact)
        action, audit_action = "verified", "fact_verified"
    elif payload.action == "reject":
        if fact.verification_status == VerificationStatus.REJECTED:
            return await serialize_fact_one(session, fact)
        was_verified = fact.verification_status == VerificationStatus.VERIFIED
        fact.verification_status = VerificationStatus.REJECTED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc
        if was_verified:
            await demote_events(session, fact, old_statement)
        action, audit_action = "rejected", "fact_rejected"
    else:  # reopen
        if fact.verification_status == VerificationStatus.UNVERIFIED:
            return await serialize_fact_one(session, fact)
        fact.verification_status = VerificationStatus.UNVERIFIED
        fact.verified_by = None
        fact.verified_at = None
        await demote_events(session, fact, old_statement)
        action, audit_action = "reopened", "fact_reopened"

    await record_version(
        session,
        case_id=fact.case_id,
        entity_type="fact",
        entity_id=fact.id,
        data=snapshot(fact, FACT_FIELDS),
        previous=before,
        action=action,
        actor=current_user,
        source=src,
        note=note,
        skip_if_unchanged=False,
    )
    await log_event(
        session,
        user_id=current_user.id,
        action=audit_action,
        case_id=fact.case_id,
        details={
            "fact_id": str(fact.id),
            "entity_id": str(fact.id),
            "action": payload.action,
            "statement": _audit_snippet(fact),
            **({"reason": note} if payload.action == "reject" and note else {}),
        },
        request=request,
    )
    await session.commit()
    await session.refresh(fact)
    return await serialize_fact_one(session, fact)


def _is_noise(fact: CaseFact) -> bool:
    stmt = (fact.statement or "").strip()
    if stmt.lower() == "(no speech detected)":
        return True
    words = stmt.split()
    return (
        len(words) < 4
        and fact.category in (FactCategory.FACT, FactCategory.CLAIM)
        and not any(ch.isdigit() for ch in stmt)
    )


@router.delete("/api/cases/{case_id}/facts/clear-noise")
async def clear_noise_facts(
    case_id: uuid.UUID,
    request: Request,
    dry_run: bool = Query(default=False, description="List what would be removed without removing it"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Remove unverified placeholder facts ("(no speech detected)") and very short filler. Parties, evidence and
    anything containing a number are never touched, and facts someone has already edited are kept. Each removed
    fact keeps its full text in the change history (and can be restored from there)."""
    await verify_case_access(session, case_id, current_user)
    require_advocate(current_user, "clear unclear facts")
    res = await session.execute(
        select(CaseFact).where(
            CaseFact.case_id == case_id,
            CaseFact.verification_status == VerificationStatus.UNVERIFIED,
        )
    )
    candidates = [f for f in res.scalars().all() if _is_noise(f)]
    if candidates:
        edited_rows = await session.execute(
            select(RecordVersion.entity_id).where(
                RecordVersion.entity_type == "fact",
                RecordVersion.entity_id.in_([f.id for f in candidates]),
                RecordVersion.action.in_(["edited", "restored"]),
            )
        )
        edited_ids = {r[0] for r in edited_rows.all()}
        candidates = [f for f in candidates if f.id not in edited_ids]
    if dry_run:
        return {
            "removed": 0,
            "would_remove": len(candidates),
            "facts": [{"id": str(f.id), "statement": f.statement} for f in candidates],
        }
    for fact in candidates:
        data = snapshot(fact, FACT_FIELDS)
        await record_version(
            session,
            case_id=case_id,
            entity_type="fact",
            entity_id=fact.id,
            data=data,
            previous=data,
            action="deleted",
            actor=current_user,
            source="manual",
            note="Removed as unclear or too short",
            meta={"reason": "noise"},
            skip_if_unchanged=False,
        )
        await session.delete(fact)
    if candidates:
        await log_event(
            session,
            user_id=current_user.id,
            action="facts_noise_cleared",
            case_id=case_id,
            details={"removed": len(candidates), "fact_ids": [str(f.id) for f in candidates][:100]},
            request=request,
        )
    await session.commit()
    return {"removed": len(candidates)}


@router.post("/api/cases/{case_id}/facts/bulk-verify")
async def bulk_verify_facts(
    case_id: uuid.UUID,
    payload: BulkVerifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Verify several unverified facts at once (advocates only).

    Safety rules: facts the system flagged as "missing / needs confirmation" and facts without a
    transcript source are never verified in bulk; "approve_high_conf" additionally needs high confidence
    and an explicitly mentioned source. Pass `fact_ids` to limit the action to what is on screen.
    """
    await verify_case_access(session, case_id, current_user)
    require_advocate(current_user, "verify facts")
    ctx = await load_fact_context(session, case_id)
    q = select(CaseFact).where(
        CaseFact.case_id == case_id,
        CaseFact.verification_status == VerificationStatus.UNVERIFIED,
    )
    if payload.fact_ids is not None:
        q = q.where(CaseFact.id.in_(payload.fact_ids))
    facts = list((await session.execute(q)).scalars().all())

    now_utc = datetime.now(timezone.utc)
    approved: list[CaseFact] = []
    skipped = {"needs_confirmation": 0, "no_source": 0, "not_high_confidence": 0}
    for fact in facts:
        if fact.source_basis == "missing_needs_confirmation":
            skipped["needs_confirmation"] += 1
            continue
        if resolve_segment(fact, ctx) is None:
            skipped["no_source"] += 1
            continue
        if payload.action == "approve_high_conf" and (
            fact.confidence != ConfidenceLevel.HIGH or fact.source_basis != "explicitly_mentioned"
        ):
            skipped["not_high_confidence"] += 1
            continue
        before = snapshot(fact, FACT_FIELDS)
        fact.verification_status = VerificationStatus.VERIFIED
        fact.verified_by = current_user.id
        fact.verified_at = now_utc
        await promote_events(session, fact)
        await record_version(
            session,
            case_id=case_id,
            entity_type="fact",
            entity_id=fact.id,
            data=snapshot(fact, FACT_FIELDS),
            previous=before,
            action="verified",
            actor=current_user,
            source=payload.source or "manual",
            meta={"bulk": True, "bulk_action": payload.action},
            skip_if_unchanged=False,
        )
        approved.append(fact)

    await log_event(
        session,
        user_id=current_user.id,
        action="facts_bulk_verified",
        case_id=case_id,
        details={
            "action": payload.action,
            "approved_count": len(approved),
            "skipped": skipped,
            "fact_ids": [str(f.id) for f in approved][:100],
        },
        request=request,
    )
    await session.commit()
    return {
        "approved_count": len(approved),
        "skipped_count": sum(skipped.values()),
        "skipped": skipped,
    }


@router.get("/api/cases/{case_id}/timeline")
async def get_case_timeline(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Chronological verified timeline events for the Timeline tab.
    Excludes candidate events until an advocate verifies the corresponding fact.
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
    out = []
    for e in events:
        parsed = dates_svc.parse_date_text(e.date_text or "")
        precision = parsed.precision if parsed else ("day" if not e.is_approximate else "year")
        out.append(
            {
                "id": str(e.id),
                "date_text": e.date_text,
                "event_date": e.event_date.isoformat() if e.event_date else None,
                "description": e.description,
                "is_approximate": e.is_approximate,
                "date_precision": precision,
                "source_segment_id": e.source_segment_id,
                "consultation_id": str(e.consultation_id) if e.consultation_id else None,
                "source_type": e.source_type,
            }
        )
    return out
