"""
CaseSaathi Legal Documents router: generate, review, edit, finalise and export court drafts.

A draft is a typed document (services/documents/ir.py). The editor, the on-screen preview, the
Word export and the PDF export all read that one structure, so what you preview is what you
download. Every change writes a version (who, when, how, why) and edits are guarded by an
optimistic version number. Full contract: docs/revamp/08-documents-contract.md.

Legacy routes (kept working): list, generate, PATCH/DELETE /api/legal-docs/{id}, GET export.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import Brief, Case, DocumentTemplate, GeneratedDocument, RecordVersion, User
from services import languages as langs
from services.access import verify_case_access
from services.audit_trail import log_event
from services.documents import doctypes, labels as lb, store
from services.documents.generate import GenerationError, generate_document
from services.documents.htmlout import render_html
from services.documents.ir import AI_LABEL, Document, parse_document
from services.documents.legacy import ir_from_text
from services.documents.localise import apply_locale, build_locale_map
from services.documents.lint import REVIEW, LintResult, lint_document
from services.documents.pdf import ConversionError
from services.documents.record import CaseRecord, load_case_record
from services.documents.render_docx import render_plain_text
from services.documents.retarget import translate_document
from services.documents.revise import ReviseError, revise as revise_document
from services.documents.store import DocError, Op
from services.documents.templates import page_from_spec
from services.permissions import can, denied_message
from services.versioning import record_version

MAX_IR_BYTES = 3 * 1024 * 1024
MAX_INSTRUCTIONS = 2000


router = APIRouter(tags=["Legal Documents"], route_class=store.doc_route_class())


# ─────────────────────────────── request models ───────────────────────────────


class GenerateLegalDocRequest(BaseModel):
    doc_type: str = Field(..., max_length=50)
    language: Optional[str] = Field(default=None, max_length=20)
    template_id: Optional[uuid.UUID] = None
    # True = do not apply the firm's default court format (plain standard layout).
    no_template: bool = False
    custom_instructions: Optional[str] = None
    brief_id: Optional[uuid.UUID] = None
    deponent_name: Optional[str] = Field(default=None, max_length=200)


class UpdateLegalDocRequest(BaseModel):
    """Legacy body of PATCH /api/legal-docs/{id}."""

    title: Optional[str] = None
    content: Optional[str] = None
    status: Optional[Literal["draft", "finalized"]] = None
    base_version: Optional[int] = None


class EditRequest(BaseModel):
    base_version: Optional[int] = None
    source: Literal["manual", "voice", "selection_edit", "ai"] = "manual"
    note: Optional[str] = Field(default=None, max_length=1500)
    title: Optional[str] = Field(default=None, max_length=500)
    ir: Optional[dict] = None
    ops: Optional[list[Op]] = None
    template_id: Optional[uuid.UUID] = None
    clear_template: bool = False


class Selection(BaseModel):
    block_id: str
    start: int
    end: int
    text: Optional[str] = None


class ReviseRequest(BaseModel):
    base_version: Optional[int] = None
    block_ids: list[str] = Field(default_factory=list)
    selection: Optional[Selection] = None
    instruction: str = Field(default="", max_length=3000)
    action: Optional[Literal["rephrase", "formal", "shorter", "longer", "fix_grammar", "translate", "custom"]] = None
    target_language: Optional[str] = Field(default=None, max_length=20)
    replace_with: Optional[str] = Field(default=None, max_length=8000)


class TranslateRequest(BaseModel):
    target_language: str = Field(..., max_length=20)
    title: Optional[str] = Field(default=None, max_length=500)


class FinalizeRequest(BaseModel):
    base_version: Optional[int] = None
    acknowledge: list[str] = Field(default_factory=list)
    acknowledge_all: bool = False
    note: Optional[str] = Field(default=None, max_length=1000)


class ReopenRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)
    base_version: Optional[int] = None


class RestoreRequest(BaseModel):
    version: int = Field(..., ge=1)
    base_version: Optional[int] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class LintRequest(BaseModel):
    ir: Optional[dict] = None


# ─────────────────────────────── helpers ───────────────────────────────

ACK_HINT = "Review the highlighted items, then confirm you have checked them."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_instructions(text: Optional[str]) -> str:
    t = (text or "").replace("\x00", " ")
    t = "\n".join(line.rstrip() for line in t.splitlines()).strip()
    return t[:MAX_INSTRUCTIONS]


def _doc_lang(value: Optional[str], default: str = "en") -> str:
    if value is None or not str(value).strip():
        return default
    code = langs.normalize_language(str(value))
    if not code:
        raise DocError(400, "That language isn't supported for documents. Choose one from the list.", "bad_language")
    return code


async def _record_for(
    session: AsyncSession, case: Case, user: User, row: Optional[GeneratedDocument], *, localised: bool = False
) -> CaseRecord:
    """The verified record of THIS case. `localised` puts court/place/names into the draft's own script
    (only for re-composing blocks; lint and prompts use the original wording)."""
    meta = (row.generation_meta or {}) if row is not None else {}
    try:
        rec = await load_case_record(
            session, case, user=user,
            brief_id=row.brief_id if row is not None else None,
            custom_instructions=meta.get("instructions") or None,
            require_confirmed_summary=False,
        )
    except LookupError:
        rec = await load_case_record(
            session, case, user=user, brief_id=None,
            custom_instructions=meta.get("instructions") or None, require_confirmed_summary=False,
        )
    if localised and row is not None and meta.get("locale_map") and meta.get("locale_lang") == (row.language or "en"):
        rec = apply_locale(rec, meta["locale_map"])
    return rec


def _lint(doc: Document, record: Optional[CaseRecord], spec_key: Optional[str] = None) -> LintResult:
    spec = doctypes.get_spec(spec_key or doc.doc_type)
    return lint_document(
        doc, record,
        citation_required=bool(spec and spec.citation_required),
        allowed_sections=set(spec.allowed_refs) if spec and spec.allowed_refs else None,
    )


async def _template_of(session: AsyncSession, row: GeneratedDocument) -> Optional[DocumentTemplate]:
    return await store.load_template(session, row.template_id)


async def _translations_of(session: AsyncSession, row: GeneratedDocument) -> list[dict]:
    root_id = row.translated_from_id or row.id
    res = await session.execute(
        select(GeneratedDocument.id, GeneratedDocument.language, GeneratedDocument.title, GeneratedDocument.status, GeneratedDocument.translated_from_id)
        .where(GeneratedDocument.case_id == row.case_id)
        .where((GeneratedDocument.translated_from_id == root_id) | (GeneratedDocument.id == root_id))
        .order_by(GeneratedDocument.created_at.asc())
    )
    return [
        {"id": str(i), "language": lg, "title": t, "status": st, "is_original": tf is None, "current": i == row.id}
        for i, lg, t, st, tf in res.all()
        if i != row.id
    ]


async def _fresh(session: AsyncSession, row: GeneratedDocument) -> None:
    """Server-side timestamps are expired after an UPDATE; load them before the row is serialised."""
    await session.refresh(row, ["created_at", "updated_at"])


async def _user_names(session: AsyncSession, rows: list[GeneratedDocument]) -> dict[str, str]:
    """Display names for everyone who created, last saved or finalised these drafts."""
    ids: set[uuid.UUID] = set()
    for r in rows:
        for u in (r.created_by, r.updated_by, r.finalized_by):
            if u:
                ids.add(u)
    if not ids:
        return {}
    res = await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
    return {str(i): n for i, n in res.all()}


def _need(user: User, capability: str) -> None:
    if not can(user, capability):
        raise DocError(403, denied_message(capability), "not_allowed")


async def _full(
    session: AsyncSession, case: Case, user: User, row: GeneratedDocument, doc: Optional[Document] = None, *, with_lint: bool = True
) -> dict:
    await _fresh(session, row)
    doc = doc or store.ir_of(row)
    tpl = await _template_of(session, row)
    # The record is needed for the citation popovers (`sources`) whether or not the findings are wanted.
    record = await _record_for(session, case, user, row)
    lint = _lint(doc, record) if with_lint else None
    return store.serialize_full(
        row, doc, template=tpl, lint=lint, record=record,
        translations=await _translations_of(session, row),
        can_edit=can(user, "create_drafts"), can_finalize=can(user, "finalize_drafts"),
        names=await _user_names(session, [row]),
    )


async def _version(
    session: AsyncSession,
    case: Case,
    row: GeneratedDocument,
    user: User,
    *,
    action: str,
    source: str,
    previous: Optional[dict],
    note: Optional[str] = None,
    meta: Optional[dict] = None,
    skip_if_unchanged: bool = True,
) -> Optional[RecordVersion]:
    v = await record_version(
        session,
        case_id=row.case_id,
        entity_type="legal_doc",
        entity_id=row.id,
        data=store.state_snapshot(row),
        previous=previous,
        action=action,
        actor=user,
        source=source,
        note=note,
        meta=meta,
        skip_if_unchanged=skip_if_unchanged,
    )
    if v is not None:
        row.version = v.version
        row.updated_by = user.id
    return v


def _finding_dicts(findings) -> list[dict]:
    return [f.to_dict() for f in findings]


def _blocking_message(blocking) -> str:
    phs: list[str] = []
    for f in blocking:
        if f.type == "placeholder" and f.text not in phs:
            phs.append(f.text)
    others = [f for f in blocking if f.type != "placeholder"]
    parts = []
    if phs:
        shown = ", ".join(phs[:6]) + (f" and {len(phs) - 6} more" if len(phs) > 6 else "")
        parts.append(f"fill in {shown}")
    if others:
        parts.append(f"fix {len(others)} other item{'s' if len(others) != 1 else ''} (blank lines, empty paragraphs or links to records from another case)")
    return "This draft can't be finalised yet: " + " and ".join(parts) + "."


async def _gate_finalize(
    doc: Document, record: Optional[CaseRecord], spec_key: str, *, acknowledge: list[str], acknowledge_all: bool, require_ack: bool
) -> tuple[list, list]:
    lint = _lint(doc, record, spec_key)
    if lint.blocking:
        raise DocError(
            422, _blocking_message(lint.blocking), "cannot_finalize",
            findings=_finding_dicts(lint.findings), blocking_count=len(lint.blocking),
        )
    review = lint.review
    unacked = [f for f in review if f.id not in set(acknowledge)]
    if require_ack and unacked and not acknowledge_all:
        raise DocError(
            422,
            f"{len(unacked)} item{'s' if len(unacked) != 1 else ''} in this draft need{'s' if len(unacked) == 1 else ''} your check before it can be finalised. {ACK_HINT}",
            "needs_acknowledgement",
            findings=_finding_dicts(review), unacknowledged=[f.id for f in unacked],
        )
    return review, unacked


# ─────────────────────────────── catalogue ───────────────────────────────


@router.get("/api/legal-doc-types")
async def legal_document_types(current_user: User = Depends(get_current_user)):
    """Document types for the 'new draft' picker, and the languages a document can be written in."""
    languages = [
        {
            "code": lg.code,
            "name": lg.name,
            "native_name": lg.native_name,
            "script": lg.script,
            "core": lg.tier == "core",
            "fully_localised": lb.has_localised_sentences(lg.code),
        }
        for lg in langs.LANGUAGES.values()
    ]
    return {"types": doctypes.picker(), "languages": languages, "ai_label": AI_LABEL}


# ─────────────────────────────── list / generate ───────────────────────────────


@router.get("/api/cases/{case_id}/legal-docs")
async def list_legal_documents(
    case_id: uuid.UUID,
    status_filter: Optional[Literal["draft", "finalized"]] = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """AI-drafted and advocate-edited legal documents for a case (newest first)."""
    await verify_case_access(session, case_id, current_user)
    stmt = select(GeneratedDocument).where(GeneratedDocument.case_id == case_id)
    if status_filter:
        stmt = stmt.where(GeneratedDocument.status == status_filter)
    rows = list((await session.execute(stmt.order_by(GeneratedDocument.created_at.desc()))).scalars().all())
    tpl_ids = {r.template_id for r in rows if r.template_id}
    names: dict[uuid.UUID, str] = {}
    if tpl_ids:
        res = await session.execute(select(DocumentTemplate.id, DocumentTemplate.name).where(DocumentTemplate.id.in_(tpl_ids)))
        names = {i: n for i, n in res.all()}
    people = await _user_names(session, rows)
    return [
        store.serialize_summary(r, template_name=names.get(r.template_id) if r.template_id else None, names=people)
        for r in rows
    ]


@router.post("/api/cases/{case_id}/legal-docs/generate", status_code=status.HTTP_201_CREATED)
async def generate_legal_document_draft(
    case_id: uuid.UUID,
    payload: GenerateLegalDocRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Draft a court document from this case's verified facts, parties, court, hearings and confirmed summary."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "create_drafts")

    spec = doctypes.get_spec(payload.doc_type)
    if spec is None:
        raise DocError(400, "That kind of document isn't available. Pick one from the list.", "bad_doc_type")

    tpl: Optional[DocumentTemplate] = None
    template_source = "none"
    if payload.template_id:
        template_source = "chosen"
        tpl = await store.load_template(session, payload.template_id)
        if tpl is None:
            raise DocError(404, "That court format was not found. It may have been deleted.", "template_not_found")
        if tpl.doc_type and tpl.doc_type != spec.key and doctypes.get_spec(tpl.doc_type) is not spec:
            label = doctypes.get_spec(tpl.doc_type).label if doctypes.get_spec(tpl.doc_type) else tpl.doc_type
            raise DocError(400, f"This court format is set up for “{label}”. Choose a format for {spec.label}, or change the format's type first.", "template_mismatch")
        if not spec.court_formatted and spec.kind not in ("notice",):
            raise DocError(400, f"{spec.label} doesn't use a court format.", "template_not_applicable")
    elif not payload.no_template:
        tpl = await store.default_template_for(session, spec.key, case.court)
        if tpl is not None:
            template_source = "default"
    lang = _doc_lang(payload.language, default=(tpl.language if tpl and tpl.language else "en"))

    instructions = _clean_instructions(payload.custom_instructions)
    try:
        record = await load_case_record(
            session, case, user=current_user, brief_id=payload.brief_id,
            custom_instructions=instructions or None,
        )
    except LookupError:
        raise DocError(404, "That summary does not belong to this case.", "brief_not_found")

    if not record.facts and not record.summary:
        any_brief = (await session.execute(select(Brief.id).where(Brief.case_id == case_id).limit(1))).first()
        if any_brief is None:
            raise DocError(400, "Record a consultation summary or verify case facts before generating legal drafts.", "no_record")
        raise DocError(
            400,
            "Please confirm the Case Summary first so CaseSaathi can finalize the structured Case Snapshot before drafting legal documents.",
            "summary_not_confirmed",
        )

    page = page_from_spec(tpl.spec or {}) if tpl is not None else None
    try:
        doc, meta = await generate_document(
            record, spec, lang, instructions=instructions, page=page,
            template_id=str(tpl.id) if tpl else None, deponent_name=(payload.deponent_name or "").strip() or None,
        )
    except GenerationError as exc:
        raise DocError(503, str(exc), "generation_failed")

    meta["instructions"] = instructions
    meta["template_source"] = template_source
    row = GeneratedDocument(
        case_id=case_id,
        brief_id=uuid.UUID(record.brief_id) if record.brief_id else None,
        doc_type=spec.key,
        title=doc.title,
        content="",
        status="draft",
        created_by=current_user.id,
        language=lang,
        template_id=tpl.id if tpl else None,
        version=1,
        generation_meta=meta,
    )
    store.commit_ir(row, doc)
    session.add(row)
    await session.flush()
    await _version(
        session, case, row, current_user, action="created", source="ai", previous=None,
        meta={"language": lang, "template_id": str(tpl.id) if tpl else None, "mode": meta.get("mode"), "template_source": template_source},
    )
    await log_event(
        session, user_id=current_user.id, action="legal_doc_generated", case_id=case_id, request=request,
        details={"generated_doc_id": str(row.id), "doc_type": spec.key, "language": lang,
                 "template_id": str(tpl.id) if tpl else None, "mode": meta.get("mode")},
    )
    await session.commit()
    return await _full(session, case, current_user, row, doc)


# ─────────────────────────────── read / edit ───────────────────────────────


@router.get("/api/cases/{case_id}/legal-docs/{doc_id}")
async def get_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    lint: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The draft as editable blocks (IR), with findings, citations and the exact page spec."""
    case = await verify_case_access(session, case_id, current_user)
    row = await store.load_row(session, case_id, doc_id)
    return await _full(session, case, current_user, row, with_lint=lint)


@router.patch("/api/cases/{case_id}/legal-docs/{doc_id}")
async def edit_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: EditRequest,
    request: Request,
    lint: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Save an edit: replace the whole IR, or apply operations. 409 when `base_version` is stale."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "create_drafts")
    row = await store.load_row(session, case_id, doc_id, lock=True)
    store.ensure_editable(row)
    store.check_base_version(row, payload.base_version)

    doc = store.ir_of(row)
    before = store.state_snapshot(row, doc)
    touched: list[str] = []

    if payload.ir is not None:
        import json

        if len(json.dumps(payload.ir, ensure_ascii=False)) > MAX_IR_BYTES:
            raise DocError(413, "This document is too large to save in one go.", "too_large")
        try:
            new_doc = parse_document(payload.ir)
        except ValidationError:
            raise DocError(422, "The document structure isn't valid, so nothing was saved.", "invalid_ir")
        if not new_doc.blocks:
            raise DocError(422, "A document needs at least one block.", "empty_ir")
        store.flip_composed(doc, new_doc)  # edited "from case record" blocks become the advocate's own text
        old_ids = {b.id: b.model_dump() for b in doc.blocks}
        touched = [b.id for b in new_doc.blocks if old_ids.get(b.id) != b.model_dump()]
        new_doc.doc_type = row.doc_type
        doc = new_doc
    if payload.ops:
        record = None
        if any(o.op == "set_fields" for o in payload.ops):
            record = await _record_for(session, case, current_user, row, localised=True)
        touched = store.apply_ops(doc, payload.ops, record)

    if payload.title is not None:
        t = payload.title.strip()
        if not t:
            raise DocError(422, "The title cannot be empty.", "empty_title")
        row.title = t
    if payload.template_id is not None or payload.clear_template:
        if payload.clear_template:
            row.template_id = None
        else:
            tpl = await store.load_template(session, payload.template_id)
            if tpl is None:
                raise DocError(404, "That court format was not found.", "template_not_found")
            row.template_id = tpl.id
            doc.page = page_from_spec(tpl.spec or {})
        note_extra = "Court format changed"
    else:
        note_extra = None

    store.commit_ir(row, doc)
    note = (payload.note or "").strip() or note_extra
    v = await _version(
        session, case, row, current_user, action="edited", source=payload.source, previous=before, note=note,
        meta={"blocks": touched[:50]} if touched else None,
    )
    if v is not None:
        await log_event(
            session, user_id=current_user.id, action="legal_doc_updated", case_id=case_id, request=request,
            details={"generated_doc_id": str(row.id), "status": row.status, "source": payload.source, "version": row.version},
        )
    await session.commit()
    out = await _full(session, case, current_user, row, doc, with_lint=lint)
    out["changed_block_ids"] = touched
    out["unchanged"] = v is None
    return out


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/revise")
async def revise_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: ReviseRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Suggest a rewrite of a selection or of whole paragraphs. Nothing is saved: show it against the
    original; Accept sends `apply` back through PATCH (ops, source selection_edit)."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "create_drafts")
    row = await store.load_row(session, case_id, doc_id)
    store.ensure_editable(row)
    if payload.base_version is not None:
        store.check_base_version(row, payload.base_version)
    doc = store.ir_of(row)
    record = await _record_for(session, case, current_user, row)
    return await revise_document(
        doc, record,
        block_ids=payload.block_ids,
        selection=payload.selection.model_dump() if payload.selection else None,
        instruction=payload.instruction,
        action=payload.action,
        target_language=payload.target_language,
        replace_with=payload.replace_with,
        base_version=int(row.version or 1),
        instructions_on_file=((row.generation_meta or {}).get("instructions") or ""),
    )


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/translate", status_code=status.HTTP_201_CREATED)
async def translate_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: TranslateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """A translated copy (a new draft linked to this one). The original is untouched."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "create_drafts")
    row = await store.load_row(session, case_id, doc_id)
    target = _doc_lang(payload.target_language, default="")
    if not target:
        raise DocError(422, "Choose the language to translate into.", "no_target_language")
    doc = store.ir_of(row)
    if target == (doc.language or row.language):
        raise DocError(400, "The draft is already in that language.", "same_language")
    record = await _record_for(session, case, current_user, row)
    locale_map = await build_locale_map(record, target)
    source_record = await _record_for(session, case, current_user, row, localised=True)
    new_doc, ok, warnings = await translate_document(doc, apply_locale(record, locale_map), target, source_record)

    lname = langs.english_name(target)
    title = (payload.title or "").strip() or f"{row.title} ({lname})"
    new_doc.title = title
    new_row = GeneratedDocument(
        case_id=case_id,
        brief_id=row.brief_id,
        doc_type=row.doc_type,
        title=title,
        content="",
        status="draft",
        created_by=current_user.id,
        language=target,
        template_id=row.template_id,
        version=1,
        translated_from_id=row.id,
        generation_meta={**(row.generation_meta or {}), "translated_from": str(row.id), "warnings": warnings,
                         "generated_at": _now().isoformat(), "locale_map": locale_map, "locale_lang": target},
    )
    store.commit_ir(new_row, new_doc)
    session.add(new_row)
    await session.flush()
    await _version(
        session, case, new_row, current_user, action="translated", source="ai", previous=None,
        note=f"Translated from {langs.english_name(doc.language)} to {lname}",
        meta={"translated_from_id": str(row.id), "from_language": doc.language, "to_language": target},
    )
    await log_event(
        session, user_id=current_user.id, action="legal_doc_generated", case_id=case_id, request=request,
        details={"generated_doc_id": str(new_row.id), "doc_type": row.doc_type, "language": target,
                 "translated_from": str(row.id)},
    )
    await session.commit()
    out = await _full(session, case, current_user, new_row, new_doc)
    out["translated"] = ok
    out["warnings"] = warnings
    return out


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/finalize")
async def finalize_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: FinalizeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Mark the draft final. Needs an advocate. Blocked by open placeholders, blanks and empty paragraphs;
    every other finding must be acknowledged (acknowledge ids, or acknowledge_all)."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "finalize_drafts")
    row = await store.load_row(session, case_id, doc_id, lock=True)
    if row.status == "finalized":
        return await _full(session, case, current_user, row)
    if payload.base_version is not None:
        store.check_base_version(row, payload.base_version)
    doc = store.ir_of(row)
    record = await _record_for(session, case, current_user, row)
    review, unacked = await _gate_finalize(
        doc, record, row.doc_type, acknowledge=payload.acknowledge, acknowledge_all=payload.acknowledge_all, require_ack=True
    )
    before = store.state_snapshot(row, doc)
    row.status = "finalized"
    row.finalized_by = current_user.id
    row.finalized_at = _now()
    meta = dict(row.generation_meta or {})
    meta["finalize"] = {"review_items": len(review), "acknowledged": [f.id for f in review], "by": str(current_user.id), "at": row.finalized_at.isoformat()}
    row.generation_meta = meta
    store.commit_ir(row, doc)
    await _version(
        session, case, row, current_user, action="finalized", source="manual", previous=before,
        note=(payload.note or "").strip() or None, meta={"review_items": len(review)}, skip_if_unchanged=False,
    )
    await log_event(
        session, user_id=current_user.id, action="legal_doc_finalized", case_id=case_id, request=request,
        details={"generated_doc_id": str(row.id), "status": "finalized", "version": row.version, "review_items": len(review)},
    )
    await session.commit()
    return await _full(session, case, current_user, row, doc)


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/reopen")
async def reopen_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: ReopenRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Make a finalised document editable again (a new version is written)."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "finalize_drafts")
    row = await store.load_row(session, case_id, doc_id, lock=True)
    if row.status != "finalized":
        return await _full(session, case, current_user, row)
    if payload.base_version is not None:
        store.check_base_version(row, payload.base_version)
    doc = store.ir_of(row)
    before = store.state_snapshot(row, doc)
    row.status = "draft"
    row.finalized_by = None
    row.finalized_at = None
    store.commit_ir(row, doc)
    await _version(
        session, case, row, current_user, action="reopened", source="manual", previous=before,
        note=(payload.note or "").strip() or None, skip_if_unchanged=False,
    )
    await log_event(
        session, user_id=current_user.id, action="legal_doc_updated", case_id=case_id, request=request,
        details={"generated_doc_id": str(row.id), "status": "draft", "reopened": True, "version": row.version},
    )
    await session.commit()
    return await _full(session, case, current_user, row, doc)


async def _restore(
    session: AsyncSession, case: Case, row: GeneratedDocument, user: User, target: RecordVersion, note: Optional[str]
) -> RecordVersion:
    data = target.data or {}
    if data.get("ir"):
        try:
            doc = parse_document(data["ir"])
        except ValidationError:
            raise DocError(422, "That version can't be opened any more.", "version_unreadable")
    elif data.get("content"):
        doc = ir_from_text(
            data.get("content") or "", data.get("doc_type") or row.doc_type, data.get("title") or row.title,
            data.get("language") or row.language or "en",
        )
    else:
        raise DocError(400, "That version has nothing to restore.", "empty_version")
    before = store.state_snapshot(row)
    if data.get("title"):
        row.title = str(data["title"])
    if data.get("language"):
        row.language = str(data["language"])
    tid = data.get("template_id")
    row.template_id = None
    if tid:
        try:
            if await store.load_template(session, uuid.UUID(str(tid))) is not None:
                row.template_id = uuid.UUID(str(tid))
        except ValueError:
            pass
    row.status = "draft"
    row.finalized_by = None
    row.finalized_at = None
    doc.doc_type = row.doc_type
    store.commit_ir(row, doc)
    v = await _version(
        session, case, row, user, action="restored", source="restore", previous=before, note=note,
        meta={"restored_from_version": target.version}, skip_if_unchanged=False,
    )
    assert v is not None
    return v


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/restore")
async def restore_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: RestoreRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Bring an earlier version back as a NEW version (history is never rewritten). Restored drafts are drafts."""
    case = await verify_case_access(session, case_id, current_user)
    _need(current_user, "create_drafts")
    row = await store.load_row(session, case_id, doc_id, lock=True)
    if payload.base_version is not None:
        store.check_base_version(row, payload.base_version)
    target = (
        await session.execute(
            select(RecordVersion).where(
                RecordVersion.case_id == case_id,
                RecordVersion.entity_type == "legal_doc",
                RecordVersion.entity_id == doc_id,
                RecordVersion.version == payload.version,
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise DocError(404, "That version was not found.", "version_not_found")
    if payload.version == int(row.version or 1) and row.status != "finalized":
        raise DocError(409, "This is already the current version. Nothing to restore.", "already_current")
    await _restore(session, case, row, current_user, target, (payload.note or "").strip() or None)
    await log_event(
        session, user_id=current_user.id, action="legal_doc_updated", case_id=case_id, request=request,
        details={"generated_doc_id": str(row.id), "status": row.status, "restored_from_version": payload.version, "version": row.version},
    )
    await session.commit()
    return await _full(session, case, current_user, row)


@router.get("/api/cases/{case_id}/legal-docs/{doc_id}/lint")
async def lint_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    case = await verify_case_access(session, case_id, current_user)
    row = await store.load_row(session, case_id, doc_id)
    doc = store.ir_of(row)
    record = await _record_for(session, case, current_user, row)
    return {**_lint(doc, record, row.doc_type).to_dict(), "version": int(row.version or 1)}


@router.post("/api/cases/{case_id}/legal-docs/{doc_id}/lint")
async def lint_unsaved_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    payload: LintRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Findings for unsaved editor content (send the IR), so the editor can highlight while typing."""
    case = await verify_case_access(session, case_id, current_user)
    row = await store.load_row(session, case_id, doc_id)
    if payload.ir is not None:
        try:
            doc = parse_document(payload.ir)
        except ValidationError:
            raise DocError(422, "The document structure isn't valid.", "invalid_ir")
    else:
        doc = store.ir_of(row)
    record = await _record_for(session, case, current_user, row)
    return {**_lint(doc, record, row.doc_type).to_dict(), "version": int(row.version or 1)}


# ─────────────────────────────── preview / export ───────────────────────────────


async def _bytes_for(session: AsyncSession, row: GeneratedDocument, fmt: str) -> tuple[bytes, str, str]:
    """(payload, media_type, extension)"""
    doc = store.ir_of(row)
    tpl = await _template_of(session, row)
    draft = row.status != "finalized"
    try:
        if fmt == "pdf":
            return await store.pdf_bytes(row, doc, tpl), "application/pdf", "pdf"
        if fmt == "docx":
            return (
                await store.docx_bytes(row, doc, tpl),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "docx",
            )
    except ConversionError as exc:
        raise DocError(503, str(exc), "render_failed")
    if fmt == "txt":
        return render_plain_text(doc, draft=draft).encode("utf-8"), "text/plain; charset=utf-8", "txt"
    html_text = render_html(doc, draft=draft)
    if fmt == "doc":
        return html_text.encode("utf-8"), "application/msword; charset=utf-8", "doc"
    return html_text.encode("utf-8"), "text/html; charset=utf-8", "html"


def _doc_headers(row: GeneratedDocument, disposition: str) -> dict:
    return {
        "Content-Disposition": disposition,
        "X-Document-Version": str(int(row.version or 1)),
        "X-Document-Status": row.status,
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }


@router.get("/api/cases/{case_id}/legal-docs/{doc_id}/preview.pdf")
async def preview_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The saved draft exactly as it prints: the same file the PDF export returns. Inline."""
    await verify_case_access(session, case_id, current_user)
    row = await store.load_row(session, case_id, doc_id)
    data, media, ext = await _bytes_for(session, row, "pdf")
    return Response(content=data, media_type=media, headers=_doc_headers(row, store.content_disposition(row.title, ext, inline=True)))


async def _export(
    session: AsyncSession, request: Request, user: User, row: GeneratedDocument, fmt: str
) -> Response:
    data, media, ext = await _bytes_for(session, row, fmt)
    await log_event(
        session, user_id=user.id, action="legal_doc_exported", case_id=row.case_id, request=request,
        details={"generated_doc_id": str(row.id), "format": fmt, "version": int(row.version or 1)},
    )
    await session.commit()
    return Response(content=data, media_type=media, headers=_doc_headers(row, store.content_disposition(row.title, ext)))


ExportFormat = Literal["docx", "pdf", "txt", "html", "doc"]


@router.get("/api/cases/{case_id}/legal-docs/{doc_id}/export")
async def export_case_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    request: Request,
    format: ExportFormat = Query(default="docx"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Download as Word (docx), PDF, plain text or HTML. Word and PDF come from the same rendering."""
    await verify_case_access(session, case_id, current_user)
    _need(current_user, "export_drafts")
    row = await store.load_row(session, case_id, doc_id)
    return await _export(session, request, current_user, row, format)


# ─────────────────────────────── legacy routes (id only) ───────────────────────────────


@router.get("/api/legal-docs/{doc_id}/export")
async def export_legal_document(
    doc_id: uuid.UUID,
    request: Request,
    format: ExportFormat = Query(default="pdf"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Legacy export route: PDF (default), Word, plain text or HTML."""
    row = await store.load_row_any_case(session, doc_id)
    await verify_case_access(session, row.case_id, current_user)
    _need(current_user, "export_drafts")
    return await _export(session, request, current_user, row, format)


@router.patch("/api/legal-docs/{doc_id}")
async def update_legal_document_draft(
    doc_id: uuid.UUID,
    payload: UpdateLegalDocRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Legacy: edit title/plain text, or mark final. The new editor uses PATCH /api/cases/{case_id}/legal-docs/{doc_id}."""
    row = await store.load_row_any_case(session, doc_id, lock=True)
    case = await verify_case_access(session, row.case_id, current_user)
    if payload.title is not None or payload.content is not None:
        _need(current_user, "create_drafts")
    if payload.base_version is not None:
        store.check_base_version(row, payload.base_version)

    doc = store.ir_of(row)
    before = store.state_snapshot(row, doc)
    action = "edited"
    note: Optional[str] = None
    audit_action = "legal_doc_updated"

    if payload.status == "draft" and row.status == "finalized":
        _need(current_user, "finalize_drafts")
        row.status = "draft"
        row.finalized_by = None
        row.finalized_at = None
        action = "reopened"
    if (payload.title is not None or payload.content is not None) and row.status == "finalized":
        store.ensure_editable(row)

    if payload.title is not None:
        cleaned = payload.title.strip()
        if not cleaned:
            raise DocError(400, "Document title cannot be empty", "empty_title")
        row.title = cleaned
    if payload.content is not None:
        cleaned_content = payload.content.strip()
        if not cleaned_content:
            raise DocError(400, "Document content cannot be empty", "empty_content")
        if cleaned_content != (row.content or "").strip():
            doc = ir_from_text(
                cleaned_content, row.doc_type, row.title, row.language or doc.language,
                page=doc.page, template_id=str(row.template_id) if row.template_id else None, fields=doc.fields,
                meta={k: v for k, v in doc.meta.items() if k not in ("legacy", "from_text")},
            )
    if payload.status == "finalized" and row.status != "finalized":
        _need(current_user, "finalize_drafts")
        record = await _record_for(session, case, current_user, row)
        review, unacked = await _gate_finalize(doc, record, row.doc_type, acknowledge=[], acknowledge_all=True, require_ack=False)
        row.status = "finalized"
        row.finalized_by = current_user.id
        row.finalized_at = _now()
        meta = dict(row.generation_meta or {})
        meta["finalize"] = {"review_items": len(review), "acknowledged": [], "unacknowledged": [f.id for f in unacked], "by": str(current_user.id), "at": row.finalized_at.isoformat()}
        row.generation_meta = meta
        action = "finalized"
        audit_action = "legal_doc_finalized"

    store.commit_ir(row, doc)
    v = await _version(
        session, case, row, current_user, action=action, source="manual", previous=before, note=note,
        skip_if_unchanged=(action == "edited"),
    )
    if v is not None or action != "edited":
        await log_event(
            session, user_id=current_user.id, action=audit_action, case_id=row.case_id, request=request,
            details={"generated_doc_id": str(row.id), "status": row.status, "version": row.version},
        )
    await session.commit()
    await _fresh(session, row)
    return store.serialize_summary(row, names=await _user_names(session, [row]))


async def _delete(session: AsyncSession, request: Request, user: User, row: GeneratedDocument) -> dict:
    await verify_case_access(session, row.case_id, user)
    _need(user, "create_drafts")
    case_id, doc_type, doc_id = row.case_id, row.doc_type, row.id
    await log_event(
        session, user_id=user.id, action="legal_doc_deleted", case_id=case_id, request=request,
        details={"generated_doc_id": str(doc_id), "doc_type": doc_type, "title": row.title},
    )
    store.purge_renders(row)
    await session.delete(row)
    await session.commit()
    return {"deleted": True, "id": str(doc_id)}


@router.delete("/api/legal-docs/{doc_id}")
async def delete_legal_document_draft(
    doc_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Delete a generated legal document draft."""
    row = await store.load_row_any_case(session, doc_id)
    return await _delete(session, request, current_user, row)


@router.delete("/api/cases/{case_id}/legal-docs/{doc_id}")
async def delete_case_legal_document(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    await verify_case_access(session, case_id, current_user)
    row = await store.load_row(session, case_id, doc_id)
    return await _delete(session, request, current_user, row)


# ─────────────────────────────── history integration ───────────────────────────────


def _register_history_restorer() -> None:
    """Let the generic history screen restore a draft too (same logic as the dedicated route)."""
    try:
        from routers import history
    except Exception:  # history router unavailable: the dedicated restore route still works
        return

    async def _restore_for_history(session, case, entity_id, target, user, note):
        from fastapi import HTTPException

        try:
            row = await store.load_row(session, case.id, entity_id, lock=True)
            if int(target.version) == int(row.version or 1) and row.status != "finalized":
                raise DocError(409, "This is already the current version. Nothing to restore.", "already_current")
            v = await _restore(session, case, row, user, target, note)
        except DocError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
        await session.flush()
        await _fresh(session, row)
        return history.RestoreOutcome(row, v, store.serialize_summary(row, names=await _user_names(session, [row])), f"Restored version {target.version}.", {})

    try:
        history.register_restorer("legal_doc", _restore_for_history)
    except Exception:
        pass


_register_history_restorer()
