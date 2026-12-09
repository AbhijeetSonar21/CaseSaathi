"""
CaseSaathi Client Updates Router: plain-language updates for the client, in the client's own language,
written ONLY from advocate-verified facts, with a senior advocate's approval before anything is shared.

Life of an update:  draft -> approved (senior) -> sent (marked after it is shared)
  * editing an approved update puts it back to draft (it must be approved again);
  * a sent update is final: write a new one;
  * "send in another language" makes a NEW draft translated from the current text.
"""

from __future__ import annotations

import re
import urllib.parse
import uuid
from datetime import date, datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user, require_role
from database import get_session
from models import (
    Case,
    ClientUpdate,
    UpdateStatus,
    User,
    VerificationStatus,
)
from providers.llm import get_llm_provider
from services import client_update_text as CT
from services import languages as L
from services import translation as T
from services.access import log_audit, verify_case_access
from services.ai_gateway import ai_live, generate_json
from services.categorizer import AI_ASSISTED_LABEL
from services.permissions import ADVOCATE_ROLES, role_value
from services.versioning import CLIENT_UPDATE_FIELDS, record_version, snapshot

router = APIRouter(tags=["Client Updates"])

EditSource = Literal["manual", "voice", "selection_edit", "ai"]
WRITE_FAILED = "Couldn't write the update right now. Try again."


class GenerateClientUpdateRequest(BaseModel):
    language: Optional[str] = Field(default=None, max_length=40)  # defaults to the client's language


class ApproveClientUpdateRequest(BaseModel):
    content: Optional[str] = Field(default=None, max_length=20000)


class EditClientUpdateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    source: EditSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


ShareChannel = Literal["whatsapp", "copy", "email", "other"]


class MarkSentRequest(BaseModel):
    """How the approved update was shared. Optional: without a body it is recorded as "other"."""

    channel: ShareChannel = "other"


class RetranslateRequest(BaseModel):
    language: str = Field(max_length=40)


def _wa_number(phone: Optional[str]) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits
    return digits if 11 <= len(digits) <= 15 else ""


def _serialize_update(u: ClientUpdate, client_phone: Optional[str] = None, names: Optional[dict] = None, **extra) -> dict:
    names = names or {}
    is_approved = u.status in (UpdateStatus.APPROVED, UpdateStatus.SENT)
    encoded = urllib.parse.quote(u.content) if is_approved else None
    number = _wa_number(client_phone)
    sent_at = u.sent_at.isoformat() if u.sent_at else None
    return {
        "id": str(u.id),
        "case_id": str(u.case_id),
        "language": u.language,
        "language_name": (L.get_language(u.language).name if L.get_language(u.language) else u.language),
        "content": u.content,
        "status": u.status.value,
        "approved_by": str(u.approved_by) if u.approved_by else None,
        "approved_by_name": names.get(u.approved_by) if u.approved_by else None,
        "approved_at": u.approved_at.isoformat() if u.approved_at else None,
        "sent_at": sent_at,
        "sent_by": str(u.sent_by) if u.sent_by else None,
        "sent_by_name": names.get(u.sent_by) if u.sent_by else None,
        "sent_via": u.sent_via,
        # the same facts under the names the interface uses for "shared with the client"
        "shared_at": sent_at,
        "shared_by_name": names.get(u.sent_by) if u.sent_by else None,
        "shared_via": u.sent_via,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "share_unlocked": is_approved,
        "whatsapp_url": f"https://wa.me/{number}?text={encoded}" if encoded else None,
        "ai_label": AI_ASSISTED_LABEL,
        **extra,
    }


async def _names(session: AsyncSession, *ids: Optional[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    res = await session.execute(select(User.id, User.full_name).where(User.id.in_(wanted)))
    return {row[0]: row[1] for row in res.all()}


async def _present(session: AsyncSession, u: ClientUpdate, client_phone: Optional[str] = None, **extra) -> dict:
    """The update as the interface sees it, with the names of whoever approved and shared it."""
    return _serialize_update(u, client_phone, names=await _names(session, u.approved_by, u.sent_by), **extra)


async def _load_update(session: AsyncSession, update_id: uuid.UUID, user: User) -> tuple[ClientUpdate, Case]:
    update = (await session.execute(select(ClientUpdate).where(ClientUpdate.id == update_id))).scalar_one_or_none()
    if update is None:
        raise HTTPException(status_code=404, detail="Client update not found")
    case = await verify_case_access(session, update.case_id, user)
    if update.status == UpdateStatus.DRAFT and role_value(user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=404, detail="Client update not found")
    return update, case


def verified_facts_of(case: Case) -> list[dict]:
    return [
        {"id": str(f.id), "statement": f.statement, "category": f.category.value}
        for f in case.facts
        if f.verification_status == VerificationStatus.VERIFIED
    ]


def case_info_of(case: Case, lang: str = "en") -> dict:
    """What the writer may use. The hearing date is already written out the way the client reads it, never ISO."""
    return {
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "client_name": case.client.name if case.client else "Client",
        "next_hearing_date": CT.format_date(case.next_hearing_date, lang) if case.next_hearing_date else None,
    }


def _plausible_native_name(out: "T.TranslationOutcome", name: str) -> bool:
    text = (out.text or "").strip()
    return bool(text) and not out.preview and not out.needs_review and not text.isascii() and "\n" not in text \
        and not any(ch.isdigit() for ch in text) and len(text) <= 3 * len(name) + 6


async def _signature_for(user: User, lang: str) -> str:
    """'— Adv. Priya Sharma', in the client's script when a native form of the name is known (or the live service can write one)."""
    code = L.normalize_language(lang) or "en"
    name = CT.bare_name(user.full_name)
    native = CT.known_native_name(user.full_name, code)
    if native is None and code != "en" and name and T.translation_is_live():
        try:
            out = await T.translate_text(name, code, source_language="en")
            if _plausible_native_name(out, name):
                native = out.text.strip()
        except Exception:  # a signature must never block the update: fall back to the Latin name
            native = None
    return CT.signature_line(user.full_name, code, native)


@router.get("/api/cases/{case_id}/client-updates")
async def list_client_updates(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Client updates, newest first. Drafts are for advocates; paralegals see approved and sent updates."""
    case = await verify_case_access(session, case_id, current_user)
    q = select(ClientUpdate).where(ClientUpdate.case_id == case_id).order_by(ClientUpdate.created_at.desc())
    if role_value(current_user) not in ADVOCATE_ROLES:
        q = q.where(ClientUpdate.status != UpdateStatus.DRAFT)
    phone = case.client.phone if case.client else None
    rows = list((await session.execute(q)).scalars().all())
    names = await _names(session, *[x for u in rows for x in (u.approved_by, u.sent_by)])
    return [_serialize_update(u, phone, names=names) for u in rows]


class _WrittenUpdate(BaseModel):
    update_text: str


_WRITER_SYSTEM = (
    "You write short messages from an Indian advocate's office to a client about their case. Plain, warm, respectful language a person "
    "with no legal training understands. No legal jargon, no Latin, no promises about outcomes.\n"
    "Rules:\n"
    "1. Use ONLY the advocate-verified facts and the case details given. Never add a fact, date, amount or name that is not given.\n"
    "2. Keep every date, number, case number and name exactly as given.\n"
    "3. Start with a greeting using the client's name. Say where the case stands, then the next hearing date if there is one, "
    "then what the client should do or bring (only if the facts say so). End by inviting questions. Do not write a name, a signature or a sign-off line: the office adds it.\n"
    "4. Write dates in words with the month name (for example 22 December 2026). Never write a date as 2026-12-22 or 22/12/2026.\n"
    "5. At most 150 words. Short paragraphs; a short bullet list only if there are several points."
)


async def _write_english(case: Case, verified: list[dict], case_info: dict) -> str:
    facts = "\n".join(f"- {f['statement']}" for f in verified)
    prompt = f"CASE DETAILS: {case_info}\n\nADVOCATE-VERIFIED FACTS:\n{facts}\n\nWrite the message in English."
    res = await generate_json("client_update", prompt=prompt, schema=_WrittenUpdate, system=_WRITER_SYSTEM, max_output_tokens=1024)
    if not res.ok or res.data is None or not res.data.update_text.strip():
        raise HTTPException(status_code=503, detail=WRITE_FAILED)
    return res.data.update_text.strip()


@router.post("/api/cases/{case_id}/client-updates/generate")
async def generate_client_update(
    case_id: uuid.UUID,
    payload: GenerateClientUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Write a plain-language update from advocate-verified facts, in the client's language."""
    case = await verify_case_access(session, case_id, current_user)
    if role_value(current_user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=403, detail="Only an advocate can write a client update.")

    verified = verified_facts_of(case)
    if not verified:
        raise HTTPException(
            status_code=400,
            detail="At least one fact must be verified by an advocate before generating a client update.",
        )

    wanted = payload.language or (case.client.language if case.client else None) or case.language or "en"
    target = L.normalize_language(wanted)
    if target is None or not (L.get_language(target) and L.get_language(target).supports_translation):
        raise HTTPException(status_code=400, detail="That language isn't supported yet. Pick one from the list.")

    case_info = case_info_of(case, "en")
    needs_review = False
    note: Optional[str] = None
    if ai_live():
        # Write once in English from the verified facts, then translate with the verified pipeline (numbers, names, legal terms).
        text, _ = CT.strip_signoff(await _write_english(case, verified, case_info))
        language = "en"
        if target != "en":
            try:
                out = await T.translate_text(text, target, source_language="en", glossary_names=[case_info["client_name"]])
            except T.TranslationUnavailable:
                raise HTTPException(status_code=503, detail=T.UNAVAILABLE_MESSAGE)
            text, language, needs_review = out.text, target, out.needs_review
    else:
        llm = get_llm_provider()
        english = await llm.generate_client_update(verified_facts=verified, case_info=case_info, target_language="en")
        text, language = CT.strip_signoff(english.update_text)[0], "en"
        if target != "en":
            hit = T.fixture_lookup(text, target)
            if hit is not None:
                text, language = hit, target
            else:
                native = await llm.generate_client_update(verified_facts=verified, case_info=case_info_of(case, target), target_language=target)
                if native.language == target:
                    text, language = native.update_text, target
                else:
                    note = "Demo Mode can write this update in English, Hindi, Marathi, Telugu and Tamil. Shown in English."
    # Dates the way the client reads them, and the writing advocate's name instead of a generic office line.
    text = CT.apply_signature(CT.humanize_iso_dates(text, language), await _signature_for(current_user, language))

    update = ClientUpdate(case_id=case.id, language=language, content=text, status=UpdateStatus.DRAFT)
    session.add(update)
    await session.flush()
    await record_version(
        session, case_id=case.id, entity_type="client_update", entity_id=update.id, data=snapshot(update, CLIENT_UPDATE_FIELDS),
        action="created", actor=current_user, source="ai",
    )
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
    extra = {"needs_review": needs_review}
    if note:
        extra["note"] = note
    return await _present(session, update, case.client.phone if case.client else None, **extra)


@router.patch("/api/client-updates/{update_id}")
async def edit_client_update(
    update_id: uuid.UUID,
    payload: EditClientUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit the message (typed, spoken or rewritten from a selection). An approved update goes back to draft."""
    update, case = await _load_update(session, update_id, current_user)
    if role_value(current_user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=403, detail="Only an advocate can change a client update.")
    if update.status == UpdateStatus.SENT:
        raise HTTPException(status_code=409, detail="This update was already sent. Write a new one.")
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="The message can't be empty.")
    if content == update.content:
        return await _present(session, update, case.client.phone if case.client else None)
    before = snapshot(update, CLIENT_UPDATE_FIELDS)
    update.content = content
    was_approved = update.status == UpdateStatus.APPROVED
    if was_approved:
        update.status = UpdateStatus.DRAFT
        update.approved_by = None
        update.approved_at = None
    await record_version(
        session, case_id=update.case_id, entity_type="client_update", entity_id=update.id, data=snapshot(update, CLIENT_UPDATE_FIELDS),
        previous=before, action="edited", actor=current_user, source=payload.source, note=payload.note,
    )
    await log_audit(
        session, user_id=current_user.id, case_id=update.case_id, action="client_update_edited",
        details={"update_id": str(update.id), "approval_reset": was_approved}, ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(update)
    return await _present(session, update, case.client.phone if case.client else None, approval_reset=was_approved)


@router.post("/api/client-updates/{update_id}/approve")
async def approve_client_update(
    update_id: uuid.UUID,
    payload: ApproveClientUpdateRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate approves a draft client update, unlocking Copy & Share on WhatsApp."""
    update, case = await _load_update(session, update_id, current_user)
    if update.status == UpdateStatus.SENT:
        raise HTTPException(status_code=409, detail="This update was already sent. Write a new one.")
    new_content = (payload.content or "").strip()
    if update.status == UpdateStatus.APPROVED and (not new_content or new_content == update.content):
        return await _present(session, update, case.client.phone if case.client else None)

    before = snapshot(update, CLIENT_UPDATE_FIELDS)
    if new_content:
        update.content = new_content
    else:
        # The advocate who approves takes responsibility for the message: it carries their name.
        update.content = CT.apply_signature(update.content, await _signature_for(current_user, update.language))
    update.status = UpdateStatus.APPROVED
    update.approved_by = current_user.id
    update.approved_at = datetime.now(timezone.utc)
    await record_version(
        session, case_id=update.case_id, entity_type="client_update", entity_id=update.id, data=snapshot(update, CLIENT_UPDATE_FIELDS),
        previous=before, action="approved", actor=current_user, source="manual",
    )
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
    return await _present(session, update, case.client.phone if case.client else None)


@router.post("/api/client-updates/{update_id}/mark-sent")
async def mark_client_update_sent(
    update_id: uuid.UUID,
    request: Request,
    payload: Optional[MarkSentRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Record that an approved update was shared with the client (after Copy / WhatsApp)."""
    update, case = await _load_update(session, update_id, current_user)
    if role_value(current_user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=403, detail="Only an advocate can mark an update as sent.")
    if update.status == UpdateStatus.DRAFT:
        raise HTTPException(status_code=409, detail="A senior advocate needs to approve this update before it is sent.")
    if update.status == UpdateStatus.SENT:
        return await _present(session, update, case.client.phone if case.client else None)
    before = snapshot(update, CLIENT_UPDATE_FIELDS)
    channel = payload.channel if payload else "other"
    update.status = UpdateStatus.SENT
    update.sent_at = datetime.now(timezone.utc)
    update.sent_by = current_user.id
    update.sent_via = channel
    await record_version(
        session, case_id=update.case_id, entity_type="client_update", entity_id=update.id, data=snapshot(update, CLIENT_UPDATE_FIELDS),
        previous=before, action="status_changed", actor=current_user, source="manual", note=f"Marked as sent ({channel})",
        meta={"channel": channel},
    )
    await log_audit(
        session, user_id=current_user.id, case_id=update.case_id, action="client_update_sent",
        details={"update_id": str(update.id), "language": update.language, "channel": channel},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(update)
    return await _present(session, update, case.client.phone if case.client else None)


@router.post("/api/client-updates/{update_id}/retranslate")
async def retranslate_client_update(
    update_id: uuid.UUID,
    payload: RetranslateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Make a NEW draft of this update in another language (the original stays as it is). It needs approval again."""
    update, case = await _load_update(session, update_id, current_user)
    if role_value(current_user) not in ADVOCATE_ROLES:
        raise HTTPException(status_code=403, detail="Only an advocate can write a client update.")
    target = L.normalize_language(payload.language)
    lang = L.get_language(target) if target else None
    if lang is None or not lang.supports_translation:
        raise HTTPException(status_code=400, detail="That language isn't supported yet. Pick one from the list.")
    if target == L.normalize_language(update.language):
        raise HTTPException(status_code=400, detail="This update is already in that language.")
    body, _ = CT.strip_signoff(update.content)
    try:
        out = await T.translate_text(body, target, source_language=update.language, glossary_names=[case.client.name if case.client else ""])
    except T.TranslationUnavailable:
        raise HTTPException(status_code=503, detail=T.UNAVAILABLE_MESSAGE)
    if out.preview:
        raise HTTPException(status_code=422, detail="Demo Mode can only translate the sample messages. This works with the live service.")
    signed = CT.apply_signature(CT.humanize_iso_dates(out.text, target), await _signature_for(current_user, target))
    draft = ClientUpdate(case_id=case.id, language=target, content=signed, status=UpdateStatus.DRAFT)
    session.add(draft)
    await session.flush()
    await record_version(
        session, case_id=case.id, entity_type="client_update", entity_id=draft.id, data=snapshot(draft, CLIENT_UPDATE_FIELDS),
        action="translated", actor=current_user, source="ai", note=f"Translated from {update.language} update {update.id}",
        meta={"translated_from": str(update.id)},
    )
    await log_audit(
        session, user_id=current_user.id, case_id=case.id, action="client_update_generated",
        details={"update_id": str(draft.id), "language": target, "translated_from": str(update.id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(draft)
    return await _present(session, draft, case.client.phone if case.client else None, needs_review=out.needs_review)


# ── History: let the generic version screen restore an earlier wording of a message ──


def _register_history_restorer() -> None:
    try:
        from routers import history
    except Exception:
        return

    async def _restore_update(session, case, entity_id, target, user, note):
        u = (
            await session.execute(select(ClientUpdate).where(ClientUpdate.id == entity_id, ClientUpdate.case_id == case.id))
        ).scalar_one_or_none()
        if u is None:
            raise HTTPException(status_code=404, detail="Client update not found")
        if role_value(user) not in ADVOCATE_ROLES:
            raise HTTPException(status_code=403, detail="Only an advocate can change a client update.")
        if u.status == UpdateStatus.SENT:
            raise HTTPException(status_code=409, detail="This update was already sent. Write a new one.")
        data = target.data or {}
        content = (data.get("content") or "").strip()
        if not content:
            raise HTTPException(status_code=400, detail="That version has no text to restore")
        if content == u.content:
            raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
        before = snapshot(u, CLIENT_UPDATE_FIELDS)
        u.content = content
        if L.normalize_language(data.get("language")):
            u.language = L.normalize_language(data.get("language"))
        reset = u.status == UpdateStatus.APPROVED
        if reset:
            u.status = UpdateStatus.DRAFT
            u.approved_by = None
            u.approved_at = None
        row = await record_version(
            session, case_id=case.id, entity_type="client_update", entity_id=u.id, data=snapshot(u, CLIENT_UPDATE_FIELDS),
            previous=before, action="restored", actor=user, source="restore", note=note,
            meta={"restored_from_version": target.version}, skip_if_unchanged=False,
        )
        await session.flush()
        return history.RestoreOutcome(
            u, row, await _present(session, u, case.client.phone if case.client else None, approval_reset=reset),
            f"Restored version {target.version}.", {"approval_reset": reset},
        )

    try:
        history.register_restorer("client_update", _restore_update)
    except Exception:
        pass


_register_history_restorer()
