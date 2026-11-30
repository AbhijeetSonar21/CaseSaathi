"""
CaseSaathi Access Control & Audit Helpers.

Shared dependency helpers enforcing case-level participant scoping and audit logging.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import AuditLog, Case, CaseParticipant, User


async def verify_case_access(
    session: AsyncSession,
    case_id: uuid.UUID,
    user: User,
    allow_trashed: bool = False,
) -> Case:
    """
    Ensure `case_id` exists and `user` is listed in `case_participants`.
    Rejects trashed cases unless `allow_trashed=True`.
    """
    case_res = await session.execute(
        select(Case)
        .options(
            selectinload(Case.client),
            selectinload(Case.participants).selectinload(CaseParticipant.user),
        )
        .where(Case.id == case_id)
    )
    case = case_res.scalar_one_or_none()
    if case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Case not found",
        )

    is_member = any(p.user_id == user.id for p in case.participants)
    if not is_member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not a participant on this case",
        )
    if case.deleted_at is not None and not allow_trashed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Case is in the Trash Bin. Restore it before opening or editing records.",
        )
    return case


async def log_audit(
    session: AsyncSession,
    user_id: uuid.UUID,
    action: str,
    case_id: Optional[uuid.UUID] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """Append an entry to audit_logs within the current transaction."""
    entry = AuditLog(
        user_id=user_id,
        case_id=case_id,
        action=action,
        details=details,
        ip_address=ip_address,
    )
    session.add(entry)
    return entry
