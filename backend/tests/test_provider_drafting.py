"""Drafting provider (summaries, snapshots, hearing updates, handovers): honest provenance, no invented content,
no silent fallbacks, one date parser. Pure unit tests: no database, no network."""

from __future__ import annotations

from datetime import date

import pytest

from providers import demo_extraction as demo
from providers import llm as L
from schemas.ai_schemas import CoherentCaseSummary
from services import ai_gateway as ai
from services import dates as D

BASE = date(2026, 12, 9)

SEGS = [
    {"source_segment_id": "seg_01", "speaker": "Client", "language": "EN", "original_text": "I run a small bakery in Indore. My supplier did not deliver flour worth 45,000 rupees in March.",
     "translated_text": None, "edited_text": None, "start_time": 0.0, "end_time": 8.0, "confidence": 0.95},
    {"source_segment_id": "seg_02", "speaker": "Advocate", "language": "EN", "original_text": "Did you send him a notice? Please bring the purchase order and the payment receipt. We will file a recovery suit.",
     "translated_text": None, "edited_text": None, "start_time": 8.5, "end_time": 15.0, "confidence": 0.96},
]
CTX = {"title": "Sharma Bakers v. City Suppliers", "client_name": "Sharma Bakers", "case_type": "Commercial Dispute", "court": "District Court, Indore"}


def test_hearing_update_never_invents_directions_orders_tasks_or_a_date():
    out = demo.hearing_update("The matter was called and heard briefly.", base_date=BASE)
    assert out.next_hearing_date is None
    assert out.orders_passed is None
    assert out.court_directions == [] and out.arguments_made == [] and out.pending_tasks == []


def test_hearing_update_resolves_the_dictated_date_with_the_shared_parser():
    text = "Court directed the defendant to file the written statement. Next hearing next Friday."
    out = demo.hearing_update(text, base_date=BASE)
    assert out.next_hearing_date == D.resolve_relative_ist_date("next Friday", BASE)
    assert out.court_directions, "the direction that was dictated is kept"


def test_a_word_inside_another_word_is_not_a_date():
    """B-14: 'kal' inside 'vakalatnama' used to mean tomorrow."""
    assert L.resolve_relative_ist_date("Sign the vakalatnama for the Kalyan court", BASE) is None
    assert L.resolve_relative_ist_date("next Friday", BASE) == D.resolve_relative_ist_date("next Friday", BASE)


def test_the_advocates_questions_are_not_facts_and_nothing_is_invented():
    brief = demo.case_brief(SEGS, CTX)
    statements = [f.statement for f in brief.facts]
    assert statements and not [s for s in statements if s.endswith("?")]
    text = " ".join([brief.summary, *statements, *brief.suggested_tasks, *brief.missing_documents]).lower()
    assert "bakery" in text and "flour" in text
    assert any("purchase order" in d.lower() for d in brief.missing_documents)
    assert not any(w in text for w in ("deshmukh", "tehsildar", "kulkarni", "7/12", "section 106"))


def test_needs_verification_is_by_rule():
    assert demo.needs_verification("The supplier owes 45,000 rupees.")
    assert demo.needs_verification("He met Mr. Iyer on Monday.")
    assert not demo.needs_verification("He was very rude to us during the whole visit.")


def test_snapshot_items_have_no_source_when_no_transcript_line_supports_them():
    snap = demo.case_snapshot("The client states that the supplier failed to deliver flour. The advocate will file a recovery suit.", [], CTX)
    for group in (snap.key_facts, snap.main_allegations_and_claims, snap.important_evidence_and_documents, snap.key_legal_issues):
        for item in group:
            assert item.source_segment_id in (None, ""), item
            assert item.start_time in (None, 0.0) or item.source_segment_id
    snap2 = demo.case_snapshot("", SEGS, CTX)
    assert any(i.source_segment_id == "seg_01" for i in snap2.key_facts)


def test_handover_is_built_from_the_package_only():
    pkg = {"title": "Mehta v. Mehta", "case_number": "FC/1/2026", "court": "Family Court, Bandra", "client_name": "P. Mehta",
           "verified_facts": [{"statement": "The marriage took place on 12 February 2018."}], "unverified_count": 2, "timeline_events": [],
           "missing_documents": ["Marriage certificate"], "pending_tasks": [{"title": "Collect fee receipts", "due_date": "2026-12-15"}],
           "hearings": [], "next_hearing_date": "2026-12-22", "parties": ["P. Mehta (Client)"]}
    out = demo.handover(pkg, "Do not agree below 35,000.")
    blob = " ".join([out.case_background, out.verified_facts_summary, *out.pending_items, *out.critical_notes]).lower()
    assert "marriage" in blob and "35,000" in blob and "marriage certificate" in blob and "22 december 2026" in blob
    assert not any(w in blob for w in ("deshmukh", "nashik", "kulkarni"))


class _FakeProvider(L.CaseLLMProvider):
    pass


async def test_a_live_failure_returns_a_basic_draft_flagged_degraded(monkeypatch):
    """The model is down: the draft comes from the records, is marked degraded, and is not reported as the model's work."""
    monkeypatch.setattr(ai, "ai_live", lambda: True)

    async def down(purpose, *, prompt, schema, system=None, mock=None, mock_on_failure=False, **kw):
        data = mock()
        return ai.LLMResult(ok=True, data=data, model="mock", fallback_used=True, degraded=True, error="503 UNAVAILABLE")

    monkeypatch.setattr(ai, "generate_json", down)
    llm = L.CaseLLMProvider()
    out = await llm.generate_case_summary(SEGS, CTX)
    assert isinstance(out, CoherentCaseSummary) and "bakery" in out.narrative_summary.lower()
    assert out.degraded is True
    assert llm.provider_name == "gemini" and llm.label_for(out) == "basic"


async def test_demo_mode_reports_the_mock_provider_and_is_not_degraded():
    llm = L.get_llm_provider()
    if ai.ai_live():
        pytest.skip("live key present")
    out = await llm.generate_case_summary(SEGS, CTX)
    assert out.degraded is False and llm.label_for(out) == "mock"


def test_degraded_flag_is_not_part_of_the_model_schema_or_the_stored_json():
    assert "degraded" not in CoherentCaseSummary.model_json_schema()["properties"]
    out = demo.case_summary(SEGS, CTX).mark_degraded()
    assert "degraded" not in out.model_dump() and out.degraded
