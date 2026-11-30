"""
CaseSaathi Tasks Router — Case tasks, AI-suggested 1-click confirmations, and Voice Command task creation.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    CaseParticipant,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    User,
)
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Tasks"])


class CreateTaskRequest(BaseModel):
    title: str
    description: Optional[str] = None
    assigned_to: Optional[str] = None
    due_date: Optional[date] = None
    priority: TaskPriority = TaskPriority.MEDIUM
    source: TaskSource = TaskSource.MANUAL
    ai_confirmed: bool = True


class UpdateTaskRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[TaskStatus] = None
    priority: Optional[TaskPriority] = None
    due_date: Optional[date] = None
    assigned_to: Optional[str] = None
    confirm_ai: Optional[bool] = None


def _serialize_task(t: Task) -> dict:
    today = date.today()
    is_overdue = (
        t.status != TaskStatus.COMPLETED
        and t.due_date is not None
        and t.due_date < today
    )
    return {
        "id": str(t.id),
        "case_id": str(t.case_id),
        "title": t.title,
        "description": t.description,
        "assigned_to": str(t.assigned_to) if t.assigned_to else None,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "status": t.status.value,
        "priority": t.priority.value,
        "source": t.source.value,
        "ai_confirmed": t.ai_confirmed,
        "is_overdue": is_overdue,
        "ai_label": AI_ASSISTED_LABEL if t.source == TaskSource.AI_SUGGESTED else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


@router.get("/api/tasks")
async def list_all_user_tasks(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List all tasks across cases accessible to the current user."""
    res = await session.execute(
        select(Task)
        .join(CaseParticipant, CaseParticipant.case_id == Task.case_id)
        .where(CaseParticipant.user_id == current_user.id)
        .order_by(Task.due_date.asc().nullslast(), Task.created_at.desc())
    )
    tasks = res.scalars().unique().all()
    return [_serialize_task(t) for t in tasks]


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
    return [_serialize_task(t) for t in res.scalars().all()]


@router.post("/api/cases/{case_id}/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    case_id: uuid.UUID,
    payload: CreateTaskRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create a task on a case."""
    await verify_case_access(session, case_id, current_user)
    assigned_uuid = uuid.UUID(payload.assigned_to) if payload.assigned_to else current_user.id

    task = Task(
        case_id=case_id,
        title=payload.title.strip(),
        description=payload.description,
        assigned_to=assigned_uuid,
        due_date=payload.due_date,
        status=TaskStatus.PENDING,
        priority=payload.priority,
        source=payload.source,
        ai_confirmed=payload.ai_confirmed,
    )
    session.add(task)
    await session.flush()

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="task_created",
        details={"task_id": str(task.id), "title": task.title},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(task)
    return _serialize_task(task)


@router.patch("/api/tasks/{task_id}")
async def update_task(
    task_id: uuid.UUID,
    payload: UpdateTaskRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Update a task or confirm an AI-suggested task with 1 click."""
    res = await session.execute(select(Task).where(Task.id == task_id))
    task = res.scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    await verify_case_access(session, task.case_id, current_user)

    if payload.title is not None:
        task.title = payload.title.strip()
    if payload.description is not None:
        task.description = payload.description
    if payload.status is not None:
        task.status = payload.status
    if payload.priority is not None:
        task.priority = payload.priority
    if payload.due_date is not None:
        task.due_date = payload.due_date
    if payload.assigned_to is not None:
        task.assigned_to = uuid.UUID(payload.assigned_to)
    if payload.confirm_ai:
        task.ai_confirmed = True
        if task.assigned_to is None:
            task.assigned_to = current_user.id

    await session.commit()
    await session.refresh(task)
    return _serialize_task(task)


@router.delete("/api/tasks/{task_id}")
async def delete_task(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Delete or dismiss a task."""
    res = await session.execute(select(Task).where(Task.id == task_id))
    task = res.scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    await verify_case_access(session, task.case_id, current_user)
    await session.delete(task)
    await session.commit()
    return {"status": "deleted"}
