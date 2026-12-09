"""
CaseSaathi Handover Router — Senior-to-Junior Case Handover & Conversational Handover Q&A.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    CaseParticipant,
    Handover,
    HandoverStatus,
    TaskStatus,
    TimelineEvent,
    User,
    VerificationStatus,
)
from providers.llm import get_llm_provider
from routers.qa import run_grounded_case_qa
from services.access import log_audit, verify_case_access
from services import client_update_text as CT
from services import languages as L
from services import translation as T
from services.categorizer import AI_ASSISTED_LABEL
from services.permissions import ADVOCATE_ROLES, check, require, role_value
from services.versioning import HANDOVER_FIELDS as _BASE_HANDOVER_FIELDS
from services.versioning import record_version, snapshot

router = APIRouter(tags=["Handover"])


# What a handover version keeps: the instructions, who it is for, where it stands, the language it is written in and
# the compiled background (so the senior can see and restore an earlier wording of either).
HANDOVER_FIELDS = [*_BASE_HANDOVER_FIELDS, "language", "case_background"]

EditSource = Literal["manual", "voice", "selection_edit", "ai"]


class GenerateHandoverRequest(BaseModel):
    senior_instructions: Optional[str] = Field(default=None, max_length=20000)
    junior_id: Optional[str] = None
    language: Optional[str] = Field(default=None, max_length=40)  # language the instructions are written in (detected if omitted)


class UpdateHandoverRequest(BaseModel):
    """Only the fields sent are changed. A draft or released (not yet acknowledged) handover can be edited."""

    senior_instructions: Optional[str] = Field(default=None, max_length=20000)
    case_background: Optional[str] = Field(default=None, max_length=40000)
    junior_id: Optional[str] = None
    language: Optional[str] = Field(default=None, max_length=40)
    source: EditSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class ReleaseHandoverRequest(BaseModel):
    junior_id: Optional[str] = None


class HandoverQARequest(BaseModel):
    question: str
    history: Optional[list[dict]] = None  # earlier turns [{"role": "user"|"assistant", "content": "..."}]
    language: Optional[str] = None  # force the answer language; default: the language of the question


async def _build_case_package_data(session: AsyncSession, case_id: uuid.UUID, user: User) -> dict:
    case = await verify_case_access(session, case_id, user)
    verified_facts = [
        {"id": str(f.id), "category": f.category.value, "statement": f.statement}
        for f in case.facts
        if f.verification_status == VerificationStatus.VERIFIED
    ]
    unverified_count = sum(
        1 for f in case.facts if f.verification_status == VerificationStatus.UNVERIFIED
    )
    tl_res = await session.execute(
        select(TimelineEvent)
        .where(TimelineEvent.case_id == case.id, TimelineEvent.source_type != "candidate")
        .order_by(TimelineEvent.event_date.asc().nullslast())
    )
    timeline = [
        {"date_text": t.date_text, "description": t.description}
        for t in tl_res.scalars().all()
    ]
    latest_brief = (
        sorted(case.briefs, key=lambda b: b.created_at, reverse=True)[0]
        if case.briefs
        else None
    )
    missing_docs = latest_brief.missing_documents or [] if latest_brief else []
    parties = latest_brief.parties or [] if latest_brief else []
    pending_tasks = [
        {
            "id": str(t.id),
            "title": t.title,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "priority": t.priority.value,
        }
        for t in case.tasks
        if t.status != TaskStatus.COMPLETED
    ]
    hearings = [
        {
            "hearing_date": h.hearing_date.isoformat(),
            "status": h.status.value,
            "orders_passed": h.orders_passed,
            "court_directions": h.court_directions or [],
        }
        for h in sorted(case.hearings, key=lambda x: x.hearing_date, reverse=True)
    ]

    return {
        "case_id": str(case.id),
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "client_name": case.client.name if case.client else "Client",
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
        "parties": parties,
        "verified_facts": verified_facts,
        "unverified_count": unverified_count,
        "timeline_events": timeline,
        "missing_documents": missing_docs,
        "pending_tasks": pending_tasks,
        "hearings": hearings,
        "evidence_count": sum(1 for f in verified_facts if f["category"] == "evidence") + len(case.documents),
    }


async def _names(session: AsyncSession, *ids: Optional[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = [i for i in ids if i]
    if not wanted:
        return {}
    res = await session.execute(select(User.id, User.full_name).where(User.id.in_(wanted)))
    return {row[0]: row[1] for row in res.all()}


def _serialize_handover(h: Handover, package: Optional[dict] = None, names: Optional[dict] = None) -> dict:
    names = names or {}
    compiled = h.compiled or {}
    frozen = h.status != HandoverStatus.DRAFT and h.released_package is not None
    released = h.status != HandoverStatus.DRAFT
    acknowledged = h.status == HandoverStatus.ACKNOWLEDGED
    return {
        "id": str(h.id),
        "case_id": str(h.case_id),
        "senior_id": str(h.senior_id),
        "senior_name": names.get(h.senior_id),
        "junior_id": str(h.junior_id) if h.junior_id else None,
        "junior_name": names.get(h.junior_id) if h.junior_id else None,
        "senior_instructions": h.senior_instructions,
        "language": h.language,
        "case_background": h.case_background,
        "pending_items": compiled.get("pending_items") or [],
        "key_parties": compiled.get("key_parties") or [],
        "critical_notes": compiled.get("critical_notes") or [],
        "recipient_name": names.get(h.junior_id) if h.junior_id else None,
        "status": h.status.value,
        "released_by": str(h.senior_id) if released else None,
        "released_by_name": names.get(h.senior_id) if released else None,
        "released_at": h.released_at.isoformat() if h.released_at else None,
        "acknowledged_by": str(h.junior_id) if acknowledged and h.junior_id else None,
        "acknowledged_by_name": names.get(h.junior_id) if acknowledged and h.junior_id else None,
        "acknowledged_at": h.acknowledged_at.isoformat() if h.acknowledged_at else None,
        "created_at": h.created_at.isoformat() if h.created_at else None,
        "updated_at": h.updated_at.isoformat() if h.updated_at else None,
        "ai_label": AI_ASSISTED_LABEL,
        "package": h.released_package if frozen else package,
        "package_frozen": frozen,
    }


def _can_see(h: Handover, user: User) -> bool:
    """Drafts belong to the senior who wrote them. A released handover goes to the junior it was handed to."""
    if h.status == HandoverStatus.DRAFT:
        return h.senior_id == user.id
    if role_value(user) == "junior_advocate":
        return h.junior_id is None or h.junior_id == user.id
    return True


def _body_language(text: Optional[str], given: Optional[str]) -> Optional[str]:
    """Registry code for the language the instructions are written in: the given one, else guessed from the script."""
    if given:
        code = L.normalize_language(given)
        if not code:
            raise HTTPException(status_code=400, detail="That language isn't supported yet.")
        return code
    if not (text or "").strip():
        return None
    return L.guess_language_by_script(text) or ("en" if L.latin_text_is_probably_english(text) else None)


async def _resolve_junior(session: AsyncSession, raw: Optional[str]) -> Optional[User]:
    if not raw:
        return None
    try:
        uid = uuid.UUID(str(raw))
    except ValueError:
        raise HTTPException(status_code=400, detail="Choose the junior advocate from the list.")
    user = await session.get(User, uid)
    if user is None or not user.is_active or role_value(user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=400, detail="Choose the junior advocate from the list.")
    return user


def _humanize_compiled(compiled):
    """Written dates ("22 December 2026") in the compiled prose, never 2026-12-22."""
    try:
        return type(compiled).model_validate(CT.humanize_structure(compiled.model_dump(), "en"))
    except Exception:
        return compiled


def _background_text(compiled) -> str:
    """The generated background. The senior's own instructions are stored separately, so they are not repeated here."""
    notes = [n for n in compiled.critical_notes if not n.strip().lower().startswith("senior instructions")]
    return (
        f"{compiled.case_background}\n\n"
        f"Verified Facts Summary: {compiled.verified_facts_summary}\n\n"
        f"Timeline: {compiled.timeline_summary}\n\n"
        f"Critical Notes: {' • '.join(notes) if notes else 'None.'}"
    )


async def _load_handover(session: AsyncSession, handover_id: uuid.UUID, user: User) -> Handover:
    h = (await session.execute(select(Handover).where(Handover.id == handover_id))).scalar_one_or_none()
    if h is None:
        raise HTTPException(status_code=404, detail="Handover not found")
    await verify_case_access(session, h.case_id, user)
    if not _can_see(h, user):
        raise HTTPException(status_code=404, detail="Handover not found")
    return h


async def _prewarm_translation(fields: dict, target: str, names: list[str]) -> None:
    """After release, translate the handover into the junior's reading language so their first view is instant."""
    try:
        await T.translate_structure(fields, target, glossary_names=names)
    except Exception:  # best effort only; the translate endpoint will do it on demand
        pass


@router.get("/api/cases/{case_id}/handovers")
async def list_handovers(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Handovers on a case, newest first. Drafts are visible to their author only; a junior sees what was handed to them."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(select(Handover).where(Handover.case_id == case_id).order_by(Handover.created_at.desc()))
    items = [h for h in res.scalars().all() if _can_see(h, current_user)]
    package = await _build_case_package_data(session, case_id, current_user)
    names = await _names(session, *[x for h in items for x in (h.senior_id, h.junior_id)])
    return [_serialize_handover(h, package, names) for h in items]


@router.get("/api/handovers/{handover_id}")
async def get_handover(
    handover_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    h = await _load_handover(session, handover_id, current_user)
    package = await _build_case_package_data(session, h.case_id, current_user)
    names = await _names(session, h.senior_id, h.junior_id)
    return _serialize_handover(h, package, names)


@router.post("/api/cases/{case_id}/handovers/generate")
async def generate_handover(
    case_id: uuid.UUID,
    payload: GenerateHandoverRequest,
    request: Request,
    current_user: User = Depends(require("write_handovers")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate compiles a handover brief with optional Senior Instructions (in any language)."""
    package = await _build_case_package_data(session, case_id, current_user)
    junior = await _resolve_junior(session, payload.junior_id)
    instructions = (payload.senior_instructions or "").strip() or None
    language = _body_language(instructions, payload.language)
    llm = get_llm_provider()
    compiled = _humanize_compiled(await llm.compile_handover(case_data=package, senior_instructions=instructions))

    handover = Handover(
        case_id=case_id,
        senior_id=current_user.id,
        junior_id=junior.id if junior else None,
        senior_instructions=instructions,
        language=language,
        case_background=_background_text(compiled),
        compiled=compiled.model_dump(),
        status=HandoverStatus.DRAFT,
    )
    session.add(handover)
    await session.flush()
    await record_version(
        session, case_id=case_id, entity_type="handover", entity_id=handover.id, data=snapshot(handover, HANDOVER_FIELDS),
        action="created", actor=current_user, source="ai",
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="handover_generated",
        details={"handover_id": str(handover.id), "language": language},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(handover)
    names = await _names(session, handover.senior_id, handover.junior_id)
    return _serialize_handover(handover, package, names)


@router.patch("/api/handovers/{handover_id}")
async def update_handover(
    handover_id: uuid.UUID,
    payload: UpdateHandoverRequest,
    request: Request,
    current_user: User = Depends(require("write_handovers")),
    session: AsyncSession = Depends(get_session),
):
    """Edit the instructions (typed, spoken or rewritten from a selection), the language or the junior. Versioned."""
    h = await _load_handover(session, handover_id, current_user)
    if h.senior_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the senior advocate who wrote this handover can change it.")
    if h.status == HandoverStatus.ACKNOWLEDGED:
        raise HTTPException(status_code=409, detail="The junior advocate has already acknowledged this handover. Write a new one.")
    before = snapshot(h, HANDOVER_FIELDS)
    if payload.senior_instructions is not None:
        text = payload.senior_instructions.strip()
        h.senior_instructions = text or None
        h.language = _body_language(text, payload.language)
    elif payload.language is not None:
        h.language = _body_language(h.senior_instructions, payload.language)
    if payload.case_background is not None:
        h.case_background = payload.case_background.strip() or None
    if payload.junior_id is not None:
        junior = await _resolve_junior(session, payload.junior_id or None)
        h.junior_id = junior.id if junior else None
    h.updated_at = datetime.now(timezone.utc)
    await record_version(
        session, case_id=h.case_id, entity_type="handover", entity_id=h.id, data=snapshot(h, HANDOVER_FIELDS), previous=before,
        action="edited", actor=current_user, source=payload.source, note=payload.note,
    )
    await log_audit(
        session, user_id=current_user.id, case_id=h.case_id, action="handover_edited",
        details={"handover_id": str(h.id)}, ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(h)
    package = await _build_case_package_data(session, h.case_id, current_user)
    return _serialize_handover(h, package, await _names(session, h.senior_id, h.junior_id))


@router.post("/api/handovers/{handover_id}/regenerate")
async def regenerate_handover(
    handover_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require("write_handovers")),
    session: AsyncSession = Depends(get_session),
):
    """Rebuild the background of a DRAFT handover from the current case records (new facts, tasks, dates)."""
    h = await _load_handover(session, handover_id, current_user)
    if h.senior_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the senior advocate who wrote this handover can change it.")
    if h.status != HandoverStatus.DRAFT:
        raise HTTPException(status_code=409, detail="Only a draft can be rebuilt. This handover has already been released.")
    package = await _build_case_package_data(session, h.case_id, current_user)
    compiled = _humanize_compiled(await get_llm_provider().compile_handover(case_data=package, senior_instructions=h.senior_instructions))
    before = snapshot(h, HANDOVER_FIELDS)
    h.case_background = _background_text(compiled)
    h.compiled = compiled.model_dump()
    h.updated_at = datetime.now(timezone.utc)
    await record_version(
        session, case_id=h.case_id, entity_type="handover", entity_id=h.id,
        data=snapshot(h, HANDOVER_FIELDS), previous=before,
        action="regenerated", actor=current_user, source="ai",
    )
    await log_audit(
        session, user_id=current_user.id, case_id=h.case_id, action="handover_regenerated",
        details={"handover_id": str(h.id)}, ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(h)
    return _serialize_handover(h, package, await _names(session, h.senior_id, h.junior_id))


@router.post("/api/handovers/{handover_id}/release")
async def release_handover(
    handover_id: uuid.UUID,
    payload: ReleaseHandoverRequest,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(require("write_handovers")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate releases the handover to a Junior Advocate. The case package is frozen at this moment."""
    h = await _load_handover(session, handover_id, current_user)
    if h.senior_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the senior advocate who wrote this handover can release it.")
    if h.status == HandoverStatus.ACKNOWLEDGED:
        raise HTTPException(status_code=409, detail="The junior advocate has already acknowledged this handover.")

    junior = await _resolve_junior(session, payload.junior_id) if payload.junior_id else None
    if junior is not None:
        h.junior_id = junior.id
    elif h.junior_id:
        junior = await session.get(User, h.junior_id)
    if junior is None:
        raise HTTPException(status_code=400, detail="Choose the junior advocate this is for.")

    part = (
        await session.execute(
            select(CaseParticipant).where(CaseParticipant.case_id == h.case_id, CaseParticipant.user_id == junior.id)
        )
    ).scalar_one_or_none()
    if part is None:
        session.add(CaseParticipant(case_id=h.case_id, user_id=junior.id, role="assisting_advocate"))
        await log_audit(
            session, user_id=current_user.id, case_id=h.case_id, action="permission_changed",
            details={"user_id": str(junior.id), "name": junior.full_name, "role": "assisting_advocate", "via": "handover_release", "granted": True},
            ip_address=request.client.host if request.client else None,
        )

    before = snapshot(h, HANDOVER_FIELDS)
    package = await _build_case_package_data(session, h.case_id, current_user)
    h.released_package = package
    h.status = HandoverStatus.RELEASED
    h.released_at = datetime.now(timezone.utc)
    h.updated_at = h.released_at
    await record_version(
        session, case_id=h.case_id, entity_type="handover", entity_id=h.id, data=snapshot(h, HANDOVER_FIELDS), previous=before,
        action="released", actor=current_user, source="manual",
    )
    await log_audit(
        session, user_id=current_user.id, case_id=h.case_id, action="handover_released",
        details={"handover_id": str(h.id), "junior_id": str(h.junior_id)}, ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(h)

    # Make the junior's first read instant: translate into their reading language while the senior moves on.
    reading = L.normalize_language(junior.reading_language or junior.preferred_language)
    if reading and reading != (h.language or "en") and T.translation_is_live():
        fields = {k: v for k, v in {"senior_instructions": h.senior_instructions, "case_background": h.case_background}.items() if v}
        background.add_task(_prewarm_translation, fields, reading, [])
    return _serialize_handover(h, h.released_package, await _names(session, h.senior_id, h.junior_id))


@router.post("/api/handovers/{handover_id}/acknowledge")
async def acknowledge_handover(
    handover_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The junior advocate it was handed to confirms they have read it."""
    h = await _load_handover(session, handover_id, current_user)
    if h.status == HandoverStatus.DRAFT:
        raise HTTPException(status_code=409, detail="This handover has not been released yet.")
    check(current_user, "acknowledge_handovers", "Only the junior advocate this was handed to can acknowledge it.")
    if h.junior_id is not None and h.junior_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the junior advocate this was handed to can acknowledge it.")
    if h.status == HandoverStatus.ACKNOWLEDGED:
        return _serialize_handover(h, h.released_package, await _names(session, h.senior_id, h.junior_id))

    before = snapshot(h, HANDOVER_FIELDS)
    h.status = HandoverStatus.ACKNOWLEDGED
    h.acknowledged_at = datetime.now(timezone.utc)
    h.updated_at = h.acknowledged_at
    if h.junior_id is None:
        h.junior_id = current_user.id
    await record_version(
        session, case_id=h.case_id, entity_type="handover", entity_id=h.id, data=snapshot(h, HANDOVER_FIELDS), previous=before,
        action="acknowledged", actor=current_user, source="manual",
    )
    await log_audit(
        session, user_id=current_user.id, case_id=h.case_id, action="handover_acknowledged",
        details={"handover_id": str(h.id)}, ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(h)
    return _serialize_handover(h, h.released_package, await _names(session, h.senior_id, h.junior_id))


@router.post("/api/cases/{case_id}/handovers/qa")
async def handover_qa(
    case_id: uuid.UUID,
    payload: HandoverQARequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Conversational Handover Q&A strictly grounded in this case's records and verified facts."""
    await verify_case_access(session, case_id, current_user)
    result = await run_grounded_case_qa(
        session=session,
        case_id=case_id,
        question=payload.question.strip(),
        history=payload.history,
        scope="handover",
        role=current_user.role.value,
        language=payload.language,
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="handover_qa_queried",
        details={"question": payload.question[:120]},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return result


# ── History: let the generic version screen restore an earlier wording of the instructions ──


def _register_history_restorer() -> None:
    try:
        from routers import history
    except Exception:  # history router unavailable: nothing to register
        return

    async def _restore_handover(session, case, entity_id, target, user, note):
        h = (
            await session.execute(select(Handover).where(Handover.id == entity_id, Handover.case_id == case.id))
        ).scalar_one_or_none()
        if h is None or not _can_see(h, user):
            raise HTTPException(status_code=404, detail="Handover not found")
        if h.senior_id != user.id:
            raise HTTPException(status_code=403, detail="Only the senior advocate who wrote this handover can restore an earlier version.")
        if h.status == HandoverStatus.ACKNOWLEDGED:
            raise HTTPException(status_code=409, detail="The junior advocate has already acknowledged this handover. Write a new one.")
        data = target.data or {}
        text = (data.get("senior_instructions") or "").strip() or None
        background = (data.get("case_background") or "").strip() or None if "case_background" in data else h.case_background
        if text == h.senior_instructions and background == h.case_background:
            raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
        before = snapshot(h, HANDOVER_FIELDS)
        h.senior_instructions = text
        h.case_background = background
        h.language = _body_language(text, None)
        h.updated_at = datetime.now(timezone.utc)
        row = await record_version(
            session, case_id=case.id, entity_type="handover", entity_id=h.id, data=snapshot(h, HANDOVER_FIELDS), previous=before,
            action="restored", actor=user, source="restore", note=note, meta={"restored_from_version": target.version},
            skip_if_unchanged=False,
        )
        await session.flush()
        return history.RestoreOutcome(
            h, row, _serialize_handover(h, h.released_package, await _names(session, h.senior_id, h.junior_id)),
            f"Restored version {target.version}.", {},
        )

    try:
        history.register_restorer("handover", _restore_handover)
    except Exception:
        pass


_register_history_restorer()
