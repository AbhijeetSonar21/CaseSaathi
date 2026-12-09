"""
Follow-ups from the frontend: revise output hygiene, Hindi/Marathi openers, firm default court format,
author names on drafts, `sources` without lint, server-side `composed` flip, localised case line.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest
import pytest_asyncio

from services.documents import openers
from tests.documents.test_templates import _make_format, _upload

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _blocks(doc: dict, type_: str) -> list[dict]:
    return [b for b in doc["ir"]["blocks"] if b["type"] == type_]


def _text(block: dict) -> str:
    return "".join(r["text"] for r in block.get("runs", []))


def _free_paras(doc: dict) -> list[dict]:
    return [b for b in _blocks(doc, "numbered_para") if not b.get("composed")]


# ───────────────────────── 1. revise: no duplicated numbering ─────────────────────────


async def test_revise_strips_a_leading_number_and_tells_the_model_not_to_add_one(api, monkeypatch):
    from services import ai_gateway
    from services.documents.revise import RewriteOut

    doc = await api.generate("patil", "affidavit")
    para = _free_paras(doc)[0]
    original = _text(para)
    prompts: list[str] = []

    async def fake(purpose, **kw):
        prompts.append(kw["prompt"] + "\n" + (kw.get("system") or ""))
        return SimpleNamespace(ok=True, data=RewriteOut(text="1. " + original), model="gemini-test", fallback_used=False, error=None)

    monkeypatch.setattr(ai_gateway, "generate_json", fake)
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={"block_ids": [para["id"]], "action": "formal"})
    assert r.status_code == 200, r.text
    ch = r.json()["changes"][0]
    assert not ch["proposed"].startswith("1."), ch["proposed"]
    assert ch["proposed"].strip() == original.strip()
    assert ch["apply"]["text"] == ch["proposed"]
    joined = "\n".join(prompts).lower()
    assert "paragraph number" in joined and "list marker" in joined


async def test_revise_keeps_a_number_that_belongs_to_a_mid_paragraph_selection(api, monkeypatch):
    from services import ai_gateway
    from services.documents.revise import RewriteOut

    doc = await api.generate("patil", "affidavit")
    para = _free_paras(doc)[0]
    text = _text(para)
    start = len(text) // 2
    sel = text[start:start + 12]

    async def fake(purpose, **kw):
        return SimpleNamespace(ok=True, data=RewriteOut(text="1. " + sel), model="gemini-test", fallback_used=False, error=None)

    monkeypatch.setattr(ai_gateway, "generate_json", fake)
    r = await api.post(api.url("patil", doc["id"], "/revise"), json={
        "selection": {"block_id": para["id"], "start": start, "end": start + 12, "text": sel}, "action": "rephrase"})
    assert r.status_code == 200
    # a selection in the middle of a paragraph is not a paragraph start: left exactly as proposed
    assert r.json()["changes"][0]["proposed"].startswith("1. ")


# ───────────────────────── 2. Hindi / Marathi openers ─────────────────────────


async def _fake_prefixing_translator(texts, target, source=None, *, context="", allow_preview=False):
    """A translator that renders every "That ..." paragraph with the wrong opener, as seen in the wild."""
    return [("द कि " + t) for t in texts], True, None


async def test_generated_hindi_and_marathi_paragraphs_get_the_right_opener(api, monkeypatch):
    from services.documents import generate

    monkeypatch.setattr(generate, "translate_texts", _fake_prefixing_translator)
    for lang, opener in (("hi", "यह कि"), ("mr", "की,")):
        doc = await api.generate("patil", "affidavit", language=lang)
        paras = _free_paras(doc)
        assert paras, "the narrative paragraphs are written by the translator here"
        for b in paras:
            t = _text(b)
            assert t.startswith(opener + " "), (lang, t[:40])
            assert "द कि" not in t
        assert "द कि" not in doc["content"]
        # nothing left to flag
        assert not [f for f in doc["lint"]["findings"] if f["type"] == "bad_opener"]


async def test_translate_copy_fixes_openers_and_localises_the_case_line(api, monkeypatch):
    from services.documents import retarget

    doc = await api.generate("patil", "affidavit")

    async def fake(texts, target, source=None, *, context="", allow_preview=False):
        return [("द कि " + t) for t in texts], True, None

    monkeypatch.setattr(retarget, "translate_texts", fake)
    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "hi"})
    assert r.status_code == 201, r.text
    t = r.json()
    for b in _free_paras(t):
        assert _text(b).startswith("यह कि "), _text(b)[:30]
    case_line = _blocks(t, "cause_title")[0]["case_line"]
    assert "Regular Civil Suit" not in case_line and case_line.endswith("RCS/2026/412")

    r = await api.post(api.url("patil", doc["id"], "/translate"), json={"target_language": "mr"})
    assert r.status_code == 201
    mr = r.json()
    assert _blocks(mr, "cause_title")[0]["case_line"] == "नियमित दिवाणी दावा क्र. RCS/2026/412"
    for b in _free_paras(mr):
        assert _text(b).startswith("की, ")


async def test_marathi_case_line_is_localised_when_generated_directly(api):
    doc = await api.generate("patil", "affidavit", language="mr")
    assert _blocks(doc, "cause_title")[0]["case_line"] == "नियमित दिवाणी दावा क्र. RCS/2026/412"
    assert doc["ir"]["fields"]["case_line"] == "नियमित दिवाणी दावा क्र. RCS/2026/412"
    hi = await api.generate("patil", "plaint", language="hi")
    assert _blocks(hi, "cause_title")[0]["case_line"].startswith("नियमित दीवानी वाद क्र.")


async def test_lint_flags_a_wrong_opener_in_a_hindi_draft(api):
    doc = await api.generate("patil", "affidavit", language="hi")
    para = _free_paras(doc)[0]
    r = await api.patch(api.url("patil", doc["id"]), json={
        "base_version": doc["version"], "ops": [{"op": "set_text", "id": para["id"], "text": "द कि मैं उपरोक्त मामले में वादी हूँ।"}]})
    assert r.status_code == 200, r.text
    finds = [f for f in r.json()["lint"]["findings"] if f["type"] == "bad_opener"]
    assert len(finds) == 1
    f = finds[0]
    assert f["severity"] == "review" and f["block_id"] == para["id"] and f["text"] == "द कि"
    assert (f["start"], f["end"]) == (0, 5) and "यह कि" in f["message"] and "यह कि" in f["suggestion"]
    # fixing the text clears it
    r = await api.patch(api.url("patil", doc["id"]), json={
        "base_version": r.json()["version"], "ops": [{"op": "set_text", "id": para["id"], "text": "यह कि मैं उपरोक्त मामले में वादी हूँ।"}]})
    assert not [f for f in r.json()["lint"]["findings"] if f["type"] == "bad_opener"]
    # an English draft never gets this finding
    en = await api.generate("patil", "affidavit")
    r = await api.get(api.url("patil", en["id"], "/lint"))
    assert not [f for f in r.json()["findings"] if f["type"] == "bad_opener"]


# ───────────────────────── 3. firm default court format ─────────────────────────


@pytest_asyncio.fixture(loop_scope="session")
async def clean_defaults(api):
    yield
    for t in (await api.get("/api/templates")).json():
        if t["is_default"]:
            r = await api.patch(f"/api/templates/{t['id']}", json={"is_default": False})
            assert r.status_code == 200, r.text
        if not t["is_sample"] and t["name"].startswith("DFLT "):
            await api.delete(f"/api/templates/{t['id']}")


async def _ready_format(api, name: str, *, doc_type="affidavit", user="sharma") -> dict:
    r = await _upload(api, _make_format(header=name), f"{name}.docx", user=user, name="DFLT " + name, doc_type=doc_type)
    assert r.status_code == 201, r.text
    t = r.json()
    r = await api.patch(f"/api/templates/{t['id']}", user=user, json={"status": "ready"})
    assert r.status_code == 200, r.text
    return r.json()


async def test_default_format_is_applied_by_generate_and_unsets_the_previous_one(api, clean_defaults):
    a = await _ready_format(api, "alpha")
    b = await _ready_format(api, "beta")
    assert a["is_default"] is False and a["default_court"] is None

    r = await api.patch(f"/api/templates/{a['id']}", json={"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"] is True
    got = (await api.get("/api/templates/default?doc_type=affidavit")).json()
    assert got["template"]["id"] == a["id"] and got["scope"] == "type"

    # generate without a template_id uses it
    doc = await api.generate("patil", "affidavit")
    assert doc["template_id"] == a["id"] and doc["template"]["id"] == a["id"]
    assert doc["generation"]["template_source"] == "default"
    # explicit choices still win, and "no format" is possible
    chosen = await api.generate("patil", "affidavit", template_id=b["id"])
    assert chosen["template_id"] == b["id"] and chosen["generation"]["template_source"] == "chosen"
    plain = await api.generate("patil", "affidavit", no_template=True)
    assert plain["template_id"] is None and plain["generation"]["template_source"] == "none"
    # another document type is unaffected
    plaint = await api.generate("patil", "plaint")
    assert plaint["template_id"] is None

    # making another format the default unsets the first
    r = await api.patch(f"/api/templates/{b['id']}", json={"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"] is True
    listing = {t["id"]: t for t in (await api.get("/api/templates?doc_type=affidavit")).json()}
    assert listing[a["id"]]["is_default"] is False and listing[b["id"]]["is_default"] is True
    assert sum(1 for t in listing.values() if t["is_default"]) == 1
    doc2 = await api.generate("patil", "affidavit")
    assert doc2["template_id"] == b["id"]

    # un-defaulting
    r = await api.patch(f"/api/templates/{b['id']}", json={"is_default": False})
    assert r.json()["is_default"] is False
    assert (await api.get("/api/templates/default?doc_type=affidavit")).json() == {"template": None, "scope": None}
    assert (await api.generate("patil", "affidavit"))["template_id"] is None


async def test_default_format_can_be_scoped_to_a_court(api, clean_defaults):
    anywhere = await _ready_format(api, "anywhere")
    pune = await _ready_format(api, "pune")
    other = await _ready_format(api, "other")
    assert (await api.patch(f"/api/templates/{anywhere['id']}", json={"is_default": True})).status_code == 200
    r = await api.patch(f"/api/templates/{pune['id']}", json={"is_default": True, "default_court": "pune civil court"})
    assert r.status_code == 200 and r.json()["default_court"] == "pune civil court"
    # both coexist: different scopes
    listing = {t["id"]: t for t in (await api.get("/api/templates?doc_type=affidavit")).json()}
    assert listing[anywhere["id"]]["is_default"] and listing[pune["id"]]["is_default"]

    patil = await api.generate("patil", "affidavit")       # Pune Civil Court
    reddy = await api.generate("reddy", "affidavit")       # Hyderabad City Civil Court
    assert patil["template_id"] == pune["id"]
    assert reddy["template_id"] == anywhere["id"]
    got = (await api.get("/api/templates/default?doc_type=affidavit&court=Pune Civil Court, 3rd Joint Civil Judge Senior Division")).json()
    assert got["template"]["id"] == pune["id"] and got["scope"] == "court"
    got = (await api.get("/api/templates/default?doc_type=affidavit&court=Hyderabad City Civil Court")).json()
    assert got["template"]["id"] == anywhere["id"] and got["scope"] == "type"

    # a third format for the same court replaces the Pune one, not the any-court one
    assert (await api.patch(f"/api/templates/{other['id']}", json={"is_default": True, "default_court": "  Pune   Civil Court "})).status_code == 200
    listing = {t["id"]: t for t in (await api.get("/api/templates?doc_type=affidavit")).json()}
    assert listing[pune["id"]]["is_default"] is False and listing[pune["id"]]["default_court"] is None
    assert listing[other["id"]]["is_default"] and listing[anywhere["id"]]["is_default"]
    assert (await api.generate("patil", "affidavit"))["template_id"] == other["id"]


async def test_default_needs_a_reviewed_format_of_a_known_type(api, clean_defaults):
    r = await _upload(api, _make_format(), "raw.docx", name="DFLT raw", doc_type="affidavit")
    t = r.json()
    assert t["status"] == "needs_review"
    r = await api.patch(f"/api/templates/{t['id']}", json={"is_default": True})
    assert r.status_code == 400 and r.json()["code"] == "default_needs_review"
    # reviewing and defaulting in one request works
    r = await api.patch(f"/api/templates/{t['id']}", json={"status": "ready", "is_default": True})
    assert r.status_code == 200 and r.json()["is_default"] is True
    # sending it back for review withdraws the default
    r = await api.patch(f"/api/templates/{t['id']}", json={"status": "needs_review"})
    assert r.json()["status"] == "needs_review" and r.json()["is_default"] is False
    # no document type, no default
    r = await api.patch(f"/api/templates/{t['id']}", json={"status": "ready", "clear_doc_type": True, "is_default": True})
    assert r.status_code == 400 and r.json()["code"] == "default_needs_type"
    assert (await api.get("/api/templates/default?doc_type=nonsense")).status_code == 400


async def test_default_permissions_and_samples(api, clean_defaults):
    mine = await _ready_format(api, "juniors", user="verma")
    assert (await api.patch(f"/api/templates/{mine['id']}", user="nair", json={"is_default": True})).status_code == 403
    assert (await api.patch(f"/api/templates/{mine['id']}", user="verma", json={"is_default": True})).status_code == 200
    sample = next(t for t in (await api.get("/api/templates?doc_type=legal_notice")).json() if t["is_sample"])
    # a sample may be chosen as the default by a senior advocate, but not edited
    assert (await api.patch(f"/api/templates/{sample['id']}", user="verma", json={"is_default": True})).status_code == 403
    r = await api.patch(f"/api/templates/{sample['id']}", json={"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"] is True
    assert (await api.patch(f"/api/templates/{sample['id']}", json={"is_default": True, "name": "x"})).status_code == 403
    doc = await api.generate("patil", "legal_notice")
    assert doc["template_id"] == sample["id"] and doc["generation"]["template_source"] == "default"
    # deleting a default format simply leaves no default
    assert (await api.delete(f"/api/templates/{mine['id']}")).status_code == 200
    assert (await api.get("/api/templates/default?doc_type=affidavit")).json()["template"] is None


# ───────────────────────── 4. author names ─────────────────────────


async def test_drafts_carry_author_and_last_editor_names(api):
    doc = await api.generate("patil", "affidavit", user="verma")
    assert doc["created_by_name"] == "Adv. Rahul Verma"
    assert doc["updated_by_name"] == "Adv. Rahul Verma" and doc["updated_at"]
    item = next(d for d in (await api.get(f"/api/cases/{api.case('patil')}/legal-docs")).json() if d["id"] == doc["id"])
    assert item["created_by_name"] == "Adv. Rahul Verma" and item["updated_by_name"] == "Adv. Rahul Verma"
    assert item["updated_by"] == item["created_by"] and item["updated_at"]

    para = _free_paras(doc)[0]
    r = await api.patch(api.url("patil", doc["id"]), user="sharma", json={
        "base_version": doc["version"], "ops": [{"op": "set_text", "id": para["id"], "text": "That I am the plaintiff."}]})
    assert r.status_code == 200
    one = r.json()
    assert one["created_by_name"] == "Adv. Rahul Verma" and one["updated_by_name"] == "Adv. Priya Sharma"
    assert one["updated_by"] != one["created_by"]
    item = next(d for d in (await api.get(f"/api/cases/{api.case('patil')}/legal-docs")).json() if d["id"] == doc["id"])
    assert item["created_by_name"] == "Adv. Rahul Verma" and item["updated_by_name"] == "Adv. Priya Sharma"
    got = (await api.get(api.url("patil", doc["id"]))).json()
    assert got["updated_by_name"] == "Adv. Priya Sharma"

    # a no-op save does not change the last editor
    r = await api.patch(api.url("patil", doc["id"]), user="verma", json={"base_version": one["version"], "ops": [
        {"op": "set_text", "id": para["id"], "text": "That I am the plaintiff."}]})
    assert r.json()["unchanged"] is True and r.json()["updated_by_name"] == "Adv. Priya Sharma"

    # legacy PATCH returns the names too
    r = await api.patch(f"/api/legal-docs/{doc['id']}", user="verma", json={"title": "Renamed by Rahul"})
    assert r.status_code == 200 and r.json()["updated_by_name"] == "Adv. Rahul Verma"


async def test_finalizer_name_is_included(api):
    doc = await api.generate("patil", "case_brief")
    r = await api.post(api.url("patil", doc["id"], "/finalize"), json={"base_version": doc["version"], "acknowledge_all": True})
    assert r.status_code == 200, r.text
    assert r.json()["finalized_by_name"] == "Adv. Priya Sharma" and r.json()["updated_by_name"] == "Adv. Priya Sharma"


# ───────────────────────── 5. sources with lint=false ─────────────────────────


async def test_sources_are_returned_with_and_without_lint(api):
    doc = await api.generate("patil", "affidavit")
    full = (await api.get(api.url("patil", doc["id"]))).json()
    cheap = (await api.get(api.url("patil", doc["id"]) + "?lint=false")).json()
    assert full["sources"] and cheap["sources"] == full["sources"]
    assert cheap["lint"] is None and full["lint"] is not None
    cited = {sid for b in _blocks(cheap, "numbered_para") for r in b["runs"] for sid in r["source_ids"]}
    assert cited and cited <= set(cheap["sources"])
    # PATCH ?lint=false too
    para = _free_paras(doc)[0]
    r = await api.patch(api.url("patil", doc["id"]) + "?lint=false", json={
        "base_version": doc["version"], "ops": [{"op": "set_text", "id": para["id"], "text": _text(para) + " "}]})
    assert r.status_code == 200 and r.json()["lint"] is None and r.json()["sources"]


# ───────────────────────── 6. full-IR save flips `composed` ─────────────────────────


async def test_full_ir_save_flips_composed_on_edited_blocks_only(api):
    doc = await api.generate("patil", "affidavit")
    ir = copy.deepcopy(doc["ir"])
    ver = next(b for b in ir["blocks"] if b["type"] == "verification")
    competence = next(b for b in ir["blocks"] if b["type"] == "numbered_para" and b["composed"])
    header = next(b for b in ir["blocks"] if b["type"] == "court_header")
    assert ver["composed"] and competence["composed"] and header["composed"]
    ver["runs"][0]["text"] += " (Edited by hand.)"
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": doc["version"], "ir": ir})
    assert r.status_code == 200, r.text
    out = r.json()
    blocks = {b["id"]: b for b in out["ir"]["blocks"]}
    assert blocks[ver["id"]]["composed"] is False
    assert blocks[header["id"]]["composed"] is True and blocks[competence["id"]]["composed"] is True
    assert ver["id"] in out["changed_block_ids"] and header["id"] not in out["changed_block_ids"]

    # saving the same document again changes nothing
    r2 = await api.patch(api.url("patil", doc["id"]), json={"base_version": out["version"], "ir": out["ir"]})
    assert r2.json()["unchanged"] is True


async def test_full_ir_save_does_not_flip_composed_for_renumbering_or_run_splits(api):
    doc = await api.generate("patil", "affidavit")
    ir = copy.deepcopy(doc["ir"])
    competence = next(b for b in ir["blocks"] if b["type"] == "numbered_para" and b["composed"])
    run = competence["runs"][0]
    half = len(run["text"]) // 2
    # the same words, split into two runs (a rich-text editor does this)
    competence["runs"] = [{**run, "text": run["text"][:half]}, {**run, "text": run["text"][half:]}]
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": doc["version"], "ir": ir})
    assert r.status_code == 200
    blk = next(b for b in r.json()["ir"]["blocks"] if b["id"] == competence["id"])
    assert blk["composed"] is True

    # a block that did not exist before cannot claim to be composed by code
    ir2 = copy.deepcopy(r.json()["ir"])
    ir2["blocks"].insert(3, {"type": "para", "id": "b_brand_new", "composed": True, "kind": "spacer",
                             "runs": [{"text": "A new paragraph typed by the advocate.", "source_ids": []}]})
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": r.json()["version"], "ir": ir2})
    assert r.status_code == 200, r.text
    new = next(b for b in r.json()["ir"]["blocks"] if b["id"] == "b_brand_new")
    assert new["composed"] is False
