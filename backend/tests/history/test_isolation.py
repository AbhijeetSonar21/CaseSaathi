"""Case isolation for history, activity and restore: case A must never expose or change case B."""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def outsider(ctx):
    """A signed-in advocate who is on neither test case."""
    tag = uuid.uuid4().hex[:8]
    r = await ctx.client.post("/api/auth/register", json={
        "full_name": "Adv. Outsider",
        "email": f"outsider-{tag}@example.com",
        "phone": f"+9198{int(tag, 16) % 100000000:08d}",
        "password": "outsider123",
        "role": "junior_advocate",
    })
    assert r.status_code == 201, r.text
    ctx.tokens["outsider"] = r.json()["access_token"]
    return "outsider"


async def test_history_of_one_case_never_lists_the_other(api, case_a, case_b):
    fa = await api.add_fact(case_a.id, "Only in case A: the shed has a tin roof")
    fb = await api.add_fact(case_b.id, "Only in case B: the lease has a lock-in period")
    await api.ok("PATCH", f"/api/facts/{fa['id']}", json={"statement": "Only in case A: the shed has a tiled roof"})

    a_hist = await api.ok("GET", f"/api/cases/{case_a.id}/history", params={"limit": 500})
    b_hist = await api.ok("GET", f"/api/cases/{case_b.id}/history", params={"limit": 500})
    a_ids = {v["entity_id"] for v in a_hist["versions"]}
    b_ids = {v["entity_id"] for v in b_hist["versions"]}
    assert fa["id"] in a_ids and fb["id"] not in a_ids
    assert fb["id"] in b_ids and fa["id"] not in b_ids
    assert all(v["case_id"] == str(case_a.id) for v in a_hist["versions"])
    # asking for A's record under B's address finds nothing
    cross = await api.ok("GET", f"/api/cases/{case_b.id}/history", params={"entity_type": "fact", "entity_id": fa["id"]})
    assert cross["total"] == 0 and cross["versions"] == []
    await api.fail("GET", f"/api/cases/{case_b.id}/history/fact/{fa['id']}/1", status=404)


async def test_restore_cannot_cross_cases(api, case_a, case_b):
    fa = await api.add_fact(case_a.id, "Case A fact for the cross-case restore")
    await api.ok("PATCH", f"/api/facts/{fa['id']}", json={"statement": "Case A fact, edited"})
    await api.fail("POST", f"/api/cases/{case_b.id}/history/fact/{fa['id']}/restore", status=404, json={"version": 1})
    assert (await api.ok("GET", f"/api/facts/{fa['id']}"))["statement"] == "Case A fact, edited"


async def test_activity_feed_is_per_case(api, case_a, case_b):
    marker = f"zebra-{uuid.uuid4().hex[:6]}"
    await api.add_fact(case_a.id, f"Marker fact {marker}")
    a_feed = await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"q": marker})
    b_feed = await api.ok("GET", f"/api/cases/{case_b.id}/activity", params={"q": marker})
    assert a_feed["items"], "the marker should be found in case A"
    assert b_feed["items"] == []


async def test_people_off_the_case_are_refused(api, case_a, outsider):
    fact = await api.add_fact(case_a.id, "Private to the case team")
    for path in (
        f"/api/cases/{case_a.id}/history",
        f"/api/cases/{case_a.id}/history/fact/{fact['id']}/1",
        f"/api/cases/{case_a.id}/activity",
        f"/api/cases/{case_a.id}/facts",
        f"/api/cases/{case_a.id}/tasks",
        f"/api/cases/{case_a.id}/audit",
        f"/api/cases/{case_a.id}/audit/export.csv",
    ):
        r = await api.call("GET", path, outsider)
        assert r.status_code in (403, 404), f"{path} -> {r.status_code}"
    r = await api.call("POST", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/restore", outsider, json={"version": 1})
    assert r.status_code in (403, 404)
    r = await api.call("PATCH", f"/api/facts/{fact['id']}", outsider, json={"statement": "hijacked"})
    assert r.status_code in (403, 404)
    r = await api.call("POST", f"/api/facts/{fact['id']}/verify", outsider, json={"action": "approve"})
    assert r.status_code in (403, 404)
    assert (await api.ok("GET", f"/api/facts/{fact['id']}"))["statement"] == "Private to the case team"


async def test_firm_wide_lists_hide_cases_the_user_is_not_on(api, case_a, outsider):
    task = await api.add_task(case_a.id, "Visible only to the case team")
    mine = await api.ok("GET", "/api/tasks", outsider)
    assert task["id"] not in [t["id"] for t in mine]
    audit = await api.ok("GET", "/api/audit", outsider, params={"limit": 250})
    assert all(a["case_id"] != str(case_a.id) for a in audit)


async def test_summaries_and_lines_are_scoped_to_their_case(api, case_a, case_b):
    c = await api.dictation_session(case_a.id, [("Client", "A line that belongs to case A only.")])
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    seg_id = detail["segments"][0]["id"]
    await api.fail("GET", f"/api/cases/{case_b.id}/consultations/{c['id']}/transcript", status=404)
    versions_b = await api.ok("GET", f"/api/cases/{case_b.id}/history", params={"entity_type": "transcript_segment", "entity_id": seg_id})
    assert versions_b["total"] == 0
