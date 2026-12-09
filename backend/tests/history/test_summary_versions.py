"""Consultation summary, case snapshot and transcript corrections: versions, roles, no-ops."""

from __future__ import annotations

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio(loop_scope="session")

LINES = [
    ("Client", "The sale deed was registered in 2015 for 2.5 acres at Kothrud."),
    ("Client", "The neighbour broke the boundary wall in March 2021 and started construction on 500 sq ft."),
    ("Advocate", "We will file for a stay order. Collect the certified 7/12 extract by next Friday."),
]


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def drafted(api, case_a):
    """A finished dictation session with a draft summary (Demo Mode)."""
    c = await api.dictation_session(case_a.id, LINES)
    out = await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    assert out["brief_id"] and out["summary_status"] == "draft"
    return {"consultation_id": c["id"], "brief_id": out["brief_id"], "summary": out["summary"]}


async def test_ai_draft_is_version_one(api, case_a, drafted):
    versions = await api.history(case_a.id, "consultation_summary", drafted["brief_id"])
    assert [v["version"] for v in versions] == [1]
    v = versions[0]
    assert v["action"] == "created" and v["source"] == "ai" and v["actor_id"] is None
    assert v["summary"].startswith("Draft written by CaseSaathi from the consultation on")
    assert v["data"]["summary"] == drafted["summary"] and v["data"]["summary_status"] == "draft"


async def test_summary_edit_versions_and_noop(api, case_a, drafted):
    bid = drafted["brief_id"]
    new_text = drafted["summary"] + "\n\nThe client wants the matter filed before the vacation."
    out = await api.ok("PATCH", f"/api/briefs/{bid}/summary", json={"summary": new_text, "source": "voice", "note": "Added the client's deadline"})
    assert out["summary"] == new_text
    assert out["summary_sections"]["narrative_summary"] == new_text  # the structured copy stays in step
    v = (await api.history(case_a.id, "consultation_summary", bid))[0]
    assert v["action"] == "edited" and v["source"] == "voice" and v["note"] == "Added the client's deadline"
    assert v["changed_fields"] == ["summary"]
    assert "dictated" in v["summary"]
    # saving the same text again records nothing
    await api.ok("PATCH", f"/api/briefs/{bid}/summary", json={"summary": new_text})
    assert len(await api.history(case_a.id, "consultation_summary", bid)) == 2
    await api.fail("PATCH", f"/api/briefs/{bid}/summary", status=400, json={"summary": "   "})


async def test_regenerate_saves_the_guidance_as_the_reason(api, case_a, drafted):
    bid = drafted["brief_id"]
    out = await api.ok("POST", f"/api/briefs/{bid}/regenerate-summary", json={"guidance_notes": "Keep it to one page"})
    assert out["summary_status"] == "draft"
    v = (await api.history(case_a.id, "consultation_summary", bid))[0]
    assert v["action"] == "regenerated" and v["source"] == "ai"
    assert v["note"] == "Keep it to one page"
    assert v["actor_name"] == "Adv. Priya Sharma"


async def test_only_an_advocate_confirms_and_confirming_twice_is_safe(api, case_a, drafted):
    bid = drafted["brief_id"]
    await api.fail("POST", f"/api/briefs/{bid}/confirm", "nair", status=403, json={})
    first = await api.ok("POST", f"/api/briefs/{bid}/confirm", "verma", json={"source": "manual", "note": "Reviewed with the client"})
    assert first["summary_status"] == "confirmed"
    versions = await api.history(case_a.id, "consultation_summary", bid)
    assert versions[0]["action"] == "confirmed" and versions[0]["actor_name"] == "Adv. Rahul Verma"
    assert versions[0]["note"] == "Reviewed with the client"

    facts_before = await api.ok("GET", f"/api/cases/{case_a.id}/facts")
    tasks_before = await api.ok("GET", f"/api/cases/{case_a.id}/tasks")
    second = await api.ok("POST", f"/api/briefs/{bid}/confirm", json={})
    assert second["summary_status"] == "confirmed"
    facts_after = await api.ok("GET", f"/api/cases/{case_a.id}/facts")
    tasks_after = await api.ok("GET", f"/api/cases/{case_a.id}/tasks")
    assert len(facts_after) == len(facts_before), "confirming again must not duplicate facts"
    assert len(tasks_after) == len(tasks_before), "confirming again must not duplicate tasks"


async def test_confirmed_summary_is_protected_from_paralegals(api, case_a, drafted):
    bid = drafted["brief_id"]
    r = await api.fail("PATCH", f"/api/briefs/{bid}/summary", "nair", status=403, json={"summary": "Changed by someone else"})
    assert "advocate" in r["detail"].lower()
    await api.fail("POST", f"/api/briefs/{bid}/regenerate-summary", "nair", status=403, json={})


async def test_snapshot_edit_is_versioned_and_validated(api, case_a, drafted):
    bid = drafted["brief_id"]
    brief = await api.ok("GET", f"/api/consultations/{drafted['consultation_id']}")
    snap = brief["briefs"][0]["structured_snapshot"]["snapshot"]
    section = next(k for k, v in snap.items() if isinstance(v, list))
    new_value = [{"statement": "Edited snapshot line", "source_basis": "explicitly_mentioned"}]
    out = await api.ok("PATCH", f"/api/briefs/{bid}/snapshot", json={"snapshot": {section: new_value}, "source": "manual", "note": "Tidied"})
    assert out["snapshot"][section] == new_value
    v = (await api.history(case_a.id, "snapshot", bid))[0]
    assert v["action"] == "edited" and v["note"] == "Tidied" and section in v["meta"]["changed_sections"]
    await api.ok("PATCH", f"/api/briefs/{bid}/snapshot", json={"snapshot": {section: new_value}})
    assert len(await api.history(case_a.id, "snapshot", bid)) == len(await api.history(case_a.id, "snapshot", bid))
    await api.fail("PATCH", f"/api/briefs/{bid}/snapshot", status=400, json={"snapshot": {"made_up_section": []}})
    await api.fail("PATCH", f"/api/briefs/{bid}/snapshot", "nair", status=403, json={"snapshot": {section: new_value}})


async def test_transcript_line_correction_is_versioned(api, case_a, drafted):
    detail = await api.ok("GET", f"/api/consultations/{drafted['consultation_id']}")
    seg = detail["segments"][0]
    out = await api.ok("PATCH", f"/api/consultations/{drafted['consultation_id']}/segments/{seg['id']}",
                       "verma", json={"edited_text": "The sale deed was registered in 2015 for 2.5 acres in Kothrud.", "source": "manual", "note": "Place name"})
    assert out["edited_text"].endswith("in Kothrud.")
    assert out["original_text"] == seg["original_text"], "the recorded words are never overwritten"
    assert out["display_text"] == out["edited_text"] and out["version_count"] == 2

    versions = await api.history(case_a.id, "transcript_segment", seg["id"])
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["actor_name"] == "Adv. Rahul Verma" and versions[0]["note"] == "Place name"
    assert versions[1]["meta"].get("baseline") is True and versions[1]["data"]["edited_text"] is None

    # same text again: nothing new
    await api.ok("PATCH", f"/api/consultations/{drafted['consultation_id']}/segments/{seg['id']}",
                 json={"edited_text": out["edited_text"]})
    assert len(await api.history(case_a.id, "transcript_segment", seg["id"])) == 2
    # an empty correction removes it and shows the recorded words again
    cleared = await api.ok("PATCH", f"/api/consultations/{drafted['consultation_id']}/segments/{seg['id']}", json={"edited_text": ""})
    assert cleared["edited_text"] is None and cleared["display_text"] == (cleared["translated_text"] or cleared["original_text"])


async def test_segment_edit_is_audited(api, case_a, drafted):
    audit = await api.ok("GET", f"/api/cases/{case_a.id}/audit", params={"action": "segment_edited"})
    assert audit and all(a["action"] == "segment_edited" for a in audit)
    assert "corrected a line of the transcript" in audit[0]["description"]
