"""
CaseSaathi Audit Router — Immutable activity trail for case views, audio playbacks,
fact verifications, handovers, and permission changes.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth import get_current_user
from database import get_session
from models import AuditLog, CaseParticipant, User
from services.access import verify_case_access

router = APIRouter(tags=["Audit"])


def _serialize_audit(entry: AuditLog) -> dict:
    return {
        "id": str(entry.id),
        "user_id": str(entry.user_id),
        "user_name": entry.user.full_name if entry.user else "System",
        "user_email": entry.user.email if entry.user else "",
        "user_role": entry.user.role.value if entry.user else "",
        "case_id": str(entry.case_id) if entry.case_id else None,
        "action": entry.action,
        "details": entry.details or {},
        "ip_address": entry.ip_address,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


@router.get("/api/audit")
async def list_audit_logs(
    limit: int = 100,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List audit logs for cases the current user participates in (plus own logins)."""
    part_res = await session.execute(
        select(CaseParticipant.case_id).where(CaseParticipant.user_id == current_user.id)
    )
    accessible_case_ids = list(part_res.scalars().all())

    res = await session.execute(
        select(AuditLog)
        .options(selectinload(AuditLog.user))
        .where(
            or_(
                AuditLog.case_id.in_(accessible_case_ids) if accessible_case_ids else false(),
                AuditLog.user_id == current_user.id,
            )
        )
        .order_by(AuditLog.created_at.desc())
        .limit(min(limit, 250))
    )
    return [_serialize_audit(e) for e in res.scalars().all()]


@router.get("/api/cases/{case_id}/audit")
async def list_case_audit_logs(
    case_id: uuid.UUID,
    limit: int = 100,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List audit logs scoped to a specific case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(AuditLog)
        .options(selectinload(AuditLog.user))
        .where(AuditLog.case_id == case_id)
        .order_by(AuditLog.created_at.desc())
        .limit(min(limit, 250))
    )
    return [_serialize_audit(e) for e in res.scalars().all()]
