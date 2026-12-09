"""
Storage-facing helpers for generated documents: IR <-> row, the state snapshot written to
version history, edit operations, rendering with an on-disk cache, and serialisation.

Routers stay thin; everything about "what a draft is" lives here and in the IR modules.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import quote

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from config import settings
from models import DocumentTemplate, GeneratedDocument

from . import pdf as pdfmod
from .compose import recompose
from .doctypes import get_spec
from .ir import (
    AI_LABEL,
    PAGE_SIZES_MM,
    Block,
    Document,
    PageSpec,
    block_text,
    clone_with_new_ids,
    container_block,
    container_text,
    document_text,
    find_container,
    new_id,
    parse_document,
    renumber,
    replace_range,
    set_container_text,
)
from .legacy import ir_from_text
from .lint import LintResult, lint_document
from .record import CaseRecord, source_map_for

_BLOCK_ADAPTER = TypeAdapter(Block)

STATE_VERSION = 1
FONT_STACK = (
    '"Times New Roman", "Liberation Serif", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Telugu", '
    '"Noto Serif Tamil", "Noto Serif Kannada", "Noto Serif Malayalam", "Noto Serif Gujarati", '
    '"Noto Serif Bengali", "Noto Serif Gurmukhi", "Noto Sans Oriya", "Noto Naskh Arabic", '
    '"Noto Sans Meetei Mayek", "Noto Sans Ol Chiki", serif'
)


class DocError(Exception):
    """A user-facing problem. `detail` is plain language; extra keys travel in the JSON body."""

    def __init__(self, status: int, detail: str, code: str = "error", **extra: Any):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.code = code
        self.extra = extra

    def body(self) -> dict:
        return {"detail": self.detail, "code": self.code, **self.extra}


def doc_route_class():
    """APIRoute subclass that turns DocError (and revise errors) into plain JSON {detail, code, ...}."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from fastapi.routing import APIRoute

    class DocRoute(APIRoute):
        def get_route_handler(self):
            original = super().get_route_handler()

            async def handler(request: Request):
                try:
                    return await original(request)
                except DocError as exc:
                    return JSONResponse(exc.body(), status_code=exc.status)
                except ValueError as exc:  # ReviseError / TemplateError carry .code/.status when they want to
                    code = getattr(exc, "code", None)
                    st = getattr(exc, "status", None)
                    if code is None or st is None:
                        raise
                    return JSONResponse({"detail": str(exc), "code": code}, status_code=st)

            return handler

    return DocRoute


# ─────────────────────────────── row <-> IR ───────────────────────────────


def to_json(doc: Document) -> dict:
    return doc.model_dump(mode="json")


def ir_of(row: GeneratedDocument) -> Document:
    """The IR for a row; legacy plain-text drafts are converted (not persisted until edited)."""
    if row.ir:
        try:
            doc = parse_document(row.ir)
            doc.title = row.title or doc.title
            return doc
        except ValidationError:
            pass
    meta = {"legacy": True}
    return ir_from_text(row.content or "", row.doc_type, row.title, row.language or "en", meta=meta,
                        template_id=str(row.template_id) if row.template_id else None)


def placeholders_of(doc: Document) -> list[str]:
    return lint_document(doc, None).placeholders()


def commit_ir(row: GeneratedDocument, doc: Document) -> None:
    """Make the row reflect `doc` (IR, plain-text content, open placeholders, language)."""
    renumber(doc)
    doc.title = row.title or doc.title
    doc.template_id = str(row.template_id) if row.template_id else None
    row.ir = to_json(doc)
    row.content = document_text(doc) or row.content or ""
    row.missing_placeholders = placeholders_of(doc)
    row.language = doc.language or row.language or "en"


def state_snapshot(row: GeneratedDocument, doc: Optional[Document] = None) -> dict:
    """What a version row stores: enough to restore the draft exactly."""
    doc = doc or ir_of(row)
    return {
        "title": row.title,
        "doc_type": row.doc_type,
        "status": row.status,
        "language": row.language or doc.language,
        "template_id": str(row.template_id) if row.template_id else None,
        "content": row.content,
        "missing_placeholders": list(row.missing_placeholders or []),
        "ir": to_json(doc),
    }


async def load_row(session: AsyncSession, case_id: uuid.UUID, doc_id: uuid.UUID, *, lock: bool = False) -> GeneratedDocument:
    """The draft, only if it belongs to `case_id` (a draft of another case is simply not found)."""
    if lock:
        from services.versioning import lock_entity

        await lock_entity(session, "legal_doc", doc_id)
    stmt = (
        select(GeneratedDocument)
        .options(undefer(GeneratedDocument.ir))
        .where(GeneratedDocument.id == doc_id, GeneratedDocument.case_id == case_id)
    )
    if lock:
        stmt = stmt.execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise DocError(404, "That document was not found in this case.", "not_found")
    return row


async def load_row_any_case(session: AsyncSession, doc_id: uuid.UUID, *, lock: bool = False) -> GeneratedDocument:
    if lock:
        from services.versioning import lock_entity

        await lock_entity(session, "legal_doc", doc_id)
    stmt = select(GeneratedDocument).options(undefer(GeneratedDocument.ir)).where(GeneratedDocument.id == doc_id)
    if lock:
        stmt = stmt.execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise DocError(404, "Generated document not found", "not_found")
    return row


async def load_template(session: AsyncSession, template_id: Optional[uuid.UUID]) -> Optional[DocumentTemplate]:
    if not template_id:
        return None
    return (await session.execute(select(DocumentTemplate).where(DocumentTemplate.id == template_id))).scalar_one_or_none()


def court_matches(default_court: Optional[str], case_court: Optional[str]) -> bool:
    """A default set for "Pune Civil Court" applies to "Pune Civil Court, 3rd Joint Civil Judge Senior Division"."""
    dc = " ".join((default_court or "").lower().split())
    cc = " ".join((case_court or "").lower().split())
    return bool(dc and cc and dc in cc)


async def default_template_for(session: AsyncSession, doc_type: str, case_court: Optional[str]) -> Optional[DocumentTemplate]:
    """The firm's default court format for this document type: the one set for this court (longest match
    wins), else the one set for the type without a court. Only formats that are ready are used."""
    spec = get_spec(doc_type)
    if spec is None or not (spec.court_formatted or spec.kind in ("notice",)):
        return None
    rows = (
        await session.execute(
            select(DocumentTemplate).where(DocumentTemplate.is_default.is_(True), DocumentTemplate.status == "ready")
        )
    ).scalars().all()
    mine = [t for t in rows if t.doc_type and get_spec(t.doc_type) is spec]
    by_court = [t for t in mine if t.default_court and court_matches(t.default_court, case_court)]
    if by_court:
        return max(by_court, key=lambda t: len(t.default_court or ""))
    return next((t for t in mine if not t.default_court), None)


def template_path(tpl: DocumentTemplate) -> Path:
    return Path(settings.STORAGE_PATH) / tpl.file_path


def read_template_bytes(tpl: Optional[DocumentTemplate]) -> Optional[bytes]:
    if tpl is None:
        return None
    try:
        return template_path(tpl).read_bytes()
    except OSError:
        return None


def check_base_version(row: GeneratedDocument, base_version: Optional[int]) -> None:
    if base_version is None:
        raise DocError(422, "Send the version you are editing (base_version) so changes are never overwritten.", "base_version_required")
    if int(base_version) != int(row.version or 1):
        raise DocError(
            409,
            "This document was changed by someone else (or in another window) after you opened it. Reload to see the latest version, then repeat your change.",
            "stale_version",
            current_version=int(row.version or 1),
            your_version=int(base_version),
        )


def ensure_editable(row: GeneratedDocument) -> None:
    if row.status == "finalized":
        raise DocError(409, "This document is finalised. Reopen it to make changes.", "finalized", current_version=int(row.version or 1))


# ─────────────────────────────── edit operations ───────────────────────────────


class Op(BaseModel):
    op: Literal["set_text", "replace_range", "replace_block", "insert_after", "delete_block", "move_block", "set_fields", "set_page"]
    id: Optional[str] = None
    text: Optional[str] = None
    start: Optional[int] = None
    end: Optional[int] = None
    expect: Optional[str] = None
    block: Optional[dict] = None
    after_id: Optional[str] = None
    fields: Optional[dict[str, str]] = None
    page: Optional[dict] = None


def _owner(doc: Document, container_id: str) -> Any:
    return container_block(doc, container_id)


def _text_changed(op_id: str) -> DocError:
    return DocError(409, "That passage has changed since the suggestion was made. Select it again.", "text_changed", block_id=op_id)


def apply_ops(doc: Document, ops: list[Op], record: Optional[CaseRecord] = None) -> list[str]:
    """Apply edit operations in order. Returns the ids of blocks touched. Raises DocError."""
    touched: list[str] = []

    def touch(i: Optional[str]) -> None:
        if i and i not in touched:
            touched.append(i)

    for op in ops:
        kind = op.op
        if kind in ("set_text", "replace_range"):
            c = find_container(doc, op.id or "")
            if c is None:
                b = doc.block(op.id or "")
                if b is not None and b.type in ("heading", "para", "numbered_para", "verification"):
                    c = b
            if c is None:
                raise DocError(404, "That part of the document no longer exists. Reload and try again.", "block_not_found", block_id=op.id)
            current = container_text(c)
            if kind == "set_text":
                if op.text is None:
                    raise DocError(422, "No text was given.", "bad_op")
                if op.expect is not None and op.expect != current:
                    raise _text_changed(op.id or "")
                set_container_text(c, op.text)
            else:
                if op.start is None or op.end is None or op.text is None:
                    raise DocError(422, "A range edit needs start, end and text.", "bad_op")
                s, e = int(op.start), int(op.end)
                if not (0 <= s <= e <= len(current)):
                    raise DocError(409, "That passage has changed. Select it again.", "text_changed", block_id=op.id)
                if op.expect is not None and current[s:e] != op.expect:
                    raise _text_changed(op.id or "")
                c.runs = replace_range(c.runs, s, e, op.text)
            owner = _owner(doc, c.id) or c
            if getattr(owner, "composed", False):
                owner.composed = False
            touch(owner.id)
        elif kind == "replace_block":
            data = op.block or {}
            bid = op.id or data.get("id")
            idx = next((i for i, b in enumerate(doc.blocks) if b.id == bid), None)
            if idx is None:
                raise DocError(404, "That block no longer exists. Reload and try again.", "block_not_found", block_id=bid)
            data = {**data, "id": bid}
            try:
                new = _BLOCK_ADAPTER.validate_python(data)
            except ValidationError:
                raise DocError(422, "That change isn't a valid part of a court document.", "invalid_block")
            if new.model_dump() != doc.blocks[idx].model_dump():
                new.composed = False
            doc.blocks[idx] = new
            touch(new.id)
        elif kind == "insert_after":
            data = dict(op.block or {})
            data.pop("id", None)
            try:
                new = _BLOCK_ADAPTER.validate_python(data)
            except ValidationError:
                raise DocError(422, "That isn't a valid part of a court document.", "invalid_block")
            new = clone_with_new_ids(new)
            new.composed = False
            if op.after_id:
                idx = next((i for i, b in enumerate(doc.blocks) if b.id == op.after_id), None)
                if idx is None:
                    raise DocError(404, "The place to insert after no longer exists. Reload and try again.", "block_not_found", block_id=op.after_id)
                doc.blocks.insert(idx + 1, new)
            else:
                doc.blocks.append(new)
            touch(new.id)
        elif kind == "delete_block":
            idx = next((i for i, b in enumerate(doc.blocks) if b.id == op.id), None)
            if idx is None:
                raise DocError(404, "That block no longer exists. Reload and try again.", "block_not_found", block_id=op.id)
            if len(doc.blocks) <= 1:
                raise DocError(422, "A document needs at least one block.", "last_block")
            doc.blocks.pop(idx)
            touch(op.id)
        elif kind == "move_block":
            idx = next((i for i, b in enumerate(doc.blocks) if b.id == op.id), None)
            if idx is None:
                raise DocError(404, "That block no longer exists. Reload and try again.", "block_not_found", block_id=op.id)
            blk = doc.blocks.pop(idx)
            if op.after_id:
                j = next((i for i, b in enumerate(doc.blocks) if b.id == op.after_id), None)
                if j is None:
                    doc.blocks.insert(idx, blk)
                    raise DocError(404, "The place to move to no longer exists. Reload and try again.", "block_not_found", block_id=op.after_id)
                doc.blocks.insert(j + 1, blk)
            else:
                doc.blocks.insert(0, blk)
            touch(blk.id)
        elif kind == "set_fields":
            for k, v in (op.fields or {}).items():
                key = str(k).strip()[:60]
                if not key:
                    continue
                doc.fields[key] = str(v)[:500]
            for bid in recompose(doc, record):
                touch(bid)
        elif kind == "set_page":
            try:
                merged = {**doc.page.model_dump(mode="json"), **{k: v for k, v in (op.page or {}).items() if k != "margins_mm"}}
                if isinstance((op.page or {}).get("margins_mm"), dict):
                    merged["margins_mm"] = {**doc.page.margins_mm.model_dump(), **op.page["margins_mm"]}
                doc.page = PageSpec.model_validate(merged)
            except ValidationError:
                raise DocError(422, "That page setting isn't valid (font size 6-28 pt, line spacing 0.8-3.0).", "invalid_page")
    renumber(doc)
    return touched


_CONTENT_IGNORED = {"composed", "number"}


def _norm(value: Any) -> Any:
    """Comparable form of a block: runs collapse to their text (how a run is split is not an edit)."""
    if isinstance(value, dict):
        return {
            k: ("".join(str(r.get("text", "")) for r in v) if k == "runs" and isinstance(v, list) else _norm(v))
            for k, v in value.items()
            if k not in _CONTENT_IGNORED
        }
    if isinstance(value, list):
        return [_norm(x) for x in value]
    return value


def _content_dump(block: Any) -> Any:
    return _norm(block.model_dump())


def flip_composed(old: Document, new: Document) -> list[str]:
    """Server-side rule for a full-IR save: a block the client still marks `composed` but whose content
    differs from the stored one (or that did not exist) is the advocate's text now, so later
    re-composition must never overwrite it. Renumbering alone does not count. Returns the flipped ids."""
    old_by = {b.id: b for b in old.blocks}
    flipped: list[str] = []
    for b in new.blocks:
        if not getattr(b, "composed", False):
            continue
        o = old_by.get(b.id)
        if o is None or _content_dump(o) != _content_dump(b):
            b.composed = False
            flipped.append(b.id)
    return flipped


# ─────────────────────────────── page spec for the editor ───────────────────────────────


def page_css(page: PageSpec) -> dict:
    w, h = PAGE_SIZES_MM.get(page.size, PAGE_SIZES_MM["A4"])
    m = page.margins_mm
    return {
        "size": page.size,
        "width_mm": w,
        "height_mm": h,
        "margins_mm": {"top": m.top_mm, "bottom": m.bottom_mm, "left": m.left_mm, "right": m.right_mm},
        "content_width_mm": round(w - m.left_mm - m.right_mm, 2),
        "content_height_mm": round(h - m.top_mm - m.bottom_mm, 2),
        "font_family": page.font_family,
        "font_stack": FONT_STACK,
        "font_size_pt": page.font_size_pt,
        "line_height": page.line_spacing,
        "paragraph_spacing_pt": page.paragraph_spacing_pt,
        "text_align": page.align,
        "numbered_para_hanging_indent_mm": 12.7,
        "page_numbers": page.page_numbers,
        "footer_font_size_pt": 9,
    }


# ─────────────────────────────── rendering ───────────────────────────────


def _tpl_stamp(tpl: Optional[DocumentTemplate]) -> str:
    if tpl is None:
        return "none"
    return f"{tpl.id}:{tpl.sha256 or ''}:{tpl.updated_at.isoformat() if tpl.updated_at else ''}"


def render_stamp(row: GeneratedDocument, tpl: Optional[DocumentTemplate]) -> str:
    return pdfmod.cache_key("legal", row.id, row.version, row.status == "finalized", _tpl_stamp(tpl))


def _namespace(row: GeneratedDocument) -> str:
    return f"legal/{row.case_id}"


def _build_docx(doc: Document, row: GeneratedDocument, tpl: Optional[DocumentTemplate]) -> bytes:
    from . import render_docx

    draft = row.status != "finalized"
    tpl_bytes = read_template_bytes(tpl)
    return render_docx.render(
        doc,
        draft=draft,
        template_bytes=tpl_bytes,
        spec=(tpl.spec if tpl else None),
        is_pdf_template=bool(tpl and tpl.source_format == "pdf"),
    )


async def docx_bytes(row: GeneratedDocument, doc: Document, tpl: Optional[DocumentTemplate]) -> bytes:
    key = f"{row.id}_{render_stamp(row, tpl)}"
    path = pdfmod.cached_path(_namespace(row), key, "docx")
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    data = await asyncio.to_thread(_build_docx, doc, row, tpl)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data


async def pdf_bytes(row: GeneratedDocument, doc: Document, tpl: Optional[DocumentTemplate]) -> bytes:
    key = f"{row.id}_{render_stamp(row, tpl)}"
    path = pdfmod.cached_path(_namespace(row), key, "pdf")
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    data = await docx_bytes(row, doc, tpl)
    out = await pdfmod.convert_to_pdf(data)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(out)
    tmp.replace(path)
    return out


def purge_renders(row: GeneratedDocument) -> None:
    d = pdfmod.cache_dir() / _namespace(row)
    if d.is_dir():
        for p in d.glob(f"{row.id}_*"):
            try:
                p.unlink()
            except OSError:
                pass


def content_disposition(title: str, ext: str, *, inline: bool = False) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:60]
    ascii_name = f"{slug or 'legal_draft'}.{ext}"
    full = re.sub(r"[\\/:*?\"<>|\r\n]+", "_", title).strip()[:80] or "legal_draft"
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(full + '.' + ext)}"


# ─────────────────────────────── serialisation ───────────────────────────────


def serialize_summary(row: GeneratedDocument, *, template_name: Optional[str] = None, names: Optional[dict] = None) -> dict:
    """List item and legacy response shape (no IR). `names` maps user id (str) -> display name."""
    spec = get_spec(row.doc_type)
    names = names or {}
    updated_by = row.updated_by or row.created_by  # drafts saved before the column existed: the creator
    return {
        "id": str(row.id),
        "case_id": str(row.case_id),
        "brief_id": str(row.brief_id) if row.brief_id else None,
        "doc_type": row.doc_type,
        "doc_type_label": spec.label if spec else row.doc_type.replace("_", " ").title(),
        "title": row.title,
        "content": row.content,
        "missing_placeholders": row.missing_placeholders or [],
        "status": row.status,
        "language": row.language or "en",
        "version": int(row.version or 1),
        "template_id": str(row.template_id) if row.template_id else None,
        "template_name": template_name,
        "translated_from_id": str(row.translated_from_id) if row.translated_from_id else None,
        "created_by": str(row.created_by),
        "created_by_name": names.get(str(row.created_by)),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_by": str(updated_by) if updated_by else None,
        "updated_by_name": names.get(str(updated_by)) if updated_by else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "finalized_by": str(row.finalized_by) if row.finalized_by else None,
        "finalized_by_name": names.get(str(row.finalized_by)) if row.finalized_by else None,
        "finalized_at": row.finalized_at.isoformat() if row.finalized_at else None,
        "ai_label": AI_LABEL,
        "disclaimer": "Draft for the advocate's review. It is not a filing until an advocate has checked and finalised it.",
    }


def serialize_full(
    row: GeneratedDocument,
    doc: Document,
    *,
    template: Optional[DocumentTemplate] = None,
    lint: Optional[LintResult] = None,
    record: Optional[CaseRecord] = None,
    translations: Optional[list[dict]] = None,
    can_edit: bool = True,
    can_finalize: bool = True,
    names: Optional[dict] = None,
) -> dict:
    out = serialize_summary(row, template_name=template.name if template else None, names=names)
    meta = dict(row.generation_meta or {})
    sources: dict = {}
    if record is not None:
        from .ir import all_source_ids

        sources = source_map_for(record, all_source_ids(doc))
    out.update(
        {
            "ir": to_json(doc),
            "page": page_css(doc.page),
            "lint": lint.to_dict() if lint is not None else None,
            "sources": sources,
            "generation": {k: meta.get(k) for k in ("mode", "warnings", "missing_details", "generated_at", "instructions", "template_source") if k in meta},
            "template": (
                {"id": str(template.id), "name": template.name, "source_format": template.source_format,
                 "mode": (template.spec or {}).get("mode"), "status": template.status}
                if template else None
            ),
            "translations": translations or [],
            "editable": bool(can_edit and row.status != "finalized"),
            "can_finalize": bool(can_finalize),
            "legacy": bool(doc.meta.get("legacy") or doc.meta.get("from_text")),
            "plain_text": document_text(doc),
        }
    )
    return out


def blocks_preview(doc: Document, n: int = 3) -> list[str]:
    return [block_text(b)[:160] for b in doc.blocks[:n]]


def new_suggestion_id() -> str:
    return new_id("s")
