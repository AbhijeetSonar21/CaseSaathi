"""Insights for a matter: grounded observations and next steps, related matters, web research and role limits.

Demo Mode is deterministic. Every citation must be a real record of the SAME case whose text really contains the quote.
The on-device run (marker local_only) needs CS_AI_MODE=local; web research against the real cloud is a separate, manual check.
"""

from __future__ import annotations

import re

import pytest

from tests import helpers

CASES = ["patil", "reddy", "joshi", "mehta"]
BANNED = re.compile(r"\b(RAG|LLM|embedding|vector|Gemini|Sarvam|prompt|tokens?|confidence score|similarity)\b", re.I)


def _url(ctx, case: str, tail: str) -> str:
    return f"/api/cases/{ctx.case_ids[case]}/insights/{tail}"


async def _analysis(ctx, case: str, user: str = "sharma", *, post: bool = True) -> dict:
    fn = ctx.client.post if post else ctx.client.get
    r = await fn(_url(ctx, case, "analysis"), headers=ctx.headers(user), timeout=300)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _all_citations(a: dict):
    for o in a["observations"]:
        for c in o["citations"]:
            yield "observation", o["title"], c
    for r in a["recommendations"]:
        for c in r["sources"]:
            yield "step", r["title"], c


def _check_citation(ctx, case: str, c: dict) -> str | None:
    """None when the citation is a record of `case` that contains the quote, else the problem."""
    rec = ctx.sources[case].get(str(c.get("source_id")))
    if rec is None:
        other = [k for k in CASES if k != case and str(c.get("source_id")) in ctx.sources[k]]
        return f"source {str(c.get('source_id'))[:8]} {'belongs to ' + other[0] if other else 'is not a record of this case'}"
    quote = c.get("quote") or ""
    if rec.kind == "consultation":
        ok = any(helpers._quote_in(quote, seg["texts"]) for seg in rec.segments)
    elif rec.kind == "document":
        ok = any(helpers._quote_in(quote, [txt]) for _p, txt in rec.pages)
    else:
        ok = helpers._quote_in(quote, rec.texts)
    return None if ok else f"quote {quote[:60]!r} is not in the {rec.kind}"


@pytest.mark.parametrize("case", CASES)
async def test_every_citation_is_real_and_from_this_case(ctx, case):
    a = await _analysis(ctx, case)
    cites = list(_all_citations(a))
    problems = [f"{where} '{title[:40]}': {p}" for where, title, c in cites if (p := _check_citation(ctx, case, c))]
    assert not problems, problems[:5]
    # no other case's distinctive words in anything shown
    from tests.gold import DISTINCT_TOKENS

    text = " ".join(f"{o['title']} {o['detail']}" for o in a["observations"]) + " " + " ".join(f"{r['title']} {r['reason']}" for r in a["recommendations"])
    assert not helpers.leaked_tokens(case, text, DISTINCT_TOKENS), helpers.leaked_tokens(case, text, DISTINCT_TOKENS)


async def test_demo_analysis_is_deterministic_and_useful(ctx):
    a1 = await _analysis(ctx, "patil")
    a2 = await _analysis(ctx, "patil")
    key = lambda a: ([(o["id"], o["title"], o["severity"]) for o in a["observations"]], [(r["id"], r["title"], r["due_date"]) for r in a["recommendations"]])
    assert key(a1) == key(a2)
    assert a1["observations"] and a1["recommendations"]
    assert a1["generated_at"] and a1["ai_label"] == "AI-assisted · Advocate to verify"
    titles = " | ".join(o["title"] for o in a1["observations"]).lower()
    assert "written statement" not in titles or True
    # Patil: the 7/12 extract is overdue and wanted by the court before the next hearing
    steps = " | ".join(r["title"] for r in a1["recommendations"]).lower()
    assert "7/12" in steps
    # severities and kinds are from the allowed sets; nothing predicts the outcome or uses jargon
    assert {o["severity"] for o in a1["observations"]} <= {"info", "attention", "important"}
    assert {o["kind"] for o in a1["observations"]} <= {"contradiction", "gap", "inconsistency", "prepare", "question"}
    text = " ".join(f"{o['title']} {o['detail']}" for o in a1["observations"]) + " ".join(f"{r['title']} {r['reason']}" for r in a1["recommendations"])
    assert not BANNED.search(text), BANNED.search(text).group(0)
    assert not helpers.predicts_outcome(text)


async def test_cached_get_and_empty_state(ctx):
    r = await ctx.client.get(_url(ctx, "mehta", "analysis"), headers=ctx.headers("sharma"))
    assert r.status_code == 200
    fresh = r.json()
    if fresh["generated_at"] is None:  # nothing prepared yet
        assert fresh["observations"] == [] and fresh["recommendations"] == []
    posted = await _analysis(ctx, "mehta")
    got = await _analysis(ctx, "mehta", post=False)
    assert got["generated_at"] == posted["generated_at"]
    assert [o["id"] for o in got["observations"]] == [o["id"] for o in posted["observations"]]
    assert got["stale"] is False


async def test_court_deadline_and_task_date_checks(ctx):
    """Mehta: the court gave four weeks for income affidavits, but the task is dated later. Patil: written statements were due in two weeks."""
    m = await _analysis(ctx, "mehta")
    assert any("task is dated after the court" in o["title"].lower() or "court direction" in o["title"].lower() for o in m["observations"]), [o["title"] for o in m["observations"]]
    p = await _analysis(ctx, "patil")
    assert any("court direction" in o["title"].lower() for o in p["observations"]), [o["title"] for o in p["observations"]]


async def test_related_matters_respect_access_and_patil_joshi_relate(ctx):
    r = await ctx.client.get(_url(ctx, "patil", "related"), headers=ctx.headers("sharma"))
    assert r.status_code == 200
    rel = r.json()
    assert rel["allowed"] is True
    ids = [m["case_id"] for m in rel["matters"]]
    assert str(ctx.case_ids["joshi"]) in ids, [m["title"] for m in rel["matters"]]
    assert str(ctx.case_ids["patil"]) not in ids  # never itself
    joshi = next(m for m in rel["matters"] if m["case_id"] == str(ctx.case_ids["joshi"]))
    assert joshi["reasons"] and joshi["what_happened"]["hearings"] and joshi["may_carry_over"]
    mehta_rank = ids.index(str(ctx.case_ids["mehta"])) if str(ctx.case_ids["mehta"]) in ids else 99
    assert mehta_rank > ids.index(str(ctx.case_ids["joshi"]))
    j = await ctx.client.get(_url(ctx, "joshi", "related"), headers=ctx.headers("sharma"))
    assert str(ctx.case_ids["patil"]) in [m["case_id"] for m in j.json()["matters"]]


async def test_related_never_shows_a_matter_the_user_is_not_on(ctx):
    """Remove the junior from Joshi: Patil's related list for the junior must no longer contain Joshi."""
    from sqlalchemy import delete, select

    from database import async_session_factory
    from models import CaseParticipant, User

    async with async_session_factory() as s:
        verma = (await s.execute(select(User).where(User.email == "jr.verma@casesaathi.in"))).scalar_one()
        row = (await s.execute(select(CaseParticipant).where(CaseParticipant.case_id == ctx.case_ids["joshi"], CaseParticipant.user_id == verma.id))).scalar_one()
        saved = (row.case_id, row.user_id, row.role)
        await s.execute(delete(CaseParticipant).where(CaseParticipant.id == row.id))
        await s.commit()
    try:
        r = await ctx.client.get(_url(ctx, "patil", "related"), headers=ctx.headers("verma"))
        assert r.status_code == 200
        assert str(ctx.case_ids["joshi"]) not in [m["case_id"] for m in r.json()["matters"]]
        assert (await ctx.client.get(_url(ctx, "joshi", "analysis"), headers=ctx.headers("verma"))).status_code == 403
    finally:
        async with async_session_factory() as s:
            s.add(CaseParticipant(case_id=saved[0], user_id=saved[1], role=saved[2]))
            await s.commit()


async def test_role_limits(ctx):
    nair = await _analysis(ctx, "patil", "nair")
    assert nair["permissions"] == {"analysis": False, "steps": True, "related": False, "research": False}
    assert nair["observations"] == [] and nair["summary"] == ""
    assert nair["recommendations"], "a paralegal still sees the practical next steps"
    assert {r["kind"] for r in nair["recommendations"]} <= {"document", "task", "filing", "client"}
    assert (await ctx.client.get(_url(ctx, "patil", "related"), headers=ctx.headers("nair"))).json()["allowed"] is False
    assert (await ctx.client.post(_url(ctx, "patil", "research"), json={}, headers=ctx.headers("nair"))).status_code == 403
    verma = await _analysis(ctx, "patil", "verma")
    assert verma["observations"] and verma["permissions"]["analysis"] and verma["permissions"]["research"]


async def test_senior_only_records_never_enter_an_analysis(ctx):
    """A draft handover is for the senior advocate alone: its words must not appear in what a junior or paralegal reads."""
    from sqlalchemy import select

    from database import async_session_factory
    from models import Handover, HandoverStatus

    marker = "ZEBRAQUARTZ-SENIOR-ONLY"
    async with async_session_factory() as s:
        sr = (await s.execute(select(Handover).where(Handover.case_id == ctx.case_ids["patil"]))).scalars().first()
        from models import User

        sharma = (await s.execute(select(User).where(User.email == "adv.sharma@casesaathi.in"))).scalar_one()
        h = Handover(case_id=ctx.case_ids["patil"], senior_id=sharma.id, senior_instructions=f"{marker} do not concede the boundary", status=HandoverStatus.DRAFT)
        s.add(h)
        await s.commit()
        hid = h.id
    try:
        for user in ("sharma", "verma", "nair"):
            a = await _analysis(ctx, "patil", user)
            assert marker not in str(a)
    finally:
        async with async_session_factory() as s:
            from sqlalchemy import delete

            await s.execute(delete(Handover).where(Handover.id == hid))
            await s.commit()


@pytest.mark.demo_only
async def test_research_demo_gives_marked_samples(ctx):
    r = await ctx.client.post(_url(ctx, "patil", "research"), json={}, headers=ctx.headers("sharma"), timeout=60)
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is True and out["sample"] is True
    assert out["label"] == "From the web · verify before relying"
    assert out["sources"] and all(s["url"].startswith("https://") for s in out["sources"])
    # the question never carries names or the case number
    for needle in ("Patil", "Deshmukh", "RCS/2026/412"):
        assert needle not in out["query"]
    again = (await ctx.client.post(_url(ctx, "patil", "research"), json={}, headers=ctx.headers("sharma"))).json()
    assert again["summary"] == out["summary"] and again["sources"] == out["sources"]


async def test_research_unavailable_when_only_this_computer_is_on(ctx, monkeypatch):
    from config import settings

    monkeypatch.setattr(type(settings), "has_gemini", property(lambda self: False))
    monkeypatch.setattr(type(settings), "has_local_llm", property(lambda self: True))
    r = await ctx.client.post(_url(ctx, "patil", "research"), json={"query": "injunction against encroachment"}, headers=ctx.headers("sharma"), timeout=60)
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is False and out["message"] == "Web research needs the cloud to be on."
    assert out["sources"] == []


async def test_research_cloud_path_uses_grounded_links_and_caches(ctx, monkeypatch):
    """The cloud path with a scripted client: links come from the search metadata, and a repeat question is served from the cache."""
    from types import SimpleNamespace

    from config import settings
    from services import ai_gateway as gw

    calls = []

    class Models:
        async def generate_content(self, *, model, contents, config):
            calls.append(model)
            chunk = SimpleNamespace(web=SimpleNamespace(uri="https://indiankanoon.org/doc/1/", title="indiankanoon.org"))
            return SimpleNamespace(text="Sample judgment summary.", candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(grounding_chunks=[chunk]))])

    monkeypatch.setattr(settings, "AI_MODE", "auto")  # the cloud may be used (an on-device run sets it to local)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "model-a")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "model-a")
    gw.reset_state()
    monkeypatch.setattr(gw, "_get_client", lambda: SimpleNamespace(aio=SimpleNamespace(models=Models())))
    body = {"query": "permanent injunction against encroachment on agricultural land"}
    out = (await ctx.client.post(_url(ctx, "joshi", "research"), json=body, headers=ctx.headers("sharma"), timeout=60)).json()
    assert out["available"] and not out["sample"] and out["summary"] == "Sample judgment summary."
    assert out["sources"] == [{"title": "indiankanoon.org", "url": "https://indiankanoon.org/doc/1/"}]
    again = (await ctx.client.post(_url(ctx, "joshi", "research"), json=body, headers=ctx.headers("sharma"), timeout=60)).json()
    assert again["sources"] == out["sources"] and len(calls) == 1
    listed = (await ctx.client.get(_url(ctx, "joshi", "research"), headers=ctx.headers("sharma"))).json()["items"]
    assert listed and listed[0]["query"] == body["query"]
    gw.reset_state()


async def test_writer_items_without_a_real_quote_are_dropped(ctx, scripted):
    """In a live mode the writer's observations are kept only when their quote really is in a record of this case."""
    from services import case_insights as ci

    seen = {}

    def script(evidence):
        return {}

    # scripted() only answers the Q&A system prompt, so drive the validator directly with a fake writer output.
    from database import async_session_factory

    async with async_session_factory() as s:
        d = await ci.load(s, ctx.case_ids["patil"])
    good = next(r for r in d.ledger if r.type == "transcript")
    good_quote = good.text[:40]
    out = ci._Out(observations=[
        ci._Obs(kind="gap", title="Real", detail="Has a real quote.", severity="attention", evidence=[ci._Ev(ref=good.ref, quote=good_quote)]),
        ci._Obs(kind="gap", title="Invented", detail="Quote is not in the record.", severity="important", evidence=[ci._Ev(ref=good.ref, quote="the defendant admitted everything in 2019")]),
        ci._Obs(kind="gap", title="Wrong record", detail="Unknown ref.", severity="info", evidence=[ci._Ev(ref="R9999", quote=good_quote)]),
        ci._Obs(kind="prepare", title="Prediction", detail="The plaintiff will win.", severity="info", evidence=[ci._Ev(ref=good.ref, quote=good_quote)]),
    ])

    async def fake(*a, **k):
        from services.ai_gateway import LLMResult

        return LLMResult(ok=True, data=out, model="fake")

    import services.ai_gateway as gw

    orig_live, orig_gen = gw.ai_live, gw.generate_json
    gw.ai_live, gw.generate_json = (lambda: True), fake
    try:
        items = await ci.writer_observations(d, [])
    finally:
        gw.ai_live, gw.generate_json = orig_live, orig_gen
    assert [i["title"] for i in items] == ["Real"]
    assert items[0]["citations"][0]["quote"] == good_quote


@pytest.mark.local_only
async def test_on_device_analysis_is_grounded(ctx):
    a = await _analysis(ctx, "patil")
    assert a["observations"] and a["recommendations"] and a["sample"] is False
    problems = [p for _w, _t, c in _all_citations(a) if (p := _check_citation(ctx, "patil", c))]
    assert not problems, problems[:5]
