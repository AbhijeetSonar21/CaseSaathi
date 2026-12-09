"""
CaseSaathi Cases Router — Case workspace CRUD, participant scoping, and Global Voice Command Bar.
"""

from __future__ import annotations

import re
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth import get_current_user, require_role
from database import get_session
from models import (
    AuditLog,
    Brief,
    Case,
    CaseFact,
    CaseParticipant,
    CaseStatus,
    Client,
    ClientUpdate,
    Consultation,
    Document,
    DocumentChunk,
    GeneratedDocument,
    Handover,
    Hearing,
    RecordVersion,
    Task,
    TaskStatus,
    TimelineEvent,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from providers.llm import current_ist_date
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL
from services.languages import normalize_language
from services.versioning import CASE_FIELDS, changed_keys, record_version, snapshot
from storage import storage

router = APIRouter(prefix="/api/cases", tags=["Cases"])

EditSource = Literal["manual", "voice", "selection_edit", "ai"]
ADVOCATE_ROLES = ("senior_advocate", "junior_advocate")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Client fields that live on the Client row but are versioned together with the case.
CLIENT_VERSION_FIELDS = ("client_name", "client_phone", "client_email", "client_language")


class CreateCaseRequest(BaseModel):
    case_number: str = Field(..., min_length=1, max_length=100)
    title: str = Field(..., min_length=1, max_length=500)
    court: str = Field(..., min_length=1, max_length=255)
    judge: Optional[str] = Field(default=None, max_length=255)
    case_type: str = Field(default="Civil", min_length=1, max_length=100)
    language: str = Field(default="hi", max_length=40)
    next_hearing_date: Optional[date] = None
    client_name: str = Field(..., min_length=1, max_length=255)
    client_phone: Optional[str] = Field(default=None, max_length=40)
    client_email: Optional[str] = Field(default=None, max_length=255)
    client_language: Optional[str] = Field(default=None, max_length=40)
    participant_ids: list[str] = Field(default_factory=list, max_length=50)


class UpdateCaseRequest(BaseModel):
    """Every field optional; only the fields sent are changed (null clears judge, hearing date, phone, email)."""

    title: Optional[str] = Field(default=None, max_length=500)
    case_number: Optional[str] = Field(default=None, max_length=100)
    court: Optional[str] = Field(default=None, max_length=255)
    judge: Optional[str] = Field(default=None, max_length=255)
    case_type: Optional[str] = Field(default=None, max_length=100)
    language: Optional[str] = Field(default=None, max_length=40)
    next_hearing_date: Optional[date] = None
    client_name: Optional[str] = Field(default=None, max_length=255)
    client_phone: Optional[str] = Field(default=None, max_length=40)
    client_email: Optional[str] = Field(default=None, max_length=255)
    client_language: Optional[str] = Field(default=None, max_length=40)
    source: EditSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class AddParticipantRequest(BaseModel):
    user_id: uuid.UUID
    role: str = Field(default="assisting_advocate", min_length=1, max_length=50)


class VoiceCommandRequest(BaseModel):
    command_text: str


def _require_advocate(user: User, message: str) -> None:
    """Close / reopen / trash / restore / edit are advocate actions (paralegals read and manage tasks)."""
    if user.role.value not in ADVOCATE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


def _normalise_client_phone(raw: Optional[str]) -> Optional[str]:
    if raw is None or not str(raw).strip():
        return None
    digits = "".join(ch for ch in str(raw) if ch.isdigit())
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Client mobile number must be exactly 10 digits",
    )


def _normalise_client_email(raw: Optional[str]) -> Optional[str]:
    if raw is None or not str(raw).strip():
        return None
    email = str(raw).strip()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a valid client email address")
    return email


def _require_language(raw: Optional[str], default: Optional[str] = None) -> str:
    """Registry code for `raw`. Blank -> `default` (400 when there is none); unknown -> 400 "Unsupported language"."""
    if raw is None or not str(raw).strip():
        if default is not None:
            return default
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported language")
    code = normalize_language(raw)
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported language")
    return code


async def _case_number_taken(session: AsyncSession, number: str, exclude_id: Optional[uuid.UUID] = None) -> bool:
    q = select(Case.id).where(func.lower(Case.case_number) == number.strip().lower())
    if exclude_id is not None:
        q = q.where(Case.id != exclude_id)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


def _case_state(case: Case) -> dict[str, Any]:
    """User-facing state of a case (and its client) for version history."""
    data = snapshot(case, CASE_FIELDS)
    data["deleted_at"] = case.deleted_at.isoformat() if case.deleted_at else None
    client = case.client
    data["client_name"] = client.name if client else None
    data["client_phone"] = client.phone if client else None
    data["client_email"] = client.email if client else None
    data["client_language"] = client.language if client else None
    return data


def _case_summary_dict(case: Case) -> dict:
    today = current_ist_date()
    pending_tasks = [t for t in case.tasks if t.status != TaskStatus.COMPLETED]
    overdue_tasks = [
        t for t in pending_tasks if t.due_date is not None and t.due_date < today
    ]
    unverified_facts = [
        f for f in case.facts if f.verification_status == VerificationStatus.UNVERIFIED
    ]
    verified_facts = [
        f for f in case.facts if f.verification_status == VerificationStatus.VERIFIED
    ]
    latest_brief = (
        sorted(case.briefs, key=lambda b: b.created_at, reverse=True)[0]
        if case.briefs
        else None
    )
    missing_docs = latest_brief.missing_documents or [] if latest_brief else []
    follow_ups = latest_brief.follow_up_questions or [] if latest_brief else []
    latest_snapshot = ((latest_brief.structured_snapshot or {}).get("snapshot") if latest_brief else None) or {}
    collected = [
        {k: c.get(k) for k in ("item", "status", "document_id", "document_name", "by_name", "at")}
        for c in (latest_snapshot.get("documents_collected") or [] if isinstance(latest_snapshot, dict) else [])
        if isinstance(c, dict) and c.get("item")
    ]

    return {
        "id": str(case.id),
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "judge": case.judge,
        "case_type": case.case_type,
        "status": case.status.value,
        "language": case.language,
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
        "deleted_at": case.deleted_at.isoformat() if case.deleted_at else None,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "client": {
            "id": str(case.client.id),
            "name": case.client.name,
            "language": case.client.language,
            "phone": case.client.phone,
            "email": case.client.email,
        }
        if case.client
        else None,
        "stats": {
            "pending_tasks_count": len(pending_tasks),
            "overdue_tasks_count": len(overdue_tasks),
            "unverified_facts_count": len(unverified_facts),
            "verified_facts_count": len(verified_facts),
            "missing_documents_count": len(missing_docs),
            "consultations_count": len(case.consultations),
            "documents_count": len(case.documents),
        },
        "missing_documents": missing_docs,
        "documents_collected": collected,
        "follow_up_questions": follow_ups,
        "latest_brief_summary": latest_brief.summary if latest_brief else None,
    }


@router.get("")
async def list_cases(
    bucket: Literal["all", "active", "closed", "trash"] = "all",
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    List cases where the current user is in case_participants.
    bucket:
      - all: non-trashed cases (active + closed)
      - active: open active cases only
      - closed: closed cases only
      - trash: soft-deleted cases in Trash Bin
    """
    query = (
        select(Case)
        .join(CaseParticipant, CaseParticipant.case_id == Case.id)
        .options(
            selectinload(Case.client),
            selectinload(Case.tasks),
            selectinload(Case.facts),
            selectinload(Case.briefs),
            selectinload(Case.consultations),
            selectinload(Case.documents),
            selectinload(Case.participants).selectinload(CaseParticipant.user),
        )
        .where(CaseParticipant.user_id == current_user.id)
    )
    if bucket == "trash":
        query = query.where(Case.deleted_at.is_not(None)).order_by(Case.deleted_at.desc())
    else:
        query = query.where(Case.deleted_at.is_(None))
        if bucket == "active":
            query = query.where(Case.status == CaseStatus.ACTIVE)
        elif bucket == "closed":
            query = query.where(Case.status == CaseStatus.CLOSED)
        query = query.order_by(Case.created_at.desc())

    res = await session.execute(query)
    cases = res.scalars().unique().all()
    out = []
    for c in cases:
        item = _case_summary_dict(c)
        # Team avatars for the cases table: who works on the case, in the order they were added.
        item["participants"] = [
            {"user_id": str(p.user_id), "full_name": p.user.full_name if p.user else "", "role": p.role}
            for p in sorted(c.participants, key=lambda p: (p.added_at is None, p.added_at))
        ]
        out.append(item)
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_case(
    payload: CreateCaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create a new case and client, scoping creator + selected team into case_participants."""
    case_number = payload.case_number.strip()
    if not case_number or not payload.title.strip() or not payload.court.strip() or not payload.client_name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Case number, title, court and client name are required",
        )
    if await _case_number_taken(session, case_number):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Case number '{payload.case_number}' already exists",
        )

    normalized_client_phone = _normalise_client_phone(payload.client_phone)
    normalized_client_email = _normalise_client_email(payload.client_email)
    case_language = _require_language(payload.language, default="hi")
    client_language = _require_language(payload.client_language, default=case_language) if payload.client_language else case_language

    # Extra team members: validate the ids and that the users exist (no 500s on bad input).
    extra_user_ids: list[uuid.UUID] = []
    invalid_ids: list[str] = []
    for uid_str in payload.participant_ids:
        try:
            extra_user_ids.append(uuid.UUID(str(uid_str)))
        except ValueError:
            invalid_ids.append(str(uid_str))
    if extra_user_ids:
        found = set(
            (await session.execute(select(User.id).where(User.id.in_(extra_user_ids)))).scalars().all()
        )
        invalid_ids.extend(str(u) for u in extra_user_ids if u not in found)
    if invalid_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown team member id(s): {', '.join(invalid_ids[:5])}",
        )

    client = Client(
        name=payload.client_name.strip(),
        language=client_language,
        phone=normalized_client_phone,
        email=normalized_client_email,
    )
    session.add(client)
    await session.flush()

    new_case = Case(
        case_number=case_number,
        title=payload.title.strip(),
        court=payload.court.strip(),
        judge=(payload.judge or "").strip() or None,
        case_type=payload.case_type.strip(),
        status=CaseStatus.ACTIVE,
        language=case_language,
        client_id=client.id,
        next_hearing_date=payload.next_hearing_date,
    )
    session.add(new_case)
    await session.flush()

    added_users = {current_user.id}
    session.add(
        CaseParticipant(
            case_id=new_case.id,
            user_id=current_user.id,
            role="lead_advocate" if current_user.role.value == "senior_advocate" else current_user.role.value,
        )
    )
    for uid in extra_user_ids:
        if uid not in added_users:
            added_users.add(uid)
            session.add(
                CaseParticipant(
                    case_id=new_case.id,
                    user_id=uid,
                    role="assisting_advocate",
                )
            )

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=new_case.id,
        action="case_created",
        details={"case_number": new_case.case_number, "title": new_case.title},
        ip_address=request.client.host if request.client else None,
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Case number '{payload.case_number}' already exists",
        )

    refreshed = await verify_case_access(session, new_case.id, current_user)
    # First version = how the case was created (so edits can be compared with the original).
    await record_version(
        session,
        case_id=refreshed.id,
        entity_type="case",
        entity_id=refreshed.id,
        data=_case_state(refreshed),
        action="created",
        actor=current_user,
        source="manual",
    )
    await session.commit()
    return _case_summary_dict(refreshed)


@router.post("/voice-command")
async def parse_voice_command(
    payload: VoiceCommandRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Global Voice Command Bar endpoint (any Indian language).
    The intent comes from the writer (Gemini live, keyword rules in Demo Mode); the case, the dates and the
    case form are decided by code (services/voice_commands.py): a case is chosen only when it clearly beats
    the others, otherwise `candidates` lists the possibilities and no case is chosen.
    """
    from services.voice_commands import run_voice_command

    if not (payload.command_text or "").strip():
        raise HTTPException(status_code=400, detail="I didn't catch anything. Please say it again.")
    return await run_voice_command(session, current_user, payload.command_text)


@router.get("/{case_id}")
async def get_case_detail(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get comprehensive case overview including overview dashboard widgets, participants, and briefs."""
    case = await verify_case_access(session, case_id, current_user)

    # The workspace re-reads the case after every action; log a view at most once per user per case per hour.
    recent_view = await session.execute(
        select(AuditLog.id)
        .where(
            AuditLog.user_id == current_user.id,
            AuditLog.case_id == case.id,
            AuditLog.action == "case_viewed",
            AuditLog.created_at >= datetime.now(timezone.utc) - timedelta(hours=1),
        )
        .limit(1)
    )
    if recent_view.scalar_one_or_none() is None:
        await log_audit(
            session,
            user_id=current_user.id,
            case_id=case.id,
            action="case_viewed",
            details={"case_number": case.case_number},
            ip_address=request.client.host if request.client else None,
        )
        await session.commit()

    data = _case_summary_dict(case)
    today = current_ist_date()
    data["participants"] = [
        {
            "id": str(p.id),
            "user_id": str(p.user_id),
            "role": p.role,
            "full_name": p.user.full_name if p.user else "",
            "email": p.user.email if p.user else "",
            "user_role": p.user.role.value if p.user else "",
            "added_at": p.added_at.isoformat() if p.added_at else None,
        }
        for p in case.participants
    ]
    data["overdue_tasks"] = [
        {
            "id": str(t.id),
            "title": t.title,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "priority": t.priority.value,
            "status": t.status.value,
        }
        for t in case.tasks
        if t.status != TaskStatus.COMPLETED and t.due_date is not None and t.due_date < today
    ]
    data["pending_tasks"] = [
        {
            "id": str(t.id),
            "title": t.title,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "priority": t.priority.value,
            "status": t.status.value,
            "ai_confirmed": t.ai_confirmed,
            "source": t.source.value,
        }
        for t in case.tasks
        if t.status != TaskStatus.COMPLETED
    ]
    data["briefs"] = [
        {
            "id": str(b.id),
            "consultation_id": str(b.consultation_id),
            "summary": b.summary,
            "summary_status": b.summary_status,
            "structured_snapshot": b.structured_snapshot,
            "confirmed_at": b.confirmed_at.isoformat() if b.confirmed_at else None,
            "parties": b.parties or [],
            "missing_documents": b.missing_documents or [],
            "missing_information": b.missing_information or [],
            "follow_up_questions": b.follow_up_questions or [],
            "suggested_tasks": b.suggested_tasks or [],
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "ai_label": AI_ASSISTED_LABEL,
        }
        for b in sorted(case.briefs, key=lambda x: x.created_at, reverse=True)
    ]
    return data


@router.patch("/{case_id}")
async def update_case_details(
    case_id: uuid.UUID,
    payload: UpdateCaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit case metadata (title, number, court, judge, type, language, next hearing) and client contact details.

    Senior and junior advocates only. Only the fields sent are changed. Every change is recorded in the
    case's version history (who, when, what changed) and in the audit trail.
    """
    _require_advocate(current_user, "Paralegals can't change case details")
    case = await verify_case_access(session, case_id, current_user)
    sent = payload.model_fields_set
    before = _case_state(case)

    def _required(name: str, label: str) -> str:
        value = getattr(payload, name)
        if value is None or not str(value).strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{label} can't be empty")
        return str(value).strip()

    if "title" in sent:
        case.title = _required("title", "Title")
    if "court" in sent:
        case.court = _required("court", "Court")
    if "case_type" in sent:
        case.case_type = _required("case_type", "Case type")
    if "judge" in sent:
        case.judge = (payload.judge or "").strip() or None
    if "next_hearing_date" in sent:
        case.next_hearing_date = payload.next_hearing_date
    if "language" in sent:
        case.language = _require_language(payload.language)
    if "case_number" in sent:
        new_number = _required("case_number", "Case number")
        if new_number.lower() != case.case_number.strip().lower() and await _case_number_taken(
            session, new_number, exclude_id=case.id
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Case number '{new_number}' already exists",
            )
        case.case_number = new_number

    client = case.client
    client_fields_sent = [f for f in CLIENT_VERSION_FIELDS if f in sent]
    if client_fields_sent and client is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This case has no client record to update")
    if "client_name" in sent:
        client.name = _required("client_name", "Client name")
    if "client_phone" in sent:
        client.phone = _normalise_client_phone(payload.client_phone)
    if "client_email" in sent:
        client.email = _normalise_client_email(payload.client_email)
    if "client_language" in sent:
        client.language = _require_language(payload.client_language)

    after = _case_state(case)
    changed = changed_keys(before, after)
    if not changed:
        return _case_summary_dict(case)

    await record_version(
        session,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        data=after,
        previous=before,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=payload.note,
        baseline_source="system",
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_updated",
        # Field names only: client phone and email never go into the audit details.
        details={"case_number": case.case_number, "changed_fields": changed, "source": payload.source},
        ip_address=request.client.host if request.client else None,
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Case number already exists",
        )
    refreshed = await verify_case_access(session, case.id, current_user)
    return _case_summary_dict(refreshed)


@router.post("/{case_id}/participants")
async def add_case_participant(
    case_id: uuid.UUID,
    payload: AddParticipantRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate adds or updates a participant on the case (logged to audit_logs)."""
    case = await verify_case_access(session, case_id, current_user)
    target_uid = payload.user_id

    user_res = await session.execute(select(User).where(User.id == target_uid))
    target_user = user_res.scalar_one_or_none()
    if target_user is None:
        raise HTTPException(status_code=404, detail="Target user not found")

    part_res = await session.execute(
        select(CaseParticipant).where(
            CaseParticipant.case_id == case.id,
            CaseParticipant.user_id == target_uid,
        )
    )
    existing = part_res.scalar_one_or_none()
    if existing:
        existing.role = payload.role
    else:
        session.add(
            CaseParticipant(
                case_id=case.id,
                user_id=target_uid,
                role=payload.role,
            )
        )

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="permission_changed",
        details={
            "operation": "upsert_participant",
            "target_user_email": target_user.email,
            "assigned_role": payload.role,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return {"status": "ok", "user_id": str(target_uid), "role": payload.role}


@router.delete("/{case_id}/participants/{user_id}")
async def remove_case_participant(
    case_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate removes a participant from a case."""
    case = await verify_case_access(session, case_id, current_user)
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot remove yourself from the case")

    part_res = await session.execute(
        select(CaseParticipant).where(
            CaseParticipant.case_id == case.id,
            CaseParticipant.user_id == user_id,
        )
    )
    part = part_res.scalar_one_or_none()
    if part is None:
        raise HTTPException(status_code=404, detail="Participant not found on case")

    await session.delete(part)
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="permission_changed",
        details={"operation": "remove_participant", "target_user_id": str(user_id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return {"status": "removed"}


# ═══════════════════════════════════════════════════════
#  CASE LIFECYCLE: CLOSE / REOPEN & TRASH BIN / PERMANENT DELETE
#  Roles: senior + junior advocates run the lifecycle; only a senior advocate can erase a case for good.
# ═══════════════════════════════════════════════════════

async def _record_lifecycle(
    session: AsyncSession,
    case: Case,
    before: dict,
    *,
    action: str,
    actor: User,
) -> None:
    await record_version(
        session,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        data=_case_state(case),
        previous=before,
        action=action,
        actor=actor,
        source="manual",
        skip_if_unchanged=False,
    )


@router.post("/{case_id}/close")
async def close_case(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Mark a case as Closed (keeps all records intact in Closed Cases)."""
    _require_advocate(current_user, "Paralegals can't close cases. Ask an advocate on the case team.")
    case = await verify_case_access(session, case_id, current_user)
    before = _case_state(case)
    case.status = CaseStatus.CLOSED
    await _record_lifecycle(session, case, before, action="status_changed", actor=current_user)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_closed",
        details={"case_number": case.case_number},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    refreshed = await verify_case_access(session, case.id, current_user)
    return _case_summary_dict(refreshed)


@router.post("/{case_id}/reopen")
async def reopen_case(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Reopen a Closed case back into Active Cases."""
    _require_advocate(current_user, "Paralegals can't reopen cases. Ask an advocate on the case team.")
    case = await verify_case_access(session, case_id, current_user)
    before = _case_state(case)
    case.status = CaseStatus.ACTIVE
    await _record_lifecycle(session, case, before, action="status_changed", actor=current_user)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_reopened",
        details={"case_number": case.case_number},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    refreshed = await verify_case_access(session, case.id, current_user)
    return _case_summary_dict(refreshed)


@router.post("/{case_id}/trash")
async def move_case_to_trash(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Soft-delete a case into the Trash Bin (recoverable until permanently deleted)."""
    _require_advocate(current_user, "Paralegals can't move cases to the Trash Bin. Ask an advocate on the case team.")
    case = await verify_case_access(session, case_id, current_user)
    before = _case_state(case)
    case.deleted_at = datetime.now(timezone.utc)
    await _record_lifecycle(session, case, before, action="deleted", actor=current_user)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_trashed",
        details={"case_number": case.case_number, "title": case.title},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    refreshed = await verify_case_access(
        session, case.id, current_user, allow_trashed=True
    )
    return _case_summary_dict(refreshed)


@router.post("/{case_id}/restore")
async def restore_case_from_trash(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Restore a soft-deleted case from the Trash Bin."""
    _require_advocate(current_user, "Paralegals can't restore cases from the Trash Bin. Ask an advocate on the case team.")
    case = await verify_case_access(
        session, case_id, current_user, allow_trashed=True
    )
    if case.deleted_at is None:
        raise HTTPException(status_code=400, detail="Case is not in the Trash Bin")
    before = _case_state(case)
    case.deleted_at = None
    await _record_lifecycle(session, case, before, action="restored", actor=current_user)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_restored",
        details={"case_number": case.case_number},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    refreshed = await verify_case_access(session, case.id, current_user)
    return _case_summary_dict(refreshed)


@router.delete("/{case_id}/permanent")
async def permanently_delete_case(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Permanently delete a trashed case and all of its records and stored files (senior advocate only).

    Audit rows are KEPT (detached from the case) and one summary row records what was erased.
    Stored files are removed only after the database transaction has committed.
    """
    case = await verify_case_access(
        session, case_id, current_user, allow_trashed=True
    )
    if current_user.role.value != "senior_advocate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a senior advocate can permanently delete a case",
        )
    if case.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Move the case to the Trash Bin first before permanently deleting it",
        )

    case_num = case.case_number
    case_title = case.title
    client_id = case.client_id

    # What is about to be erased (counts go into the audit summary) and which files to remove after commit.
    file_paths: list[str] = [c.audio_path for c in case.consultations if c.audio_path]
    file_paths += [d.file_path for d in case.documents if d.file_path]
    consult_ids = [c.id for c in case.consultations]
    doc_ids = [d.id for d in case.documents]
    erased = {
        "consultations": len(case.consultations),
        "transcript_segments": sum(len(c.segments) for c in case.consultations),
        "facts": len(case.facts),
        "briefs": len(case.briefs),
        "timeline_events": len(case.timeline_events),
        "hearings": len(case.hearings),
        "documents": len(case.documents),
        "tasks": len(case.tasks),
        "handovers": len(case.handovers),
        "client_updates": len(case.client_updates),
        "drafts": len(case.generated_documents),
        "files": len(file_paths),
    }

    # Delete child/grandchild records in strict FK-safe order
    await session.execute(delete(CaseFact).where(CaseFact.case_id == case_id))
    if doc_ids:
        await session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id.in_(doc_ids))
        )
    await session.execute(delete(GeneratedDocument).where(GeneratedDocument.case_id == case_id))
    await session.execute(delete(Brief).where(Brief.case_id == case_id))
    if consult_ids:
        await session.execute(
            delete(TranscriptSegment).where(
                TranscriptSegment.consultation_id.in_(consult_ids)
            )
        )
    await session.execute(delete(TimelineEvent).where(TimelineEvent.case_id == case_id))
    await session.execute(delete(Hearing).where(Hearing.case_id == case_id))
    await session.execute(delete(Document).where(Document.case_id == case_id))
    await session.execute(delete(Task).where(Task.case_id == case_id))
    await session.execute(delete(Handover).where(Handover.case_id == case_id))
    await session.execute(delete(ClientUpdate).where(ClientUpdate.case_id == case_id))
    await session.execute(delete(Consultation).where(Consultation.case_id == case_id))
    await session.execute(
        delete(CaseParticipant).where(CaseParticipant.case_id == case_id)
    )
    # Version history of the case's records goes with the case.
    await session.execute(delete(RecordVersion).where(RecordVersion.case_id == case_id))
    # Audit rows stay: detach them from the case so the foreign key never blocks the delete.
    await session.execute(update(AuditLog).where(AuditLog.case_id == case_id).values(case_id=None))
    await session.execute(delete(Case).where(Case.id == case_id))

    # Clean up orphaned client if no other cases reference it
    other_case_res = await session.execute(
        select(Case.id).where(Case.client_id == client_id).limit(1)
    )
    if other_case_res.scalar_one_or_none() is None:
        await session.execute(delete(Client).where(Client.id == client_id))

    # One audit row summarising what was erased (case_id is None because the case is gone)
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=None,
        action="case_permanently_deleted",
        details={
            "case_number": case_num,
            "title": case_title,
            "case_id": str(case_id),
            "erased": erased,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()

    # Files only after the commit: a failed transaction never loses a stored file.
    removed = 0
    for path in file_paths:
        try:
            if await storage.delete_file(path):
                removed += 1
        except Exception:  # noqa: BLE001 - best effort; the records are already gone
            continue

    # Generated Word/PDF copies and converted uploads are kept per case under rendered/<kind>/<case_id>.
    rendered_removed = 0
    for kind in ("legal", "uploads"):
        folder = storage.base_path / "rendered" / kind / str(case_id)
        try:
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
                rendered_removed += 1
        except OSError:  # best effort, like the files above
            continue

    return {
        "status": "permanently_deleted",
        "case_id": str(case_id),
        "case_number": case_num,
        "erased": erased,
        "files_removed": removed,
        "rendered_folders_removed": rendered_removed,
    }
