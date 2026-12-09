"""
CaseSaathi Hearings Router — Post-hearing dictation extraction, confirmation, and manual hearing management.

Endpoints
  GET    /api/cases/{case_id}/hearings            list (newest first)
  POST   /api/cases/{case_id}/hearings            add a hearing by hand (any case participant, paralegals included)
  PATCH  /api/hearings/{hearing_id}               edit a hearing (any case participant)
  DELETE /api/hearings/{hearing_id}               remove a hearing (senior and junior advocates)
  POST   /api/cases/{case_id}/hearings/extract    structure a dictated post-hearing update (nothing saved)
  POST   /api/cases/{case_id}/hearings/confirm    record a completed hearing + next date + tasks

Every change is written to the record version history (who, when, what changed, typed / spoken / AI).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    Case,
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
from services.versioning import record_version, snapshot

router = APIRouter(tags=["Hearings"])

EditSource = Literal["manual", "voice", "selection_edit", "ai"]
ADVOCATE_ROLES = ("senior_advocate", "junior_advocate")
HEARING_FIELDS = [
    "hearing_date",
    "status",
    "next_hearing_date",
    "orders_passed",
    "court_directions",
    "arguments_made",
    "pending_tasks",
    "notes",
]
DATE_ORDER_ERROR = "The next hearing date must be on or after the hearing date"


class HearingExtractRequest(BaseModel):
    dictation_text: str = Field(..., min_length=1, max_length=20000)


class HearingConfirmRequest(BaseModel):
    hearing_date: Optional[date] = None  # defaults to today (IST)
    court_directions: list[str] = []
    next_hearing_date: Optional[date] = None
    orders_passed: Optional[str] = None
    arguments_made: list[str] = []
    pending_tasks: list[str] = []
    notes: Optional[str] = None
    source: EditSource = "manual"  # use "voice" when the update was dictated
    note: Optional[str] = Field(default=None, max_length=500)


class CreateHearingRequest(BaseModel):
    hearing_date: date
    status: Optional[HearingStatus] = None  # default: scheduled for today/future dates, completed for past dates
    purpose: Optional[str] = Field(default=None, max_length=500)  # stored as the first line of notes
    next_hearing_date: Optional[date] = None
    court_directions: Optional[list[str]] = None
    orders_passed: Optional[str] = Field(default=None, max_length=10000)
    notes: Optional[str] = Field(default=None, max_length=10000)
    source: EditSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class UpdateHearingRequest(BaseModel):
    """Only the fields sent are changed (null clears next_hearing_date, orders_passed and notes)."""

    hearing_date: Optional[date] = None
    status: Optional[HearingStatus] = None
    purpose: Optional[str] = Field(default=None, max_length=500)
    next_hearing_date: Optional[date] = None
    court_directions: Optional[list[str]] = None
    orders_passed: Optional[str] = Field(default=None, max_length=10000)
    arguments_made: Optional[list[str]] = None
    pending_tasks: Optional[list[str]] = None
    notes: Optional[str] = Field(default=None, max_length=10000)
    source: EditSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


def _serialize_hearing(h: Hearing) -> dict:
    return {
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


def _clean_list(items: Optional[list[str]]) -> list[str]:
    return [str(i).strip() for i in (items or []) if str(i).strip()]


def _compose_notes(purpose: Optional[str], notes: Optional[str]) -> Optional[str]:
    purpose = (purpose or "").strip()
    notes = (notes or "").strip()
    if purpose and notes:
        return f"{purpose}\n{notes}"
    return purpose or notes or None


def _require_advocate(user: User, message: str) -> None:
    if user.role.value not in ADVOCATE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


async def _refresh_case_next_hearing(
    session: AsyncSession,
    case: Case,
    touched_dates: set[date],
    *,
    actor: User,
    source: str,
) -> bool:
    """Keep Case.next_hearing_date pointing at the earliest upcoming scheduled hearing.

    Rule: after a hearing is added, edited, removed or confirmed,
      * if the case has no upcoming date (empty or already past) it takes the earliest scheduled hearing
        on or after today (IST), or becomes empty when there is none;
      * if the date the case was showing belonged to a hearing that was just moved, completed or removed,
        it moves to the earliest remaining upcoming hearing (or empties);
      * a newly scheduled hearing earlier than the current date pulls the date earlier.
    Otherwise the date the advocate set stays as it is. Returns True when the case date changed.
    """
    from routers.cases import _case_state  # local import: cases.py does not import this module

    await session.flush()
    today = current_ist_date()
    res = await session.execute(
        select(Hearing.hearing_date).where(
            Hearing.case_id == case.id,
            Hearing.status == HearingStatus.SCHEDULED,
            Hearing.hearing_date >= today,
        )
    )
    upcoming = sorted(set(res.scalars().all()))
    earliest = upcoming[0] if upcoming else None
    current = case.next_hearing_date

    new_value = current
    if current is None or current < today:
        new_value = earliest
    elif current in touched_dates and current not in upcoming:
        new_value = earliest
    elif earliest is not None and earliest < current:
        new_value = earliest

    if new_value == current:
        return False
    before = _case_state(case)
    case.next_hearing_date = new_value
    await record_version(
        session,
        case_id=case.id,
        entity_type="case",
        entity_id=case.id,
        data=_case_state(case),
        previous=before,
        action="edited",
        actor=actor,
        source="system" if source == "manual" else source,
        note="Next hearing date updated from the hearing schedule",
    )
    return True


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
    return [_serialize_hearing(h) for h in res.scalars().all()]


@router.post("/api/cases/{case_id}/hearings", status_code=status.HTTP_201_CREATED)
async def create_hearing(
    case_id: uuid.UUID,
    payload: CreateHearingRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Add a hearing by hand. Any case participant can do this (paralegals track court dates)."""
    case = await verify_case_access(session, case_id, current_user)
    if payload.next_hearing_date and payload.next_hearing_date < payload.hearing_date:
        raise HTTPException(status_code=400, detail=DATE_ORDER_ERROR)

    today = current_ist_date()
    hearing_status = payload.status or (
        HearingStatus.SCHEDULED if payload.hearing_date >= today else HearingStatus.COMPLETED
    )
    hearing = Hearing(
        case_id=case.id,
        hearing_date=payload.hearing_date,
        status=hearing_status,
        next_hearing_date=payload.next_hearing_date,
        court_directions=_clean_list(payload.court_directions),
        orders_passed=(payload.orders_passed or "").strip() or None,
        arguments_made=[],
        pending_tasks=[],
        notes=_compose_notes(payload.purpose, payload.notes),
    )
    session.add(hearing)
    await session.flush()

    await record_version(
        session,
        case_id=case.id,
        entity_type="hearing",
        entity_id=hearing.id,
        data=snapshot(hearing, HEARING_FIELDS),
        action="created",
        actor=current_user,
        source=payload.source,
        note=payload.note,
    )
    await _refresh_case_next_hearing(session, case, {payload.hearing_date}, actor=current_user, source=payload.source)
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="hearing_created",
        details={"hearing_id": str(hearing.id), "hearing_date": payload.hearing_date.isoformat(), "status": hearing_status.value},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(hearing)
    return {
        **_serialize_hearing(hearing),
        "case_next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }


async def _load_hearing(session: AsyncSession, hearing_id: uuid.UUID, user: User) -> tuple[Hearing, Case]:
    res = await session.execute(select(Hearing).where(Hearing.id == hearing_id))
    hearing = res.scalar_one_or_none()
    if hearing is None:
        raise HTTPException(status_code=404, detail="Hearing not found")
    case = await verify_case_access(session, hearing.case_id, user)
    return hearing, case


@router.patch("/api/hearings/{hearing_id}")
async def update_hearing(
    hearing_id: uuid.UUID,
    payload: UpdateHearingRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit a hearing (date, status, orders, directions, notes). Any case participant."""
    hearing, case = await _load_hearing(session, hearing_id, current_user)
    sent = payload.model_fields_set
    before = snapshot(hearing, HEARING_FIELDS)
    old_date = hearing.hearing_date

    if "hearing_date" in sent:
        if payload.hearing_date is None:
            raise HTTPException(status_code=400, detail="Hearing date can't be empty")
        hearing.hearing_date = payload.hearing_date
    if "status" in sent:
        if payload.status is None:
            raise HTTPException(status_code=400, detail="Status can't be empty")
        hearing.status = payload.status
    if "next_hearing_date" in sent:
        hearing.next_hearing_date = payload.next_hearing_date
    if hearing.next_hearing_date and hearing.next_hearing_date < hearing.hearing_date:
        raise HTTPException(status_code=400, detail=DATE_ORDER_ERROR)
    if "court_directions" in sent:
        hearing.court_directions = _clean_list(payload.court_directions)
    if "arguments_made" in sent:
        hearing.arguments_made = _clean_list(payload.arguments_made)
    if "pending_tasks" in sent:
        hearing.pending_tasks = _clean_list(payload.pending_tasks)
    if "orders_passed" in sent:
        hearing.orders_passed = (payload.orders_passed or "").strip() or None
    if "notes" in sent or "purpose" in sent:
        # `purpose` (first line) and `notes` replace the stored notes text; null clears it.
        hearing.notes = _compose_notes(
            payload.purpose if "purpose" in sent else None,
            payload.notes if "notes" in sent else None,
        )

    after = snapshot(hearing, HEARING_FIELDS)
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="hearing",
        entity_id=hearing.id,
        data=after,
        previous=before,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=payload.note,
    )
    if row is not None:
        await _refresh_case_next_hearing(
            session, case, {old_date, hearing.hearing_date}, actor=current_user, source=payload.source
        )
        await log_audit(
            session,
            user_id=current_user.id,
            case_id=case.id,
            action="hearing_edited",
            details={"hearing_id": str(hearing.id), "changed_fields": row.changed_fields or []},
            ip_address=request.client.host if request.client else None,
        )
    await session.commit()
    await session.refresh(hearing)
    return {
        **_serialize_hearing(hearing),
        "case_next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }


@router.delete("/api/hearings/{hearing_id}")
async def delete_hearing(
    hearing_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Remove a hearing entry (senior and junior advocates). The history keeps its last state."""
    _require_advocate(current_user, "Paralegals can't delete hearings. Ask an advocate on the case team.")
    hearing, case = await _load_hearing(session, hearing_id, current_user)
    last_state = snapshot(hearing, HEARING_FIELDS)
    removed_date = hearing.hearing_date
    await record_version(
        session,
        case_id=case.id,
        entity_type="hearing",
        entity_id=hearing.id,
        data=last_state,
        previous=last_state,
        action="deleted",
        actor=current_user,
        source="manual",
        skip_if_unchanged=False,
    )
    await session.delete(hearing)
    await _refresh_case_next_hearing(session, case, {removed_date}, actor=current_user, source="manual")
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="hearing_deleted",
        details={"hearing_id": str(hearing_id), "hearing_date": removed_date.isoformat()},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return {
        "status": "deleted",
        "hearing_id": str(hearing_id),
        "case_next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }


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
        "provider": llm.label_for(extracted) if hasattr(llm, "label_for") else llm.provider_name,
        "degraded": bool(getattr(extracted, "degraded", False)),
        "court_directions": extracted.court_directions,
        "next_hearing_date": extracted.next_hearing_date,
        "orders_passed": extracted.orders_passed,
        "arguments_made": extracted.arguments_made,
        "pending_tasks": extracted.pending_tasks,
    }


def _same_confirmation(h: Hearing, payload: HearingConfirmRequest) -> bool:
    """True when `h` already holds exactly this confirmation (a re-posted request)."""
    return (
        h.status == HearingStatus.COMPLETED
        and h.next_hearing_date == payload.next_hearing_date
        and (h.orders_passed or None) == ((payload.orders_passed or "").strip() or None)
        and list(h.court_directions or []) == _clean_list(payload.court_directions)
        and list(h.arguments_made or []) == _clean_list(payload.arguments_made)
        and list(h.pending_tasks or []) == _clean_list(payload.pending_tasks)
        and (h.notes or None) == ((payload.notes or "").strip() or None)
    )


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
      - Records the completed Hearing (re-using a scheduled entry for the same date instead of duplicating it)
      - Marks earlier scheduled entries as adjourned (they did not take place)
      - Updates Case.next_hearing_date and schedules the upcoming Hearing (once per date)
      - Adds a TimelineEvent
      - Creates confirmed Tasks from pending_tasks
    Posting the identical confirmation twice is safe: the second call changes nothing.
    """
    case = await verify_case_access(session, case_id, current_user)
    h_date = payload.hearing_date or current_ist_date()
    if payload.next_hearing_date and payload.next_hearing_date < h_date:
        raise HTTPException(status_code=400, detail=DATE_ORDER_ERROR)

    directions = _clean_list(payload.court_directions)
    arguments = _clean_list(payload.arguments_made)
    pending = _clean_list(payload.pending_tasks)
    orders = (payload.orders_passed or "").strip() or None
    notes = (payload.notes or "").strip() or None

    existing_res = await session.execute(
        select(Hearing).where(Hearing.case_id == case.id).order_by(Hearing.created_at)
    )
    existing = list(existing_res.scalars().all())
    same_day = [h for h in existing if h.hearing_date == h_date]

    for h in same_day:
        if _same_confirmation(h, payload):
            return {
                "status": "confirmed",
                "hearing_id": str(h.id),
                "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
                "created_task_ids": [],
                "duplicate": True,
            }

    # Earlier scheduled entries did not happen: mark them adjourned (scheduled entry on the same date is reused below).
    touched_dates: set[date] = {h_date}
    for h in existing:
        if h.status == HearingStatus.SCHEDULED and h.hearing_date < h_date:
            prev = snapshot(h, HEARING_FIELDS)
            h.status = HearingStatus.ADJOURNED
            touched_dates.add(h.hearing_date)
            await record_version(
                session,
                case_id=case.id,
                entity_type="hearing",
                entity_id=h.id,
                data=snapshot(h, HEARING_FIELDS),
                previous=prev,
                action="status_changed",
                actor=current_user,
                source="system",
                note="Marked adjourned when a later hearing was recorded",
                skip_if_unchanged=False,
            )

    reusable = next((h for h in same_day if h.status == HearingStatus.SCHEDULED), None)
    if reusable is not None:
        hearing = reusable
        before = snapshot(hearing, HEARING_FIELDS)
        hearing.court_directions = directions
        hearing.next_hearing_date = payload.next_hearing_date
        hearing.orders_passed = orders
        hearing.arguments_made = arguments
        hearing.pending_tasks = pending
        hearing.status = HearingStatus.COMPLETED
        hearing.notes = notes or hearing.notes
        version_action, version_previous = "edited", before
    else:
        hearing = Hearing(
            case_id=case.id,
            hearing_date=h_date,
            court_directions=directions,
            next_hearing_date=payload.next_hearing_date,
            orders_passed=orders,
            arguments_made=arguments,
            pending_tasks=pending,
            status=HearingStatus.COMPLETED,
            notes=notes,
        )
        session.add(hearing)
        version_action, version_previous = "created", None
    await session.flush()
    await record_version(
        session,
        case_id=case.id,
        entity_type="hearing",
        entity_id=hearing.id,
        data=snapshot(hearing, HEARING_FIELDS),
        previous=version_previous,
        action=version_action,
        actor=current_user,
        source=payload.source,
        note=payload.note,
        skip_if_unchanged=False,
    )

    if payload.next_hearing_date:
        next_exists = any(
            h.hearing_date == payload.next_hearing_date and h.status == HearingStatus.SCHEDULED for h in existing
        )
        if not next_exists:
            upcoming = Hearing(
                case_id=case.id,
                hearing_date=payload.next_hearing_date,
                status=HearingStatus.SCHEDULED,
                notes=f"Scheduled from hearing on {h_date.isoformat()}",
            )
            session.add(upcoming)
            await session.flush()
            await record_version(
                session,
                case_id=case.id,
                entity_type="hearing",
                entity_id=upcoming.id,
                data=snapshot(upcoming, HEARING_FIELDS),
                action="created",
                actor=current_user,
                source="system",
                note="Scheduled from a confirmed hearing update",
            )
        touched_dates.add(payload.next_hearing_date)
        # The advocate confirmed this date: it is the case's next hearing date.
        if case.next_hearing_date != payload.next_hearing_date:
            from routers.cases import _case_state

            before_case = _case_state(case)
            case.next_hearing_date = payload.next_hearing_date
            await record_version(
                session,
                case_id=case.id,
                entity_type="case",
                entity_id=case.id,
                data=_case_state(case),
                previous=before_case,
                action="edited",
                actor=current_user,
                source=payload.source,
                note="Next hearing date set from the hearing update",
            )
    else:
        await _refresh_case_next_hearing(session, case, touched_dates, actor=current_user, source=payload.source)

    summary_desc = orders or (directions[0] if directions else "Hearing proceedings recorded")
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
    for title in pending:
        if payload.next_hearing_date:
            # Two days before the next hearing, but never before the hearing being recorded.
            due = max(payload.next_hearing_date - timedelta(days=2), h_date)
        else:
            due = h_date + timedelta(days=7)
        t = Task(
            case_id=case.id,
            title=title,
            due_date=due,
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
        "duplicate": False,
    }
