"""
CaseSaathi Grounded Case Q&A Router — Strictly scoped to `case_id` with zero cross-case leakage.

Uses pgvector cosine similarity AND deterministic/keyword fallback in Demo Mode.
Strictly returns "Not found in the records. Confirm with the client." when below threshold.
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from config import settings
from database import get_session
from models import (
    CaseFact,
    Consultation,
    Document,
    DocumentChunk,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from providers.llm import NOT_FOUND_QA_ANSWER, get_llm_provider
from providers.speech import format_mm_ss
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Case Q&A"])

_STOPWORDS = {
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
    "is", "are", "was", "were", "the", "a", "an", "in", "on", "at", "to",
    "for", "of", "and", "or", "with", "about", "this", "that", "there",
    "did", "does", "do", "has", "have", "had", "any", "case", "client",
    "tell", "me", "please", "find", "show", "much", "many",
}


class CaseQARequest(BaseModel):
    question: str


def _cosine_sim(v1: list[float], v2: list[float]) -> float:
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 == 0 or n2 == 0:
        return 0.0
    return dot / (n1 * n2)


def _keyword_relevance_score(question: str, text: str) -> float:
    """
    Compute conservative lexical overlap score in [0, 1] for Demo Mode fallback.
    Prevents hallucinated matches on unrelated out-of-scope questions.
    """
    q_tokens = {
        t for t in re.findall(r"[a-z0-9/]+", question.lower())
        if len(t) > 1 and t not in _STOPWORDS
    }
    if not q_tokens:
        return 0.0

    t_low = text.lower()
    t_tokens = set(re.findall(r"[a-z0-9/]+", t_low))
    hits = 0
    for tok in q_tokens:
        if tok in t_tokens or (len(tok) >= 4 and tok in t_low):
            hits += 1

    if hits == 0:
        return 0.0

    # High confidence only if meaningful overlap exists
    ratio = hits / len(q_tokens)
    if hits >= 2 or ratio >= 0.5:
        return min(0.95, 0.74 + 0.2 * ratio)
    if hits == 1 and len(q_tokens) <= 2:
        return 0.75
    return 0.45 * ratio


async def run_grounded_case_qa(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    include_verified_facts: bool = False,
) -> dict[str, Any]:
    """
    Execute grounded Q&A strictly scoped to `case_id` transcripts and documents.
    Zero cross-case queries are possible because all SQL filters enforce `case_id`.
    """
    llm = get_llm_provider()
    q_embedding = await llm.embed_text(question)

    # 1. Fetch consultations & transcript segments ONLY for this case_id
    c_res = await session.execute(
        select(Consultation)
        .where(Consultation.case_id == case_id)
        .order_by(Consultation.started_at.asc())
    )
    consultations = list(c_res.scalars().all())
    session_label_map = {
        c.id: f"Session #{idx + 1}" for idx, c in enumerate(consultations)
    }

    seg_res = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(Consultation.case_id == case_id)
        .order_by(TranscriptSegment.segment_index.asc())
    )
    segments = list(seg_res.scalars().all())

    # 2. Fetch document chunks ONLY for this case_id
    doc_res = await session.execute(
        select(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.case_id == case_id)
        .order_by(DocumentChunk.chunk_index.asc())
    )
    doc_rows = list(doc_res.all())

    candidates: list[dict[str, Any]] = []

    for seg in segments:
        seg_text = (seg.edited_text or seg.translated_text or seg.original_text or "").strip()
        if not seg_text or "[OFF THE RECORD" in seg_text.upper():
            continue

        combined_text = (
            f"{seg_text} ({seg.original_text})"
            if seg.translated_text and seg.original_text != seg_text
            else seg_text
        )
        kw_score = _keyword_relevance_score(question, combined_text)

        if seg.embedding is not None and not settings.is_demo_mode:
            vec_score = _cosine_sim(q_embedding, list(seg.embedding))
            score = max(vec_score, kw_score if kw_score >= 0.74 else vec_score)
        else:
            # In Demo Mode / un-embedded seeded rows, blend deterministic vector + strict keyword gate
            vec_score = (
                _cosine_sim(q_embedding, list(seg.embedding))
                if seg.embedding is not None
                else 0.0
            )
            score = max(kw_score, vec_score) if kw_score >= 0.5 else min(vec_score, 0.5)

        candidates.append(
            {
                "source_type": "transcript",
                "source_label": session_label_map.get(seg.consultation_id, "Session #1"),
                "location": format_mm_ss(seg.start_time),
                "text": seg_text,
                "score": round(float(score), 4),
            }
        )

    for chunk, doc in doc_rows:
        c_text = (chunk.chunk_text or "").strip()
        if not c_text:
            continue
        kw_score = _keyword_relevance_score(question, c_text)
        vec_score = (
            _cosine_sim(q_embedding, list(chunk.embedding))
            if chunk.embedding is not None
            else 0.0
        )
        score = (
            max(vec_score, kw_score)
            if (not settings.is_demo_mode or kw_score >= 0.5)
            else min(vec_score, 0.5)
        )
        candidates.append(
            {
                "source_type": "document",
                "source_label": doc.filename,
                "location": f"p.{chunk.chunk_index + 1}",
                "text": c_text,
                "score": round(float(score), 4),
            }
        )

    if include_verified_facts:
        facts_res = await session.execute(
            select(CaseFact).where(
                CaseFact.case_id == case_id,
                CaseFact.verification_status == VerificationStatus.VERIFIED,
            )
        )
        for fact in facts_res.scalars().all():
            kw_score = _keyword_relevance_score(question, fact.statement)
            if kw_score >= settings.QA_SIMILARITY_THRESHOLD:
                candidates.append(
                    {
                        "source_type": "transcript",
                        "source_label": "Verified Fact",
                        "location": format_mm_ss(fact.start_time),
                        "text": fact.statement,
                        "score": round(float(kw_score), 4),
                    }
                )

    candidates.sort(key=lambda x: x["score"], reverse=True)

    qa_res = await llm.answer_case_qa(
        question=question,
        context_chunks=candidates,
        similarity_threshold=settings.QA_SIMILARITY_THRESHOLD,
    )

    if not qa_res.found_in_records:
        return {
            "found_in_records": False,
            "answer": NOT_FOUND_QA_ANSWER,
            "citations": [],
            "ai_label": AI_ASSISTED_LABEL,
            "provider": llm.provider_name,
        }

    return {
        "found_in_records": True,
        "answer": qa_res.answer,
        "citations": [c.model_dump() for c in qa_res.citations],
        "ai_label": AI_ASSISTED_LABEL,
        "provider": llm.provider_name,
    }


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
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="case_qa_queried",
        details={
            "question": payload.question[:120],
            "found_in_records": result["found_in_records"],
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    return result
