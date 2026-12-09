"""
CaseSaathi Case Map Router: the whole matter as a map of people, issues, facts, papers, dates, tasks and gaps.

Endpoints
  GET  /api/cases/{case_id}/map           the map, built from this case's records only (any case participant)
  POST /api/cases/{case_id}/map/enrich    name the key issues and tie facts to them (advocates); returns the new map

The map follows the same access rules as the case's other endpoints: you must be on the case, a trashed case is closed,
and records an advocate-only rule hides from your role (draft handovers, draft client updates) are left out.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import User
from services import case_map
from services.access import log_audit, verify_case_access
from services.permissions import require_advocate

router = APIRouter(tags=["Case map"])


@router.get("/api/cases/{case_id}/map")
async def get_case_map(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    case = await verify_case_access(session, case_id, current_user)
    return await case_map.build_case_map(session, case, current_user)


@router.post("/api/cases/{case_id}/map/enrich")
async def enrich_case_map(
    case_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    case = await verify_case_access(session, case_id, current_user)
    require_advocate(current_user, "organise the issues of a case")
    result = await case_map.enrich(session, case, current_user)
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="case_map_organised",
        details={"issues": sum(1 for n in result["nodes"] if n["type"] == "issue"), "assisted": result["organised"]["ai_assisted"]},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return result
