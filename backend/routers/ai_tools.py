"""
Writing and voice helpers used across the interface.

  POST /api/ai/rewrite   rewrite one selected passage (selection editing)
  POST /api/voice/fill   turn a spoken sentence into the fields of a form

Neither reads other records of a case: rewrite sees only the selected text (plus optional neighbouring
text for tone), voice fill sees only the transcript. So a suggestion can never contain another case's content.
"""

from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import User
from services.access import verify_case_access
from services.categorizer import AI_ASSISTED_LABEL
from services.entity_translation import _case_names
from services.rewrite import ACTIONS, RewriteError, rewrite_selection
from services.voice_intake import FORM_NAMES, VoiceFillError, fill_form

router = APIRouter(tags=["Writing and voice helpers"])


class RewriteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    before: Optional[str] = Field(default=None, max_length=20000)
    after: Optional[str] = Field(default=None, max_length=20000)
    action: str = "custom"
    instruction: Optional[str] = Field(default=None, max_length=2000)
    target_language: Optional[str] = Field(default=None, max_length=40)
    case_id: Optional[uuid.UUID] = None
    surface: Optional[str] = Field(default=None, max_length=60)


class VoiceFillRequest(BaseModel):
    form: str
    # What was said. `text` is accepted as an alias of `transcript`.
    transcript: Optional[str] = Field(default=None, max_length=20000)
    text: Optional[str] = Field(default=None, max_length=20000)
    language: Optional[str] = Field(default=None, max_length=40)
    # Optional list of [{key, label, type}] the screen shows. The form's fields are fixed by `form`, so this
    # is accepted for convenience and otherwise ignored (unknown keys are never invented).
    fields: Optional[list[dict]] = None

    @property
    def spoken(self) -> str:
        return (self.transcript or self.text or "").strip()


@router.post("/api/ai/rewrite")
async def rewrite(
    payload: RewriteRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Suggest a replacement for the selected text. The advocate accepts, retries or discards it."""
    names: list[str] = []
    if payload.case_id:
        case = await verify_case_access(session, payload.case_id, current_user)
        names = await _case_names(session, case)
    if payload.action not in ACTIONS:
        raise HTTPException(status_code=400, detail="Choose one of the quick changes, or type what you want changed.")
    try:
        result = await rewrite_selection(
            text=payload.text,
            action=payload.action,
            instruction=payload.instruction,
            before=payload.before or "",
            after=payload.after or "",
            target_language=payload.target_language,
            surface=payload.surface,
            glossary_names=names,
        )
    except RewriteError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    return {**result.to_dict(), "ai_label": AI_ASSISTED_LABEL}


@router.post("/api/voice/fill")
async def voice_fill(
    payload: VoiceFillRequest,
    current_user: User = Depends(get_current_user),
):
    """Fill a form from what was said. Returns each field with the words it came from and how sure we are."""
    if payload.form not in FORM_NAMES:
        raise HTTPException(status_code=400, detail="That form can't be filled by voice.")
    if not payload.spoken:
        raise HTTPException(status_code=400, detail="I didn't catch anything. Please say it again.")
    try:
        result = await fill_form(payload.form, payload.spoken, payload.language)
    except VoiceFillError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    body = result.to_dict()
    # `values` is the same answer without the evidence: {field: value}, for screens that only need the values.
    body["values"] = {k: v["value"] for k, v in body["fields"].items()}
    return {**body, "ai_label": AI_ASSISTED_LABEL}
