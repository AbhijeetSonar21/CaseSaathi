"""Restoring earlier versions: nothing is erased, verification is never granted by a restore, roles are respected."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _restore(api, case_id, entity_type, entity_id, version, user="sharma", note=None, status=200):
    body = {"version": version}
    if note:
        body["note"] = note
    return await api.ok("POST", f"/api/cases/{case_id}/history/{entity_type}/{entity_id}/restore", user, status=status, json=body)


async def test_restore_fact_wording(api, case_a):
    fact = await api.add_fact(case_a.id, "Rent is Rs. 10,000")
    fid = fact["id"]
    await api.ok("PATCH", f"/api/facts/{fid}", json={"statement": "Rent is Rs. 12,000"})
    await api.ok("PATCH", f"/api/facts/{fid}", json={"statement": "Rent is Rs. 15,000"})
    out = await _restore(api, case_a.id, "fact", fid, 1, note="The lease says 10,000")
    assert out["record"]["statement"] == "Rent is Rs. 10,000"
    assert out["restored"]["action"] == "restored" and out["restored"]["source"] == "restore"
    assert out["restored"]["meta"]["restored_from_version"] == 1
    assert "The lease says 10,000" in out["restored"]["note"]
    assert out["message"]
    versions = await api.history(case_a.id, "fact", fid)
    assert [v["version"] for v in versions] == [4, 3, 2, 1], "restoring adds a version; nothing is removed"
    assert versions[0]["summary"].startswith("Adv. Priya Sharma restored version 1")


async def test_restoring_the_current_version_is_refused(api, case_a):
    fact = await api.add_fact(case_a.id, "Nothing to restore here")
    r = await api.fail("POST", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/restore", status=409, json={"version": 1})
    assert "current version" in r["detail"].lower()


async def test_unknown_version_and_unsupported_type(api, case_a):
    fact = await api.add_fact(case_a.id, "Version lookups")
    await api.fail("POST", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/restore", status=404, json={"version": 99})
    await api.fail("GET", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/99", status=404)
    await api.fail("GET", f"/api/cases/{case_a.id}/history/spaceship/{fact['id']}/1", status=400)


async def test_restore_never_grants_verification(api, case_a):
    fact = await api.add_fact(case_a.id, "Wall built in 2012")
    fid = fact["id"]
    await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "approve"})  # v2: verified
    await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "reopen"})  # v3
    await api.ok("PATCH", f"/api/facts/{fid}", json={"statement": "Wall built in 2002"})  # v4
    out = await _restore(api, case_a.id, "fact", fid, 2)  # version 2 was "verified"
    assert out["record"]["verification_status"] == "unverified"
    assert out["record"]["statement"] == "Wall built in 2012"
    assert out["record"]["verified_by"] is None and out["record"]["verified_at"] is None
    # and when the fact IS verified at the time of restoring, the reset is announced
    await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "approve"})
    again = await _restore(api, case_a.id, "fact", fid, 4)
    assert again["record"]["verification_status"] == "unverified" and again.get("status_reset") is True
    assert "needs verification" in again["restored"]["summary"].lower()


async def test_restore_a_removed_fact(api, case_a):
    fact = await api.add_fact(case_a.id, "(no speech detected)")
    await api.ok("DELETE", f"/api/cases/{case_a.id}/facts/clear-noise")
    versions = await api.history(case_a.id, "fact", fact["id"])
    assert versions[0]["action"] == "deleted"
    out = await _restore(api, case_a.id, "fact", fact["id"], versions[0]["version"] - 1)
    assert out["record"]["statement"] == "(no speech detected)"
    assert out["record"]["verification_status"] == "unverified"
    facts = await api.ok("GET", f"/api/cases/{case_a.id}/facts")
    assert fact["id"] in [f["id"] for f in facts]
    await api.ok("DELETE", f"/api/cases/{case_a.id}/facts/clear-noise")  # tidy for other tests


async def test_restore_a_rejected_fact_goes_back_to_review(api, case_a):
    fact = await api.add_fact(case_a.id, "Boundary stones were removed")
    await api.ok("POST", f"/api/facts/{fact['id']}/verify", json={"action": "reject", "reason": "Not what the client said"})
    out = await _restore(api, case_a.id, "fact", fact["id"], 1)
    assert out["record"]["verification_status"] == "unverified"


async def test_paralegal_cannot_restore_a_verified_fact(api, case_a):
    fact = await api.add_fact(case_a.id, "Verified then pushed around")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "Verified then pushed around, edited"})
    await api.ok("POST", f"/api/facts/{fact['id']}/verify", json={"action": "approve"})
    r = await api.fail("POST", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/restore", "nair", status=403, json={"version": 1})
    assert "advocate" in r["detail"].lower()
    assert (await api.ok("GET", f"/api/facts/{fact['id']}"))["verification_status"] == "verified"


async def test_restore_task_and_deleted_task(api, case_a):
    task = await api.add_task(case_a.id, "Serve the notice", due_date="2031-05-01")
    await api.ok("PATCH", f"/api/tasks/{task['id']}", json={"due_date": "2031-05-20", "title": "Serve the notice by RPAD"})
    out = await _restore(api, case_a.id, "task", task["id"], 1)
    assert out["record"]["due_date"] == "2031-05-01" and out["record"]["title"] == "Serve the notice"

    await api.ok("DELETE", f"/api/tasks/{task['id']}")
    versions = await api.history(case_a.id, "task", task["id"])
    assert versions[0]["action"] == "deleted"
    back = await _restore(api, case_a.id, "task", task["id"], versions[0]["version"] - 1)
    assert back["record"]["title"] == "Serve the notice"
    assert task["id"] in [t["id"] for t in await api.ok("GET", f"/api/cases/{case_a.id}/tasks")]


async def test_restore_summary_snapshot_and_line(api, case_a):
    c = await api.dictation_session(case_a.id, [
        ("Client", "The tenant stopped paying rent in January 2024."),
        ("Advocate", "We will issue a notice under Section 106."),
    ])
    out = await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    bid, original = out["brief_id"], out["summary"]

    await api.ok("PATCH", f"/api/briefs/{bid}/summary", json={"summary": "A completely different summary."})
    back = await _restore(api, case_a.id, "consultation_summary", bid, 1)
    assert back["record"]["summary"] == original
    assert [v["version"] for v in await api.history(case_a.id, "consultation_summary", bid)] == [3, 2, 1]

    await api.ok("POST", f"/api/briefs/{bid}/confirm", json={})
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    snap = detail["briefs"][0]["structured_snapshot"]["snapshot"]
    section = next(k for k, v in snap.items() if isinstance(v, list))
    await api.ok("PATCH", f"/api/briefs/{bid}/snapshot", json={"snapshot": {section: []}})
    await api.fail("POST", f"/api/cases/{case_a.id}/history/snapshot/{bid}/restore", "nair", status=403, json={"version": 1})
    snap_back = await _restore(api, case_a.id, "snapshot", bid, 1)
    assert snap_back["record"]["snapshot"][section] == snap[section]

    seg = detail["segments"][0]
    await api.ok("PATCH", f"/api/consultations/{c['id']}/segments/{seg['id']}", json={"edited_text": "Corrected words"})
    line = await _restore(api, case_a.id, "transcript_segment", seg["id"], 1)
    assert line["record"]["edited_text"] is None and line["record"]["display_text"] != "Corrected words"
