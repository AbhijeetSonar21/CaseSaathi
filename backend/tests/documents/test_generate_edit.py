"""Generation, structure, placeholders, lint, editing, versions, finalise, restore, translate (Demo Mode)."""

from __future__ import annotations

import pytest

from tests.documents.conftest import norm_ws

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _blocks(doc: dict, type_: str) -> list[dict]:
    return [b for b in doc["ir"]["blocks"] if b["type"] == type_]


def _first_numbered(doc: dict) -> dict:
    return _blocks(doc, "numbered_para")[0]


def _text(block: dict) -> str:
    return "".join(r["text"] for r in block.get("runs", []))


async def test_doc_types_catalogue(api):
    r = await api.get("/api/legal-doc-types")
    assert r.status_code == 200
    keys = {t["key"] for t in r.json()["types"]}
    assert {"affidavit", "plaint", "written_statement", "legal_notice", "vakalatnama", "bail_application"} <= keys
    langs = {l["code"] for l in r.json()["languages"]}
    assert {"en", "hi", "mr", "te", "ta"} <= langs


@pytest.mark.parametrize(
    "doc_type", ["affidavit", "plaint", "written_statement", "legal_notice", "vakalatnama", "bail_application"]
)
async def test_every_court_type_generates_a_valid_ir(api, doc_type):
    doc = await api.generate("patil", doc_type)
    ir = doc["ir"]
    assert ir["schema_version"] == 1 and ir["doc_type"] == doc["doc_type"]
    assert doc["status"] == "draft" and doc["version"] == 1
    types = [b["type"] for b in ir["blocks"]]
    if doc_type != "legal_notice":  # a notice is an advocate's letter, not a court filing
        assert types[0] == "court_header"
    assert "signature" in types
    ids = [b["id"] for b in ir["blocks"]]
    assert len(ids) == len(set(ids))
    assert doc["ai_label"] == "AI-assisted · Advocate to verify"
    assert doc["content"].strip()
    assert doc["page"]["width_mm"] == 210 and doc["page"]["margins_mm"]["left"] == 38.1


async def test_affidavit_composed_blocks_come_from_the_record_not_the_model(api):
    doc = await api.generate("patil", "affidavit")
    ir = doc["ir"]
    header = _blocks(doc, "court_header")[0]
    assert header["composed"] is True
    assert any("PUNE" in ln.upper() or "COURT" in ln.upper() for ln in header["lines"])
    cause = _blocks(doc, "cause_title")[0]
    assert cause["composed"] is True and "RCS/2026/412" in cause["case_line"]
    assert any("Patil" in p["name"] for p in cause["left"] + cause["right"])
    ver = _blocks(doc, "verification")[0]
    assert ver["composed"] is True
    sig = _blocks(doc, "signature")[0]
    assert sig["composed"] is True
    # Narrative paragraphs are written text: not composed, and they cite verified facts of THIS case.
    narrative = [b for b in _blocks(doc, "numbered_para") if not b["composed"]]
    assert narrative, "expected narrative paragraphs"
    cited = {s for b in narrative for r in b["runs"] for s in r["source_ids"]}
    assert cited and cited <= set(doc["sources"].keys())
    assert all(doc["sources"][s]["verified"] for s in cited if doc["sources"][s]["kind"] == "fact")
    assert ir["fields"]["case_number"] == "RCS/2026/412"


async def test_unknown_values_are_visible_placeholders_that_block_finalising(api):
    doc = await api.generate("patil", "affidavit")
    assert doc["missing_placeholders"], "age/occupation are not in the record and must show as placeholders"
    assert any("age" in p.lower() for p in doc["missing_placeholders"])
    lint = doc["lint"]
    assert lint["can_finalize"] is False and lint["blocking_count"] >= 1
    r = await api.post(api.url("patil", doc["id"], "/finalize"), json={"acknowledge_all": True})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "cannot_finalize" and "fill in" in body["detail"].lower()
    assert body["findings"] and body["blocking_count"] >= 1


async def test_fill_placeholders_then_finalize_needs_acknowledgement_then_succeeds(api):
    doc = await api.generate("patil", "affidavit")
    r = await api.patch(
        api.url("patil", doc["id"]),
        json={"base_version": doc["version"], "ops": [{"op": "set_fields", "fields": {
            "deponent_age": "52 years", "deponent_occupation": "Agriculturist", "deponent_address": "12 Shivaji Nagar, Pune",
        }}]},
    )
    assert r.status_code == 200, r.text
    doc2 = r.json()
    assert doc2["version"] == 2
    left = [f for f in doc2["lint"]["findings"] if f["severity"] == "blocking"]
    assert not left, left
    # Composed intro was re-composed with the new values.
    intro_text = norm_ws(" ".join(_text(b) for b in doc2["ir"]["blocks"] if b["type"] == "para"))
    assert "52" in intro_text and "Agriculturist" in intro_text
    review = [f for f in doc2["lint"]["findings"] if f["severity"] == "review"]
    r = await api.post(api.url("patil", doc["id"], "/finalize"), json={"base_version": 2})
    if review:
        assert r.status_code == 422 and r.json()["code"] == "needs_acknowledgement"
        r = await api.post(api.url("patil", doc["id"], "/finalize"), json={"base_version": 2, "acknowledge": [f["id"] for f in review]})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "finalized" and done["finalized_at"] and done["editable"] is False
    # Finalised is read-only until reopened.
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": done["version"], "title": "New title"})
    assert r.status_code == 409 and r.json()["code"] == "finalized"
    r = await api.post(api.url("patil", doc["id"], "/reopen"), json={})
    assert r.status_code == 200 and r.json()["status"] == "draft" and r.json()["version"] == done["version"] + 1


async def test_only_an_advocate_can_finalise(api):
    doc = await api.generate("patil", "case_brief")
    r = await api.post(api.url("patil", doc["id"], "/finalize"), user="nair", json={"acknowledge_all": True})
    assert r.status_code == 403


async def test_lint_catches_invented_date_amount_section_and_name(api):
    doc = await api.generate("patil", "affidavit")
    para = _first_numbered(doc)
    r = await api.patch(
        api.url("patil", doc["id"]),
        json={"base_version": doc["version"], "source": "manual", "ops": [{
            "op": "set_text", "id": para["id"],
            "text": "That on 14 March 2019 the Defendant paid Rs. 7,77,777 under Section 420 of the IPC to Mr. Zebediah Quartermain.",
        }]},
    )
    assert r.status_code == 200, r.text
    types = {f["type"] for f in r.json()["lint"]["findings"] if f["block_id"] == para["id"]}
    assert {"date_not_in_record", "amount_not_in_record", "section_not_in_record", "name_not_in_record"} <= types
    msgs = " ".join(f["message"] for f in r.json()["lint"]["findings"] if f["block_id"] == para["id"])
    assert "not in this case's records" in msgs or "does not appear in this case's records" in msgs or "not mentioned anywhere" in msgs


async def test_unknown_source_id_is_blocking(api):
    doc = await api.generate("patil", "affidavit")
    para = _first_numbered(doc)
    block = dict(para)
    block["runs"] = [{"text": para["runs"][0]["text"], "source_ids": ["00000000-0000-0000-0000-00000000dead"]}]
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": doc["version"], "ops": [{"op": "replace_block", "id": para["id"], "block": block}]})
    assert r.status_code == 200
    assert any(f["type"] == "unknown_source" and f["severity"] == "blocking" for f in r.json()["lint"]["findings"])


async def test_stale_base_version_is_a_readable_409(api):
    doc = await api.generate("patil", "affidavit")
    para = _first_numbered(doc)
    op = {"op": "set_text", "id": para["id"], "text": "That the Plaintiff is the lawful owner."}
    r1 = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ops": [op]})
    assert r1.status_code == 200 and r1.json()["version"] == 2
    r2 = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ops": [op]})
    assert r2.status_code == 409
    body = r2.json()
    assert body["code"] == "stale_version" and body["current_version"] == 2
    assert "reload" in body["detail"].lower() and "someone else" in body["detail"].lower()
    r3 = await api.patch(api.url("patil", doc["id"]), json={"ops": [op]})
    assert r3.status_code == 422 and r3.json()["code"] == "base_version_required"


async def test_edit_ops_insert_move_delete_and_replace_range(api):
    doc = await api.generate("patil", "plaint")
    paras = _blocks(doc, "numbered_para")
    first = paras[0]
    text = _text(first)
    word = text.split()[2]
    start = text.index(word)
    ops = [
        {"op": "replace_range", "id": first["id"], "start": start, "end": start + len(word), "text": "REPLACED", "expect": word},
        {"op": "insert_after", "after_id": first["id"], "block": {"type": "numbered_para", "runs": [{"text": "That a new paragraph is added."}]}},
    ]
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ops": ops, "note": "tidy"})
    assert r.status_code == 200, r.text
    d = r.json()
    nums = [b for b in d["ir"]["blocks"] if b["type"] == "numbered_para"]
    assert "REPLACED" in _text(nums[0]) and _text(nums[1]) == "That a new paragraph is added."
    assert [n["number"] for n in nums] == list(range(1, len(nums) + 1)), "paragraph numbers are consecutive after an insert"
    assert nums[0]["composed"] is False
    new_id = nums[1]["id"]
    # delete the inserted block, then a stale expectation is rejected
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 2, "ops": [{"op": "delete_block", "id": new_id}]})
    assert r.status_code == 200 and all(b["id"] != new_id for b in r.json()["ir"]["blocks"])
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 3, "ops": [
        {"op": "replace_range", "id": first["id"], "start": 0, "end": 4, "text": "X", "expect": "nope"}]})
    assert r.status_code == 409 and r.json()["code"] == "text_changed"


async def test_whole_ir_replace_and_invalid_ir_rejected(api):
    doc = await api.generate("patil", "legal_notice")
    ir = doc["ir"]
    ir["blocks"].append({"type": "para", "runs": [{"text": "Added by the editor."}]})
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ir": ir, "source": "manual"})
    assert r.status_code == 200 and "Added by the editor." in r.json()["content"]
    bad = {"blocks": [{"type": "nonsense"}]}
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 2, "ir": bad})
    assert r.status_code == 422 and r.json()["code"] == "invalid_ir"


async def test_versions_written_and_restore(api, ctx):
    from sqlalchemy import select

    from database import async_session_factory
    from models import RecordVersion

    doc = await api.generate("patil", "affidavit")
    para = _first_numbered(doc)
    original = _text(para)
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "source": "voice", "note": "dictated change", "ops": [
        {"op": "set_text", "id": para["id"], "text": "That this paragraph was dictated afresh."}]})
    assert r.status_code == 200 and r.json()["version"] == 2
    async with async_session_factory() as s:
        rows = (await s.execute(select(RecordVersion).where(RecordVersion.entity_id == __import__("uuid").UUID(doc["id"])).order_by(RecordVersion.version))).scalars().all()
    assert [v.action for v in rows] == ["created", "edited"]
    assert rows[1].source == "voice" and rows[1].note == "dictated change" and rows[1].actor_name
    assert rows[0].data["ir"]["blocks"] and rows[1].data["content"]

    r = await api.post(api.url("patil", doc["id"], "/restore"), json={"version": 1})
    assert r.status_code == 200, r.text
    back = r.json()
    assert back["version"] == 3 and original in " ".join(_text(b) for b in back["ir"]["blocks"] if b["type"] == "numbered_para")
    r = await api.post(api.url("patil", doc["id"], "/restore"), json={"version": 3})
    assert r.status_code == 409
    r = await api.post(api.url("patil", doc["id"], "/restore"), json={"version": 99})
    assert r.status_code == 404


async def test_revise_is_a_suggestion_only_and_accept_goes_through_patch(api):
    doc = await api.generate("patil", "affidavit")
    para = _first_numbered(doc)
    text = _text(para)
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={"block_ids": [para["id"]], "action": "formal", "base_version": 1})
    assert r.status_code == 200, r.text
    sug = r.json()
    assert sug["scope"] == "blocks" and sug["changes"][0]["original"] == text
    assert sug["ai_label"] == "AI-assisted · Advocate to verify"
    after = (await api.get(api.url("patil", doc["id"]))).json()
    assert after["version"] == 1 and _first_numbered(after)["runs"][0]["text"] == text, "revise must not save anything"
    if sug["apply"]:
        r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "source": "selection_edit", "note": "formal", "ops": sug["apply"]})
        assert r.status_code == 200 and r.json()["version"] == 2


async def test_revise_selection_and_actions(api):
    doc = await api.generate("patil", "plaint")
    para = _blocks(doc, "numbered_para")[0]
    text = _text(para)
    s, e = 0, min(len(text), 60)
    for action in ("rephrase", "formal", "shorter", "longer", "fix_grammar"):
        r = await api.post(api.url("patil", doc["id"], "/revise"), json={
            "selection": {"block_id": para["id"], "start": s, "end": e, "text": text[s:e]}, "action": action})
        assert r.status_code == 200, (action, r.text)
        ch = r.json()["changes"][0]
        assert ch["original"] == text[s:e] and ch["apply"]["op"] == "replace_range" and ch["apply"]["expect"] == text[s:e]
    # a selection that no longer matches is a readable 409
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={
        "selection": {"block_id": para["id"], "start": 0, "end": 10, "text": "not this text"}, "action": "formal"})
    assert r.status_code == 409 and "select it again" in r.json()["detail"].lower()
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={"action": "formal"})
    assert r.status_code == 422


async def test_revise_spoken_replacement_is_verbatim_and_linted(api):
    doc = await api.generate("patil", "plaint")
    para = _blocks(doc, "numbered_para")[0]
    text = _text(para)
    spoken = "That the cause of action arose on 3 February 2011 and the sum of Rs. 9,99,999 is due."
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={"block_ids": [para["id"]], "replace_with": spoken, "instruction": "replace with my words"})
    assert r.status_code == 200
    ch = r.json()["changes"][0]
    assert ch["proposed"] == spoken and ch["original"] == text
    kinds = {f["type"] for f in ch["lint"]}
    assert "date_not_in_record" in kinds and "amount_not_in_record" in kinds
    assert r.json()["needs_review"] is True


async def test_revise_custom_instruction_change_x_to_y_in_demo_mode(api):
    doc = await api.generate("patil", "plaint")
    para = next(b for b in _blocks(doc, "numbered_para") if "Patil" in _text(b) or "Plaintiff" in _text(b))
    text = _text(para)
    target = "Plaintiff" if "Plaintiff" in text else "Patil"
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={"block_ids": [para["id"]], "instruction": f"change {target} to Appellant"})
    assert r.status_code == 200
    ch = r.json()["changes"][0]
    assert "Appellant" in ch["proposed"] and target not in ch["proposed"].split("Appellant")[0][-0:]


async def test_translate_makes_a_linked_copy(api):
    doc = await api.generate("patil", "affidavit")
    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "mr"})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["language"] == "mr" and t["translated_from_id"] == doc["id"] and t["id"] != doc["id"]
    assert t["ir"]["language"] == "mr"
    # block ids line up with the original (paragraph-by-paragraph comparison)
    assert [b["id"] for b in t["ir"]["blocks"]] == [b["id"] for b in doc["ir"]["blocks"]]
    assert any(0x900 <= ord(c) <= 0x97F for c in t["content"]), "composed blocks are re-composed in Devanagari"
    # the client stays the deponent: known details (address, role) must not turn into blanks in the copy
    of, tf = doc["ir"]["fields"], t["ir"]["fields"]
    if not of["deponent_address"].startswith("["):
        assert not tf["deponent_address"].startswith("["), tf["deponent_address"]
    assert tf["deponent_role"] == of["deponent_role"]
    orig = (await api.get(api.url("patil", doc["id"]))).json()
    assert orig["language"] == "en" and any(x["id"] == t["id"] for x in orig["translations"])
    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "en"})
    assert r.status_code == 400
    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "xx-nope"})
    assert r.status_code == 400


async def test_translate_puts_the_client_name_in_the_target_script_and_keeps_known_details(api, monkeypatch):
    from routers import legal_docs as ld

    doc = await api.generate("patil", "affidavit")
    f = doc["ir"]["fields"]
    assert not f["deponent_name"].startswith("[")
    mapping = {f["client_name"]: "रमेश पाटील"}
    if f["client_address"] and not f["client_address"].startswith("["):
        mapping[f["client_address"]] = "फ्लॅट ३०२, शांती नगर, कोथरूड, पुणे"

    async def fake_map(record, target):
        return dict(mapping)

    monkeypatch.setattr(ld, "build_locale_map", fake_map)
    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "mr"})
    assert r.status_code == 201, r.text
    tf = r.json()["ir"]["fields"]
    assert tf["deponent_name"] == "रमेश पाटील"
    if f["client_address"] and not f["client_address"].startswith("["):
        assert tf["deponent_address"] == mapping[f["client_address"]]
    assert tf["deponent_role"] == f["deponent_role"]
    assert "रमेश पाटील" in r.json()["content"]


async def test_generate_in_marathi_and_telugu_composes_localised_structure(api):
    for lang, lo, hi in (("mr", 0x900, 0x97F), ("te", 0xC00, 0xC7F)):
        doc = await api.generate("reddy" if lang == "te" else "patil", "affidavit", language=lang)
        assert doc["language"] == lang
        header = _blocks(doc, "court_header")[0]
        ver = _blocks(doc, "verification")[0]
        text = " ".join(header["lines"]) + " " + ver["heading"] + " " + _text(ver)
        assert any(lo <= ord(c) <= hi for c in text), f"{lang} verification must be in its own script"


async def test_generation_errors_are_plain(api):
    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "nonsense"})
    assert r.status_code == 400 and "isn't available" in r.json()["detail"]
    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "affidavit", "language": "klingon"})
    assert r.status_code == 400
    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "affidavit", "template_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404
    import uuid

    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "affidavit", "brief_id": str(uuid.uuid4())})
    assert r.status_code == 404
    # legacy document-type keys still work
    for legacy in ("affidavit_draft", "petition_draft"):
        r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": legacy})
        assert r.status_code == 201, (legacy, r.text)
    # no brand slips into messages
    r = await api.post(f"/api/cases/{api.case('patil')}/legal-docs/generate", json={"doc_type": "zzz"})
    assert "K Saathi" not in r.text


async def test_legacy_endpoints_still_work(api):
    doc = await api.generate("patil", "case_brief")
    lst = (await api.get(f"/api/cases/{api.case('patil')}/legal-docs")).json()
    row = next(d for d in lst if d["id"] == doc["id"])
    for key in ("id", "case_id", "brief_id", "doc_type", "title", "content", "missing_placeholders", "status", "created_by", "created_at", "updated_at", "ai_label"):
        assert key in row
    r = await api.patch(f"/api/legal-docs/{doc['id']}", json={"title": "Renamed brief", "content": "CASE BRIEF\n\n1. That the first point stands.\n\nPlain closing line."})
    assert r.status_code == 200 and r.json()["title"] == "Renamed brief"
    cur = (await api.get(api.url("patil", doc["id"]))).json()
    assert cur["version"] == 2 and any(b["type"] == "numbered_para" for b in cur["ir"]["blocks"])
    assert any(b["type"] == "heading" for b in cur["ir"]["blocks"])
    r = await api.patch(f"/api/legal-docs/{doc['id']}", json={"content": "  "})
    assert r.status_code == 400
    r = await api.patch(f"/api/legal-docs/{doc['id']}", json={"status": "finalized"})
    assert r.status_code == 200 and r.json()["status"] == "finalized"
    r = await api.patch(f"/api/legal-docs/{doc['id']}", json={"title": "blocked"})
    assert r.status_code == 409
    r = await api.patch(f"/api/legal-docs/{doc['id']}", json={"status": "draft", "title": "Reopened"})
    assert r.status_code == 200 and r.json()["status"] == "draft" and r.json()["title"] == "Reopened"
    for fmt, marker in (("txt", b"Reopened"), ("html", b"<html"), ("doc", b"<html"), ("pdf", b"%PDF"), ("docx", b"PK")):
        r = await api.get(f"/api/legal-docs/{doc['id']}/export?format={fmt}")
        assert r.status_code == 200, (fmt, r.text[:200])
        assert marker in r.content[:4000], fmt
    r = await api.delete(f"/api/legal-docs/{doc['id']}")
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert (await api.get(api.url("patil", doc["id"]))).status_code == 404


async def test_legal_doc_audit_trail(api):
    from sqlalchemy import select

    from database import async_session_factory
    from models import AuditLog

    doc = await api.generate("joshi", "legal_notice")
    para = _first_numbered(doc) if _blocks(doc, "numbered_para") else None
    if para:
        await api.patch(api.url("joshi", doc["id"]), json={"base_version": 1, "ops": [{"op": "set_text", "id": para["id"], "text": "That the notice is edited."}]})
    await api.get(api.url("joshi", doc["id"], "/export?format=docx"))
    async with async_session_factory() as s:
        rows = (await s.execute(select(AuditLog.action).where(AuditLog.details["generated_doc_id"].as_string() == doc["id"]))).scalars().all()
    assert "legal_doc_generated" in rows and "legal_doc_exported" in rows
    if para:
        assert "legal_doc_updated" in rows
