"""Facts: every write path leaves a version (who, when, before, how, why) and no-op edits are not recorded."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from database import async_session_factory
from models import CaseFact, ConfidenceLevel, FactCategory, VerificationStatus

from .conftest import NAIR_ID, SHARMA_ID, VERMA_ID

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _legacy_fact(case_id, statement: str) -> str:
    """A fact that exists but has no history (data created before versioning, or imported)."""
    async with async_session_factory() as s:
        f = CaseFact(
            case_id=uuid.UUID(str(case_id)),
            category=FactCategory.FACT,
            statement=statement,
            confidence=ConfidenceLevel.MEDIUM,
            source_basis="ai_inferred",
            needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        s.add(f)
        await s.commit()
        return str(f.id)


async def test_created_fact_has_version_one(api, case_a):
    fact = await api.add_fact(case_a.id, "The agreement was signed on 4 June 2019", source="voice", note="Dictated after the call")
    versions = await api.history(case_a.id, "fact", fact["id"])
    assert [v["version"] for v in versions] == [1]
    v = versions[0]
    assert v["action"] == "created" and v["source"] == "voice"
    assert v["actor_name"] == "Adv. Priya Sharma" and v["actor_id"] == SHARMA_ID
    assert v["note"] == "Dictated after the call"
    assert v["data"]["statement"] == "The agreement was signed on 4 June 2019"
    assert v["summary"].startswith("Adv. Priya Sharma added this fact")
    assert fact["version_count"] == 1


async def test_edit_creates_version_with_before_and_after(api, case_a):
    fact = await api.add_fact(case_a.id, "Rent was Rs. 20,000 per month")
    edited = await api.ok("PATCH", f"/api/facts/{fact['id']}", json={
        "statement": "Rent was Rs. 25,000 per month", "source": "voice", "note": "Client corrected the amount",
    })
    assert edited["statement"] == "Rent was Rs. 25,000 per month"
    assert edited["version_count"] == 2 and edited["is_edited"] is True
    assert edited["last_changed_by"] == "Adv. Priya Sharma" and edited["last_change_source"] == "voice"

    versions = await api.history(case_a.id, "fact", fact["id"])
    assert [v["version"] for v in versions] == [2, 1]  # newest first
    v2 = versions[0]
    assert v2["action"] == "edited" and v2["source"] == "voice"
    assert v2["changed_fields"] == ["statement"]
    assert v2["note"] == "Client corrected the amount"
    assert "dictated" in v2["summary"]
    change = v2["changes"][0]
    assert change["before"] == "Rent was Rs. 20,000 per month" and change["after"] == "Rent was Rs. 25,000 per month"

    one = await api.ok("GET", f"/api/cases/{case_a.id}/history/fact/{fact['id']}/2")
    assert one["version"]["version"] == 2 and one["previous"]["version"] == 1
    assert one["previous"]["data"]["statement"] == "Rent was Rs. 20,000 per month"


async def test_noop_edit_is_not_recorded(api, case_a):
    fact = await api.add_fact(case_a.id, "The notice was sent by RPAD")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "The notice was sent by RPAD"})
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "  The notice was sent by RPAD  "})
    assert len(await api.history(case_a.id, "fact", fact["id"])) == 1


async def test_baseline_is_written_for_records_without_history(api, case_a):
    fid = await _legacy_fact(case_a.id, "Original wording on file")
    assert await api.history(case_a.id, "fact", fid) == []
    await api.ok("PATCH", f"/api/facts/{fid}", json={"statement": "Changed wording"})
    versions = await api.history(case_a.id, "fact", fid)
    assert [v["version"] for v in versions] == [2, 1]
    base = versions[1]
    assert base["action"] == "created" and base["data"]["statement"] == "Original wording on file"
    assert base["meta"]["baseline"] is True
    assert "before changes were tracked" in base["summary"]


async def test_verify_reject_reopen_trail(api, case_a):
    fact = await api.add_fact(case_a.id, "Possession was handed over in 2020")
    fid = fact["id"]
    v = await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "approve"})
    assert v["verification_status"] == "verified" and v["verified_by_name"] == "Adv. Priya Sharma"
    r = await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "reject", "reason": "Client says it was 2021"})
    assert r["verification_status"] == "rejected" and r["rejection_reason"] == "Client says it was 2021"
    o = await api.ok("POST", f"/api/facts/{fid}/verify", json={"action": "reopen"})
    assert o["verification_status"] == "unverified"
    actions = [x["action"] for x in reversed(await api.history(case_a.id, "fact", fid))]
    assert actions == ["created", "verified", "rejected", "reopened"]
    rejected = [x for x in await api.history(case_a.id, "fact", fid) if x["action"] == "rejected"][0]
    assert rejected["note"] == "Client says it was 2021"
    assert "Rejected by Adv. Priya Sharma" in rejected["summary"]


async def test_edit_and_verify_is_one_version(api, case_a):
    fact = await api.add_fact(case_a.id, "Notice served on 2 May")
    out = await api.ok("POST", f"/api/facts/{fact['id']}/verify", json={
        "action": "edit_approve", "edited_statement": "Notice served on 2 May 2024", "source": "voice",
    })
    assert out["verification_status"] == "verified" and out["statement"] == "Notice served on 2 May 2024"
    versions = await api.history(case_a.id, "fact", fact["id"])
    assert [x["action"] for x in versions] == ["verified", "created"]
    assert set(versions[0]["changed_fields"]) >= {"statement", "verification_status"}
    assert "Edited and verified by Adv. Priya Sharma" in versions[0]["summary"]


async def test_wording_change_on_verified_fact_needs_verification_again(api, case_a):
    fact = await api.add_fact(case_a.id, "The plot is 4,000 sq ft")
    await api.ok("POST", f"/api/facts/{fact['id']}/verify", json={"action": "approve"})
    out = await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "The plot is 4,500 sq ft"})
    assert out["verification_status"] == "unverified"
    latest = (await api.history(case_a.id, "fact", fact["id"]))[0]
    assert latest["action"] == "edited"
    assert "verification_status" in latest["changed_fields"]


async def test_category_change_is_versioned(api, case_a):
    fact = await api.add_fact(case_a.id, "Stay order requested", category="fact")
    out = await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"category": "claim"})
    assert out["category"] == "claim"
    latest = (await api.history(case_a.id, "fact", fact["id"]))[0]
    assert latest["changed_fields"] == ["category"]
    assert "category" in latest["summary"].lower()


async def test_source_defaults_and_validation(api, case_a):
    fact = await api.add_fact(case_a.id, "Source check")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "Source check 2", "source": "selection_edit"})
    assert (await api.history(case_a.id, "fact", fact["id"]))[0]["source"] == "selection_edit"
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "Source check 3"})
    assert (await api.history(case_a.id, "fact", fact["id"]))[0]["source"] == "manual"
    await api.fail("PATCH", f"/api/facts/{fact['id']}", status=422, json={"statement": "x", "source": "telepathy"})


async def test_paralegal_suggests_but_cannot_verify(api, case_a):
    fact = await api.add_fact(case_a.id, "Neighbour saw the demolition", user="nair")
    versions = await api.history(case_a.id, "fact", fact["id"], user="nair")
    assert versions[0]["actor_name"] == "Anjali Nair"
    await api.fail("POST", f"/api/facts/{fact['id']}/verify", "nair", status=403, json={"action": "approve"})
    await api.ok("PATCH", f"/api/facts/{fact['id']}", "nair", json={"statement": "Neighbour saw the demolition on a Sunday"})
    await api.ok("POST", f"/api/facts/{fact['id']}/verify", "sharma", json={"action": "approve"})
    await api.fail("PATCH", f"/api/facts/{fact['id']}", "nair", status=403, json={"statement": "Something else"})
    # nothing the paralegal tried changed the verified record
    current = await api.ok("GET", f"/api/facts/{fact['id']}")
    assert current["verification_status"] == "verified"
    assert current["statement"] == "Neighbour saw the demolition on a Sunday"


async def test_bulk_verify_records_each_fact_and_stays_safe(api, case_a):
    c = await api.dictation_session(case_a.id, [("Client", f"Bulk source line {i} about the plot") for i in range(3)])
    ids = []
    for i in range(3):
        f = await api.add_fact(case_a.id, f"Bulk fact number {i}", consultation_id=c["id"], source_segment_id=f"seg_{i + 1:02d}")
        ids.append(f["id"])
    typed = await api.add_fact(case_a.id, "Typed by hand, no transcript source")
    out = await api.ok("POST", f"/api/cases/{case_a.id}/facts/bulk-verify",
                       json={"action": "approve_all_unverified", "fact_ids": ids + [typed["id"]]})
    assert out["approved_count"] == 3
    assert out["skipped"]["needs_confirmation"] == 1  # hand-typed facts need their own decision
    for fid in ids:
        versions = await api.history(case_a.id, "fact", fid)
        assert versions[0]["action"] == "verified"
        assert versions[0]["meta"].get("bulk") is True
    assert (await api.ok("GET", f"/api/facts/{typed['id']}"))["verification_status"] == "unverified"
    # a paralegal can't bulk verify; and rejected facts are never swept in
    await api.fail("POST", f"/api/cases/{case_a.id}/facts/bulk-verify", "nair", status=403, json={"action": "approve_all_unverified"})
    rej = await api.add_fact(case_a.id, "Rejected before the sweep", consultation_id=c["id"], source_segment_id="seg_01")
    await api.ok("POST", f"/api/facts/{rej['id']}/verify", json={"action": "reject", "reason": "wrong"})
    await api.ok("POST", f"/api/cases/{case_a.id}/facts/bulk-verify", json={"action": "approve_all_unverified"})
    assert (await api.ok("GET", f"/api/facts/{rej['id']}"))["verification_status"] == "rejected"
    # the activity feed shows the sweep as one line, not one per fact
    feed = await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"limit": 100})
    texts = [(i.get("summary") or i.get("description") or "") for i in feed["items"]]
    assert any("verified" in t and "together" in t for t in texts), texts[:10]


async def test_clear_noise_keeps_the_text_in_history(api, case_a):
    fact = await api.add_fact(case_a.id, "(no speech detected)")
    dry = await api.ok("DELETE", f"/api/cases/{case_a.id}/facts/clear-noise", params={"dry_run": "true"})
    assert dry["would_remove"] >= 1 and dry["removed"] == 0
    out = await api.ok("DELETE", f"/api/cases/{case_a.id}/facts/clear-noise")
    assert out["removed"] >= 1
    facts = await api.ok("GET", f"/api/cases/{case_a.id}/facts")
    assert fact["id"] not in [f["id"] for f in facts]
    versions = await api.history(case_a.id, "fact", fact["id"])
    assert versions[0]["action"] == "deleted"
    assert versions[0]["data"]["statement"] == "(no speech detected)"
    await api.fail("DELETE", f"/api/cases/{case_a.id}/facts/clear-noise", "nair", status=403)


async def test_fact_lists_carry_history_badges(api, case_a):
    fact = await api.add_fact(case_a.id, "Badge fact")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", "verma", json={"statement": "Badge fact, edited"})
    facts = {f["id"]: f for f in await api.ok("GET", f"/api/cases/{case_a.id}/facts")}
    f = facts[fact["id"]]
    assert f["version_count"] == 2
    assert f["last_changed_by"] == "Adv. Rahul Verma"
    assert f["last_changed_at"] and f["last_change_source"] == "manual"
    assert f["is_edited"] is True and f["original_statement"] == "Badge fact"


async def test_fact_status_filter_is_validated(api, case_a):
    await api.fail("GET", f"/api/cases/{case_a.id}/facts", status=400, params={"status_filter": "nonsense"})
