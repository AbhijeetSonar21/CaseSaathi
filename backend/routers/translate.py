"""
Languages and translation endpoints.

  GET  /api/languages                       the language registry (public, static)
  POST /api/translate                       translate free text, any language to any other
  POST /api/cases/{case_id}/translate       translate one stored record of a case ("Read in: తెలుగు")

Translating is a read: nothing here changes a record. Errors are plain language for the interface.
"""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import User
from services import languages as L
from services import translation as T
from services.access import verify_case_access
from services.categorizer import AI_ASSISTED_LABEL
from services.entity_translation import ENTITY_TYPES, translate_entity

router = APIRouter(tags=["Translation"])

MAX_TEXTS = 100
MAX_TEXT_CHARS = 20000
MAX_TOTAL_CHARS = 120000


class TranslateRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_TEXTS)
    target_language: str
    source_language: Optional[str] = None
    case_id: Optional[uuid.UUID] = None


class EntityTranslateRequest(BaseModel):
    entity_type: str
    entity_id: Optional[uuid.UUID] = None
    target_language: str


def _target_or_400(code: str) -> str:
    target = L.normalize_language(code)
    lang = L.get_language(target)
    if lang is None:
        raise HTTPException(status_code=400, detail="That language isn't supported yet.")
    if not lang.supports_translation:
        raise HTTPException(status_code=400, detail=f"Translation into {lang.name} isn't available yet.")
    return lang.code


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail=T.UNAVAILABLE_MESSAGE)


@router.get("/api/languages")
async def list_languages():
    """Every language the app can read, speak or translate. Static, so no sign-in is needed."""
    return {"languages": [l.public() for l in L._LANGUAGES], "default": L.DEFAULT_LANGUAGE}


@router.post("/api/translate")
async def translate(
    payload: TranslateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Translate texts into `target_language`. The source language is detected unless given."""
    target = _target_or_400(payload.target_language)
    source = None
    if payload.source_language and payload.source_language.strip().lower() not in {"auto", "unknown", ""}:
        source = L.normalize_language(payload.source_language)
        if not source:
            raise HTTPException(status_code=400, detail="The language of the text isn't supported yet.")
    if any(len(t or "") > MAX_TEXT_CHARS for t in payload.texts) or sum(len(t or "") for t in payload.texts) > MAX_TOTAL_CHARS:
        raise HTTPException(status_code=413, detail="That text is too long to translate at once. Translate it in parts.")

    names: list[str] = []
    if payload.case_id:
        case = await verify_case_access(session, payload.case_id, current_user)
        from services.entity_translation import _case_names

        names = await _case_names(session, case)

    try:
        outcomes = await T.translate_texts(payload.texts, target, source_language=source, glossary_names=names)
    except T.TranslationUnavailable:
        raise _unavailable()
    sources = Counter(o.source_language for o in outcomes if o.changed and o.text.strip())
    return {
        "translations": [o.text for o in outcomes],
        "source_language": source or (sources.most_common(1)[0][0] if sources else target),
        "target_language": target,
        "needs_review": [bool(o.needs_review) for o in outcomes],
        "preview": any(o.preview for o in outcomes),
        "ai_label": AI_ASSISTED_LABEL,
    }


@router.post("/api/cases/{case_id}/translate")
async def translate_case_record(
    case_id: uuid.UUID,
    payload: EntityTranslateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Translate one record of the case (summary, snapshot, transcript, handover, update, draft, ...)."""
    if payload.entity_type not in ENTITY_TYPES:
        raise HTTPException(status_code=400, detail="This kind of record can't be translated.")
    target = _target_or_400(payload.target_language)
    case = await verify_case_access(session, case_id, current_user)
    try:
        result = await translate_entity(session, case, current_user, payload.entity_type, payload.entity_id, target)
    except T.TranslationUnavailable:
        raise _unavailable()
    return {
        "entity_type": result.entity_type,
        "entity_id": result.entity_id,
        "target_language": result.target_language,
        "source_language": result.source_language,
        "fields": result.fields,
        "needs_review": result.needs_review,
        "preview": result.preview,
        "ai_label": AI_ASSISTED_LABEL,
    }
