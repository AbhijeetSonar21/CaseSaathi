"""The Today page endpoint (GET /api/home): what is waiting, what was handed over, what the team did.

Seeded records: the Mehta and Reddy client updates are drafts, the Reddy legal notice is a draft, the Mehta handover is
a draft (the senior's to release) and the Joshi / Patil handovers are released to the junior.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _home(ctx, user):
    r = await ctx.client.get("/api/home", headers=ctx.headers(user))
    assert r.status_code == 200, r.text
    return r.json()


async def test_requires_sign_in(ctx):
    r = await ctx.client.get("/api/home")
    assert r.status_code in (401, 403)


async def test_senior_sees_what_waits_for_a_decision(ctx):
    data = await _home(ctx, "sharma")
    kinds = {w["kind"] for w in data["waiting"]}
    assert {"client_update", "draft", "facts", "handover"} <= kinds
    mehta = str(ctx.case_ids["mehta"])
    assert any(w["kind"] == "handover" and w["case_id"] == mehta for w in data["waiting"])
    for w in data["waiting"]:
        assert w["case_id"] and w["case_number"] and w["tab"]


async def test_facts_are_counted_per_case(ctx):
    data = await _home(ctx, "sharma")
    facts = [w for w in data["waiting"] if w["kind"] == "facts"]
    assert facts and all(w["count"] > 0 for w in facts)
    assert len({w["case_id"] for w in facts}) == len(facts)


async def test_junior_gets_handovers_released_to_them(ctx):
    data = await _home(ctx, "verma")
    ids = {h["case_id"] for h in data["handovers"]}
    assert str(ctx.case_ids["joshi"]) in ids and str(ctx.case_ids["patil"]) in ids
    # an acknowledged handover and a draft one are not "to read"
    assert str(ctx.case_ids["reddy"]) not in ids and str(ctx.case_ids["mehta"]) not in ids


async def test_senior_has_no_handovers_to_read(ctx):
    assert (await _home(ctx, "sharma"))["handovers"] == []


async def test_team_activity_excludes_own_actions_and_page_views(ctx):
    data = await _home(ctx, "sharma")
    assert all(r["who"] != "Adv. Priya Sharma" for r in data["recent"])
    assert all("signed in" not in r["what"] and "opened the case" not in r["what"] for r in data["recent"])
    assert len(data["recent"]) <= 8


async def test_only_cases_the_person_is_on(ctx):
    """Another person's home never lists a case they are not on."""
    from database import async_session_factory
    from models import CaseParticipant
    from sqlalchemy import select

    async with async_session_factory() as session:
        rows = (await session.execute(select(CaseParticipant.case_id, CaseParticipant.user_id))).all()
    me = (await ctx.client.get("/api/auth/me", headers=ctx.headers("nair"))).json()["id"]
    mine = {str(c) for c, u in rows if str(u) == me}
    data = await _home(ctx, "nair")
    for item in data["waiting"] + data["handovers"]:
        assert item["case_id"] in mine
