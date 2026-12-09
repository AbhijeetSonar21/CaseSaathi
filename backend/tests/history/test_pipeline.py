"""Fact pipeline: honest provenance (B-10), per-consultation lookups (B-20), safe re-confirmation (B-18), verification rules (B-17)."""

from __future__ import annotations

import re

import pytest

from models import FactCategory
from schemas.ai_schemas import SnapshotItem
from services import categorizer as K

pytestmark = pytest.mark.asyncio(loop_scope="session")

FIRST = [
    ("Client", "The sale deed was registered in 2015 for 2.5 acres at Kothrud."),
    ("Client", "The neighbour broke the boundary wall in March 2021 and started construction on 500 sq ft."),
    ("Advocate", "We will file for a stay order. Collect the certified 7/12 extract by next Friday."),
]
SECOND = [
    ("Client", "The agreement with the tenant was signed on 4 June 2019 at Hyderabad."),
    ("Client", "The tenant stopped paying rent in January 2024 and owes Rs. 90,000."),
]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 3}


async def _confirmed(api, case_id, lines):
    c = await api.dictation_session(case_id, lines)
    out = await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    await api.ok("POST", f"/api/briefs/{out['brief_id']}/confirm", json={})
    return c["id"], out["brief_id"]


async def _facts_of(api, case_id, consultation_id):
    return [f for f in await api.ok("GET", f"/api/cases/{case_id}/facts") if f.get("consultation_id") == consultation_id]


async def test_every_source_link_points_at_a_real_supporting_line(api, case_a):
    cid, _ = await _confirmed(api, case_a.id, FIRST)
    facts = await _facts_of(api, case_a.id, cid)
    assert facts, "confirming should have produced facts"
    detail = await api.ok("GET", f"/api/consultations/{cid}")
    texts = {s["source_segment_id"]: s for s in detail["segments"]}
    linked = [f for f in facts if f["source_segment_id"]]
    assert linked
    for f in linked:
        seg = texts[f["source_segment_id"]]
        assert f["provenance"] == "linked"
        assert f["source_quote"]["consultation_id"] == cid
        assert f["source_quote"]["original_text"] == seg["original_text"]
        stmt_words = _words(re.sub(r"\(.*?\)", "", f["statement"]))
        assert stmt_words & _words(seg["original_text"] + " " + (seg["translated_text"] or "")), f"{f['statement']!r} is not supported by {seg['original_text']!r}"
    for f in facts:
        if not f["source_segment_id"]:
            assert f["provenance"] == "missing" and f["source_quote"] is None
            assert f["source_basis"] != "explicitly_mentioned" and f["confidence"] == "low"
            assert f["needs_verification"] is True


async def test_sources_are_looked_up_in_the_right_consultation(api, case_a):
    c1, _ = await _confirmed(api, case_a.id, SECOND)
    c2, _ = await _confirmed(api, case_a.id, [("Client", "The shop was sealed by the municipal corporation on 12 May 2022."),
                                              ("Client", "The owner has not received any notice of demolition.")])
    for cid in (c1, c2):
        for f in await _facts_of(api, case_a.id, cid):
            if f["source_segment_id"]:
                assert f["source_quote"]["consultation_id"] == cid, "seg_01 of one session must never be shown for another"
    # both sessions have a "seg_01"; a fact of session 2 never shows session 1's wording
    for f in await _facts_of(api, case_a.id, c2):
        if f["source_quote"]:
            assert "agreement with the tenant" not in f["source_quote"]["original_text"]


async def test_a_citation_the_text_does_not_support_is_not_kept(api, case_a, monkeypatch):
    real = K.get_llm_provider()

    class Overreaching:
        provider_name = real.provider_name

        def __getattr__(self, name):
            return getattr(real, name)

        async def extract_case_snapshot(self, *a, **k):
            snap = await real.extract_case_snapshot(*a, **k)
            snap.key_facts.append(SnapshotItem(
                statement="The accused absconded to Nepal after the incident",
                source_basis="explicitly_mentioned", source_segment_id="seg_01"))
            snap.key_facts.append(SnapshotItem(
                statement="Possession was handed over in the presence of two witnesses",
                source_basis="explicitly_mentioned", source_segment_id="seg_99"))
            return snap

    monkeypatch.setattr(K, "get_llm_provider", lambda: Overreaching())
    cid, _ = await _confirmed(api, case_a.id, SECOND)
    facts = {f["statement"]: f for f in await _facts_of(api, case_a.id, cid)}
    for text in ("The accused absconded to Nepal after the incident", "Possession was handed over in the presence of two witnesses"):
        f = facts[text]
        assert f["source_segment_id"] is None and f["provenance"] == "missing", "nothing is invented to fill a gap"
        assert f["source_basis"] == "ai_inferred" and f["confidence"] == "low" and f["needs_verification"] is True
        assert f["source_quote"] is None


async def test_a_question_put_to_the_client_is_never_stored_as_a_fact(api, case_a, monkeypatch):
    real = K.get_llm_provider()

    class Chatty:
        provider_name = real.provider_name

        def __getattr__(self, name):
            return getattr(real, name)

        async def extract_case_snapshot(self, *a, **k):
            snap = await real.extract_case_snapshot(*a, **k)
            snap.important_evidence_and_documents.append(SnapshotItem(
                statement="Did you send any legal notice before filing the suit?",
                source_basis="explicitly_mentioned", source_segment_id="seg_01"))
            return snap

    monkeypatch.setattr(K, "get_llm_provider", lambda: Chatty())
    cid, _ = await _confirmed(api, case_a.id, SECOND)
    statements = [f["statement"] for f in await _facts_of(api, case_a.id, cid)]
    assert statements, "the real facts are still recorded"
    assert not [s for s in statements if s.rstrip().endswith("?")]


async def test_confirming_again_never_duplicates_or_overwrites_reviewed_work(api, case_a):
    cid, bid = await _confirmed(api, case_a.id, FIRST)
    before = await _facts_of(api, case_a.id, cid)
    keys = lambda fs: sorted((f["category"], re.sub(r"\W+", " ", f["statement"].lower()).strip()) for f in fs)  # noqa: E731
    assert len(keys(before)) == len(set(keys(before))), "no duplicate facts after the first confirmation"

    target = next(f for f in before if f["source_segment_id"])
    other = next(f for f in before if f["id"] != target["id"] and f["source_segment_id"])
    await api.ok("POST", f"/api/facts/{target['id']}/verify", json={"action": "approve"})
    edited = await api.ok("PATCH", f"/api/facts/{other['id']}", json={"statement": other["statement"] + " (checked with the client)"})

    # nothing changed in the summary: confirming again is a no-op that keeps everything as it is
    again = await api.ok("POST", f"/api/briefs/{bid}/confirm", json={})
    assert again["new_facts_count"] == 0
    # the advocate changes the summary and confirms once more: facts are refreshed without duplicates
    summary = (await api.ok("GET", f"/api/consultations/{cid}"))["briefs"][0]["summary"]
    await api.ok("POST", f"/api/briefs/{bid}/confirm", json={"summary": summary + "\n\nThe client also mentioned the stay order."})
    after = await _facts_of(api, case_a.id, cid)
    assert len(keys(after)) == len(set(keys(after))), "re-confirming must not duplicate facts"
    by_id = {f["id"]: f for f in after}
    assert by_id[target["id"]]["verification_status"] == "verified", "a verified fact stays verified"
    assert by_id[edited["id"]]["statement"] == edited["statement"], "an advocate's edit is never replaced"
    tasks = await api.ok("GET", f"/api/cases/{case_a.id}/tasks")
    titles = [re.sub(r"\W+", " ", t["title"].lower()).strip() for t in tasks]
    assert len(titles) == len(set(titles)), "no duplicate tasks"
    timeline = await api.ok("GET", f"/api/cases/{case_a.id}/timeline")
    seen = [(e.get("date_text"), e.get("description")) for e in timeline]
    assert len(seen) == len(set(seen)), "no duplicate timeline entries"


async def test_verification_flag_is_deterministic():
    needs = K._needs_verification
    assert needs("The wall was broken on 3 March 2021", FactCategory.FACT, "explicitly_mentioned", True) is True  # a date
    assert needs("Rent is Rs. 25,000", FactCategory.FACT, "explicitly_mentioned", True) is True  # an amount
    assert needs("Ramesh Patil (Client)", FactCategory.PARTY, "explicitly_mentioned", True) is True  # names are always checked
    assert needs("The tenant left without notice", FactCategory.FACT, "ai_inferred", True) is True  # inferred
    assert needs("The tenant left without notice", FactCategory.FACT, "explicitly_mentioned", False) is True  # no source
    assert needs("The tenant left without notice", FactCategory.FACT, "explicitly_mentioned", True) is False


async def test_provenance_resolver_unit():
    class Seg:
        def __init__(self, i, text):
            self.id = i
            self.source_segment_id = f"seg_{i:02d}"
            self.segment_index = i - 1
            self.original_text = text
            self.translated_text = text
            self.edited_text = None

    segs = [Seg(1, "Tell me about the sale deed of 2015."), Seg(2, "The neighbour demolished the boundary wall in March 2021."), Seg(3, "[OFF THE RECORD GAP]")]
    seg, score = K.resolve_provenance("Neighbour demolished the boundary wall in 2021", "seg_01", segs)
    assert seg.source_segment_id == "seg_02" and score > 0.3, "a wrong citation is replaced by the line that really says it"
    seg, _ = K.resolve_provenance("Neighbour demolished the boundary wall in 2021", "seg_02", segs)
    assert seg.source_segment_id == "seg_02"
    none, _ = K.resolve_provenance("The accused absconded to Nepal", "seg_01", segs)
    assert none is None
    none, _ = K.resolve_provenance("Anything at all", "seg_03", segs)
    assert none is None, "an off-the-record marker is never a source"
    assert K.resolve_provenance("Anything", None, [])[0] is None
