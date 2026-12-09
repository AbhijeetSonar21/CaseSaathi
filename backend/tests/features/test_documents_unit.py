"""
Documents: pure unit tests (no server, no database, no network).

They cover the pieces of routers/documents.py that decide what is accepted, what text is read, and what is
indexed, including how the module behaves in Demo Mode (no Gemini key): an image or a scanned PDF must never
get invented text. It gets a labelled placeholder and zero chunks.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from models import Document, DocumentChunk, User, UserRole
from routers import documents as docs


# ───────────────────────────── helpers ─────────────────────────────


def make_pdf(lines: list[str]) -> bytes:
    """A minimal valid one-page PDF with real (digital) text."""
    esc = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in lines]
    ops = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
    for i, ln in enumerate(esc):
        ops.append(f"({ln}) Tj" if i == 0 else f"T* ({ln}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1", errors="replace")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(pdf)


def make_docx(paragraphs: list[str], table: list[list[str]] | None = None, extra_xml_prefix: str = "") -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    if table:
        rows = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
            for row in table
        )
        body += f"<w:tbl>{rows}</w:tbl>"
    xml = f'{extra_xml_prefix}<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def demo_mode(monkeypatch):
    """No Gemini key: the shared gateway reports 'not live'."""
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: False)


# ───────────────────────────── file name and type ─────────────────────────────


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("../../etc/passwd.txt", "passwd.txt"),
        ("C:\\Users\\clerk\\Notice 2026.pdf", "Notice 2026.pdf"),
        ("a\x00b\x07c.txt", "abc.txt"),
        ('what<>:"|?*.txt', "what.txt"),
        ("   ..hidden..  ", "hidden"),
        ("", "document"),
        (None, "document"),
        ("../", "document"),
        ("पंचनामा.pdf", "पंचनामा.pdf"),
    ],
)
def test_display_filename_is_clean(raw, expected):
    assert docs._display_filename(raw) == expected


def test_display_filename_is_limited_to_255_and_keeps_extension():
    name = docs._display_filename("x" * 400 + ".pdf")
    assert len(name) <= 255 and name.endswith(".pdf")


@pytest.mark.parametrize("display", ["notice.pdf", "पंचनामा.pdf", "a b c.txt", "..txt", "x" * 300 + ".docx"])
def test_storage_filename_is_ascii_and_unique(display):
    one, two = docs._storage_filename(display), docs._storage_filename(display)
    assert one != two  # a fresh id each time: two uploads never overwrite each other
    assert one.isascii() and "/" not in one and "\\" not in one and ".." not in one.replace("...", "")
    assert len(one) < 120


@pytest.mark.parametrize(
    "name, ctype, expected_ext",
    [
        ("a.PDF", "application/octet-stream", ".pdf"),
        ("a.jpeg", None, ".jpeg"),
        ("a.docx", "text/plain", ".docx"),
        ("a.csv", "application/vnd.ms-excel", ".csv"),
        ("scan", "image/png", ".png"),  # no extension: the declared type decides
        ("scan", "text/plain; charset=utf-8", ".txt"),
    ],
)
def test_resolve_type_accepts_allow_list(name, ctype, expected_ext):
    ext, _kind, mime = docs._resolve_type(name, ctype)
    assert ext == expected_ext and mime


@pytest.mark.parametrize(
    "name, ctype",
    [
        ("virus.exe", "application/pdf"),  # a spoofed type never rescues a bad extension
        ("page.html", "text/html"),
        ("run.sh", "text/plain"),
        ("archive.zip", "application/zip"),
        ("noext", "application/x-msdownload"),
        ("noext", None),
    ],
)
def test_resolve_type_rejects_everything_else(name, ctype):
    with pytest.raises(HTTPException) as exc:
        docs._resolve_type(name, ctype)
    assert exc.value.status_code == 415


@pytest.mark.parametrize(
    "ext, data, ok",
    [
        (".pdf", b"%PDF-1.7\n...", True),
        (".pdf", b"<html>not a pdf</html>", False),
        (".png", PNG_BYTES, True),
        (".png", b"\xff\xd8\xff\xe0jpeg", False),
        (".jpg", b"\xff\xd8\xff\xe0jpeg", True),
        (".webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ", True),
        (".webp", b"RIFF\x00\x00\x00\x00WAVEfmt ", False),
        (".tif", b"II*\x00rest", True),
        (".docx", b"PK\x03\x04rest", True),
        (".docx", b"plain text", False),
        (".txt", "नमस्ते".encode(), True),
        (".txt", b"binary\x00data", False),
        (".csv", b"a,b\n1,2\n", True),
    ],
)
def test_signature_check(ext, data, ok):
    assert docs._matches_signature(ext, data) is ok


@pytest.mark.parametrize("name", ["notice.pdf", "पंचनामा.pdf", 'we"ird.pdf', "line\nbreak.pdf"])
def test_content_disposition_is_a_safe_attachment(name):
    header = docs._content_disposition(docs._display_filename(name))
    assert header.startswith("attachment;")
    assert "\n" not in header and "\r" not in header
    assert "filename*=UTF-8''" in header


# ───────────────────────────── text readers ─────────────────────────────


def test_decode_text_handles_utf8_bom_utf16_and_cp1252():
    assert docs._decode_text("\ufeffनमस्ते".encode("utf-8")) == "नमस्ते"
    assert docs._decode_text("Sale deed".encode("utf-16")) == "Sale deed"
    assert docs._decode_text("Client’s rent".encode("cp1252")) == "Client’s rent"  # not valid UTF-8


def test_docx_reads_paragraphs_and_tables_in_order():
    data = make_docx(["Sale deed dated 12 March 2015"], table=[["Plot", "Area"], ["Kothrud", "2.5 acre"]])
    text = docs._extract_docx_text(data)
    assert text.index("Sale deed") < text.index("Plot | Area") < text.index("Kothrud | 2.5 acre")


def test_docx_with_a_dtd_is_refused():
    evil = make_docx(["hello"], extra_xml_prefix='<!DOCTYPE d [<!ENTITY x "boom">]>')
    assert docs._extract_docx_text(evil) == ""


def test_docx_that_is_not_a_zip_gives_nothing():
    assert docs._extract_docx_text(b"PK\x03\x04 garbage") == ""


def test_chunking_overlaps_and_covers_everything():
    text = " ".join(f"word{i}" for i in range(400))
    chunks = docs._chunk_text(text, chunk_size=450, overlap=60)
    assert len(chunks) > 1
    assert all(len(c) <= 450 for c in chunks)
    assert chunks[0].startswith("word0") and chunks[-1].endswith("word399")
    assert docs._chunk_text("   \n  ") == []


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Here is the transcription:\nNOTICE under Section 125", "NOTICE under Section 125"),
        ("```text\nRent Rs. 45,000\n```", "Rent Rs. 45,000"),
        ("[illegible]", ""),  # nothing readable: no text
        ("  ", ""),
        ("[Page 1]\n[illegible]", ""),
        ("[Page 1]\nसाक्षीदार: रमेश", "[Page 1]\nसाक्षीदार: रमेश"),
        ("[no text]", ""),  # the reader's own "nothing here" answer is not document text
        ("[No text].", ""),
        ("[Page 1]\n[no text]", ""),
        ("[Page 1]\n[no text]\n[Page 2]\nRent due 14 February", "[Page 1]\n[Page 2]\nRent due 14 February"),
    ],
)
def test_clean_ocr_text(raw, expected):
    assert docs._clean_ocr_text(raw) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("The tenant shall pay rent on the first of every month.", "en"),
        ("किराया हर महीने की पहली तारीख को देना होगा", "hi"),
        ("అద్దె ప్రతి నెల మొదటి తేదీన చెల్లించాలి", "te"),
        ("[Page 1]  [illegible]", None),
        ("", None),
    ],
)
def test_detect_text_language(text, expected):
    assert docs.detect_text_language(text) == expected


# ───────────────────────────── extraction (Demo Mode) ─────────────────────────────


async def test_text_files_read_the_same_in_demo_mode(demo_mode):
    res = await docs.extract_document_text("Client: Ramesh Patil\nNext hearing 14 February".encode(), ".txt")
    assert res.ocr_status == "text" and "Ramesh Patil" in res.text and res.readable


async def test_digital_pdf_keeps_page_markers(demo_mode):
    res = await docs.extract_document_text(make_pdf(["Sale deed 2015 for Kothrud plot, area two and a half acre, registered at the sub registrar office."]), ".pdf")
    assert res.ocr_status == "text" and res.text.startswith("[Page 1]") and "Kothrud" in res.text


async def test_image_in_demo_mode_is_a_placeholder_not_invented_text(demo_mode):
    res = await docs.extract_document_text(PNG_BYTES, ".png")
    assert res.ocr_status == "placeholder"
    assert res.text == docs.PLACEHOLDER_TEXT
    assert not res.readable


async def test_scanned_pdf_in_demo_mode_is_a_placeholder(demo_mode):
    res = await docs.extract_document_text(make_pdf([]), ".pdf")  # a page with no text at all
    assert res.ocr_status == "placeholder" and not res.readable


async def test_empty_text_file_is_a_placeholder(demo_mode):
    res = await docs.extract_document_text(b"   \n  ", ".txt")
    assert res.ocr_status == "placeholder"


async def test_live_read_failure_is_a_placeholder_never_invented(monkeypatch):
    """Live mode but the shared gateway fails: still no made-up text."""
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.settings, "GEMINI_API_KEY", "fake-key")  # the cloud reader is configured

    async def failing(*_a, **_k):
        return docs.ai_gateway.LLMResult(ok=False, error="timeout")

    monkeypatch.setattr(docs.ai_gateway, "generate_text", failing)
    res = await docs.extract_document_text(PNG_BYTES, ".png")
    assert res.ocr_status == "placeholder" and res.text == docs.PLACEHOLDER_TEXT


async def test_live_read_success_is_labelled_ocr_and_cleaned(monkeypatch):
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.settings, "GEMINI_API_KEY", "fake-key")  # the cloud reader is configured
    calls = []

    async def fake(purpose, **kw):
        calls.append((purpose, kw.get("temperature")))
        return docs.ai_gateway.LLMResult(ok=True, data="Here is the transcription:\nRent Rs. 45,000 due 14 February 2027")

    monkeypatch.setattr(docs.ai_gateway, "generate_text", fake)
    res = await docs.extract_document_text(PNG_BYTES, ".png")
    assert res.ocr_status == "ocr" and res.text == "Rent Rs. 45,000 due 14 February 2027"
    assert calls == [("extract", 0.0)]  # through the shared gateway, deterministic


def _png(color="white", size=(240, 80), draw_text=None) -> bytes:
    PIL = pytest.importorskip("PIL")  # noqa: F841
    from PIL import Image, ImageDraw

    im = Image.new("RGB", size, color)
    if draw_text:
        ImageDraw.Draw(im).text((10, 10), draw_text, fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_blank_image_check():
    assert docs._image_is_blank(_png("white")) is True
    assert docs._image_is_blank(_png("#d8d8d8")) is True  # any flat colour
    assert docs._image_is_blank(_png("white", draw_text="Rent Rs. 45,000")) is False
    assert docs._image_is_blank(PNG_BYTES) is False  # not decodable: leave it to the reader


async def test_blank_image_never_reaches_the_reader_even_in_live_mode(monkeypatch):
    """A blank page gives a reader nothing to read, and a reader may then write something plausible."""
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.settings, "GEMINI_API_KEY", "fake-key")  # the cloud reader is configured
    calls = []

    async def fake(*_a, **_k):
        calls.append(1)
        return docs.ai_gateway.LLMResult(ok=True, data="1. The following are the details of the property")

    monkeypatch.setattr(docs.ai_gateway, "generate_text", fake)
    res = await docs.extract_document_text(_png("white"), ".png")
    assert calls == [] and res.ocr_status == "placeholder" and res.text == docs.PLACEHOLDER_TEXT


async def test_reader_saying_no_text_gives_a_placeholder(monkeypatch):
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.settings, "GEMINI_API_KEY", "fake-key")  # the cloud reader is configured

    async def fake(*_a, **_k):
        return docs.ai_gateway.LLMResult(ok=True, data="[no text]")

    monkeypatch.setattr(docs.ai_gateway, "generate_text", fake)
    res = await docs.extract_document_text(_png("white", draw_text="x"), ".png")
    assert res.ocr_status == "placeholder"


def test_the_reader_prompts_forbid_invented_content():
    for prompt in (docs.OCR_PROMPT_IMAGE, docs.OCR_PROMPT_PDF):
        assert docs.NO_TEXT_MARKER in prompt and "[illegible]" in prompt and "do not translate" in prompt


# ───────────────────────────── indexing (one seam) ─────────────────────────────


class FakeSession:
    def __init__(self):
        self.added: list = []
        self.flushed = 0

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        self.flushed += 1


def _doc() -> Document:
    return Document(id=uuid.uuid4(), case_id=uuid.uuid4(), filename="x.txt", file_path="p", file_type="text/plain", file_size=1)


async def test_index_embeds_all_chunks_in_one_batch_call(monkeypatch):
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.ai_gateway, "embeddings_live", lambda: True)  # a real vector engine is configured
    batches = []

    async def fake_embed(texts, *, task_type="RETRIEVAL_DOCUMENT", timeout_s=30.0):
        batches.append((list(texts), task_type))
        return [[float(i)] * 3 for i in range(len(texts))], True

    monkeypatch.setattr(docs.ai_gateway, "embed_texts", fake_embed)
    session = FakeSession()
    n = await docs.index_document_chunks(session, _doc(), "alpha beta gamma " * 120)
    assert n > 1 and len(batches) == 1 and len(batches[0][0]) == n
    assert batches[0][1] == "RETRIEVAL_DOCUMENT"
    chunks = [o for o in session.added if isinstance(o, DocumentChunk)]
    assert [c.chunk_index for c in chunks] == list(range(n))
    assert all(c.embedding is not None for c in chunks)


async def test_index_stores_null_not_a_stand_in_when_live_embedding_fails(monkeypatch):
    """Two vector spaces must never share one column: a failed live call stores NULL."""
    monkeypatch.setattr(docs.ai_gateway, "ai_live", lambda: True)
    monkeypatch.setattr(docs.ai_gateway, "embeddings_live", lambda: True)  # a real vector engine is configured

    async def fake_embed(texts, **_k):
        return [[0.1] * 3 for _ in texts], False  # the gateway's offline stand-in

    monkeypatch.setattr(docs.ai_gateway, "embed_texts", fake_embed)
    session = FakeSession()
    n = await docs.index_document_chunks(session, _doc(), "some readable text " * 40)
    chunks = [o for o in session.added if isinstance(o, DocumentChunk)]
    assert n == len(chunks) > 0 and all(c.embedding is None for c in chunks)


async def test_index_in_demo_mode_keeps_the_offline_vectors(demo_mode):
    session = FakeSession()
    n = await docs.index_document_chunks(session, _doc(), "some readable text " * 40)
    chunks = [o for o in session.added if isinstance(o, DocumentChunk)]
    assert n == len(chunks) > 0 and all(c.embedding is not None for c in chunks)


async def test_index_nothing_for_empty_text(demo_mode):
    session = FakeSession()
    assert await docs.index_document_chunks(session, _doc(), "  \n ") == 0
    assert session.added == []


# ───────────────────────────── who may delete ─────────────────────────────


def _user(role: UserRole) -> User:
    return User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex[:6]}@x.in", full_name="T", role=role)


def _doc_by(user: User | None, age_hours: float) -> Document:
    d = _doc()
    d.uploaded_by = user.id if user else None
    d.created_at = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    return d


def test_advocates_can_delete_any_document():
    for role in (UserRole.SENIOR_ADVOCATE, UserRole.JUNIOR_ADVOCATE):
        assert docs._can_delete(_user(role), _doc_by(None, 500))


def test_paralegal_can_delete_only_own_recent_uploads():
    p = _user(UserRole.PARALEGAL)
    other = _user(UserRole.PARALEGAL)
    assert docs._can_delete(p, _doc_by(p, 1))
    assert not docs._can_delete(p, _doc_by(p, 30))  # own, but older than a day
    assert not docs._can_delete(p, _doc_by(other, 1))  # somebody else's
    assert not docs._can_delete(p, _doc_by(None, 1))


def test_naive_timestamps_are_treated_as_utc():
    p = _user(UserRole.PARALEGAL)
    d = _doc_by(p, 1)
    d.created_at = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(tzinfo=None)
    assert docs._can_delete(p, d)


# ───────────────────────────── serialised shape ─────────────────────────────


def test_serialize_has_the_additive_fields_and_a_plain_notice():
    d = _doc()
    d.created_at = datetime.now(timezone.utc)
    d.extracted_text = docs.PLACEHOLDER_TEXT
    d.ocr_status, d.text_language, d.uploaded_by = "placeholder", None, uuid.uuid4()
    out = docs._serialize(d, chunks_count=0, uploaded_by_name="Clerk Nair")
    for key in ("id", "case_id", "filename", "file_type", "file_size", "extracted_text_preview", "chunks_count",
                "created_at", "ocr_status", "text_language", "uploaded_by", "uploaded_by_name", "notice"):
        assert key in out
    assert out["ocr_status"] == "placeholder" and out["chunks_count"] == 0
    assert out["notice"] == docs.NOTICE_UNREADABLE
    lowered = out["notice"].lower()
    assert not any(w in lowered for w in ("ocr", "gemini", "model", "embedding", " ai "))

    d.ocr_status = "text"
    assert docs._serialize(d, chunks_count=3, uploaded_by_name=None)["notice"] is None


async def test_on_device_reader_takes_over_when_the_cloud_reader_fails(monkeypatch):
    """No cloud reader answer (quota, outage, or AI_MODE=local): the page is read on this computer instead."""
    monkeypatch.setattr(docs.settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(docs.settings, "LOCAL_OCR", True)

    async def failing(*_a, **_k):
        return docs.ai_gateway.LLMResult(ok=False, error="429 quota")

    async def local_read(data, **_k):
        return "शपथ पत्र\nसर्वे नंबर 45/2"

    monkeypatch.setattr(docs.ai_gateway, "generate_text", failing)
    monkeypatch.setattr(docs.local_ocr, "read_image", local_read)
    res = await docs.extract_document_text(_png("white", draw_text="x"), ".png")
    assert res.ocr_status == "ocr" and "45/2" in res.text
