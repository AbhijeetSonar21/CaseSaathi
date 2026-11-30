"""
CaseSaathi Cases Router — Case workspace CRUD, participant scoping, and Global Voice Command Bar.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import delete, select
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
    Task,
    TaskStatus,
    TimelineEvent,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from providers.llm import current_ist_date, get_llm_provider
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL
from storage import storage

router = APIRouter(prefix="/api/cases", tags=["Cases"])


class CreateCaseRequest(BaseModel):
    case_number: str
    title: str
    court: str
    judge: Optional[str] = None
    case_type: str = "Civil"
    language: str = "hi"
    next_hearing_date: Optional[date] = None
    client_name: str
    client_phone: Optional[str] = None
    client_email: Optional[str] = None
    client_language: Optional[str] = None
    participant_ids: list[str] = []


class AddParticipantRequest(BaseModel):
    user_id: str
    role: str = "assisting_advocate"


class VoiceCommandRequest(BaseModel):
    command_text: str


def _case_summary_dict(case: Case) -> dict:
    today = date.today()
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
    return [_case_summary_dict(c) for c in cases]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_case(
    payload: CreateCaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create a new case and client, scoping creator + selected team into case_participants."""
    existing = await session.execute(
        select(Case).where(Case.case_number == payload.case_number.strip())
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Case number '{payload.case_number}' already exists",
        )

    normalized_client_phone: Optional[str] = None
    if payload.client_phone and payload.client_phone.strip():
        phone_digits = "".join(ch for ch in payload.client_phone if ch.isdigit())
        if len(phone_digits) == 10:
            normalized_client_phone = f"+91{phone_digits}"
        elif len(phone_digits) == 12 and phone_digits.startswith("91"):
            normalized_client_phone = f"+{phone_digits}"
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Client mobile number must be exactly 10 digits",
            )

    client = Client(
        name=payload.client_name.strip(),
        language=(payload.client_language or payload.language or "en").lower(),
        phone=normalized_client_phone,
        email=payload.client_email,
    )
    session.add(client)
    await session.flush()

    new_case = Case(
        case_number=payload.case_number.strip(),
        title=payload.title.strip(),
        court=payload.court.strip(),
        judge=payload.judge,
        case_type=payload.case_type.strip(),
        status=CaseStatus.ACTIVE,
        language=payload.language.lower(),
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
    for uid_str in payload.participant_ids:
        try:
            uid = uuid.UUID(uid_str)
        except ValueError:
            continue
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
    await session.commit()

    refreshed = await verify_case_access(session, new_case.id, current_user)
    return _case_summary_dict(refreshed)


@router.post("/voice-command")
async def parse_voice_command(
    payload: VoiceCommandRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Global Voice Command Bar endpoint.
    Parses natural command, fuzzy-matches user's assigned cases, and resolves IST relative date.
    """
    res = await session.execute(
        select(Case)
        .join(CaseParticipant, CaseParticipant.case_id == Case.id)
        .options(selectinload(Case.client))
        .where(
            CaseParticipant.user_id == current_user.id,
            Case.deleted_at.is_(None),
            Case.status == CaseStatus.ACTIVE,
        )
    )
    cases = res.scalars().unique().all()
    case_dicts = [
        {
            "id": str(c.id),
            "case_number": c.case_number,
            "title": c.title,
            "client_name": c.client.name if c.client else "",
        }
        for c in cases
    ]

    llm = get_llm_provider()
    today_ist = current_ist_date().isoformat()
    parsed = await llm.parse_voice_command(
        payload.command_text,
        user_cases=case_dicts,
        current_ist_date_str=today_ist,
    )

    matched_case: Optional[dict] = None
    best_score = 0.0
    if parsed.case_query:
        q = parsed.case_query.lower()
        for c in case_dicts:
            haystack = f"{c['title']} {c['case_number']} {c['client_name']}".lower()
            if q in haystack:
                score = 1.0
            else:
                score = max(
                    SequenceMatcher(None, q, word).ratio()
                    for word in haystack.split()
                )
            if score > best_score and score >= 0.55:
                best_score = score
                matched_case = c
    elif len(case_dicts) == 1:
        matched_case = case_dicts[0]

    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": llm.provider_name,
        "intent": parsed.intent,
        "case_query": parsed.case_query,
        "matched_case_id": matched_case["id"] if matched_case else None,
        "matched_case_title": matched_case["title"] if matched_case else None,
        "matched_case_number": matched_case["case_number"] if matched_case else None,
        "task_title": parsed.task_title,
        "due_date": parsed.due_date,
        "ist_reference_date": today_ist,
        "available_cases": case_dicts,
    }


@router.get("/{case_id}")
async def get_case_detail(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get comprehensive case overview including overview dashboard widgets, participants, and briefs."""
    case = await verify_case_access(session, case_id, current_user)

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
    today = date.today()
    data["participants"] = [
        {
            "id": str(p.id),
            "user_id": str(p.user_id),
            "role": p.role,
            "full_name": p.user.full_name if p.user else "",
            "email": p.user.email if p.user else "",
            "user_role": p.user.role.value if p.user else "",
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
    target_uid = uuid.UUID(payload.user_id)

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
# ═══════════════════════════════════════════════════════

@router.post("/{case_id}/close")
async def close_case(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Mark a case as Closed (keeps all records intact in Closed Cases)."""
    case = await verify_case_access(session, case_id, current_user)
    case.status = CaseStatus.CLOSED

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
    case = await verify_case_access(session, case_id, current_user)
    case.status = CaseStatus.ACTIVE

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
    case = await verify_case_access(session, case_id, current_user)
    case.deleted_at = datetime.now(timezone.utc)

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
    case = await verify_case_access(
        session, case_id, current_user, allow_trashed=True
    )
    if case.deleted_at is None:
        raise HTTPException(status_code=400, detail="Case is not in the Trash Bin")
    case.deleted_at = None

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
    Permanently delete a trashed case and ALL associated database records and stored files:
      facts, briefs, transcript segments, consultations, timeline events, hearings,
      document chunks, documents, tasks, handovers, client updates, participants, and case audit logs.
    """
    case = await verify_case_access(
        session, case_id, current_user, allow_trashed=True
    )
    if case.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Move the case to the Trash Bin first before permanently deleting it",
        )

    case_num = case.case_number
    case_title = case.title
    client_id = case.client_id

    # Delete stored audio and document files from StorageService
    for c in case.consultations:
        if c.audio_path:
            await storage.delete_file(c.audio_path)
    for d in case.documents:
        if d.file_path:
            await storage.delete_file(d.file_path)

    consult_ids = [c.id for c in case.consultations]
    doc_ids = [d.id for d in case.documents]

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
    await session.execute(delete(AuditLog).where(AuditLog.case_id == case_id))
    await session.execute(delete(Case).where(Case.id == case_id))

    # Clean up orphaned client if no other cases reference it
    other_case_res = await session.execute(
        select(Case.id).where(Case.client_id == client_id).limit(1)
    )
    if other_case_res.scalar_one_or_none() is None:
        await session.execute(delete(Client).where(Client.id == client_id))

    # Record permanent deletion in audit_logs (with case_id=None since the case is gone)
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=None,
        action="case_permanently_deleted",
        details={"case_number": case_num, "title": case_title},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()

    return {
        "status": "permanently_deleted",
        "case_id": str(case_id),
        "case_number": case_num,
    }
