"""
Uploaded case documents, viewable in the browser.

  GET /api/documents/{document_id}/view    the file inline with the right content type
                                           (PDF and images as they are; Word and TIFF converted to PDF; text as text)
  GET /api/documents/{document_id}/pages   page count and the text of every page, for highlighting and
                                           for jumping to the page a citation points at

Both enforce case access. Embed with fetch + the Authorization header and a blob URL (an <iframe src>
cannot send the token). Full contract: docs/revamp/08-documents-contract.md.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload

from auth import get_current_user
from database import get_session
from models import Case, CaseParticipant, Document, User
from services.audit_trail import log_view_once
from services.documents import pdf as pdfmod
from services.documents import store
from services.documents.store import DocError
from storage import storage

logger = logging.getLogger("casesaathi.documents.viewer")

router = APIRouter(tags=["Document Viewer"], route_class=store.doc_route_class())

_PLACEHOLDER_PREFIXES = ("[OCR Extracted Scan", "Uploaded PDF document", "[Text could not be read")
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_TEXT_EXT = {".txt", ".md", ".csv"}
_WORD_EXT = {".docx", ".doc"}
_PAGE_MARK = re.compile(r"^\[Page\s+(\d+)\]\s*", re.M)
MAX_PAGES_TEXT = 400


async def _authorise(session: AsyncSession, case_id: uuid.UUID, user: User) -> None:
    """Case-participant check without loading the case's documents and chunks."""
    row = (await session.execute(select(Case.id, Case.deleted_at).where(Case.id == case_id))).first()
    if row is None:
        raise DocError(404, "Case not found", "not_found")
    member = (
        await session.execute(
            select(CaseParticipant.id).where(CaseParticipant.case_id == case_id, CaseParticipant.user_id == user.id).limit(1)
        )
    ).first()
    if member is None:
        raise DocError(403, "Access denied: you are not a participant on this case", "forbidden")
    if row.deleted_at is not None:
        raise DocError(400, "Case is in the Trash Bin. Restore it before opening or editing records.", "trashed")


async def _load(session: AsyncSession, document_id: uuid.UUID, user: User) -> Document:
    doc = (
        await session.execute(select(Document).options(lazyload(Document.chunks)).where(Document.id == document_id))
    ).scalar_one_or_none()
    if doc is None:
        raise DocError(404, "Document not found", "not_found")
    await _authorise(session, doc.case_id, user)
    return doc


def _ext(doc: Document) -> str:
    return os.path.splitext(doc.filename or "")[1].lower() or os.path.splitext(doc.file_path or "")[1].lower()


def _kind(doc: Document, data: bytes) -> str:
    """pdf | image | tiff | word | text | other, from the extension AND the bytes (never the client's claim)."""
    ext = _ext(doc)
    if data[:5] == b"%PDF-" or ext == ".pdf" and b"%PDF-" in data[:2048]:
        return "pdf"
    if ext in _IMAGE_TYPES:
        return "image"
    if ext in (".tif", ".tiff"):
        return "tiff"
    if ext in _WORD_EXT and (data[:2] == b"PK" or data[:4] == b"\xd0\xcf\x11\xe0"):
        return "word"
    if ext in _TEXT_EXT or (ext == "" and b"\x00" not in data[:4096]):
        return "text"
    return "other"


def _image_type(data: bytes, ext: str) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return _IMAGE_TYPES.get(ext, "application/octet-stream")


def _tiff_to_pdf(data: bytes) -> bytes:
    from PIL import Image, ImageSequence

    im = Image.open(io.BytesIO(data))
    frames = [f.convert("RGB") for f in ImageSequence.Iterator(im)][:40]
    if not frames:
        raise ValueError("empty image")
    out = io.BytesIO()
    frames[0].save(out, "PDF", save_all=True, append_images=frames[1:], resolution=200.0)
    return out.getvalue()


async def _as_pdf(doc: Document, data: bytes, kind: str) -> bytes:
    """PDF bytes for PDF, Word and TIFF uploads (converted once, cached)."""
    if kind == "pdf":
        return data
    key = f"{doc.id}_{pdfmod.cache_key('upload', len(data), doc.created_at.isoformat() if doc.created_at else '')}"
    path = pdfmod.cached_path(f"uploads/{doc.case_id}", key, "pdf")
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    try:
        if kind == "word":
            out = await pdfmod.convert_to_pdf(data, ".docx" if data[:2] == b"PK" else ".doc")
        else:
            out = await asyncio.to_thread(_tiff_to_pdf, data)
    except pdfmod.ConversionError as exc:
        raise DocError(503, str(exc), "convert_failed")
    except Exception:
        raise DocError(422, "This file couldn't be opened for viewing. Download it to open it on your computer.", "unreadable")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(out)
    tmp.replace(path)
    return out


def _headers(doc: Document, media: str, *, ext: str) -> dict:
    return {
        "Content-Disposition": store.content_disposition(os.path.splitext(doc.filename or "document")[0], ext, inline=True),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }


async def _read(doc: Document) -> bytes:
    if not doc.file_path or not await storage.file_exists(doc.file_path):
        raise DocError(404, "The file is no longer in storage. Ask whoever uploaded it to upload it again.", "file_missing")
    return await storage.read_file(doc.file_path)


@router.get("/api/documents/{document_id}/view")
async def view_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The uploaded file for inline viewing. PDF and images as stored; Word and TIFF as PDF; text as text."""
    doc = await _load(session, document_id, current_user)
    data = await _read(doc)
    kind = _kind(doc, data)
    if await log_view_once(
        session, user_id=current_user.id, action="document_viewed", case_id=doc.case_id, entity_id=doc.id,
        details={"document_id": str(doc.id), "filename": doc.filename}, request=request,
    ):
        await session.commit()

    if kind == "image":
        media = _image_type(data, _ext(doc))
        return Response(content=data, media_type=media, headers=_headers(doc, media, ext=_ext(doc).lstrip(".") or "png"))
    if kind == "text":
        text = data.decode("utf-8", errors="replace")
        return Response(content=text, media_type="text/plain; charset=utf-8", headers=_headers(doc, "text/plain", ext="txt"))
    if kind in ("pdf", "word", "tiff"):
        pdf = await _as_pdf(doc, data, kind)
        return Response(content=pdf, media_type="application/pdf", headers=_headers(doc, "application/pdf", ext="pdf"))
    raise DocError(415, "This kind of file can't be shown here. Download it instead.", "not_viewable")


# ─────────────────────────────── pages ───────────────────────────────


def _pdf_pages(pdf: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    out: list[str] = []
    for i, page in enumerate(reader.pages):
        if i >= MAX_PAGES_TEXT:
            break
        try:
            out.append((page.extract_text() or "").strip())
        except Exception:
            out.append("")
    return out


def _page_count(pdf: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(pdf)).pages)


def _stored_pages(text: str) -> dict[int, str]:
    """Pages from the text saved at upload time ('[Page N] ...' sections, also written by the scan reader)."""
    t = (text or "").strip()
    if not t or t.startswith(_PLACEHOLDER_PREFIXES):
        return {}
    marks = list(_PAGE_MARK.finditer(t))
    if not marks:
        return {1: t}
    pages: dict[int, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(t)
        n = int(m.group(1))
        body = t[m.end():end].strip()
        if body and not body.startswith("[no text]"):
            pages[n] = (pages.get(n, "") + "\n" + body).strip()
    return pages


@router.get("/api/documents/{document_id}/pages")
async def document_pages(
    document_id: uuid.UUID,
    q: Optional[str] = Query(default=None, max_length=200),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Page count and per-page text. `q` adds the pages (and positions) where a phrase occurs."""
    doc = await _load(session, document_id, current_user)
    data = await _read(doc)
    kind = _kind(doc, data)
    stored = _stored_pages(doc.extracted_text or "")

    pages: list[str] = []
    page_count = 1
    source = "stored"
    if kind in ("pdf", "word", "tiff"):
        pdf = await _as_pdf(doc, data, kind)
        try:
            page_count = await asyncio.to_thread(_page_count, pdf)
            native = await asyncio.to_thread(_pdf_pages, pdf)
        except Exception:
            native, page_count = [], max(1, max(stored) if stored else 1)
        pages = []
        for i in range(page_count):
            t = native[i] if i < len(native) else ""
            if not t and (i + 1) in stored:
                t = stored[i + 1]
                source = "ocr"
            pages.append(t)
        if any(native):
            source = "pdf" if source != "ocr" else "mixed"
    elif kind == "text":
        pages = [data.decode("utf-8", errors="replace").strip()]
    else:  # image: the stored text is the scan's reading
        pages = [stored.get(1) or "\n".join(stored[k] for k in sorted(stored))]
        source = "ocr" if pages[0] else "none"

    out = {
        "document_id": str(doc.id),
        "filename": doc.filename,
        "kind": kind,
        "file_type": doc.file_type,
        "page_count": page_count if kind in ("pdf", "word", "tiff") else 1,
        "viewable": kind in ("pdf", "image", "word", "tiff", "text"),
        "view_url": f"/api/documents/{doc.id}/view",
        "text_source": source,
        "ocr_status": doc.ocr_status,
        "language": doc.text_language,
        "readable": any(p.strip() for p in pages),
        "pages": [{"page": i + 1, "text": t, "chars": len(t)} for i, t in enumerate(pages)],
    }
    if q and q.strip():
        needle = q.strip().lower()
        matches = []
        for i, t in enumerate(pages):
            low = t.lower()
            start = 0
            while len(matches) < 200:
                j = low.find(needle, start)
                if j < 0:
                    break
                matches.append({"page": i + 1, "start": j, "end": j + len(needle)})
                start = j + max(1, len(needle))
        out["matches"] = matches
    return out
