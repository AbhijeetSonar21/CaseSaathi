"""
CaseSaathi Client Updates Router — Plain-language regional updates (HI/TE/EN)
using ONLY advocate-verified facts, with mandatory Senior approval before sharing.
"""

from __future__ import annotations

import urllib.parse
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
    ClientUpdate,
    UpdateStatus,
    User,
    VerificationStatus,
)
from providers.llm import get_llm_provider
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Client Updates"])


class GenerateClientUpdateRequest(BaseModel):
    language: Optional[str] = None  # defaults to client's language


class ApproveClientUpdateRequest(BaseModel):
    content: Optional[str] = None


def _serialize_update(u: ClientUpdate) -> dict:
    is_approved = u.status in (UpdateStatus.APPROVED, UpdateStatus.SENT)
    encoded = urllib.parse.quote(u.content) if is_approved else None
    return {
        "id": str(u.id),
        "case_id": str(u.case_id),
        "language": u.language,
        "content": u.content,
        "status": u.status.value,
        "approved_by": str(u.approved_by) if u.approved_by else None,
        "approved_at": u.approved_at.isoformat() if u.approved_at else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "share_unlocked": is_approved,
        "whatsapp_url": f"https://wa.me/?text={encoded}" if encoded else None,
        "ai_label": AI_ASSISTED_LABEL,
    }


@router.get("/api/cases/{case_id}/client-updates")
async def list_client_updates(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List client updates for a case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(ClientUpdate)
        .where(ClientUpdate.case_id == case_id)
        .order_by(ClientUpdate.created_at.desc())
    )
    return [_serialize_update(u) for u in res.scalars().all()]


@router.post("/api/cases/{case_id}/client-updates/generate")
async def generate_client_update(
    case_id: uuid.UUID,
    payload: GenerateClientUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Generate a plain-language update strictly from advocate-verified facts."""
    case = await verify_case_access(session, case_id, current_user)

    verified = [
        {"id": str(f.id), "statement": f.statement, "category": f.category.value}
        for f in case.facts
        if f.verification_status == VerificationStatus.VERIFIED
    ]
    if not verified:
        raise HTTPException(
            status_code=400,
            detail="At least one fact must be verified by an advocate before generating a client update.",
        )

    target_lang = (payload.language or (case.client.language if case.client else case.language) or "en").lower()
    case_info = {
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "client_name": case.client.name if case.client else "Client",
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }

    llm = get_llm_provider()
    generated = await llm.generate_client_update(
        verified_facts=verified,
        case_info=case_info,
        target_language=target_lang,
    )

    update = ClientUpdate(
        case_id=case.id,
        language=generated.language,
        content=generated.update_text,
        status=UpdateStatus.DRAFT,
    )
    session.add(update)
    await session.flush()

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="client_update_generated",
        details={"update_id": str(update.id), "language": update.language, "verified_facts_used": len(verified)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(update)
    return _serialize_update(update)


@router.post("/api/client-updates/{update_id}/approve")
async def approve_client_update(
    update_id: uuid.UUID,
    payload: ApproveClientUpdateRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate approves a draft client update, unlocking Copy & Share on WhatsApp."""
    res = await session.execute(select(ClientUpdate).where(ClientUpdate.id == update_id))
    update = res.scalar_one_or_none()
    if update is None:
        raise HTTPException(status_code=404, detail="Client update not found")

    await verify_case_access(session, update.case_id, current_user)

    if payload.content and payload.content.strip():
        update.content = payload.content.strip()

    update.status = UpdateStatus.APPROVED
    update.approved_by = current_user.id
    update.approved_at = datetime.now(timezone.utc)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=update.case_id,
        action="client_update_approved",
        details={"update_id": str(update.id), "language": update.language},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(update)
    return _serialize_update(update)
