"""
CaseSaathi Hearings Router — Post-hearing dictation extraction, sample dictation, and confirmation.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    Hearing,
    HearingStatus,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    TimelineEvent,
    User,
)
from providers.llm import current_ist_date, get_llm_provider
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Hearings"])


class HearingExtractRequest(BaseModel):
    dictation_text: str


class HearingConfirmRequest(BaseModel):
    hearing_date: Optional[date] = None
    court_directions: list[str] = []
    next_hearing_date: Optional[date] = None
    orders_passed: Optional[str] = None
    arguments_made: list[str] = []
    pending_tasks: list[str] = []
    notes: Optional[str] = None


@router.get("/api/cases/{case_id}/hearings")
async def list_hearings(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List hearings for a case ordered chronologically descending."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(Hearing)
        .where(Hearing.case_id == case_id)
        .order_by(Hearing.hearing_date.desc())
    )
    hearings = res.scalars().all()
    return [
        {
            "id": str(h.id),
            "case_id": str(h.case_id),
            "hearing_date": h.hearing_date.isoformat(),
            "next_hearing_date": h.next_hearing_date.isoformat() if h.next_hearing_date else None,
            "court_directions": h.court_directions or [],
            "orders_passed": h.orders_passed,
            "arguments_made": h.arguments_made or [],
            "pending_tasks": h.pending_tasks or [],
            "status": h.status.value,
            "notes": h.notes,
        }
        for h in hearings
    ]


@router.post("/api/cases/{case_id}/hearings/extract")
async def extract_hearing_dictation(
    case_id: uuid.UUID,
    payload: HearingExtractRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Stage 2 extraction on post-hearing dictation text; advocate reviews before saving."""
    case = await verify_case_access(session, case_id, current_user)
    llm = get_llm_provider()
    extracted = await llm.extract_hearing_update(
        payload.dictation_text,
        case_context={"case_number": case.case_number, "title": case.title},
    )
    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": llm.provider_name,
        "court_directions": extracted.court_directions,
        "next_hearing_date": extracted.next_hearing_date,
        "orders_passed": extracted.orders_passed,
        "arguments_made": extracted.arguments_made,
        "pending_tasks": extracted.pending_tasks,
    }


@router.post("/api/cases/{case_id}/hearings/confirm")
async def confirm_hearing_update(
    case_id: uuid.UUID,
    payload: HearingConfirmRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Advocate confirms extracted post-hearing update:
      - Records completed Hearing
      - Updates Case.next_hearing_date (and schedules upcoming Hearing row)
      - Adds TimelineEvent
      - Creates confirmed Tasks from pending_tasks
    """
    case = await verify_case_access(session, case_id, current_user)
    h_date = payload.hearing_date or current_ist_date()

    hearing = Hearing(
        case_id=case.id,
        hearing_date=h_date,
        court_directions=payload.court_directions,
        next_hearing_date=payload.next_hearing_date,
        orders_passed=payload.orders_passed,
        arguments_made=payload.arguments_made,
        pending_tasks=payload.pending_tasks,
        status=HearingStatus.COMPLETED,
        notes=payload.notes,
    )
    session.add(hearing)

    if payload.next_hearing_date:
        case.next_hearing_date = payload.next_hearing_date
        session.add(
            Hearing(
                case_id=case.id,
                hearing_date=payload.next_hearing_date,
                status=HearingStatus.SCHEDULED,
                notes=f"Scheduled from hearing on {h_date.isoformat()}",
            )
        )

    summary_desc = payload.orders_passed or (
        payload.court_directions[0] if payload.court_directions else "Hearing proceedings recorded"
    )
    session.add(
        TimelineEvent(
            case_id=case.id,
            date_text=h_date.isoformat(),
            event_date=h_date,
            description=f"Court Hearing: {summary_desc}",
            is_approximate=False,
            source_type="hearing",
        )
    )

    created_task_ids: list[str] = []
    for title in payload.pending_tasks:
        if not title.strip():
            continue
        t = Task(
            case_id=case.id,
            title=title.strip(),
            due_date=(payload.next_hearing_date - timedelta(days=2))
            if payload.next_hearing_date
            else (h_date + timedelta(days=7)),
            status=TaskStatus.PENDING,
            priority=TaskPriority.HIGH,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=True,
            assigned_to=current_user.id,
        )
        session.add(t)
        await session.flush()
        created_task_ids.append(str(t.id))

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="hearing_updated",
        details={
            "hearing_date": h_date.isoformat(),
            "next_hearing_date": payload.next_hearing_date.isoformat() if payload.next_hearing_date else None,
            "tasks_created": len(created_task_ids),
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return {
        "status": "confirmed",
        "hearing_id": str(hearing.id),
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
        "created_task_ids": created_task_ids,
    }
