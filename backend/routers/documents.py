"""
CaseSaathi Documents Router: upload (PDF, image, Word, text), download, delete, list.

Upload pipeline
  1. Size is capped while the file is read (settings.MAX_DOCUMENT_UPLOAD_MB), the type is checked against an
     allow-list AND the file's first bytes, and the stored name is sanitised (the original name is kept for display).
  2. Text is extracted: digital text for PDF / Word / text files; for images and scanned PDFs the text is
     transcribed by the vision model through the shared gateway, in the original language and script.
  3. If the text cannot be read (Demo Mode, a failed read, a blank file) the document is stored with a clearly
     labelled placeholder and NOTHING is indexed, so questions can never be answered from invented text.
  4. Readable text is chunked and embedded in batches (`index_document_chunks`, the single seam for retrieval).
  5. A version row ("created") and an audit row are written in the same transaction.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote
from xml.etree import ElementTree

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from pypdf import PdfReader
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

try:  # pragma: no cover - import guard for environments without the SDK
    from google.genai import types as _gtypes
except Exception:  # pragma: no cover
    _gtypes = None  # type: ignore[assignment]

from auth import get_current_user
from config import settings
from database import get_session
from models import AuditLog, Document, DocumentChunk, User
from services import ai_gateway, local_ocr
from services.access import log_audit, verify_case_access
from services.languages import guess_language_by_script, latin_text_is_probably_english
from services.permissions import can, require, who_can
from services.versioning import record_version, snapshot
from storage import storage

logger = logging.getLogger("casesaathi.documents")

router = APIRouter(tags=["Documents"])

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

# extension -> (kind, canonical content type). Only these are accepted; the stored/served content type is
# always the canonical one, never what the client claimed.
_TYPES: dict[str, tuple[str, str]] = {
    ".pdf": ("pdf", "application/pdf"),
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".tif": ("image", "image/tiff"),
    ".tiff": ("image", "image/tiff"),
    ".txt": ("text", "text/plain"),
    ".md": ("text", "text/markdown"),
    ".csv": ("text", "text/csv"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
}
_EXT_FROM_CONTENT_TYPE = {mime: ext for ext, (_k, mime) in _TYPES.items() if ext not in (".jpeg", ".tiff")}
_EXT_FROM_CONTENT_TYPE["image/jpg"] = ".jpg"

_SAFE_DOWNLOAD_TYPES = {mime for _k, mime in _TYPES.values()} | {"application/msword", "application/octet-stream"}

MSG_UNSUPPORTED = "This file type isn't supported. Upload a PDF, image, Word, or text file."
PLACEHOLDER_TEXT = "[Text could not be read from this file. Open the original to view it.]"
NOTICE_UNREADABLE = "Couldn't read the text in this file. The original is saved."

OCR_PDF_MAX_BYTES = 15 * 1024 * 1024
OCR_IMAGE_MAX_BYTES = 8 * 1024 * 1024
OCR_TIFF_MAX_FRAMES = 5
# A digital PDF page has hundreds of characters; fewer than this on average means it is a scan.
SCANNED_PDF_CHARS_PER_PAGE = 40

DOCUMENT_FIELDS = ["filename", "file_type", "file_size", "ocr_status", "text_language"]

OCR_SYSTEM = (
    "You are a careful document transcriber for an Indian law office. You output only the text that is visible "
    "in the document, exactly as written."
)
_OCR_RULES = (
    "Transcribe all the text in this document exactly as written. Rules: keep the original language and script of "
    "every line (Devanagari, Telugu, Tamil, Latin and others) and do not translate; preserve line breaks, numbering, "
    "bullets and table rows (separate table cells with ' | '); copy names, numbers, dates, amounts, section numbers "
    "and case numbers exactly; write [illegible] for any part you cannot read; do not summarise, explain, correct or "
    "add anything. If there is no readable text at all (a blank page, a plain photo, a drawing), output exactly "
    "[no text] and nothing else. Never write example or placeholder content."
)
NO_TEXT_MARKER = "[no text]"
OCR_PROMPT_IMAGE = _OCR_RULES + " Output only the transcription."
OCR_PROMPT_PDF = (
    _OCR_RULES
    + " Start each page with a line that reads exactly [Page N] (N is the page number), then that page's text. "
    "Output only the transcription."
)


@dataclass
class Extracted:
    text: str
    ocr_status: str  # "text" | "ocr" | "placeholder"

    @property
    def readable(self) -> bool:
        return self.ocr_status != "placeholder"


# ─────────────────────────────────────────────────────────────────────────────
# File-name and type helpers
# ─────────────────────────────────────────────────────────────────────────────


def _display_filename(raw: Optional[str]) -> str:
    """The name shown to users: no path, no control characters, at most 255 characters."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*')
    name = name.strip().strip(".")
    if not name:
        return "document"
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name


def _storage_filename(display_name: str) -> str:
    """ASCII-safe unique name used on disk (no separators, no traversal)."""
    stem, ext = os.path.splitext(display_name)
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_stem).strip("._-")[:80] or "document"
    safe_ext = re.sub(r"[^A-Za-z0-9.]", "", ext.lower())[:10]
    return f"{uuid.uuid4().hex[:8]}_{ascii_stem}{safe_ext}"


def _resolve_type(display_name: str, content_type: Optional[str]) -> tuple[str, str, str]:
    """(extension, kind, canonical content type) or raise 415."""
    ext = os.path.splitext(display_name)[1].lower()
    if ext and ext not in _TYPES:
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=MSG_UNSUPPORTED)
    if not ext:  # no extension: fall back to the declared content type (the file's bytes are still checked)
        guessed = _EXT_FROM_CONTENT_TYPE.get((content_type or "").split(";")[0].strip().lower())
        if not guessed:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=MSG_UNSUPPORTED)
        ext = guessed
    kind, mime = _TYPES[ext]
    return ext, kind, mime


def _matches_signature(ext: str, data: bytes) -> bool:
    kind = _TYPES[ext][0]
    head = data[:2048]
    if kind == "pdf":
        return b"%PDF-" in head
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext in (".tif", ".tiff"):
        return head[:4] in (b"II*\x00", b"MM\x00*")
    if kind == "docx":
        return head.startswith(b"PK\x03\x04")
    if kind == "text":
        return b"\x00" not in data[:4096]
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Text extraction
# ─────────────────────────────────────────────────────────────────────────────


def _extract_pdf_text(file_bytes: bytes) -> str:
    """Extract text page-by-page from PDF bytes using pypdf."""
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        pages = []
        for idx, page in enumerate(reader.pages):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"[Page {idx + 1}] {txt}")
        return "\n\n".join(pages)
    except Exception:
        return ""


def _pdf_stats(file_bytes: bytes) -> tuple[str, int, int]:
    """(digital text with [Page n] markers, page count, characters of real text)."""
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        pages: list[str] = []
        chars = 0
        n_pages = len(reader.pages)
        for idx, page in enumerate(reader.pages):
            txt = (page.extract_text() or "").strip()
            if txt:
                chars += len(txt)
                pages.append(f"[Page {idx + 1}] {txt}")
        return "\n\n".join(pages), n_pages, chars
    except Exception:
        return "", 0, 0


def _decode_text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16").replace("\x00", "")
        except UnicodeError:
            pass
    try:
        return data.decode("utf-8-sig").replace("\x00", "")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace").replace("\x00", "")


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _extract_docx_text(data: bytes) -> str:
    """Paragraphs and tables from a .docx, in document order (standard library only)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo("word/document.xml")
            if info.file_size > 40_000_000:
                return ""
            xml = zf.read("word/document.xml")
    except Exception:
        return ""
    if re.search(rb"<!(DOCTYPE|ENTITY)", xml[:4096], re.IGNORECASE):  # a real .docx has no DTD
        return ""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return ""
    body = root.find(f"{_W}body")
    if body is None:
        return ""

    def para_text(p: ElementTree.Element) -> str:
        parts: list[str] = []
        for el in p.iter():
            if el.tag == f"{_W}t" and el.text:
                parts.append(el.text)
            elif el.tag == f"{_W}tab":
                parts.append("\t")
            elif el.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        return "".join(parts)

    lines: list[str] = []
    for child in body:
        if child.tag == f"{_W}p":
            lines.append(para_text(child))
        elif child.tag == f"{_W}tbl":
            for tr in child.iter(f"{_W}tr"):
                cells = []
                for tc in tr.findall(f"{_W}tc"):
                    cells.append(" ".join(para_text(p).strip() for p in tc.iter(f"{_W}p")).strip())
                lines.append(" | ".join(cells))
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def detect_text_language(text: str) -> Optional[str]:
    """Main language of the text as a registry code (script heuristic; Latin text is treated as English
    only when it reads like English). None when unsure."""
    body = re.sub(r"\[Page \d+\]|\[illegible\]|\[no text\]", " ", text or "", flags=re.IGNORECASE)[:6000]
    code = guess_language_by_script(body)
    if code:
        return code
    if re.search(r"[A-Za-z]{3}", body) and latin_text_is_probably_english(body):
        return "en"
    return None


_CHATTER_RE = re.compile(r"^\s*(here is|here's|sure|certainly|okay|the following|below is)\b[^\n]*:\s*$", re.IGNORECASE)


def _clean_ocr_text(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    lines = text.splitlines()
    if lines and _CHATTER_RE.match(lines[0]):
        lines = lines[1:]
    # A page the reader found empty says so; that marker is not document text.
    lines = [ln for ln in lines if ln.strip().strip(".").lower() != NO_TEXT_MARKER]
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    meaningful = re.sub(r"\[illegible\]|\[Page \d+\]|\s+", "", text, flags=re.IGNORECASE)
    return text if len(meaningful) >= 3 else ""


def _image_is_blank(data: bytes) -> bool:
    """True for a picture with no content at all (one flat colour). Such a page is never sent to the reader:
    with nothing to read, a reader can be tempted to write something plausible. Unreadable files return False."""
    try:
        from PIL import Image, ImageSequence

        with Image.open(io.BytesIO(data)) as im:
            for i, frame in enumerate(ImageSequence.Iterator(im)):
                if i >= OCR_TIFF_MAX_FRAMES:
                    break
                if frame.width * frame.height > 40_000_000:
                    return False  # too large to check cheaply: let the reader decide
                lo, hi = frame.convert("L").getextrema()
                if hi - lo >= 8:  # any real content, or scanner noise, is not "blank"
                    return False
        return True
    except Exception:
        return False


async def _gemini_transcribe(data: bytes, mime: str, *, pdf: bool) -> str:
    """Vision transcription through the gateway. "" when unavailable (Demo Mode) or failed. Never invents text."""
    if not settings.has_gemini or _gtypes is None:
        return ""
    res = await ai_gateway.generate_text(
        "extract",
        prompt=[_gtypes.Part.from_bytes(data=data, mime_type=mime), OCR_PROMPT_PDF if pdf else OCR_PROMPT_IMAGE],
        system=OCR_SYSTEM,
        temperature=0.0,
        timeout_s=55 if pdf else 40,
        mock=None,
    )
    if not res.ok or not res.data:
        logger.warning("document text read failed: %s", res.error)
        return ""
    return _clean_ocr_text(res.data)


def _prepare_images_for_ocr(data: bytes, ext: str) -> list[tuple[bytes, str]]:
    """Return (bytes, mime) frames the vision model accepts. TIFF is converted; very large images are
    downscaled. Falls back to the original bytes when Pillow can't help."""
    mime = _TYPES[ext][1]
    needs_convert = ext in (".tif", ".tiff") or len(data) > OCR_IMAGE_MAX_BYTES
    if not needs_convert:
        return [(data, mime)]
    try:
        from PIL import Image, ImageSequence  # local import: Pillow is only needed here

        frames: list[tuple[bytes, str]] = []
        with Image.open(io.BytesIO(data)) as im:
            for i, frame in enumerate(ImageSequence.Iterator(im)):
                if i >= OCR_TIFF_MAX_FRAMES:
                    break
                f = frame.convert("RGB")
                f.thumbnail((3000, 3000))
                out = io.BytesIO()
                if ext in (".tif", ".tiff"):
                    f.save(out, format="PNG")
                    frames.append((out.getvalue(), "image/png"))
                else:
                    f.save(out, format="JPEG", quality=85)
                    frames.append((out.getvalue(), "image/jpeg"))
        return frames or [(data, mime)]
    except Exception as exc:  # pragma: no cover - depends on the image
        logger.warning("image preparation failed: %s", exc)
        return [(data, mime)] if len(data) <= OCR_PDF_MAX_BYTES and ext not in (".tif", ".tiff") else []


async def extract_document_text(data: bytes, ext: str, lang_hint: Optional[str] = None) -> Extracted:
    """Turn an uploaded file into text. Never fabricates: unreadable files get a labelled placeholder."""
    kind = _TYPES[ext][0]

    if kind == "text":
        text = _decode_text(data).strip()
        return Extracted(text, "text") if text else Extracted(PLACEHOLDER_TEXT, "placeholder")

    if kind == "docx":
        text = await asyncio.to_thread(_extract_docx_text, data)
        return Extracted(text, "text") if text else Extracted(PLACEHOLDER_TEXT, "placeholder")

    if kind == "pdf":
        digital, n_pages, chars = await asyncio.to_thread(_pdf_stats, data)
        scanned = chars == 0 or (n_pages > 0 and chars < SCANNED_PDF_CHARS_PER_PAGE * n_pages)
        if scanned and len(data) <= OCR_PDF_MAX_BYTES:
            ocr = await _gemini_transcribe(data, "application/pdf", pdf=True)
            if not ocr and settings.has_local_ocr:
                ocr = _clean_ocr_text(await local_ocr.read_pdf(data, lang_hint=lang_hint))
            if ocr:
                return Extracted(ocr, "ocr")
        if digital.strip():
            return Extracted(digital, "text")
        return Extracted(PLACEHOLDER_TEXT, "placeholder")

    # image
    if await asyncio.to_thread(_image_is_blank, data):
        return Extracted(PLACEHOLDER_TEXT, "placeholder")
    frames = await asyncio.to_thread(_prepare_images_for_ocr, data, ext)
    parts: list[str] = []
    for idx, (frame_bytes, frame_mime) in enumerate(frames):
        piece = await _gemini_transcribe(frame_bytes, frame_mime, pdf=False)
        if not piece and settings.has_local_ocr:
            piece = _clean_ocr_text(await local_ocr.read_image(frame_bytes, lang_hint=lang_hint))
        if piece:
            parts.append(f"[Page {idx + 1}] {piece}" if len(frames) > 1 else piece)
    if parts:
        return Extracted("\n\n".join(parts), "ocr")
    return Extracted(PLACEHOLDER_TEXT, "placeholder")


# ─────────────────────────────────────────────────────────────────────────────
# Chunking and indexing
# ─────────────────────────────────────────────────────────────────────────────


def _chunk_text(text: str, chunk_size: int = 450, overlap: int = 60) -> list[str]:
    """Split text into overlapping chunks for vector indexing."""
    cleaned = text.strip()
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + chunk_size)
        chunks.append(cleaned[start:end].strip())
        if end == len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


async def index_document_chunks(session: AsyncSession, document: Document, text: str) -> int:
    """Build, embed (in batches) and store the retrieval chunks for one document. Returns the chunk count.

    SINGLE SEAM FOR RETRIEVAL INDEXING: the search agent may change chunk format/size or swap the whole body
    (every upload path calls only this function). Rules to keep: nothing is indexed for unreadable text, and a
    failed live embedding stores NULL, never a stand-in vector, so two vector spaces never share one column.
    """
    chunks = _chunk_text(text)
    if not chunks:
        return 0
    vectors, live = await ai_gateway.embed_texts(chunks, task_type="RETRIEVAL_DOCUMENT")
    store_vectors = live or not ai_gateway.embeddings_live()  # Demo Mode vectors are the real index in Demo Mode
    if not store_vectors:
        ai_gateway.report_fail_open("documents.index", "embedding_unavailable", "QUALITY", f"document={document.id}")
    for idx, chunk in enumerate(chunks):
        session.add(
            DocumentChunk(
                document_id=document.id,
                chunk_index=idx,
                chunk_text=chunk,
                embedding=vectors[idx] if store_vectors else None,
            )
        )
    await session.flush()
    return len(chunks)


async def _retrieval_hook(name: str, *args) -> None:
    """Optional notification to the retrieval service (owned by the search agent). Best effort only."""
    try:
        from services import retrieval  # type: ignore

        hook = getattr(retrieval, name, None)
        if hook is not None:
            res = hook(*args)
            if asyncio.iscoroutine(res):
                await res
    except ImportError:
        return
    except Exception as exc:  # never fail an upload/delete because of the index
        logger.warning("retrieval hook %s failed: %s", name, exc)


# ─────────────────────────────────────────────────────────────────────────────
# Serialisation
# ─────────────────────────────────────────────────────────────────────────────


def _notice_for(ocr_status: Optional[str]) -> Optional[str]:
    return NOTICE_UNREADABLE if ocr_status == "placeholder" else None


def _serialize(doc: Document, *, chunks_count: int, uploaded_by_name: Optional[str], preview: Optional[str] = None) -> dict:
    return {
        "id": str(doc.id),
        "case_id": str(doc.case_id),
        "filename": doc.filename,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "extracted_text_preview": preview if preview is not None else (doc.extracted_text or "")[:320],
        "chunks_count": chunks_count,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "ocr_status": doc.ocr_status,
        "text_language": doc.text_language,
        "uploaded_by": str(doc.uploaded_by) if doc.uploaded_by else None,
        "uploaded_by_name": uploaded_by_name,
        "notice": _notice_for(doc.ocr_status),
    }


async def _read_limited(file: UploadFile, max_bytes: int) -> bytes:
    buf = bytearray()
    while True:
        piece = await file.read(1024 * 1024)
        if not piece:
            break
        buf.extend(piece)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File is larger than {settings.MAX_DOCUMENT_UPLOAD_MB} MB",
            )
    return bytes(buf)


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/api/cases/{case_id}/documents")
async def list_case_documents(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List uploaded documents on a case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(Document)
        .options(noload(Document.chunks))
        .where(Document.case_id == case_id)
        .order_by(Document.created_at.desc())
    )
    docs = res.scalars().all()
    if not docs:
        return []
    counts = dict(
        (
            await session.execute(
                select(DocumentChunk.document_id, func.count())
                .where(DocumentChunk.document_id.in_([d.id for d in docs]))
                .group_by(DocumentChunk.document_id)
            )
        ).all()
    )
    names = dict(
        (
            await session.execute(
                select(User.id, User.full_name).where(User.id.in_({d.uploaded_by for d in docs if d.uploaded_by}))
            )
        ).all()
    )
    return [
        _serialize(d, chunks_count=int(counts.get(d.id, 0)), uploaded_by_name=names.get(d.uploaded_by)) for d in docs
    ]


@router.post("/api/cases/{case_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_case_document(
    case_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(require("upload_documents")),
    session: AsyncSession = Depends(get_session),
):
    """Upload a PDF, image, Word (.docx) or text/CSV file, read its text and index it for Case Q&A."""
    case = await verify_case_access(session, case_id, current_user)
    # The client's language helps page reading pick between languages that share a script (Hindi, Nepali, Konkani...).
    lang_hint = (case.client.language if case.client else None) or case.language

    max_bytes = int(settings.MAX_DOCUMENT_UPLOAD_MB) * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes + 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File is larger than {settings.MAX_DOCUMENT_UPLOAD_MB} MB",
        )

    display_name = _display_filename(file.filename)
    ext, kind, canonical_type = _resolve_type(display_name, file.content_type)
    file_bytes = await _read_limited(file, max_bytes)
    if len(file_bytes) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if not _matches_signature(ext, file_bytes):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="This file looks damaged or isn't a valid " + {"pdf": "PDF", "image": "image", "docx": "Word", "text": "text"}[kind] + " file.",
        )
    if not os.path.splitext(display_name)[1]:
        display_name = f"{display_name}{ext}"

    extracted = await extract_document_text(file_bytes, ext, lang_hint=lang_hint)
    language = detect_text_language(extracted.text) if extracted.readable else None

    saved_path = await storage.save_document(
        data=file_bytes, case_id=str(case_id), filename=_storage_filename(display_name)
    )
    try:
        doc = Document(
            case_id=case_id,
            filename=display_name,
            file_path=saved_path,
            file_type=canonical_type[:150],
            file_size=len(file_bytes),
            uploaded_by=current_user.id,
            extracted_text=extracted.text,
            ocr_status=extracted.ocr_status,
            text_language=language,
        )
        session.add(doc)
        await session.flush()

        n_chunks = await index_document_chunks(session, doc, extracted.text) if extracted.readable else 0

        await record_version(
            session,
            case_id=case_id,
            entity_type="document",
            entity_id=doc.id,
            data={**snapshot(doc, DOCUMENT_FIELDS), "chunks_count": n_chunks, "uploaded_by_name": current_user.full_name},
            action="created",
            actor=current_user,
            source="manual",
        )
        await log_audit(
            session,
            user_id=current_user.id,
            case_id=case_id,
            action="document_uploaded",
            details={
                "document_id": str(doc.id),
                "filename": display_name,
                "chunks_indexed": n_chunks,
                "ocr_status": extracted.ocr_status,
            },
            ip_address=request.client.host if request.client else None,
        )
        await session.commit()
        await session.refresh(doc, attribute_names=["created_at"])
    except HTTPException:
        await session.rollback()
        await storage.delete_file(saved_path)
        raise
    except Exception:
        await session.rollback()
        await storage.delete_file(saved_path)
        logger.exception("document upload failed for case %s", case_id)
        raise HTTPException(status_code=500, detail="Couldn't save this document. Nothing was added. Try again.")

    await _retrieval_hook("index_document", session, doc.id)
    return _serialize(
        doc,
        chunks_count=n_chunks,
        uploaded_by_name=current_user.full_name,
        preview=extracted.text[:320],
    )


def _can_delete(user: User, doc: Document) -> bool:
    if can(user, "delete_documents"):
        return True
    created = doc.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    recent = created is not None and datetime.now(timezone.utc) - created <= timedelta(hours=24)
    return doc.uploaded_by == user.id and recent


@router.delete("/api/documents/{document_id}")
async def delete_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Delete a document, its indexed text and its stored file. Roles with "delete documents" can delete any
    document on their case; everyone else only one they uploaded in the last 24 hours. The deletion is kept in the history."""
    res = await session.execute(select(Document).options(noload(Document.chunks)).where(Document.id == document_id))
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    await verify_case_access(session, doc.case_id, current_user)
    if not _can_delete(current_user, doc):
        raise HTTPException(
            status_code=403,
            detail=(
                "Your role can only delete documents you uploaded in the last 24 hours."
                + (f" Ask {who_can('delete_documents')} to remove this one." if who_can("delete_documents") else "")
            ),
        )

    n_chunks = (
        await session.execute(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    ).scalar_one()
    before = {**snapshot(doc, DOCUMENT_FIELDS), "chunks_count": int(n_chunks)}
    case_id, file_path, filename, doc_id = doc.case_id, doc.file_path, doc.filename, doc.id

    await record_version(
        session,
        case_id=case_id,
        entity_type="document",
        entity_id=doc_id,
        data=before,
        previous=before,
        action="deleted",
        actor=current_user,
        source="manual",
    )
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="document_deleted",
        details={"document_id": str(doc_id), "filename": filename},
        ip_address=request.client.host if request.client else None,
    )
    await _retrieval_hook("forget_document", session, doc_id)
    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc_id))
    await session.execute(delete(Document).where(Document.id == doc_id))
    await session.commit()

    if file_path:
        await storage.delete_file(file_path)  # after the commit; a missing file is fine
    return {"status": "deleted", "id": str(doc_id), "case_id": str(case_id), "filename": filename}


def _content_disposition(filename: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r'[^A-Za-z0-9._ -]+', "_", ascii_name).strip() or "document"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.get("/api/documents/{document_id}/download")
async def download_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Download an uploaded case document (logged once per person per document per hour)."""
    res = await session.execute(select(Document).options(noload(Document.chunks)).where(Document.id == document_id))
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    await verify_case_access(session, doc.case_id, current_user)
    if not await storage.file_exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Document file missing in storage")

    since = datetime.now(timezone.utc) - timedelta(hours=1)
    recent = await session.execute(
        select(AuditLog.id)
        .where(
            AuditLog.user_id == current_user.id,
            AuditLog.case_id == doc.case_id,
            AuditLog.action == "document_downloaded",
            AuditLog.created_at >= since,
            AuditLog.details["document_id"].as_string() == str(doc.id),
        )
        .limit(1)
    )
    if recent.first() is None:
        await log_audit(
            session,
            user_id=current_user.id,
            case_id=doc.case_id,
            action="document_downloaded",
            details={"document_id": str(doc.id), "filename": doc.filename},
            ip_address=request.client.host if request.client else None,
        )
        await session.commit()

    data = await storage.read_file(doc.file_path)
    media_type = doc.file_type if doc.file_type in _SAFE_DOWNLOAD_TYPES else "application/octet-stream"
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": _content_disposition(doc.filename),
            "X-Content-Type-Options": "nosniff",
        },
    )
