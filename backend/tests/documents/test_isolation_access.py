"""Case isolation and access: a draft, its citations and its exports never cross cases."""

from __future__ import annotations

import re
import uuid

import pytest

from tests.documents.conftest import docx_text, norm_ws, pdf_text

pytestmark = pytest.mark.asyncio(loop_scope="session")

# Words that identify one case's parties. A draft of another case must never contain them.
SIGNATURE_WORDS = {
    "patil": ["Patil", "Deshmukh"],
    "reddy": ["Reddy"],
    "joshi": ["Joshi", "Prakash Kulkarni"],
    "mehta": ["Mehta"],
}


def _all_text(doc: dict) -> str:
    return norm_ws(doc["content"] + " " + doc["title"] + " " + " ".join(doc["ir"]["fields"].values()))


@pytest.mark.parametrize("doc_type", ["affidavit", "plaint", "legal_notice", "case_brief", "chronology_of_events"])
async def test_a_draft_never_contains_another_cases_parties(api, doc_type):
    for case_key in ("patil", "reddy", "joshi", "mehta"):
        doc = await api.generate(case_key, doc_type)
        text = _all_text(doc)
        for other, words in SIGNATURE_WORDS.items():
            if other == case_key or (case_key == "mehta") or (other == "mehta"):
                continue
            for w in words:
                assert not re.search(rf"\b{re.escape(w)}\b", text), f"{case_key} {doc_type} draft mentions {w} (case {other})"


async def test_every_citation_is_a_record_of_the_same_case(api):
    from sqlalchemy import select

    from database import async_session_factory
    from models import CaseFact, Document, Hearing

    for case_key in ("patil", "reddy", "joshi", "mehta"):
        doc = await api.generate(case_key, "plaint")
        cid = uuid.UUID(api.case(case_key))
        ids = {s for b in doc["ir"]["blocks"] for r in _runs(b) for s in r["source_ids"]}
        assert ids, "a plaint cites the verified facts"
        assert ids <= set(doc["sources"]), "every cited id resolves to a source shown to the editor"
        async with async_session_factory() as s:
            for sid in ids:
                src = doc["sources"][sid]
                if src["kind"] == "fact":
                    f = (await s.execute(select(CaseFact).where(CaseFact.id == uuid.UUID(sid)))).scalar_one()
                    assert f.case_id == cid and f.verification_status.value == "verified"
                elif src["kind"] == "hearing":
                    h = (await s.execute(select(Hearing).where(Hearing.id == uuid.UUID(sid.split(":", 1)[1])))).scalar_one()
                    assert h.case_id == cid
                elif src["kind"] == "document":
                    d = (await s.execute(select(Document.case_id).where(Document.id == uuid.UUID(sid.split(":", 1)[1])))).scalar_one()
                    assert d == cid
                elif src["kind"] == "case":
                    assert sid == f"case:{cid}"


def _runs(block: dict):
    out = list(block.get("runs", []))
    for it in block.get("items", []):
        out += it.get("runs", [])
    for row in block.get("rows", []):
        for c in row:
            out += c.get("runs", [])
    return out


async def test_a_draft_is_invisible_through_another_cases_url(api):
    doc = await api.generate("patil", "affidavit")
    other = "reddy"
    for method, tail, body in (
        ("get", "", None),
        ("get", "/preview.pdf", None),
        ("get", "/export?format=docx", None),
        ("get", "/lint", None),
        ("patch", "", {"base_version": 1, "title": "x"}),
        ("post", "/revise", {"block_ids": [doc["ir"]["blocks"][0]["id"]], "action": "formal"}),
        ("post", "/translate", {"target_language": "hi"}),
        ("post", "/finalize", {"acknowledge_all": True}),
        ("post", "/restore", {"version": 1}),
        ("delete", "", None),
    ):
        url = api.url(other, doc["id"], tail)
        r = await getattr(api, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, tail, r.status_code)
    # the draft is still there and untouched
    assert (await api.get(api.url("patil", doc["id"]))).json()["version"] == 1
    listed = (await api.get(f"/api/cases/{api.case('reddy')}/legal-docs")).json()
    assert all(d["id"] != doc["id"] for d in listed)


async def test_blocks_of_another_draft_cannot_be_addressed(api):
    a = await api.generate("patil", "affidavit")
    b = await api.generate("patil", "plaint")
    foreign = b["ir"]["blocks"][3]["id"]
    r = await api.patch(api.url("patil", a["id"]), json={"base_version": 1, "ops": [{"op": "set_text", "id": foreign, "text": "hijack"}]})
    assert r.status_code == 404 and r.json()["code"] == "block_not_found"
    r = await api.post(api.url("patil", a["id"], "/revise"), json={"block_ids": [foreign], "action": "formal"})
    assert r.status_code == 404
    r = await api.post(api.url("patil", a["id"], "/revise"), json={"selection": {"block_id": foreign, "start": 0, "end": 3}, "action": "formal"})
    assert r.status_code == 409


async def test_non_participants_get_403_everywhere(api, ctx):
    from sqlalchemy import delete

    from database import async_session_factory
    from models import CaseParticipant, User

    doc = await api.generate("mehta", "affidavit")
    tpl = (await api.get("/api/templates")).json()[0]
    async with async_session_factory() as s:
        from sqlalchemy import select

        nair = (await s.execute(select(User).where(User.email == "clerk.nair@casesaathi.in"))).scalar_one()
        part = (await s.execute(select(CaseParticipant).where(CaseParticipant.case_id == uuid.UUID(api.case("mehta")), CaseParticipant.user_id == nair.id))).scalar_one()
        role = part.role
        await s.delete(part)
        await s.commit()
    try:
        u = "nair"
        for method, url, body in (
            ("get", f"/api/cases/{api.case('mehta')}/legal-docs", None),
            ("get", api.url("mehta", doc["id"]), None),
            ("get", api.url("mehta", doc["id"], "/preview.pdf"), None),
            ("get", api.url("mehta", doc["id"], "/export?format=pdf"), None),
            ("get", f"/api/legal-docs/{doc['id']}/export?format=pdf", None),
            ("patch", api.url("mehta", doc["id"]), {"base_version": 1, "title": "x"}),
            ("patch", f"/api/legal-docs/{doc['id']}", {"title": "x"}),
            ("post", api.url("mehta", doc["id"], "/revise"), {"action": "formal", "block_ids": [doc["ir"]["blocks"][0]["id"]]}),
            ("post", f"/api/cases/{api.case('mehta')}/legal-docs/generate", {"doc_type": "affidavit"}),
            ("delete", f"/api/legal-docs/{doc['id']}", None),
        ):
            r = await getattr(api, method)(url, u, **({"json": body} if body is not None else {}))
            assert r.status_code == 403, (method, url, r.status_code, r.text[:120])
        assert tpl  # templates are firm-wide, not case data
    finally:
        async with async_session_factory() as s:
            s.add(CaseParticipant(case_id=uuid.UUID(api.case("mehta")), user_id=nair.id, role=role))
            await s.commit()


async def test_unknown_ids_are_404_and_unauthenticated_is_401(api, ctx):
    missing = str(uuid.uuid4())
    assert (await api.get(api.url("patil", missing))).status_code == 404
    assert (await api.get(f"/api/legal-docs/{missing}/export")).status_code == 404
    r = await ctx.client.get(f"/api/cases/{api.case('patil')}/legal-docs")
    assert r.status_code in (401, 403)
    r = await ctx.client.get("/api/templates")
    assert r.status_code in (401, 403)


async def test_translated_copy_and_restore_stay_in_the_same_case(api):
    doc = await api.generate("joshi", "legal_notice")
    t = (await api.post(api.url("joshi", doc["id"], "/translate"), json={"target_language": "te"})).json()
    assert t["case_id"] == doc["case_id"]
    assert (await api.get(api.url("patil", t["id"]))).status_code == 404


async def test_paralegal_can_draft_and_edit_but_not_finalise(api):
    doc = await api.generate("patil", "affidavit", user="nair")
    para = next(b for b in doc["ir"]["blocks"] if b["type"] == "numbered_para")
    r = await api.patch(api.url("patil", doc["id"]), "nair", json={"base_version": 1, "ops": [
        {"op": "set_text", "id": para["id"], "text": "That the paralegal suggests this wording."}]})
    assert r.status_code == 200
    r = await api.post(api.url("patil", doc["id"], "/finalize"), "nair", json={"acknowledge_all": True})
    assert r.status_code == 403
    r = await api.post(api.url("patil", doc["id"], "/finalize"), "verma", json={"acknowledge_all": True})
    assert r.status_code in (200, 422)  # a junior advocate may try; blockers still apply


async def test_exports_contain_only_this_cases_text(api):
    doc = await api.generate("reddy", "affidavit")
    pdf = pdf_text((await api.get(api.url("reddy", doc["id"], "/export?format=pdf"))).content)
    word = docx_text((await api.get(api.url("reddy", doc["id"], "/export?format=docx"))).content)
    for t in (pdf, word):
        assert "Reddy" in t and "OS/2026/189" in t
        for w in ("Patil", "Deshmukh", "Prakash Kulkarni", "RCS/2026/412"):
            assert w not in t
