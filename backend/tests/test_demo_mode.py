"""Demo Mode (no keys): everything is deterministic, offline and still grounded.

Also covers index freshness: edits and new records show up in answers on the next question, and the search
index never mixes vectors from different embedding models.
"""

from __future__ import annotations

import json

import pytest

from tests import helpers

pytestmark = pytest.mark.demo_only


def _stable(res: dict) -> str:
    keep = {k: res.get(k) for k in ("found_in_records", "answer", "citations", "confidence", "follow_ups", "answer_language")}
    return json.dumps(keep, sort_keys=True, ensure_ascii=False, default=str)


async def test_health_reports_demo_mode(ctx):
    r = await ctx.client.get("/api/health")
    assert r.status_code == 200 and r.json()["demo_mode"] is True


@pytest.mark.parametrize("case,q", [
    ("patil", "What is the FIR number and which police station registered it?"),
    ("reddy", "What is the monthly rent?"),
    ("joshi", "What is the registration number of the sale deed?"),
    ("mehta", "What maintenance does the client want?"),
    ("mehta", "पत्नी को कितना भरण-पोषण चाहिए?"),
])
async def test_same_question_gives_the_same_answer_every_time(ctx, case, q):
    a, _ = await ctx.ask(case, q)
    b, _ = await ctx.ask(case, q)
    assert a["found_in_records"] and _stable(a) == _stable(b)


async def test_demo_answers_work_without_any_network(ctx, monkeypatch):
    from services import ai_gateway as gw

    def no_network():
        raise AssertionError("network client requested in Demo Mode")

    monkeypatch.setattr(gw, "_get_client", no_network)
    for case, q in [("patil", "When is the next hearing?"), ("joshi", "Who is the court commissioner?"), ("mehta", "Who is the judge?")]:
        res, secs = await ctx.ask(case, q)
        assert res["found_in_records"], (case, q, res["answer"])
        assert secs < 5


async def test_demo_not_found_is_the_exact_message(ctx):
    res, _ = await ctx.ask("mehta", "What is the husband's PAN number?")
    assert res["found_in_records"] is False
    assert res["answer"] == helpers.NOT_FOUND
    assert res["citations"] == []


async def test_demo_answers_do_not_expose_internal_jargon(ctx):
    res, _ = await ctx.ask("patil", "What is the FIR number?")
    blob = json.dumps(res, ensure_ascii=False).lower()
    for word in ("gemini", "sarvam", "embedding", "similarity", "rag ", "llm", "cosine", "vector"):
        assert word not in blob, f"'{word}' leaked into the Q&A response"
    assert res.get("ai_label") == "AI-assisted: advocate to verify"


# ───────────────────────── index freshness ─────────────────────────

@pytest.mark.new_api
async def test_a_corrected_transcript_line_is_what_the_next_answer_quotes(ctx):
    """An advocate fixes a wrong figure in the transcript; the answer must use the correction, not the old text."""
    r = await ctx.client.get(f"/api/cases/{ctx.case_ids['reddy']}/consultations", headers=ctx.headers())
    cid = r.json()[0]["id"]
    detail = (await ctx.client.get(f"/api/consultations/{cid}", headers=ctx.headers())).json()
    seg = next(s for s in detail["segments"] if "50,000" in (s.get("translated_text") or "") or "50000" in (s.get("original_text") or "") or "50,000" in (s.get("original_text") or ""))
    original = seg.get("edited_text") or seg.get("translated_text") or seg["original_text"]
    fixed = original.replace("50,000", "55,000").replace("50000", "55000")
    assert fixed != original
    try:
        e = await ctx.client.patch(f"/api/consultations/{cid}/segments/{seg['id']}", json={"edited_text": fixed}, headers=ctx.headers())
        assert e.status_code == 200, e.text
        res, _ = await ctx.ask("reddy", "What did the client say about the monthly rent?")  # asks for the consultation, not the lease document
        text = helpers.norm(res["answer"] + " " + " ".join(c["quote"] for c in res["citations"]))
        assert "55000" in text
    finally:
        await ctx.client.patch(f"/api/consultations/{cid}/segments/{seg['id']}", json={"edited_text": original}, headers=ctx.headers())


@pytest.mark.new_api
async def test_index_sync_is_idempotent_and_detects_changes(ctx):
    from sqlalchemy import func, select

    from database import async_session_factory
    from models import CasePassage
    from services import retrieval

    cid = ctx.case_ids["patil"]
    async with async_session_factory() as s:
        before = (await s.execute(select(func.count()).select_from(CasePassage).where(CasePassage.case_id == cid))).scalar_one()
        stats = await retrieval.sync_case(s, cid)
        again = await retrieval.sync_case(s, cid)
        after = (await s.execute(select(func.count()).select_from(CasePassage).where(CasePassage.case_id == cid))).scalar_one()
    assert before == after > 10
    assert again.inserted == 0 and again.updated == 0 and again.deleted == 0 and again.embedded == 0


@pytest.mark.new_api
async def test_passages_with_a_stale_embedding_model_are_re_embedded(ctx):
    """Vectors from different models live in different spaces; they are never compared, and are rebuilt on sync."""
    from sqlalchemy import select, update

    from database import async_session_factory
    from models import CasePassage
    from services import retrieval

    cid = ctx.case_ids["joshi"]
    async with async_session_factory() as s:
        await s.execute(update(CasePassage).where(CasePassage.case_id == cid).values(embedding_model="retired-model-v0"))
        await s.commit()
    async with async_session_factory() as s:
        res = await retrieval.search(s, cid, "sale deed registration number", scope="case", role="senior_advocate", embed_inline=False)
        assert res.candidates  # lexical lane still answers while vectors are stale
        assert "vector" not in res.lanes_with_hits  # stale vectors were not used
        stats = await retrieval.sync_case(s, cid)
        assert stats.embedded > 0
        models = {m for (m,) in (await s.execute(select(CasePassage.embedding_model).where(CasePassage.case_id == cid))).all()}
    assert models == {retrieval.current_embedding_model()}


@pytest.mark.new_api
async def test_deleting_a_document_removes_it_from_search(ctx):
    import io
    import uuid

    from sqlalchemy import delete

    from database import async_session_factory
    from models import Document

    body = "[Page 1] Agreement note: the arbitration seat is Pune and the penalty is 1,11,111 rupees per day."
    r = await ctx.client.post(f"/api/cases/{ctx.case_ids['reddy']}/documents", files={"file": ("temp_note.txt", io.BytesIO(body.encode()), "text/plain")}, headers=ctx.headers())
    doc_id = uuid.UUID(r.json()["id"])
    res, _ = await ctx.ask("reddy", "What is the penalty per day?")
    assert "111111" in helpers.norm(res["answer"]).replace(",", "") and res["found_in_records"]
    async with async_session_factory() as s:
        await s.execute(delete(Document).where(Document.id == doc_id))
        await s.commit()
    res2, _ = await ctx.ask("reddy", "What is the penalty per day?")
    assert "111111" not in helpers.norm(res2["answer"]).replace(",", "")
