"""Consultation pipeline isolation: demo speech scripts, summaries, snapshots, facts and handover compilation.

The reported failure: a Marathi-language matrimonial case showed a summary about a Nashik plot, Kulkarni,
2022 and a legal notice that had never been discussed. Every generated record must be made of what THIS
consultation said (plus the case header), nothing else.
"""

from __future__ import annotations

import re
import uuid

import pytest
from sqlalchemy import select

from tests import helpers
from tests.gold import DISTINCT_TOKENS

LANGS = ["hi", "mr", "te", "ta", "en"]

# Strings the old demo logic injected whenever a keyword matched, whatever the case was about.
CANNED_PHRASES = [
    "deshmukh", "kothrud", "234/2021", "7/12 utara", "tehsildar", "section 106", "transfer of property act",
    "9,00,000", "clause 7", "sub-registrar registration number", "surveyor demarcation",
    "unclear due to background noise", "garments shop", "kulkarni", "nashik", "hvl4", "stay order & permanent injunction",
]


async def _case_rows(ctx):
    from database import async_session_factory
    from models import Case

    out = {}
    async with async_session_factory() as s:
        for key, cid in ctx.case_ids.items():
            c = (await s.execute(select(Case).where(Case.id == cid))).scalar_one()
            out[key] = {"title": c.title, "case_type": c.case_type, "court": c.court, "client": c.client.name if c.client else "",
                        "language": c.language, "case_number": c.case_number, "judge": c.judge or "",
                        "next": c.next_hearing_date.isoformat() if c.next_hearing_date else None}
    return out


def _seg_text(seg) -> str:
    return " ".join([getattr(seg, "original_text", "") or "", getattr(seg, "translated_text", "") or ""])


# ───────────────────────── demo speech ─────────────────────────

@pytest.mark.parametrize("lang", LANGS)
async def test_demo_stream_script_is_about_this_case_not_the_language(ctx, lang):
    """simulate_demo passes the case title and a language; the script must follow the case."""
    from providers.speech import MockSpeechProvider

    rows = await _case_rows(ctx)
    sp = MockSpeechProvider()
    bad = []
    for key, row in rows.items():
        ctx_str = f"{row['title']} — {row['case_type']}"
        segs = sp.get_demo_stream_segments(case_language=lang, case_context=ctx_str)
        text = " ".join(_seg_text(s) for s in segs)
        leaks = helpers.leaked_tokens(key, text, DISTINCT_TOKENS)
        if leaks:
            bad.append(f"{key}/{lang}: {leaks[:5]}")
    helpers.record(id=f"demo-script-{lang}", case="all", lang=lang, cat="cross_case", scope="speech", answerable=True, hard=False,
                   passed=not bad, checks={"isolated": not bad}, seconds=0, found=None, answer="", problems=bad[:6], n_citations=0)
    assert not bad, bad


async def test_demo_stream_for_matrimonial_case_is_matrimonial(ctx):
    """The reported bug: language 'mr' on the matrimonial case streamed the Nashik land script."""
    from providers.speech import MockSpeechProvider

    rows = await _case_rows(ctx)
    row = rows["mehta"]
    for lang in LANGS:
        segs = MockSpeechProvider().get_demo_stream_segments(case_language=lang, case_context=f"{row['title']} — {row['case_type']}")
        text = helpers.norm(" ".join(_seg_text(s) for s in segs))
        assert any(w in text for w in ("maintenance", "marriage", "husband", "wife", "divorce", "custody", "shaadi", "vivah", "pati")), (lang, text[:200])
        assert not any(w in text for w in ("nashik", "kulkarni", "encroach", "plot", "7/12")), (lang, text[:200])


@pytest.mark.parametrize("lang", LANGS)
async def test_demo_transcription_without_case_info_is_neutral(ctx, lang):
    """Audio upload / dictation in Demo Mode knows only a language: it must not invent any seeded case's story."""
    from providers.speech import MockSpeechProvider

    sp = MockSpeechProvider()
    res = await sp.transcribe_audio(b"\x00" * 4000, language_hint=lang)
    text = " ".join(_seg_text(s) for s in res.segments)
    chunk = await sp.transcribe_chunk(b"\x00" * 4000, 0, 0.0, language_hint=lang)
    text += " " + _seg_text(chunk)
    leaks = helpers.leaked_tokens("none", text, DISTINCT_TOKENS)
    assert not leaks, f"{lang}: {leaks[:6]}"


# ───────────────────────── summaries and snapshots ─────────────────────────

async def _segments(session, consultation_id) -> list[dict]:
    from models import TranscriptSegment

    segs = (await session.execute(select(TranscriptSegment).where(TranscriptSegment.consultation_id == consultation_id)
                                  .order_by(TranscriptSegment.segment_index))).scalars().all()
    return [{"source_segment_id": s.source_segment_id, "speaker": s.speaker, "language": s.language, "original_text": s.original_text,
             "translated_text": s.translated_text, "edited_text": s.edited_text, "start_time": s.start_time, "end_time": s.end_time,
             "confidence": s.confidence} for s in segs]


def _input_corpus(segs: list[dict], context: dict, extra: str = "") -> str:
    parts = [extra] + [str(v) for v in context.values() if v]
    for s in segs:
        parts += [s.get("original_text") or "", s.get("translated_text") or "", s.get("edited_text") or ""]
    return helpers.norm(" ".join(parts))


def _stray_specifics(output: str, corpus: str) -> list[str]:
    """Canned phrases and long numbers/ids in the output that the input never contained."""
    low = helpers.norm(output)
    stray = [p for p in CANNED_PHRASES if p in low and p not in corpus]
    for num in set(re.findall(r"\d[\d/]{2,}", low)):  # 3+ char figures, ids and years
        if num not in corpus and not re.fullmatch(r"20\d\d\d?", num):
            stray.append(num)
    for year in set(re.findall(r"\b(?:19|20)\d\d\b", low)):
        if year not in corpus:
            stray.append(year)
    return stray


async def _consultation_ids(session, case_id):
    from models import Consultation

    return [c.id for c in (await session.execute(select(Consultation).where(Consultation.case_id == case_id)
                                                 .order_by(Consultation.started_at))).scalars().all()]


@pytest.mark.parametrize("case_key", ["patil", "reddy", "joshi", "mehta"])
async def test_summary_and_snapshot_contain_only_this_consultations_content(ctx, case_key):
    from database import async_session_factory
    from providers.llm import get_llm_provider

    rows = await _case_rows(ctx)
    row = rows[case_key]
    context = {"case_number": row["case_number"], "title": row["title"], "court": row["court"], "case_type": row["case_type"],
               "client_name": row["client"], "language": row["language"], "next_hearing_date": row["next"]}
    llm = get_llm_provider()
    problems: list[str] = []
    async with async_session_factory() as s:
        cids = await _consultation_ids(s, ctx.case_ids[case_key])
        if ctx.mode == "live":
            cids = cids[:1]
        for cid in cids:
            segs = await _segments(s, cid)
            corpus = _input_corpus(segs, context)
            summary = await llm.generate_case_summary(segs, case_context=context, guidance_notes=None)
            out = " ".join([summary.narrative_summary, summary.background, summary.nature_of_dispute, *summary.parties_overview,
                            *summary.sequence_of_events, *summary.key_allegations_and_claims, *summary.arguments_and_defenses,
                            *summary.evidence_mentioned, summary.current_stage])
            leaks = helpers.leaked_tokens(case_key, out, DISTINCT_TOKENS)
            stray = _stray_specifics(out, corpus)
            if leaks or stray:
                problems.append(f"summary {str(cid)[:6]}: leaks={leaks[:4]} stray={stray[:6]}")
            snap = await llm.extract_case_snapshot(approved_summary=summary.narrative_summary, segments=segs, case_context=context)
            snap_out = " ".join(
                [snap.case_title, snap.case_type, *snap.parties_involved, *snap.important_people_and_roles, *snap.important_highlights,
                 snap.current_case_status, *snap.missing_information, *snap.follow_up_questions, *snap.suggested_tasks]
                + [i.statement for g in (snap.key_facts, snap.main_allegations_and_claims, snap.important_evidence_and_documents, snap.key_legal_issues) for i in g]
                + [d.description + " " + d.date_text for d in snap.important_dates_and_timeline]
            )
            corpus2 = _input_corpus(segs, context, extra=summary.narrative_summary)
            leaks = helpers.leaked_tokens(case_key, snap_out, DISTINCT_TOKENS)
            stray = _stray_specifics(snap_out, corpus2)
            if leaks or stray:
                problems.append(f"snapshot {str(cid)[:6]}: leaks={leaks[:4]} stray={stray[:6]}")
    helpers.record(id=f"pipeline-{case_key}", case=case_key, lang="en", cat="cross_case", scope="summary", answerable=True, hard=False,
                   passed=not problems, checks={"isolated": not problems}, seconds=0, found=None, answer="", problems=problems[:6], n_citations=0)
    assert not problems, problems


async def test_matrimonial_summary_has_no_property_dispute_content(ctx):
    """The user-reported symptom, reproduced on a real consultation of the matrimonial case."""
    from database import async_session_factory
    from providers.llm import get_llm_provider

    rows = await _case_rows(ctx)
    row = rows["mehta"]
    context = {"case_number": row["case_number"], "title": row["title"], "court": row["court"], "case_type": row["case_type"],
               "client_name": row["client"], "language": "mr"}
    async with async_session_factory() as s:
        cids = await _consultation_ids(s, ctx.case_ids["mehta"])
        segs = await _segments(s, cids[0])
    summary = await get_llm_provider().generate_case_summary(segs, case_context=context)
    low = helpers.norm(summary.narrative_summary + " " + " ".join(summary.sequence_of_events))
    for banned in ("nashik", "plot", "kulkarni", "encroach", "2022", "last month", "7/12", "sale deed"):
        assert banned not in low, f"'{banned}' in matrimonial summary: {low[:300]}"
    assert any(w in low for w in ("maintenance", "marriage", "divorce", "custody", "daughter", "aanya"))


async def test_second_session_summary_excludes_first_session_only_facts(ctx):
    """Mehta has two consultations. Session 2 talks about the notice, reply and mediation, not the flat or the marriage date."""
    from database import async_session_factory
    from providers.llm import get_llm_provider

    rows = await _case_rows(ctx)
    row = rows["mehta"]
    context = {"case_number": row["case_number"], "title": row["title"], "court": row["court"], "case_type": row["case_type"], "client_name": row["client"]}
    async with async_session_factory() as s:
        cids = await _consultation_ids(s, ctx.case_ids["mehta"])
        assert len(cids) >= 2
        segs2 = await _segments(s, cids[1])
    summary = await get_llm_provider().generate_case_summary(segs2, case_context=context)
    low = helpers.norm(" ".join([summary.narrative_summary, *summary.sequence_of_events, *summary.evidence_mentioned]))
    for session1_only in ("sai heights", "78 lakh", "12 february 2018", "section 13", "3 august 2024"):
        assert session1_only not in low, f"session-1-only '{session1_only}' in the session-2 summary"
    assert "mediation" in low or "reply" in low or "notice" in low


async def test_summary_of_a_tiny_neutral_transcript_stays_neutral(ctx):
    """No keyword in the transcript may pull in canned legal content."""
    from providers.llm import get_llm_provider

    segs = [
        {"source_segment_id": "seg_01", "speaker": "Client", "language": "EN", "original_text": "I run a small bakery in Indore and my supplier did not deliver flour worth 45,000 rupees in March.", "translated_text": None, "edited_text": None, "start_time": 0.0, "end_time": 8.0, "confidence": 0.95},
        {"source_segment_id": "seg_02", "speaker": "Advocate", "language": "EN", "original_text": "Please bring the purchase order and the payment receipt.", "translated_text": None, "edited_text": None, "start_time": 8.5, "end_time": 12.0, "confidence": 0.96},
    ]
    ctxd = {"title": "Sharma Bakers v. City Suppliers", "client_name": "Sharma Bakers", "case_type": "Commercial Dispute", "court": "District Court, Indore"}
    llm = get_llm_provider()
    brief = await llm.extract_case_brief(segs, case_context=ctxd)
    summary = await llm.generate_case_summary(segs, case_context=ctxd)
    out = " ".join([brief.summary, *brief.parties, *[f.statement for f in brief.facts], *brief.missing_documents, *brief.missing_information,
                    *brief.follow_up_questions, *brief.suggested_tasks, summary.narrative_summary, *summary.sequence_of_events])
    corpus = _input_corpus(segs, ctxd)
    assert not helpers.leaked_tokens("none", out, DISTINCT_TOKENS)
    assert not _stray_specifics(out, corpus), _stray_specifics(out, corpus)
    assert "bakery" in helpers.norm(out) or "flour" in helpers.norm(out)


async def test_needs_verification_is_flagged_by_rule_not_by_name_list(ctx):
    """Any name, date, amount or section needs verification; a plain sentence does not."""
    from providers.llm import get_llm_provider

    segs = [
        {"source_segment_id": "seg_01", "speaker": "Client", "language": "EN", "original_text": "The landlord Mr Iyer demanded 20,000 rupees on 5 May 2025 under Section 7 of the agreement.", "translated_text": None, "edited_text": None, "start_time": 0.0, "end_time": 6.0, "confidence": 0.95},
        {"source_segment_id": "seg_02", "speaker": "Client", "language": "EN", "original_text": "He was very rude to us during the whole visit and we were upset about it.", "translated_text": None, "edited_text": None, "start_time": 6.5, "end_time": 11.0, "confidence": 0.95},
    ]
    brief = await get_llm_provider().extract_case_brief(segs, case_context={"title": "Iyer matter"})
    flags = {helpers.norm(f.statement)[:40]: f.needs_verification for f in brief.facts}
    assert any(v for k, v in flags.items() if "20000" in k or "iyer" in k or "20,000" in k), flags
    plain = [f for f in brief.facts if "rude" in f.statement.lower()]
    assert all(not f.needs_verification for f in plain), [f.statement for f in plain]


# ───────────────────────── handover and facts ─────────────────────────

async def test_handover_compilation_uses_only_this_cases_package(ctx):
    r = await ctx.client.post(f"/api/cases/{ctx.case_ids['mehta']}/handovers/generate",
                              json={"senior_instructions": "Keep the mediation on 14 December 2026 and do not agree below 35,000."},
                              headers=ctx.headers("sharma"))
    assert r.status_code == 200, r.text
    body = r.json()
    text = " ".join([body.get("case_background") or "", body.get("senior_instructions") or ""])
    assert not helpers.leaked_tokens("mehta", text, DISTINCT_TOKENS), text[:400]
    assert "35,000" in text
    # clean up the extra draft so later tests see the seeded handovers only
    from database import async_session_factory
    from models import Handover
    from sqlalchemy import delete

    async with async_session_factory() as s:
        await s.execute(delete(Handover).where(Handover.id == uuid.UUID(body["id"])))
        await s.commit()


async def test_case_overview_endpoints_are_scoped(ctx):
    """Facts and timeline listings of one case contain none of another case's distinctive tokens."""
    for key, cid in ctx.case_ids.items():
        for path in (f"/api/cases/{cid}/facts", f"/api/cases/{cid}/timeline"):
            r = await ctx.client.get(path, headers=ctx.headers("sharma"))
            if r.status_code == 404:
                continue
            assert r.status_code == 200, (path, r.text[:200])
            leaks = helpers.leaked_tokens(key, r.text, DISTINCT_TOKENS)
            assert not leaks, (key, path, leaks[:5])
