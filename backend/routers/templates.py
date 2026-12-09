"""
Court formats: upload a Word or PDF format once, then draft any matching document into it.

  POST   /api/templates                   upload (multipart: file, name?, description?, doc_type?, language?)
  GET    /api/templates                   list (?doc_type=)
  GET    /api/templates/{id}              one, with the format spec to review
  PATCH  /api/templates/{id}              rename / edit the spec / mark reviewed / make it the default for its type
  GET    /api/templates/default           the default format for a document type (and court)
  DELETE /api/templates/{id}              remove (drafts made with it keep their text)
  GET    /api/templates/{id}/file         the original upload
  GET    /api/templates/{id}/preview.pdf  the original, as PDF, for the review screen

A Word format is parsed with python-docx (page, margins, fonts, spacing, header/footer, placeholders
such as {{plaintiff}}, [Place], <<date>> or ____). A PDF format is read for layout (pdfplumber) and its
section map is refined by the AI service; PDF formats are applied by rebuilding the page style in Word.
Full contract: docs/revamp/08-documents-contract.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from config import settings
from database import get_session
from models import DocumentTemplate, GeneratedDocument, User
from services import languages as langs
from services.audit_trail import log_event
from services.documents import doctypes, store
from services.documents import pdf as pdfmod
from services.documents import templates as tpl
from services.documents.store import DocError
from services.permissions import can, denied_message, who_can

router = APIRouter(tags=["Court Formats"], route_class=store.doc_route_class())

CHUNK = 1024 * 1024


class PatchTemplate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    doc_type: Optional[str] = Field(default=None, max_length=50)
    clear_doc_type: bool = False
    language: Optional[str] = Field(default=None, max_length=20)
    status: Optional[str] = Field(default=None, pattern="^(ready|needs_review)$")
    # Edited spec (placeholder-to-field matches, mode, page, typography, what the format already provides).
    spec: Optional[dict] = None
    # Firm-wide default for the format's document type. `default_court` narrows it to one court ("" clears it);
    # making a format the default unsets the previous default of the same scope.
    is_default: Optional[bool] = None
    default_court: Optional[str] = Field(default=None, max_length=255)


def _doc_type_label(key: Optional[str]) -> Optional[str]:
    if not key:
        return None
    spec = doctypes.get_spec(key)
    return spec.label if spec else key.replace("_", " ").title()


def _summary(t: DocumentTemplate, *, full: bool = False, creator: Optional[str] = None) -> dict:
    spec = t.spec or {}
    pg = spec.get("page") or {}
    ty = spec.get("typography") or {}
    out = {
        "id": str(t.id),
        "name": t.name,
        "description": t.description,
        "doc_type": t.doc_type,
        "doc_type_label": _doc_type_label(t.doc_type),
        "language": t.language or "en",
        "source_format": t.source_format,
        "original_filename": t.original_filename,
        "file_size": t.file_size,
        "status": t.status,
        "is_sample": bool(t.is_sample),
        "is_default": bool(t.is_default),
        "default_court": t.default_court,
        "created_by": str(t.created_by) if t.created_by else None,
        "created_by_name": creator,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        "summary": {
            "mode": spec.get("mode"),
            "page_size": pg.get("size"),
            "margins_mm": pg.get("margins_mm"),
            "font_family": ty.get("font_family"),
            "font_size_pt": ty.get("font_size_pt"),
            "line_spacing": ty.get("line_spacing"),
            "placeholders": len(spec.get("placeholders") or []),
            "unmatched_placeholders": len([p for p in (spec.get("placeholders") or []) if not p.get("field")]),
            "warnings": len(spec.get("warnings") or []),
        },
    }
    if full:
        out["spec"] = spec
        out["known_fields"] = _known_fields()
    return out


def _known_fields() -> list[dict]:
    from services.documents import fieldmap

    return [{"key": k, "label": k.replace("_", " ").capitalize()} for k in sorted(fieldmap.KNOWN_FIELDS)]


async def _get(session: AsyncSession, template_id: uuid.UUID) -> DocumentTemplate:
    row = (await session.execute(select(DocumentTemplate).where(DocumentTemplate.id == template_id))).scalar_one_or_none()
    if row is None:
        raise DocError(404, "That court format was not found. It may have been deleted.", "not_found")
    return row


def _can_change(user: User, t: DocumentTemplate) -> bool:
    return can(user, "manage_court_formats") or (t.created_by is not None and t.created_by == user.id)


def _only_owner_or(verb: str) -> str:
    who = who_can("manage_court_formats")
    return f"Only the person who uploaded this format{', or ' + who + ',' if who else ''} can {verb} it."


def _tdir(template_id: uuid.UUID) -> Path:
    d = Path(settings.STORAGE_PATH) / "templates" / str(template_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


async def _read_upload(file: UploadFile) -> bytes:
    buf = bytearray()
    while True:
        chunk = await file.read(CHUNK)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > tpl.MAX_TEMPLATE_BYTES:
            raise DocError(413, f"That file is too large. A court format can be up to {tpl.MAX_TEMPLATE_BYTES // (1024 * 1024)} MB.", "too_large")
    return bytes(buf)


def _safe_name(name: str) -> str:
    n = Path(name or "format").name
    keep = "".join(c if (c.isalnum() or c in "._- ") else "_" for c in n).strip(" .") or "format"
    return keep[:120]


@router.post("/api/templates", status_code=status.HTTP_201_CREATED)
async def upload_template(
    request: Request,
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None),
    description: Optional[str] = Form(default=None),
    doc_type: Optional[str] = Form(default=None),
    language: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Upload a court format (.docx or .pdf). It is read straight away; review the result, then use it."""
    data = await _read_upload(file)
    if not data:
        raise DocError(400, "That file is empty.", "empty_file")
    filename = _safe_name(file.filename or "format")
    try:
        fmt = tpl.sniff_format(data, filename)
        if fmt == "docx":
            spec = await asyncio.to_thread(tpl.parse_docx, data, filename)
        else:
            spec = await tpl.parse_pdf(data, filename)
    except tpl.TemplateError as exc:
        raise DocError(400, str(exc), "bad_format")
    except Exception:
        raise DocError(400, "That file couldn't be read as a court format. Check that it opens normally and try again.", "unreadable")
    spec = tpl.sanitize_spec(spec)

    chosen_type = (doc_type or "").strip() or None
    if chosen_type:
        ds = doctypes.get_spec(chosen_type)
        if ds is None:
            raise DocError(400, "That document type isn't available.", "bad_doc_type")
        chosen_type = ds.key
    else:
        guess = doctypes.get_spec(spec.get("doc_type_guess") or "")
        chosen_type = guess.key if guess else None
    lang = "en"
    if language and language.strip():
        lang = langs.normalize_language(language) or ""
        if not lang:
            raise DocError(400, "That language isn't supported.", "bad_language")

    tid = uuid.uuid4()
    rel = f"templates/{tid}/{filename}"
    d = _tdir(tid)
    (d / filename).write_bytes(data)
    row = DocumentTemplate(
        id=tid,
        name=(name or "").strip()[:255] or spec.get("suggested_name") or Path(filename).stem[:120],
        description=(description or "").strip()[:2000] or None,
        doc_type=chosen_type,
        language=lang,
        source_format=fmt,
        original_filename=filename,
        file_path=rel,
        file_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        spec=spec,
        status="needs_review",
        is_sample=False,
        created_by=current_user.id,
    )
    session.add(row)
    await session.flush()
    await log_event(
        session, user_id=current_user.id, action="template_uploaded", request=request,
        details={"template_id": str(tid), "name": row.name, "format": fmt, "doc_type": chosen_type},
    )
    await session.commit()
    await session.refresh(row)
    return _summary(row, full=True, creator=current_user.full_name)


@router.get("/api/templates")
async def list_templates(
    doc_type: Optional[str] = Query(default=None, max_length=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(DocumentTemplate, User.full_name).outerjoin(User, User.id == DocumentTemplate.created_by)
    if doc_type:
        ds = doctypes.get_spec(doc_type)
        keys = {doc_type}
        if ds is not None:
            keys |= {k for k, v in doctypes.DOC_TYPES.items() if v is ds}
        stmt = stmt.where(DocumentTemplate.doc_type.in_(keys))
    rows = (await session.execute(stmt.order_by(DocumentTemplate.is_sample.asc(), DocumentTemplate.created_at.desc()))).all()
    usage: dict[uuid.UUID, int] = {}
    if rows:
        res = await session.execute(
            select(GeneratedDocument.template_id, func.count()).where(GeneratedDocument.template_id.is_not(None)).group_by(GeneratedDocument.template_id)
        )
        usage = {k: v for k, v in res.all()}
    out = []
    for t, creator in rows:
        item = _summary(t, creator=creator)
        item["used_by_drafts"] = usage.get(t.id, 0)
        out.append(item)
    return out


@router.get("/api/templates/default")
async def get_default_template(
    doc_type: str = Query(..., max_length=50),
    court: Optional[str] = Query(default=None, max_length=255),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The format a new draft of this type would use when none is chosen (the one for this court, else the
    one for the type). `{"template": null}` when none is set."""
    if doctypes.get_spec(doc_type) is None:
        raise DocError(400, "That document type isn't available.", "bad_doc_type")
    t = await store.default_template_for(session, doc_type, court)
    if t is None:
        return {"template": None, "scope": None}
    creator = None
    if t.created_by:
        creator = (await session.execute(select(User.full_name).where(User.id == t.created_by))).scalar_one_or_none()
    return {"template": _summary(t, creator=creator), "scope": "court" if t.default_court else "type"}


@router.get("/api/templates/{template_id}")
async def get_template(
    template_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    t = await _get(session, template_id)
    creator = None
    if t.created_by:
        creator = (await session.execute(select(User.full_name).where(User.id == t.created_by))).scalar_one_or_none()
    out = _summary(t, full=True, creator=creator)
    out["used_by_drafts"] = (
        await session.execute(select(func.count()).select_from(GeneratedDocument).where(GeneratedDocument.template_id == t.id))
    ).scalar_one()
    out["can_change"] = (not t.is_sample) and _can_change(current_user, t)
    return out


@router.patch("/api/templates/{template_id}")
async def update_template(
    template_id: uuid.UUID,
    payload: PatchTemplate,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    t = await _get(session, template_id)
    touches_default = payload.is_default is not None or payload.default_court is not None
    other_changes = payload.clear_doc_type or any(
        v is not None for v in (payload.name, payload.description, payload.doc_type, payload.language, payload.spec, payload.status)
    )
    if t.is_sample:
        # A sample can't be edited, but the firm may choose it as its default.
        if other_changes or not touches_default:
            raise DocError(403, "Sample formats can't be changed. Upload your own court format instead.", "sample_readonly")
        if not can(current_user, "manage_court_formats"):
            raise DocError(403, denied_message("manage_court_formats"), "forbidden")
    elif not _can_change(current_user, t):
        raise DocError(403, _only_owner_or("change"), "forbidden")
    changed: list[str] = []
    if payload.name is not None:
        n = payload.name.strip()
        if not n:
            raise DocError(422, "The name cannot be empty.", "empty_name")
        t.name = n
        changed.append("name")
    if payload.description is not None:
        t.description = payload.description.strip() or None
        changed.append("description")
    if payload.clear_doc_type:
        t.doc_type = None
        changed.append("doc_type")
    elif payload.doc_type is not None:
        ds = doctypes.get_spec(payload.doc_type)
        if ds is None:
            raise DocError(400, "That document type isn't available.", "bad_doc_type")
        t.doc_type = ds.key
        changed.append("doc_type")
    if payload.language is not None:
        code = langs.normalize_language(payload.language)
        if not code:
            raise DocError(400, "That language isn't supported.", "bad_language")
        t.language = code
        changed.append("language")
    if payload.spec is not None:
        merged: dict[str, Any] = {**(t.spec or {}), **payload.spec}
        for key in ("page", "typography"):
            if isinstance((payload.spec or {}).get(key), dict):
                merged[key] = {**((t.spec or {}).get(key) or {}), **payload.spec[key]}
        t.spec = tpl.sanitize_spec(merged)
        changed.append("spec")
    if payload.status is not None:
        t.status = payload.status
        changed.append("status")
    elif changed:
        t.status = "ready" if "spec" in changed else t.status

    # ── firm default ──
    if payload.default_court is not None:
        t.default_court = " ".join(payload.default_court.split())[:255] or None
        changed.append("default_court")
    if payload.is_default is False or (payload.is_default is None and t.is_default and (t.status != "ready" or not t.doc_type)):
        if t.is_default:
            changed.append("is_default")
        t.is_default = False
        t.default_court = None
    elif payload.is_default or t.is_default:
        if not t.doc_type:
            raise DocError(400, "Choose the type of document this format is for before making it the default.", "default_needs_type")
        if t.status != "ready":
            raise DocError(400, "Review and confirm the format before making it the default.", "default_needs_review")
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('document_templates_default'))"))
        keys = {t.doc_type}
        ds = doctypes.get_spec(t.doc_type)
        if ds is not None:
            keys |= {k for k, v in doctypes.DOC_TYPES.items() if v is ds}
        await session.execute(
            update(DocumentTemplate)
            .where(
                DocumentTemplate.id != t.id,
                DocumentTemplate.is_default.is_(True),
                DocumentTemplate.doc_type.in_(keys),
                func.lower(func.coalesce(DocumentTemplate.default_court, "")) == (t.default_court or "").lower(),
            )
            .values(is_default=False, default_court=None)
        )
        if not t.is_default:
            changed.append("is_default")
        t.is_default = True
    await log_event(
        session, user_id=current_user.id, action="template_updated", request=request,
        details={"template_id": str(t.id), "name": t.name, "changed": changed},
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise DocError(409, "Someone else just set a default for this document type. Reload and try again.", "default_conflict")
    await session.refresh(t)
    return _summary(t, full=True)


@router.delete("/api/templates/{template_id}")
async def delete_template(
    template_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    t = await _get(session, template_id)
    if t.is_sample:
        raise DocError(403, "Sample formats can't be deleted.", "sample_readonly")
    if not _can_change(current_user, t):
        raise DocError(403, _only_owner_or("delete"), "forbidden")
    used = (
        await session.execute(select(func.count()).select_from(GeneratedDocument).where(GeneratedDocument.template_id == t.id))
    ).scalar_one()
    tid, name = t.id, t.name
    await log_event(
        session, user_id=current_user.id, action="template_deleted", request=request,
        details={"template_id": str(tid), "name": name, "drafts_using": used},
    )
    await session.delete(t)
    await session.commit()
    shutil.rmtree(Path(settings.STORAGE_PATH) / "templates" / str(tid), ignore_errors=True)
    return {"deleted": True, "id": str(tid), "drafts_using": used}


_MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@router.get("/api/templates/{template_id}/file")
async def download_template(
    template_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    t = await _get(session, template_id)
    data = store.read_template_bytes(t)
    if data is None:
        raise DocError(404, "The original file is no longer on this server. Upload the format again.", "file_missing")
    return Response(
        content=data,
        media_type=_MEDIA.get(t.source_format, "application/octet-stream"),
        headers={
            "Content-Disposition": store.content_disposition(Path(t.original_filename).stem, t.source_format),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/api/templates/{template_id}/preview.pdf")
async def preview_template(
    template_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The uploaded format as a PDF (Word formats are converted), for the review screen."""
    t = await _get(session, template_id)
    data = store.read_template_bytes(t)
    if data is None:
        raise DocError(404, "The original file is no longer on this server. Upload the format again.", "file_missing")
    if t.source_format == "pdf":
        pdf = data
    else:
        key = f"{t.id}_{pdfmod.cache_key('tpl', t.sha256 or '', t.updated_at.isoformat() if t.updated_at else '')}"
        path = pdfmod.cached_path("templates", key, "pdf")
        if path.exists() and path.stat().st_size > 0:
            pdf = path.read_bytes()
        else:
            try:
                pdf = await pdfmod.convert_to_pdf(data)
            except pdfmod.ConversionError as exc:
                raise DocError(503, str(exc), "render_failed")
            path.write_bytes(pdf)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": store.content_disposition(Path(t.original_filename).stem, "pdf", inline=True),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
