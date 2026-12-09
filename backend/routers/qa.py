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

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from config import settings
from database import get_session
from models import Document, User
from providers.llm import NOT_FOUND_QA_ANSWER  # noqa: F401  (re-exported for older imports)
from services import grounded_qa
from services import query_understanding as qu
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

logger = logging.getLogger("casesaathi.qa")
router = APIRouter(tags=["Case Q&A"])


class QATurn(BaseModel):
    role: Literal["user", "assistant"] = "user"
    content: str = Field(default="", max_length=2000)

    @field_validator("content", mode="after")
    @classmethod
    def _plain(cls, v: str) -> str:
        return qu.strip_control(v)


class CaseQARequest(BaseModel):
    # Pasted paragraphs are accepted (the question sentence is picked out of them, see query_understanding.clean_question);
    # an empty or blank question is a clear 422.
    question: str = Field(min_length=1, max_length=12000)
    # The last few turns of the conversation, so "and the previous one?" can be understood.
    history: Optional[list[QATurn]] = Field(default=None, max_length=12)
    # Force the answer language: any registry code or spelling (en, hi, bn, sat, "Santali"...). Default: the question's language.
    language: Optional[str] = Field(default=None, max_length=16)
    # Answer from this one document of the case only ("Ask this document"). 404 when it is not a document of this case.
    document_id: Optional[uuid.UUID] = None

    @field_validator("question", mode="after")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = qu.strip_control(v)
        if not v:
            raise ValueError("Please type or say a question.")
        return v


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
    document_id: Optional[uuid.UUID] = None,
    document_label: Optional[str] = None,
) -> dict[str, Any]:
    """Answer one question from one case's records (or from one document of the case). Returns the API response."""
    out = await grounded_qa.run(session, case_id, question, history=history, scope=scope, role=role, language=language, document_id=document_id)
    result = dict(out.response)
    result["scope"] = {"type": "document" if document_id else scope, "document_id": str(document_id) if document_id else None, "label": document_label}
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
    document_label: Optional[str] = None
    if payload.document_id is not None:
        # the document must belong to THIS case: another case's document (or a missing one) is "not found", never searched
        document_label = (await session.execute(
            select(Document.filename).where(Document.id == payload.document_id, Document.case_id == case_id)
        )).scalar_one_or_none()
        if document_label is None:
            raise HTTPException(status_code=404, detail="Document not found")
    result = await run_grounded_case_qa(
        session=session,
        case_id=case_id,
        question=payload.question.strip(),
        history=[t.model_dump() for t in payload.history] if payload.history else None,
        scope="case",
        role=current_user.role.value,
        language=payload.language,
        document_id=payload.document_id,
        document_label=document_label,
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="case_qa_queried",
        details={"question": payload.question[:120], "found_in_records": result["found_in_records"], "outcome": result.get("outcome"),
                 **({"document_id": str(payload.document_id)} if payload.document_id else {})},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return result
