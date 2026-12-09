"""Court formats: upload (Word and PDF), parsing, fill/style rendering, rules and access."""

from __future__ import annotations

import io

import pytest

from tests.documents.conftest import docx_text, norm_ws, pdf_text

pytestmark = pytest.mark.asyncio(loop_scope="session")

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _make_format(*, font="Arial", size=11, margins=(20, 20, 35, 20), placeholders=True, body_marker=True, header="HIGH COURT FORMAT") -> bytes:
    from docx import Document
    from docx.shared import Mm, Pt

    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = (Mm(m) for m in margins)
    st = d.styles["Normal"]
    st.font.name = font
    st.font.size = Pt(size)
    s.header.paragraphs[0].text = header
    p = d.add_paragraph()
    p.add_run("IN THE COURT OF " + ("{{court_name}}" if placeholders else "THE JUDGE")).bold = True
    d.add_paragraph("Case No. " + ("{{case_number}}" if placeholders else "123 of 2020"))
    d.add_paragraph(("{{plaintiff}}" if placeholders else "Plaintiff") + "  ...  Plaintiff")
    d.add_paragraph("Versus")
    d.add_paragraph(("{{defendant}}" if placeholders else "Defendant") + "  ...  Defendant")
    d.add_paragraph("AFFIDAVIT")
    if body_marker and placeholders:
        d.add_paragraph("{{BODY}}")
    d.add_paragraph("Place: {{place}}    Date: {{date}}" if placeholders else "Signed at the court premises.")
    d.add_paragraph("DEPONENT")
    return _save(d)


def _save(d) -> bytes:
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


async def _upload(api, data: bytes, filename: str, user="sharma", **form):
    return await api.post("/api/templates", user, files={"file": (filename, data, DOCX_MIME)}, data=form)


async def test_samples_are_seeded_and_listable(api):
    r = await api.get("/api/templates")
    assert r.status_code == 200
    keys = {t["doc_type"] for t in r.json() if t["is_sample"]}
    assert {"affidavit", "legal_notice", "vakalatnama"} <= keys
    one = (await api.get(f"/api/templates/{next(t['id'] for t in r.json() if t['is_sample'])}")).json()
    assert one["spec"]["page"]["size"] == "A4" and one["source_format"] == "docx" and one["known_fields"]
    f = await api.get(f"/api/templates/{one['id']}/file")
    assert f.status_code == 200 and f.content[:2] == b"PK" and "wordprocessingml" in f.headers["content-type"]
    pv = await api.get(f"/api/templates/{one['id']}/preview.pdf")
    assert pv.status_code == 200 and pv.content[:5] == b"%PDF-"
    r = await api.get("/api/templates?doc_type=affidavit")
    assert r.status_code == 200 and all(t["doc_type"] == "affidavit" for t in r.json())


async def test_sample_formats_are_read_only(api):
    sample = next(t for t in (await api.get("/api/templates")).json() if t["is_sample"])
    assert (await api.delete(f"/api/templates/{sample['id']}")).status_code == 403
    assert (await api.patch(f"/api/templates/{sample['id']}", json={"name": "x"})).status_code == 403


async def test_upload_docx_is_parsed_into_a_reviewable_spec(api):
    r = await _upload(api, _make_format(), "My Court Format.docx", name="Pune affidavit format", doc_type="affidavit")
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["name"] == "Pune affidavit format" and t["status"] == "needs_review" and t["source_format"] == "docx"
    spec = t["spec"]
    assert spec["mode"] == "fill" and spec["page"]["size"] == "A4"
    m = spec["page"]["margins_mm"]
    assert (round(m["top"]), round(m["left"]), round(m["right"])) == (20, 35, 20)
    assert spec["typography"]["font_family"] == "Arial" and spec["typography"]["font_size_pt"] == 11
    fields = {p["field"] for p in spec["placeholders"]}
    assert {"court_name", "case_number", "plaintiff", "defendant"} <= fields
    assert spec["body_marker"]
    assert t["summary"]["unmatched_placeholders"] == 0
    # review: map nothing, mark ready
    r = await api.patch(f"/api/templates/{t['id']}", json={"status": "ready", "name": "Pune affidavit (reviewed)"})
    assert r.status_code == 200 and r.json()["status"] == "ready" and r.json()["name"].endswith("(reviewed)")
    await api.delete(f"/api/templates/{t['id']}")


async def test_fill_mode_keeps_the_formats_page_font_header_and_inserts_the_body(api):
    t = (await _upload(api, _make_format(), "fmt.docx", doc_type="affidavit")).json()
    doc = await api.generate("patil", "affidavit", template_id=t["id"])
    assert doc["template"]["id"] == t["id"] and doc["template"]["mode"] == "fill"
    assert doc["page"]["margins_mm"]["left"] == 35 and doc["page"]["font_family"] == "Arial"
    dx = (await api.get(api.url("patil", doc["id"], "/export?format=docx"))).content
    from docx import Document

    out = Document(io.BytesIO(dx))
    sec = out.sections[0]
    assert round(sec.left_margin.mm) == 35 and round(sec.top_margin.mm) == 20 and round(sec.right_margin.mm) == 20
    assert "HIGH COURT FORMAT" in " ".join(p.text for p in sec.header.paragraphs)
    text = docx_text(dx)
    assert "RCS/2026/412" in text and "{{" not in text, "placeholders are filled"
    assert "{{BODY}}" not in text
    first = next(b for b in doc["ir"]["blocks"] if b["type"] == "numbered_para" and not b["composed"])
    assert norm_ws("".join(r["text"] for r in first["runs"]))[:60] in norm_ws(text)
    fonts = {r.font.name for p in out.paragraphs for r in p.runs if r.text.strip() and r.font.name}
    assert fonts <= {"Arial"} or "Arial" in fonts, fonts
    assert out.styles["Normal"].font.name == "Arial" and out.styles["Normal"].font.size.pt == 11
    pdf = pdf_text((await api.get(api.url("patil", doc["id"], "/preview.pdf"))).content)
    assert "HIGH COURT FORMAT" in pdf and "RCS/2026/412" in pdf
    await api.delete(f"/api/legal-docs/{doc['id']}")
    await api.delete(f"/api/templates/{t['id']}")


async def test_style_mode_applies_page_setup_of_a_format_without_placeholders(api):
    t = (await _upload(api, _make_format(font="Georgia", size=14, margins=(30, 30, 45, 30), placeholders=False, header="PLAIN FORMAT"), "plain.docx", doc_type="legal_notice")).json()
    assert t["spec"]["mode"] == "style"
    doc = await api.generate("patil", "legal_notice", template_id=t["id"])
    dx = (await api.get(api.url("patil", doc["id"], "/export?format=docx"))).content
    from docx import Document

    out = Document(io.BytesIO(dx))
    assert round(out.sections[0].left_margin.mm) == 45 and round(out.sections[0].top_margin.mm) == 30
    assert "PLAIN FORMAT" in " ".join(p.text for p in out.sections[0].header.paragraphs)
    assert out.styles["Normal"].font.size.pt == 14
    await api.delete(f"/api/templates/{t['id']}")


async def test_pdf_format_is_accepted_and_applied_by_rebuilding_the_page_style(api):
    from services.documents.pdf import convert_to_pdf

    pdf = await convert_to_pdf(_make_format(font="Liberation Serif", size=12, margins=(25, 25, 40, 25)))
    r = await api.post("/api/templates", files={"file": ("court-format.pdf", pdf, "application/pdf")}, data={"doc_type": "affidavit"})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["source_format"] == "pdf" and t["spec"]["mode"] == "style" and t["spec"]["page"]["size"] == "A4"
    assert t["spec"]["page"]["margins_mm"]["left"] >= 20
    doc = await api.generate("patil", "affidavit", template_id=t["id"])
    assert doc["template"]["source_format"] == "pdf"
    ex = await api.get(api.url("patil", doc["id"], "/export?format=pdf"))
    assert ex.status_code == 200 and "RCS/2026/412" in pdf_text(ex.content)
    back = await api.get(f"/api/templates/{t['id']}/file")
    assert back.content == pdf
    pv = await api.get(f"/api/templates/{t['id']}/preview.pdf")
    assert pv.content == pdf
    await api.delete(f"/api/templates/{t['id']}")


async def test_bad_uploads_are_rejected_in_plain_words(api):
    r = await api.post("/api/templates", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400 and "Word (.docx) or PDF" in r.json()["detail"]
    r = await api.post("/api/templates", files={"file": ("fake.docx", b"PK\x03\x04 not really", DOCX_MIME)})
    assert r.status_code == 400
    r = await api.post("/api/templates", files={"file": ("empty.docx", b"", DOCX_MIME)})
    assert r.status_code == 400
    r = await api.post("/api/templates", files={"file": ("old.doc", b"\xd0\xcf\x11\xe0" + b"0" * 50, "application/msword")})
    assert r.status_code == 400 and ".docx" in r.json()["detail"]
    r = await api.post("/api/templates", files={"file": ("big.pdf", b"%PDF-1.4\n" + b"0" * (16 * 1024 * 1024), "application/pdf")})
    assert r.status_code == 413
    r = await _upload(api, _make_format(), "x.docx", doc_type="not_a_type")
    assert r.status_code == 400


async def test_template_must_match_document_type(api):
    t = (await _upload(api, _make_format(), "fmt.docx", doc_type="affidavit")).json()
    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "legal_notice", "template_id": t["id"]})
    assert r.status_code == 400 and "set up for" in r.json()["detail"]
    await api.delete(f"/api/templates/{t['id']}")


async def test_only_owner_or_senior_can_change_or_delete(api):
    t = (await _upload(api, _make_format(), "mine.docx", user="verma", doc_type="affidavit")).json()
    assert (await api.patch(f"/api/templates/{t['id']}", user="nair", json={"name": "hijack"})).status_code == 403
    assert (await api.delete(f"/api/templates/{t['id']}", user="nair")).status_code == 403
    assert (await api.patch(f"/api/templates/{t['id']}", user="verma", json={"name": "mine, renamed"})).status_code == 200
    assert (await api.delete(f"/api/templates/{t['id']}", user="sharma")).status_code == 200  # senior may
    assert (await api.get(f"/api/templates/{t['id']}")).status_code == 404


async def test_deleting_a_format_keeps_drafts_made_with_it(api):
    t = (await _upload(api, _make_format(), "fmt.docx", doc_type="affidavit")).json()
    doc = await api.generate("patil", "affidavit", template_id=t["id"])
    r = await api.delete(f"/api/templates/{t['id']}")
    assert r.status_code == 200 and r.json()["drafts_using"] == 1
    after = (await api.get(api.url("patil", doc["id"]))).json()
    assert after["template_id"] is None and after["content"].strip()
    assert (await api.get(api.url("patil", doc["id"], "/export?format=pdf"))).status_code == 200


async def test_spec_edit_remaps_a_placeholder_and_changes_the_fill(api):
    data = _make_format()
    from docx import Document

    d = Document(io.BytesIO(data))
    d.add_paragraph("Counsel: {{counsel}}")
    t = (await _upload(api, _save(d), "fmt.docx", doc_type="affidavit")).json()
    unmatched = [p for p in t["spec"]["placeholders"] if not p["field"]]
    assert any(p["token"] == "{{counsel}}" for p in unmatched) or any(p["field"] == "advocate_name" for p in t["spec"]["placeholders"])
    phs = [({**p, "field": "advocate_name"} if p["token"] == "{{counsel}}" else p) for p in t["spec"]["placeholders"]]
    r = await api.patch(f"/api/templates/{t['id']}", json={"spec": {"placeholders": phs}})
    assert r.status_code == 200 and r.json()["status"] == "ready"
    doc = await api.generate("patil", "affidavit", template_id=t["id"])
    dx = docx_text((await api.get(api.url("patil", doc["id"], "/export?format=docx"))).content)
    assert "{{counsel}}" not in dx and "Sharma" in dx
    await api.delete(f"/api/templates/{t['id']}")


async def test_apply_a_format_to_an_existing_draft(api):
    t = (await _upload(api, _make_format(margins=(22, 22, 33, 22)), "fmt.docx", doc_type="affidavit")).json()
    doc = await api.generate("patil", "affidavit")
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "template_id": t["id"]})
    assert r.status_code == 200 and r.json()["template"]["id"] == t["id"] and r.json()["page"]["margins_mm"]["left"] == 33
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 2, "clear_template": True})
    assert r.status_code == 200 and r.json()["template"] is None
    await api.delete(f"/api/templates/{t['id']}")
