"""Uploaded case documents open inline: PDF, Word, images, TIFF and text, per-page text, access."""

from __future__ import annotations

import io
import uuid

import pytest

from tests.documents.conftest import pdf_pages

pytestmark = pytest.mark.asyncio(loop_scope="session")

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx(pages: int = 3, marker: str = "WITNESS STATEMENT") -> bytes:
    from docx import Document
    from docx.enum.text import WD_BREAK

    d = Document()
    for i in range(pages):
        d.add_paragraph(f"{marker} page {i + 1}: the order dated 5 March 2026 is annexed.")
        if i < pages - 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def _png(w=320, h=120) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (w, h), "white")
    ImageDraw.Draw(im).text((10, 40), "SCANNED ORDER 12", fill="black")
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _tiff(frames=2) -> bytes:
    from PIL import Image, ImageDraw

    ims = []
    for i in range(frames):
        im = Image.new("RGB", (300, 150), "white")
        ImageDraw.Draw(im).text((10, 40), f"TIFF PAGE {i + 1}", fill="black")
        ims.append(im)
    b = io.BytesIO()
    ims[0].save(b, "TIFF", save_all=True, append_images=ims[1:])
    return b.getvalue()


async def _upload(api, case_key, name, data, mime, user="sharma"):
    r = await api.post(f"/api/cases/{api.case(case_key)}/documents", user, files={"file": (name, data, mime)})
    assert r.status_code == 201, f"{name}: {r.status_code} {r.text[:300]}"
    return r.json()


def _id(doc: dict) -> str:
    return doc.get("id") or doc["document"]["id"]


async def test_pdf_is_served_inline_as_stored(api):
    from services.documents.pdf import convert_to_pdf

    pdf = await convert_to_pdf(_docx(2, "ORDER SHEET"))
    doc = await _upload(api, "patil", "order sheet.pdf", pdf, "application/pdf")
    r = await api.get(f"/api/documents/{_id(doc)}/view")
    assert r.status_code == 200 and r.content == pdf
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"
    p = (await api.get(f"/api/documents/{_id(doc)}/pages")).json()
    assert p["kind"] == "pdf" and p["page_count"] == 2 and p["viewable"] is True
    assert [x["page"] for x in p["pages"]] == [1, 2]
    assert "ORDER SHEET page 2" in p["pages"][1]["text"] and p["readable"] is True
    assert p["view_url"].endswith("/view")
    q = (await api.get(f"/api/documents/{_id(doc)}/pages?q=order dated")).json()
    assert {m["page"] for m in q["matches"]} == {1, 2}


async def test_word_document_is_converted_to_pdf_with_page_text(api):
    doc = await _upload(api, "patil", "statement.docx", _docx(3), DOCX_MIME)
    r = await api.get(f"/api/documents/{_id(doc)}/view")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
    assert pdf_pages(r.content) == 3
    p = (await api.get(f"/api/documents/{_id(doc)}/pages")).json()
    assert p["kind"] == "word" and p["page_count"] == 3
    assert all("WITNESS STATEMENT page" in x["text"] for x in p["pages"])
    again = await api.get(f"/api/documents/{_id(doc)}/view")
    assert again.content == r.content, "the converted file is cached"


async def test_image_is_served_as_is_and_tiff_becomes_pdf(api):
    png = _png()
    doc = await _upload(api, "patil", "scan.png", png, "image/png")
    r = await api.get(f"/api/documents/{_id(doc)}/view")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == png
    p = (await api.get(f"/api/documents/{_id(doc)}/pages")).json()
    assert p["kind"] == "image" and p["page_count"] == 1 and p["viewable"] is True

    tif = await _upload(api, "patil", "scan.tiff", _tiff(2), "image/tiff")
    r = await api.get(f"/api/documents/{_id(tif)}/view")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert pdf_pages(r.content) == 2
    assert (await api.get(f"/api/documents/{_id(tif)}/pages")).json()["page_count"] == 2


async def test_text_file_is_shown_as_text(api):
    doc = await _upload(api, "patil", "note.txt", "Hearing note: मराठी text and English.".encode("utf-8"), "text/plain")
    r = await api.get(f"/api/documents/{_id(doc)}/view")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain") and "मराठी" in r.text


async def test_viewer_access_rules(api):
    from sqlalchemy import select

    from database import async_session_factory
    from models import CaseParticipant, User

    doc = await _upload(api, "mehta", "file.docx", _docx(1), DOCX_MIME)
    assert (await api.get(f"/api/documents/{_id(doc)}/view", "nair")).status_code == 200  # a participant
    assert (await api.get(f"/api/documents/{uuid.uuid4()}/view")).status_code == 404
    assert (await api.get(f"/api/documents/{uuid.uuid4()}/pages")).status_code == 404
    async with async_session_factory() as s:
        nair = (await s.execute(select(User).where(User.email == "clerk.nair@casesaathi.in"))).scalar_one()
        part = (await s.execute(select(CaseParticipant).where(CaseParticipant.case_id == uuid.UUID(api.case("mehta")), CaseParticipant.user_id == nair.id))).scalar_one()
        role = part.role
        await s.delete(part)
        await s.commit()
    try:
        assert (await api.get(f"/api/documents/{_id(doc)}/view", "nair")).status_code == 403
        assert (await api.get(f"/api/documents/{_id(doc)}/pages", "nair")).status_code == 403
    finally:
        async with async_session_factory() as s:
            s.add(CaseParticipant(case_id=uuid.UUID(api.case("mehta")), user_id=nair.id, role=role))
            await s.commit()


async def test_viewing_is_audited(api):
    from sqlalchemy import select

    from database import async_session_factory
    from models import AuditLog

    doc = await _upload(api, "joshi", "audited.png", _png(), "image/png")
    await api.get(f"/api/documents/{_id(doc)}/view")
    async with async_session_factory() as s:
        n = (await s.execute(select(AuditLog).where(AuditLog.action == "document_viewed", AuditLog.details["document_id"].as_string() == _id(doc)))).scalars().all()
    assert len(n) == 1
