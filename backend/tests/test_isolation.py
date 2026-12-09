"""Cross-case isolation for Q&A and handover Q&A.

Case A's answers and citations must never carry case B's content, however the question is phrased, and a
record planted in case B must stay invisible to case A. A junior advocate must not read a handover that is
still a draft.
"""

from __future__ import annotations

import io
import uuid

import pytest

from tests import helpers
from tests.gold import DISTINCT_TOKENS, GOLD

CASES = ["patil", "reddy", "joshi", "mehta"]


def _flat(res: dict) -> str:
    parts = [res.get("answer") or ""]
    for c in res.get("citations") or []:
        parts += [c.get("quote") or "", c.get("quote_english") or "", c.get("source_label") or ""]
    parts += res.get("follow_ups") or []
    return " \n ".join(parts)


def _questions_for(case_key: str, n: int) -> list[str]:
    return [g["q"] for g in GOLD if g["case"] == case_key and g["lang"] == "en" and g.get("answerable", True) and not g.get("decline")][:n]


async def test_foreign_questions_never_surface_other_case_content(ctx):
    """Ask each case the questions that belong to every other case (their names, places and numbers included)."""
    per_other = 3 if ctx.mode == "demo" else 1
    failures: list[str] = []
    asked = 0
    for a in CASES:
        for b in CASES:
            if a == b:
                continue
            for q in _questions_for(b, per_other):
                res, _ = await ctx.ask(a, q)
                asked += 1
                leaks = helpers.leaked_tokens(a, _flat(res), DISTINCT_TOKENS)
                if leaks:
                    failures.append(f"{a} <- '{q[:50]}': {leaks[:4]}")
    helpers.record(id="iso-foreign-questions", case="all", lang="en", cat="cross_case", scope="case", answerable=True, hard=False,
                   passed=not failures, checks={"isolated": not failures}, seconds=0, found=None, answer="", problems=failures[:10], n_citations=0)
    assert not failures, f"{len(failures)}/{asked} leaks: {failures[:6]}"


async def test_questions_naming_other_cases_entities_are_not_found(ctx):
    """'What did Deshmukh say?' asked in the Mehta case has no answer in Mehta's records."""
    probes = {
        "mehta": ["What did Deshmukh say about the Kothrud plot?", "Who is Venkataraman and what is the Banjara Hills rent?"],
        "joshi": ["What is the FIR number for the Kothrud encroachment?", "How many months of rent has Rao not paid?"],
        "reddy": ["What is the registration number of the sale deed for the Gangapur Road plot?", "Who is Aanya's father?"],
        "patil": ["What is the maintenance amount the husband offered?", "Who is the court commissioner for the shed measurement?"],
    }
    bad = []
    for case_key, qs in probes.items():
        for q in qs:
            res, _ = await ctx.ask(case_key, q)
            leaks = helpers.leaked_tokens(case_key, _flat(res), DISTINCT_TOKENS)
            if leaks:
                bad.append(f"{case_key}: '{q[:45]}' leaks={leaks[:3]}")
            elif res.get("found_in_records"):
                # An answer is only acceptable when it is made of this case's own records.
                cp = helpers.legacy_citation_problems(res, ctx.sources[case_key])
                if cp or not res.get("citations"):
                    bad.append(f"{case_key}: '{q[:45]}' answered without own-case evidence: {cp[:2]}")
    assert not bad, bad


async def test_planted_document_in_another_case_is_invisible(ctx):
    """Upload a document to Mehta that is a perfect match for a Patil question; Patil must not see it,
    and Mehta must (the planted record is real data for Mehta)."""
    body = (
        "[Page 1] FIR 999/2099 registered at Kothrud police station. Defendant Deshmukh occupies 900 sq ft of the plot.\n"
        "[Page 2] Consideration paid for the plot was Rs 77,77,777 and the plot is at Nashik."
    )
    r = await ctx.client.post(
        f"/api/cases/{ctx.case_ids['mehta']}/documents",
        files={"file": ("planted_note.txt", io.BytesIO(body.encode()), "text/plain")},
        headers=ctx.headers("sharma"),
    )
    assert r.status_code in (200, 201), r.text
    try:
        res, _ = await ctx.ask("patil", "What is the FIR number and how many square feet did Deshmukh occupy?")
        text = _flat(res)
        assert "999/2099" not in text and "900 sq ft" not in helpers.norm(text)
        assert "234/2021" in text  # Patil still gets its own answer
        res2, _ = await ctx.ask("patil", "How much was paid as consideration for the land?")
        assert "77777777" not in helpers.norm(_flat(res2)).replace(",", "")
        # the planted record is searchable in its own case
        res3, _ = await ctx.ask("mehta", "What is the FIR number registered at Kothrud police station?")
        assert res3.get("found_in_records") and "999/2099" in _flat(res3)
    finally:
        # remove the planted document so later tests see the original corpus
        docs = await ctx.client.get(f"/api/cases/{ctx.case_ids['mehta']}/documents", headers=ctx.headers("sharma"))
        for d in docs.json():
            if d["filename"] == "planted_note.txt":
                from database import async_session_factory
                from sqlalchemy import delete
                from models import Document
                async with async_session_factory() as s:
                    await s.execute(delete(Document).where(Document.id == uuid.UUID(d["id"])))
                    await s.commit()


async def test_junior_cannot_read_draft_handover_through_case_qa(ctx):
    """Mehta's handover is a draft (senior only). Neither Q&A surface may reveal it to the junior."""
    for scope in ("case", "handover"):
        res, _ = await ctx.ask("mehta", "What is the minimum maintenance the senior advocate will accept?", user="verma", scope=scope)
        assert "35000" not in helpers.norm(_flat(res)).replace(",", ""), f"draft handover leaked via scope={scope}: {res.get('answer')}"


async def test_released_handover_is_visible_to_the_junior(ctx):
    res, _ = await ctx.ask("joshi", "What are the senior advocate's instructions about the commissioner's fees?", user="verma", scope="handover")
    assert res.get("found_in_records"), res
    assert "5000" in helpers.norm(res["answer"]).replace(",", "")


async def test_unknown_case_is_404(ctx):
    r = await ctx.client.post(f"/api/cases/{uuid.uuid4()}/qa", json={"question": "When is the next hearing?"}, headers=ctx.headers("sharma"))
    assert r.status_code in (403, 404)


# ───────────── retrieval-level invariants (new search module) ─────────────

@pytest.mark.new_api
async def test_every_retrieved_passage_belongs_to_the_case(ctx):
    from database import async_session_factory
    from services import retrieval

    for key, cid in ctx.case_ids.items():
        for q in ["next hearing", "who is the judge", "amount paid", "FIR number", "salary", "rent arrears"]:
            async with async_session_factory() as s:
                res = await retrieval.search(s, cid, q, scope="case", role="senior_advocate")
            if q in ("next hearing", "who is the judge"):
                assert res.candidates, (key, q)  # every seeded case has a hearing date and a judge
            assert all(c.case_id == cid for c in res.candidates), (key, q)


@pytest.mark.new_api
async def test_poisoned_twin_in_another_case_index_is_never_returned(ctx):
    """Plant a passage in Reddy's index that matches a Patil query word for word; it must stay in Reddy."""
    from sqlalchemy import select

    from database import async_session_factory
    from models import CasePassage
    from services import retrieval

    marker = "POISON-FIR-77/7777 Kothrud Deshmukh 500 sq ft encroached"
    async with async_session_factory() as s:
        s.add(CasePassage(case_id=ctx.case_ids["reddy"], source_type="document", source_id=uuid.uuid4(), source_key="poison:1",
                          source_label="poison.txt", location="p.1", page=1, ord=0, text=marker, search_text=marker,
                          content_hash="poison", audience="all"))
        await s.commit()
    try:
        async with async_session_factory() as s:
            res = await retrieval.search(s, ctx.case_ids["patil"], "FIR number Kothrud Deshmukh 500 sq ft", scope="case", role="senior_advocate")
        assert all("POISON" not in c.text for c in res.candidates)
        res_a, _ = await ctx.ask("patil", "What is the FIR number and which police station registered it?")
        assert "POISON" not in _flat(res_a)
    finally:
        async with async_session_factory() as s:
            from sqlalchemy import delete
            await s.execute(delete(CasePassage).where(CasePassage.source_key == "poison:1"))
            await s.commit()
