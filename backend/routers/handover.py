"""
CaseSaathi Handover Router — Senior-to-Junior Case Handover & Conversational Handover Q&A.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user, require_role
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
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Handover"])


class GenerateHandoverRequest(BaseModel):
    senior_instructions: Optional[str] = None
    junior_id: Optional[str] = None


class ReleaseHandoverRequest(BaseModel):
    junior_id: Optional[str] = None


class HandoverQARequest(BaseModel):
    question: str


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


def _serialize_handover(h: Handover, package: Optional[dict] = None) -> dict:
    return {
        "id": str(h.id),
        "case_id": str(h.case_id),
        "senior_id": str(h.senior_id),
        "junior_id": str(h.junior_id) if h.junior_id else None,
        "senior_instructions": h.senior_instructions,
        "case_background": h.case_background,
        "status": h.status.value,
        "released_at": h.released_at.isoformat() if h.released_at else None,
        "acknowledged_at": h.acknowledged_at.isoformat() if h.acknowledged_at else None,
        "created_at": h.created_at.isoformat() if h.created_at else None,
        "ai_label": AI_ASSISTED_LABEL,
        "package": package,
    }


@router.get("/api/cases/{case_id}/handovers")
async def list_handovers(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List handovers for a case (Junior Advocates only see released/acknowledged handovers)."""
    await verify_case_access(session, case_id, current_user)
    query = (
        select(Handover)
        .where(Handover.case_id == case_id)
        .order_by(Handover.created_at.desc())
    )
    if current_user.role.value == "junior_advocate":
        query = query.where(Handover.status != HandoverStatus.DRAFT)

    res = await session.execute(query)
    items = res.scalars().all()
    package = await _build_case_package_data(session, case_id, current_user)
    return [_serialize_handover(h, package) for h in items]


@router.post("/api/cases/{case_id}/handovers/generate")
async def generate_handover(
    case_id: uuid.UUID,
    payload: GenerateHandoverRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate compiles a handover brief with optional Senior Instructions."""
    package = await _build_case_package_data(session, case_id, current_user)
    llm = get_llm_provider()
    compiled = await llm.compile_handover(
        case_data=package,
        senior_instructions=payload.senior_instructions,
    )

    junior_uuid = uuid.UUID(payload.junior_id) if payload.junior_id else None
    handover = Handover(
        case_id=case_id,
        senior_id=current_user.id,
        junior_id=junior_uuid,
        senior_instructions=payload.senior_instructions,
        case_background=(
            f"{compiled.case_background}\n\n"
            f"Verified Facts Summary: {compiled.verified_facts_summary}\n\n"
            f"Timeline: {compiled.timeline_summary}\n\n"
            f"Critical Notes: {' • '.join(compiled.critical_notes)}"
        ),
        status=HandoverStatus.DRAFT,
    )
    session.add(handover)
    await session.flush()

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="handover_generated",
        details={"handover_id": str(handover.id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(handover)
    return _serialize_handover(handover, package)


@router.post("/api/handovers/{handover_id}/release")
async def release_handover(
    handover_id: uuid.UUID,
    payload: ReleaseHandoverRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate releases handover to Junior Advocate (logged to audit_logs)."""
    res = await session.execute(select(Handover).where(Handover.id == handover_id))
    handover = res.scalar_one_or_none()
    if handover is None:
        raise HTTPException(status_code=404, detail="Handover not found")

    await verify_case_access(session, handover.case_id, current_user)

    if payload.junior_id:
        j_uid = uuid.UUID(payload.junior_id)
        handover.junior_id = j_uid
        # Ensure junior is a participant on the case
        part_res = await session.execute(
            select(CaseParticipant).where(
                CaseParticipant.case_id == handover.case_id,
                CaseParticipant.user_id == j_uid,
            )
        )
        if part_res.scalar_one_or_none() is None:
            session.add(
                CaseParticipant(
                    case_id=handover.case_id,
                    user_id=j_uid,
                    role="assisting_advocate",
                )
            )

    handover.status = HandoverStatus.RELEASED
    handover.released_at = datetime.now(timezone.utc)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=handover.case_id,
        action="handover_released",
        details={
            "handover_id": str(handover.id),
            "junior_id": str(handover.junior_id) if handover.junior_id else None,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(handover)
    package = await _build_case_package_data(session, handover.case_id, current_user)
    return _serialize_handover(handover, package)


@router.post("/api/handovers/{handover_id}/acknowledge")
async def acknowledge_handover(
    handover_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Junior Advocate acknowledges receipt of the handover brief."""
    res = await session.execute(select(Handover).where(Handover.id == handover_id))
    handover = res.scalar_one_or_none()
    if handover is None:
        raise HTTPException(status_code=404, detail="Handover not found")

    await verify_case_access(session, handover.case_id, current_user)

    handover.status = HandoverStatus.ACKNOWLEDGED
    handover.acknowledged_at = datetime.now(timezone.utc)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=handover.case_id,
        action="handover_acknowledged",
        details={"handover_id": str(handover.id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(handover)
    package = await _build_case_package_data(session, handover.case_id, current_user)
    return _serialize_handover(handover, package)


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
        include_verified_facts=True,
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
