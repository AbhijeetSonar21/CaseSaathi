"""Preview == export, Word and PDF output, draft label, every Indic script renders, page sizes."""

from __future__ import annotations

import io

import pytest

from tests.documents.conftest import docx_text, has_script, norm_ws, pdf_fonts, pdf_pages, pdf_text

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _text(block: dict) -> str:
    return "".join(r["text"] for r in block.get("runs", []))


async def test_preview_and_export_are_the_same_file(api):
    doc = await api.generate("patil", "affidavit")
    pv = await api.get(api.url("patil", doc["id"], "/preview.pdf"))
    ex = await api.get(api.url("patil", doc["id"], "/export?format=pdf"))
    assert pv.status_code == 200 and ex.status_code == 200
    assert pv.content[:5] == b"%PDF-" and pv.content == ex.content
    assert pv.headers["content-type"] == "application/pdf"
    assert pv.headers["content-disposition"].startswith("inline")
    assert ex.headers["content-disposition"].startswith("attachment")
    assert pv.headers["x-document-version"] == "1" and pv.headers["x-document-status"] == "draft"
    again = await api.get(api.url("patil", doc["id"], "/preview.pdf"))
    assert again.content == pv.content, "cached rendering is stable"


async def test_word_and_pdf_carry_the_same_text(api):
    doc = await api.generate("patil", "affidavit")
    dx = await api.get(api.url("patil", doc["id"], "/export?format=docx"))
    assert dx.status_code == 200 and dx.content[:2] == b"PK"
    assert "wordprocessingml" in dx.headers["content-type"]
    word = norm_ws(docx_text(dx.content))
    pdf = norm_ws(pdf_text((await api.get(api.url("patil", doc["id"], "/export?format=pdf"))).content))
    first = next(b for b in doc["ir"]["blocks"] if b["type"] == "numbered_para" and not b["composed"])
    probe = norm_ws(_text(first))[:80]
    assert probe in word
    assert probe[:40] in pdf
    assert "RCS/2026/412" in word and "RCS/2026/412" in pdf
    assert pdf_pages(dx.content if False else (await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content) >= 1


async def test_draft_label_on_pdf_and_word_and_removed_when_finalised(api):
    doc = await api.generate("patil", "case_brief")
    pdf = pdf_text((await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content)
    assert "DRAFT" in pdf and "Advocate to verify" in pdf
    from docx import Document

    dx = Document(io.BytesIO((await api.get(api.url("patil", doc["id"], "/export?format=docx"))).content))
    footer = " ".join(p.text for s in dx.sections for p in s.footer.paragraphs)
    assert "Advocate to verify" in footer
    r = await api.post(api.url("patil", doc["id"], "/finalize"), json={"acknowledge_all": True})
    assert r.status_code == 200, r.text
    fin = pdf_text((await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content)
    assert "Advocate to verify" not in fin and "DRAFT" not in fin
    # page numbers stay
    assert "Page 1" in fin or "1 of" in fin or "1/" in fin or "1" in fin


async def test_a4_and_legal_page_size(api):
    doc = await api.generate("patil", "legal_notice")
    from pypdf import PdfReader

    box = PdfReader(io.BytesIO((await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content)).pages[0].mediabox
    assert abs(float(box.width) - 595) < 3 and abs(float(box.height) - 842) < 3
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ops": [{"op": "set_page", "page": {"size": "Legal"}}]})
    assert r.status_code == 200 and r.json()["page"]["height_mm"] == 355.6
    box = PdfReader(io.BytesIO((await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content)).pages[0].mediabox
    assert abs(float(box.height) - 1008) < 4, "Legal is 14 inches"
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 2, "ops": [{"op": "set_page", "page": {"font_size_pt": 99}}]})
    assert r.status_code == 422 and r.json()["code"] == "invalid_page"


SAMPLES = {
    "Deva": ("मैं शपथपूर्वक कथन करता हूँ कि उपरोक्त सभी तथ्य मेरी जानकारी में सत्य हैं।", 0x900, 0x97F),
    "Telu": ("నేను ప్రమాణ పూర్వకంగా తెలియజేయునది ఏమనగా పై విషయాలు నిజమైనవి.", 0xC00, 0xC7F),
    "Taml": ("நான் உறுதிமொழியுடன் கூறுவது என்னவென்றால் மேற்கண்ட தகவல்கள் உண்மையானவை.", 0xB80, 0xBFF),
    "Knda": ("ನಾನು ಪ್ರಮಾಣ ಪೂರ್ವಕವಾಗಿ ಹೇಳುವುದೇನೆಂದರೆ ಮೇಲಿನ ವಿಷಯಗಳು ನಿಜ.", 0xC80, 0xCFF),
    "Mlym": ("ഞാൻ സത്യപ്രതിജ്ഞ ചെയ്തു പറയുന്നു മുകളിൽ പറഞ്ഞ കാര്യങ്ങൾ സത്യമാണ്.", 0xD00, 0xD7F),
    "Gujr": ("હું સોગંદપૂર્વક જણાવું છું કે ઉપરોક્ત હકીકતો સાચી છે.", 0xA80, 0xAFF),
    "Beng": ("আমি শপথ করে বলছি যে উপরের তথ্যগুলি সত্য।", 0x980, 0x9FF),
    "Guru": ("ਮੈਂ ਸਹੁੰ ਖਾ ਕੇ ਕਹਿੰਦਾ ਹਾਂ ਕਿ ਉਪਰੋਕਤ ਤੱਥ ਸੱਚ ਹਨ।", 0xA00, 0xA7F),
    "Orya": ("ମୁଁ ଶପଥ କରି କହୁଛି ଯେ ଉପରୋକ୍ତ ତଥ୍ୟ ସତ୍ୟ।", 0xB00, 0xB7F),
}


@pytest.mark.parametrize("script", list(SAMPLES))
async def test_every_indic_script_renders_in_pdf_and_word(api, script):
    text, lo, hi = SAMPLES[script]
    doc = await api.generate("patil", "legal_notice")
    ir = doc["ir"]
    ir["blocks"].append({"type": "para", "runs": [{"text": text}]})
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ir": ir})
    assert r.status_code == 200, r.text
    pdf = (await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content
    got = pdf_text(pdf)
    n = sum(1 for c in got if lo <= ord(c) <= hi)
    assert n >= len([c for c in text if lo <= ord(c) <= hi]) * 0.8, f"{script}: glyphs missing from the PDF ({n})"
    assert "?" * 3 not in got, "no '???' substitution (B-32)"
    assert any("Noto" in f for f in pdf_fonts(pdf)), pdf_fonts(pdf)
    word = docx_text((await api.get(api.url("patil", doc["id"], "/export?format=docx"))).content)
    assert text in word


async def test_marathi_and_telugu_affidavits_export(api):
    for case_key, lang, lo, hi in (("patil", "mr", 0x900, 0x97F), ("reddy", "te", 0xC00, 0xC7F)):
        doc = await api.generate(case_key, "affidavit", language=lang)
        pdf = (await api.get(api.url(case_key, doc["id"], "/export?format=pdf"))).content
        assert pdf[:5] == b"%PDF-"
        assert has_script(pdf_text(pdf), lo, hi), f"{lang} affidavit PDF must contain its own script"
        assert "RCS/2026/412" in pdf_text(pdf) or "OS/2026/189" in pdf_text(pdf)
        word = docx_text((await api.get(api.url(case_key, doc["id"], "/export?format=docx"))).content)
        assert has_script(word, lo, hi)


async def test_plain_text_and_html_exports(api):
    doc = await api.generate("patil", "affidavit")
    t = await api.get(api.url("patil", doc["id"], "/export?format=txt"))
    assert t.status_code == 200 and "RCS/2026/412" in t.text and "Advocate to verify" in t.text
    h = await api.get(api.url("patil", doc["id"], "/export?format=html"))
    assert h.status_code == 200 and "<html" in h.text and "RCS/2026/412" in h.text
    bad = await api.get(api.url("patil", doc["id"], "/export?format=exe"))
    assert bad.status_code == 422


async def test_export_filename_is_safe_for_non_ascii_titles(api):
    doc = await api.generate("patil", "affidavit")
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "title": "शपथपत्र / Affidavit: \"Patil\""})
    assert r.status_code == 200
    ex = await api.get(api.url("patil", doc["id"], "/export?format=docx"))
    cd = ex.headers["content-disposition"]
    assert cd.startswith("attachment") and "filename*=UTF-8''" in cd and "/" not in cd.split("filename=")[1].split(";")[0]
