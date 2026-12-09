"""
CaseSaathi Tasks Router — case tasks, suggested-task confirmation, voice-command task creation.

Every create / edit / status change / confirmation / delete writes a version row, so the task's history
("who moved the due date, and from when") is available through /api/cases/{id}/history. "Today" is the IST date.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    Case,
    CaseParticipant,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    User,
)
from services.access import verify_case_access
from services.audit_trail import log_event
from services.categorizer import AI_ASSISTED_LABEL
from services.dates import today_ist
from services.permissions import require
from services.versioning import TASK_FIELDS, empty_badge, history_badges, record_version, snapshot

router = APIRouter(tags=["Tasks"])

# `source` on task creation keeps its old meaning (manual | ai_suggested) and also accepts how the
# task was entered: "voice" (spoken), "ai" (same as ai_suggested), "selection_edit".
TaskEntry = Literal["manual", "ai_suggested", "voice", "ai", "selection_edit"]
ChangeSource = Literal["manual", "voice", "selection_edit", "ai"]


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: Optional[str] = Field(default=None, max_length=4000)
    assigned_to: Optional[str] = None
    due_date: Optional[date] = None
    priority: TaskPriority = TaskPriority.MEDIUM
    source: TaskEntry = "manual"
    ai_confirmed: bool = True
    note: Optional[str] = Field(default=None, max_length=1000)


class UpdateTaskRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[TaskStatus] = None
    priority: Optional[TaskPriority] = None
    due_date: Optional[date] = None
    assigned_to: Optional[str] = None
    confirm_ai: Optional[bool] = None
    # explicit clears (an omitted field means "unchanged"; null clears when named here)
    clear_due_date: Optional[bool] = None
    clear_assignee: Optional[bool] = None
    source: Optional[ChangeSource] = None  # how the edit was made
    note: Optional[str] = Field(default=None, max_length=1000)


def _serialize_task(t: Task, badge: Optional[dict] = None, names: Optional[dict] = None) -> dict:
    today = today_ist()
    is_overdue = (
        t.status != TaskStatus.COMPLETED
        and t.due_date is not None
        and t.due_date < today
    )
    badge = badge or empty_badge()
    names = names or {}
    return {
        "id": str(t.id),
        "case_id": str(t.case_id),
        "title": t.title,
        "description": t.description,
        "assigned_to": str(t.assigned_to) if t.assigned_to else None,
        "assigned_to_name": names.get(t.assigned_to) if t.assigned_to else None,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "status": t.status.value,
        "priority": t.priority.value,
        "source": t.source.value,
        "ai_confirmed": t.ai_confirmed,
        "is_overdue": is_overdue,
        "ai_label": AI_ASSISTED_LABEL if t.source == TaskSource.AI_SUGGESTED else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        "version_count": badge.get("version_count", 1),
        "last_changed_by": badge.get("last_changed_by"),
        "last_changed_at": badge.get("last_changed_at"),
        "last_change_source": badge.get("last_change_source"),
        "last_action": badge.get("last_action"),
    }


async def serialize_tasks(session: AsyncSession, tasks: list[Task]) -> list[dict]:
    """Normal serialisation for a list of tasks (also used by restore)."""
    if not tasks:
        return []
    badges = await history_badges(session, "task", [t.id for t in tasks])
    user_ids = {t.assigned_to for t in tasks if t.assigned_to}
    names: dict = {}
    if user_ids:
        res = await session.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        names = {uid: nm for uid, nm in res.all()}
    return [_serialize_task(t, badges.get(str(t.id)), names) for t in tasks]


def _change_source(entry: str) -> str:
    return {"voice": "voice", "ai": "ai", "ai_suggested": "ai", "selection_edit": "selection_edit"}.get(entry, "manual")


async def _check_assignee(session: AsyncSession, case_id: uuid.UUID, raw: str) -> uuid.UUID:
    try:
        uid = uuid.UUID(str(raw))
    except ValueError:
        raise HTTPException(status_code=400, detail="Choose a valid person to assign this task to")
    res = await session.execute(
        select(CaseParticipant.id).where(CaseParticipant.case_id == case_id, CaseParticipant.user_id == uid)
    )
    if res.first() is None:
        raise HTTPException(status_code=400, detail="That person is not on this case. Add them to the case first.")
    return uid


@router.get("/api/tasks")
async def list_all_user_tasks(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List all tasks across the cases the current user is on (cases in the Trash are excluded)."""
    res = await session.execute(
        select(Task)
        .join(CaseParticipant, CaseParticipant.case_id == Task.case_id)
        .join(Case, Case.id == Task.case_id)
        .where(CaseParticipant.user_id == current_user.id, Case.deleted_at.is_(None))
        .order_by(Task.due_date.asc().nullslast(), Task.created_at.desc())
    )
    tasks = list(res.scalars().unique().all())
    return await serialize_tasks(session, tasks)


@router.get("/api/cases/{case_id}/tasks")
async def list_case_tasks(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List tasks for a specific case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(Task)
        .where(Task.case_id == case_id)
        .order_by(Task.ai_confirmed.asc(), Task.due_date.asc().nullslast(), Task.created_at.desc())
    )
    return await serialize_tasks(session, list(res.scalars().all()))


@router.post("/api/cases/{case_id}/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    case_id: uuid.UUID,
    payload: CreateTaskRequest,
    request: Request,
    current_user: User = Depends(require("manage_tasks")),
    session: AsyncSession = Depends(get_session),
):
    """Create a task on a case."""
    await verify_case_access(session, case_id, current_user)
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="The task needs a title")
    assigned_uuid = (
        await _check_assignee(session, case_id, payload.assigned_to) if payload.assigned_to else current_user.id
    )
    is_ai = payload.source in ("ai_suggested", "ai")

    task = Task(
        case_id=case_id,
        title=title,
        description=payload.description,
        assigned_to=assigned_uuid,
        due_date=payload.due_date,
        status=TaskStatus.PENDING,
        priority=payload.priority,
        source=TaskSource.AI_SUGGESTED if is_ai else TaskSource.MANUAL,
        ai_confirmed=payload.ai_confirmed,
    )
    session.add(task)
    await session.flush()

    await record_version(
        session,
        case_id=case_id,
        entity_type="task",
        entity_id=task.id,
        data=snapshot(task, TASK_FIELDS),
        action="created",
        actor=current_user,
        source=_change_source(payload.source),
        note=payload.note,
    )
    await log_event(
        session,
        user_id=current_user.id,
        action="task_created",
        case_id=case_id,
        details={"task_id": str(task.id), "entity_id": str(task.id), "title": task.title},
        request=request,
    )
    await session.commit()
    await session.refresh(task)
    return (await serialize_tasks(session, [task]))[0]


@router.patch("/api/tasks/{task_id}")
async def update_task(
    task_id: uuid.UUID,
    payload: UpdateTaskRequest,
    request: Request,
    current_user: User = Depends(require("manage_tasks")),
    session: AsyncSession = Depends(get_session),
):
    """Update a task, or confirm a suggested task with one click. Each change is kept in the task's history."""
    res = await session.execute(select(Task).where(Task.id == task_id))
    task = res.scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    await verify_case_access(session, task.case_id, current_user)
    before = snapshot(task, TASK_FIELDS)

    if payload.title is not None:
        new_title = payload.title.strip()
        if not new_title:
            raise HTTPException(status_code=400, detail="The task needs a title")
        task.title = new_title
    if payload.description is not None:
        task.description = payload.description
    if payload.status is not None:
        task.status = payload.status
    if payload.priority is not None:
        task.priority = payload.priority
    if payload.due_date is not None:
        task.due_date = payload.due_date
    elif payload.clear_due_date:
        task.due_date = None
    if payload.assigned_to is not None:
        task.assigned_to = await _check_assignee(session, task.case_id, payload.assigned_to)
    elif payload.clear_assignee:
        task.assigned_to = None
    if payload.confirm_ai:
        task.ai_confirmed = True
        if task.assigned_to is None:
            task.assigned_to = current_user.id

    after = snapshot(task, TASK_FIELDS)
    changed = [k for k in after if after.get(k) != before.get(k)]
    action = "edited"
    if changed == ["status"]:
        action = "status_changed"
    elif payload.confirm_ai and set(changed) <= {"ai_confirmed", "assigned_to"} and changed:
        action = "confirmed"
    row = await record_version(
        session,
        case_id=task.case_id,
        entity_type="task",
        entity_id=task.id,
        data=after,
        previous=before,
        action=action,
        actor=current_user,
        source=payload.source or "manual",
        note=payload.note,
    )
    if row is not None:
        await log_event(
            session,
            user_id=current_user.id,
            action="task_updated",
            case_id=task.case_id,
            details={
                "task_id": str(task.id),
                "entity_id": str(task.id),
                "title": task.title,
                "fields": row.changed_fields or [],
            },
            request=request,
        )
    await session.commit()
    await session.refresh(task)
    return (await serialize_tasks(session, [task]))[0]


@router.delete("/api/tasks/{task_id}")
async def delete_task(
    task_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require("manage_tasks")),
    session: AsyncSession = Depends(get_session),
):
    """Delete or dismiss a task. The task's last state stays in the history and can be restored from there."""
    res = await session.execute(select(Task).where(Task.id == task_id))
    task = res.scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    await verify_case_access(session, task.case_id, current_user)
    data = snapshot(task, TASK_FIELDS)
    await record_version(
        session,
        case_id=task.case_id,
        entity_type="task",
        entity_id=task.id,
        data=data,
        previous=data,
        action="deleted",
        actor=current_user,
        source="manual",
        skip_if_unchanged=False,
    )
    await log_event(
        session,
        user_id=current_user.id,
        action="task_deleted",
        case_id=task.case_id,
        details={"task_id": str(task.id), "entity_id": str(task.id), "title": task.title},
        request=request,
    )
    await session.delete(task)
    await session.commit()
    return {"status": "deleted"}
