"""
Insights for a matter: what stands out in the records, next steps, related matters and (on request) web research.

Everything here reads ONE case's records (plus, for "related", the user's other matters they are a participant on).
See services/case_insights.py and services/web_research.py.
"""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import User
from services import case_insights, permissions, web_research
from services.access import log_audit, verify_case_access
from services.permissions import role_value

router = APIRouter(prefix="/api/cases/{case_id}/insights", tags=["Insights"])


class ResearchRequest(BaseModel):
    query: Optional[str] = Field(default=None, max_length=400)


@router.get("/analysis")
async def get_analysis(case_id: uuid.UUID, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await verify_case_access(session, case_id, current_user)
    return await case_insights.cached_analysis(session, case_id, role_value(current_user))


@router.post("/analysis")
async def prepare_analysis(case_id: uuid.UUID, request: Request, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await verify_case_access(session, case_id, current_user)
    out = await case_insights.prepare_analysis(session, case_id, current_user)
    await log_audit(session, user_id=current_user.id, case_id=case_id, action="insights_prepared",
                    details={"observations": len(out["observations"]), "next_steps": len(out["recommendations"]), "mode": out["mode"]},
                    ip_address=request.client.host if request.client else None)
    await session.commit()
    return out


@router.get("/related")
async def get_related(case_id: uuid.UUID, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await verify_case_access(session, case_id, current_user)
    return await case_insights.related_matters(session, case_id, current_user)


@router.get("/research")
async def get_research(case_id: uuid.UUID, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await verify_case_access(session, case_id, current_user)
    permissions.check(current_user, "research_web")
    return {"items": await web_research.list_cached(session, case_id)}


@router.post("/research")
async def run_research(case_id: uuid.UUID, payload: ResearchRequest, request: Request, current_user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)):
    await verify_case_access(session, case_id, current_user)
    permissions.check(current_user, "research_web")
    out = await web_research.research(session, case_id, current_user, payload.query)
    await log_audit(session, user_id=current_user.id, case_id=case_id, action="web_research_requested",
                    details={"available": out["available"], "sample": out["sample"]}, ip_address=request.client.host if request.client else None)
    await session.commit()
    return out
