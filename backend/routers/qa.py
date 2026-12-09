"""
CaseSaathi Grounded Case Q&A Router.

Every answer is built from ONE case's records only: the search runs inside the case (services/retrieval.py),
the answer cites numbered evidence, and anything the records cannot support comes back as
"Not found in the records. Confirm with the client." See services/grounded_qa.py for the pipeline and
docs/revamp/05-ai-contract.md for the response shape.
"""

from __future__ import annotations

import logging

import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from config import settings
from database import get_session
from models import User
from providers.llm import NOT_FOUND_QA_ANSWER  # noqa: F401  (re-exported for older imports)
from services import grounded_qa
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

logger = logging.getLogger("casesaathi.qa")
router = APIRouter(tags=["Case Q&A"])


class QATurn(BaseModel):
    role: Literal["user", "assistant"] = "user"
    content: str = Field(default="", max_length=2000)


class CaseQARequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    # The last few turns of the conversation, so "and the previous one?" can be understood.
    history: Optional[list[QATurn]] = Field(default=None, max_length=12)
    # Force the answer language (en, hi, mr, te, ta). Default: the language of the question.
    language: Optional[str] = Field(default=None, max_length=5)


async def run_grounded_case_qa(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    include_verified_facts: bool = False,  # kept for older callers: verified facts are always searched now
    *,
    history: Optional[list[dict]] = None,
    scope: Literal["case", "handover"] = "case",
    role: str = "senior_advocate",
    language: Optional[str] = None,
) -> dict[str, Any]:
    """Answer one question from one case's records. Returns the API response."""
    out = await grounded_qa.run(session, case_id, question, history=history, scope=scope, role=role, language=language)
    result = dict(out.response)
    logger.info("qa scope=%s outcome=%s trace=%s", scope, result.get("outcome"), "/".join(out.trace))
    result["ai_label"] = AI_ASSISTED_LABEL
    # honest provenance: "basic" when the live service was unavailable and the answer was composed straight from the records
    result["provider"] = "basic" if (result.get("degraded") and settings.has_gemini) else settings.llm_provider_name
    return result


@router.post("/api/cases/{case_id}/qa")
async def ask_case_qa(
    case_id: uuid.UUID,
    payload: CaseQARequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Grounded Case Q&A endpoint strictly scoped to the specified case_id."""
    await verify_case_access(session, case_id, current_user)
    result = await run_grounded_case_qa(
        session=session,
        case_id=case_id,
        question=payload.question.strip(),
        history=[t.model_dump() for t in payload.history] if payload.history else None,
        scope="case",
        role=current_user.role.value,
        language=payload.language,
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="case_qa_queried",
        details={"question": payload.question[:120], "found_in_records": result["found_in_records"], "outcome": result.get("outcome")},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return result
