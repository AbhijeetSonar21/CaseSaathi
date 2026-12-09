"""
Documents: reading an image and a scanned PDF with the real service (uses the Gemini key; runs only in live mode).

  docker compose exec -T -e CS_AI_MODE=live backend python -m pytest tests/features/test_documents_ocr_live.py -q

The pictures are drawn here with known text, so the check is exact: the read text must contain the numbers
and the case number as written, and the file must be labelled as read from an image.
"""

from __future__ import annotations

import io
import re

import pytest

from config import settings
from routers import documents as docs

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not settings.has_gemini, reason="needs a Gemini key"),
]

LINES = [
    "NOTICE under Section 125 CrPC",
    "Case No. RCS/2026/412",
    "Monthly rent Rs. 45,000 due 14 February 2027",
]


def _page_image():
    PIL = pytest.importorskip("PIL")  # noqa: F841
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (1000, 300), "white")
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=30)
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    for i, line in enumerate(LINES):
        draw.text((30, 30 + i * 70), line, fill="black", font=font)
    return im


def _flat(text: str) -> str:
    return re.sub(r"[\s,]+", "", text).lower()


def _assert_reads_the_notice(text: str) -> None:
    flat = _flat(text)
    assert "rcs/2026/412" in flat, text
    assert "45000" in flat, text
    assert "125" in flat, text
    assert "14february2027" in flat or "14feb2027" in flat, text


async def test_a_photo_of_a_notice_is_read_exactly():
    buf = io.BytesIO()
    _page_image().save(buf, "PNG")
    res = await docs.extract_document_text(buf.getvalue(), ".png")
    assert res.ocr_status == "ocr" and res.readable
    _assert_reads_the_notice(res.text)
    assert docs.detect_text_language(res.text) == "en"


async def test_a_scanned_pdf_is_read_page_by_page():
    buf = io.BytesIO()
    _page_image().save(buf, "PDF")  # a PDF that holds only a picture: no digital text
    res = await docs.extract_document_text(buf.getvalue(), ".pdf")
    assert res.ocr_status == "ocr" and res.readable
    assert "[Page 1]" in res.text
    _assert_reads_the_notice(res.text)


async def test_a_blank_page_gets_a_placeholder_not_invented_text():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "white").save(buf, "PNG")
    res = await docs.extract_document_text(buf.getvalue(), ".png")
    assert res.ocr_status == "placeholder" and res.text == docs.PLACEHOLDER_TEXT


async def test_a_page_with_only_a_border_and_a_stamp_shape_has_no_invented_text():
    """Not flat (so the reader is asked), but there is nothing written on it."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (600, 400), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((20, 20, 580, 380), outline="gray", width=3)
    d.ellipse((220, 120, 380, 280), outline="gray", width=4)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    res = await docs.extract_document_text(buf.getvalue(), ".png")
    if res.ocr_status == "ocr":
        assert len(re.sub(r"\W+", "", res.text)) < 40, res.text
    else:
        assert res.ocr_status == "placeholder" and res.text == docs.PLACEHOLDER_TEXT
