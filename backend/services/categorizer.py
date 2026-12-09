"""
CaseSaathi Stage 3: Two-Phase Human-in-the-Loop Categorizer & Persistence Service.

Phase A (`generate_consultation_summary`):
  - Runs when a consultation stops (or when the advocate regenerates with guidance).
  - Embeds transcript segments for Q&A and asks Stage 2 for ONE coherent legal narrative summary.
  - Saves Brief with `summary_status="draft"` — does NOT dump fragmented facts yet.

Phase B (`confirm_summary_and_extract_snapshot`):
  - Runs ONLY AFTER the lawyer reviews, edits (optional), and confirms the summary.
  - Extracts the 12-part structured Case Snapshot (`CaseSnapshotExtraction`) distinguishing:
    explicitly_mentioned | ai_inferred | missing_needs_confirmation.
  - Persists structured `CaseFact`s (unverified), candidate `TimelineEvent`s, and proposed `Task`s.
  - Idempotent: confirming again never duplicates facts, events or tasks, and never touches a fact an
    advocate has already verified, rejected or edited.

Every record written here also gets a version row (services/versioning) so history starts at the source.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    AuditLog,
    Brief,
    Case,
    CaseFact,
    ConfidenceLevel,
    Consultation,
    ConsultationStatus,
    FactCategory,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    TimelineEvent,
    TranscriptSegment,
    VerificationStatus,
)
from providers.llm import get_llm_provider
from schemas.ai_schemas import CaseSnapshotExtraction, CoherentCaseSummary
from services import dates as dates_svc
from services.missing_documents import COLLECTED_KEY, EVIDENCE_KEY, carry_over, still_missing
from services.versioning import (
    FACT_FIELDS,
    SUMMARY_FIELDS,
    TASK_FIELDS,
    history_badges,
    record_version,
    snapshot,
)

AI_ASSISTED_LABEL = "AI-assisted: advocate to verify"


class EmptyTranscriptError(ValueError):
    """The consultation has no usable transcript lines, so there is nothing to summarise."""


def _parse_approximate_date(date_text: str) -> Optional[date]:
    """Kept for older callers. Exact dates stay exact; month-only / year-only text maps to the first day of
    that month / year (use services.dates.parse_date_text to also get the precision). Never invents a day."""
    return dates_svc.parse_approximate_date(date_text)


# ═══════════════════════════════════════════════════════
#  Provenance: link every fact to the transcript line it really came from
# ═══════════════════════════════════════════════════════

_STOP = {
    "the", "and", "for", "with", "that", "this", "was", "were", "has", "have", "had", "his", "her", "their",
    "from", "into", "under", "over", "who", "which", "been", "being", "are", "not", "but", "also", "its",
    "any", "all", "can", "will", "may", "such", "than", "then", "there", "where", "when", "while", "about",
    "client", "plaintiff", "defendant", "petitioner", "respondent", "advocate", "party", "owner", "registered",
    "mentioned", "stated", "states", "said", "case", "matter", "regarding", "against", "seeks", "claims",
}
_WORD = re.compile(r"[A-Za-zऀ-෿][A-Za-zऀ-෿'\-]+|\d[\d,./]*")


def _tokens(text: str, *, strip_parentheses: bool = False) -> set[str]:
    t = text or ""
    if strip_parentheses:
        t = re.sub(r"\([^)]*\)", " ", t)
    out = set()
    for w in _WORD.findall(t.lower()):
        w = w.strip(".,/-'")
        if not w:
            continue
        if w[0].isdigit():
            out.add(re.sub(r"[^\d]", "", w) or w)
        elif len(w) >= 3 and w not in _STOP:
            out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def _segment_text(seg: TranscriptSegment) -> str:
    return " ".join(x for x in (seg.edited_text, seg.translated_text, seg.original_text) if x)


def _overlap(stmt_tokens: set[str], seg_tokens: set[str]) -> float:
    if not stmt_tokens:
        return 0.0
    return len(stmt_tokens & seg_tokens) / len(stmt_tokens)


def resolve_provenance(
    statement: str,
    cited_id: Optional[str],
    segments: list[TranscriptSegment],
    *,
    is_party: bool = False,
) -> tuple[Optional[TranscriptSegment], float]:
    """Pick the transcript line that supports `statement`.

    The id the model cited is trusted only when that line's text really overlaps the statement. If it does not
    (or the id does not exist), the best-matching line is used. If nothing in the transcript matches, there is
    no source (None): nothing is invented, and the caller marks the fact as needing confirmation.
    """
    usable = [
        s for s in segments
        if "[OFF THE RECORD" not in (s.original_text or "").upper()
        and (s.original_text or "").strip().lower() != "(no speech detected)"
    ]
    if not usable:
        return None, 0.0
    stmt_tokens = _tokens(statement, strip_parentheses=is_party)
    if not stmt_tokens:
        return None, 0.0
    seg_tokens = {s.id: _tokens(_segment_text(s)) for s in usable}
    scores = {s.id: _overlap(stmt_tokens, seg_tokens[s.id]) for s in usable}
    threshold = 0.5 if is_party else 0.25

    cited = next((s for s in usable if s.source_segment_id == cited_id), None) if cited_id else None
    if cited is not None and scores[cited.id] >= threshold:
        return cited, scores[cited.id]
    best = max(usable, key=lambda s: (scores[s.id], -s.segment_index))
    if scores[best.id] >= (threshold if is_party else max(threshold, 0.3)):
        return best, scores[best.id]
    return None, scores[best.id]


def _needs_verification(statement: str, category: FactCategory, basis: str, linked: bool) -> bool:
    """Deterministic: names, numbers, dates and amounts must be checked; so must anything not clearly sourced."""
    if category == FactCategory.PARTY or not linked or basis != "explicitly_mentioned":
        return True
    return bool(re.search(r"\d|₹|\brs\.?\b|\blakh|\bcrore", statement or "", re.IGNORECASE))


def _is_question(statement: str) -> bool:
    """A line that ends in a question mark asks something; it does not state a fact."""
    return statement.strip().strip("\"'”’)] ").endswith(("?", "？", "؟"))


def _norm_key(category: FactCategory | str, statement: str) -> tuple[str, str]:
    cat = category.value if isinstance(category, FactCategory) else str(category)
    return cat, re.sub(r"[\W_]+", " ", (statement or "").lower()).strip()


def _title_key(title: str) -> str:
    return re.sub(r"[\W_]+", " ", (title or "").lower()).strip()


# ═══════════════════════════════════════════════════════
#  Loading
# ═══════════════════════════════════════════════════════

async def _load_consultation_segments(
    session: AsyncSession,
    consultation_id: uuid.UUID,
) -> tuple[Consultation, Case, list[TranscriptSegment], list[dict[str, Any]]]:
    res = await session.execute(
        select(Consultation).where(Consultation.id == consultation_id)
    )
    consultation = res.scalar_one_or_none()
    if consultation is None:
        raise ValueError(f"Consultation {consultation_id} not found")

    case_res = await session.execute(select(Case).where(Case.id == consultation.case_id))
    case = case_res.scalar_one()

    seg_res = await session.execute(
        select(TranscriptSegment)
        .where(TranscriptSegment.consultation_id == consultation_id)
        .order_by(TranscriptSegment.segment_index)
    )
    segments = list(seg_res.scalars().all())
    seg_dicts = [
        {
            "source_segment_id": seg.source_segment_id,
            "speaker": seg.speaker,
            "language": seg.language,
            "original_text": seg.original_text,
            "translated_text": seg.translated_text,
            "edited_text": seg.edited_text,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
            "confidence": seg.confidence,
        }
        for seg in segments
    ]
    return consultation, case, segments, seg_dicts


def has_usable_transcript(segments: list[TranscriptSegment]) -> bool:
    for s in segments:
        text = (s.edited_text or s.translated_text or s.original_text or "").strip()
        if not text or text.lower() == "(no speech detected)":
            continue
        if "[OFF THE RECORD" in (s.original_text or "").upper():
            continue
        return True
    return False


def _consult_meta(consultation: Consultation) -> dict:
    d = dates_svc.to_ist(consultation.started_at).date().isoformat() if consultation.started_at else None
    return {"consultation_id": str(consultation.id), "consultation_date": d}


def _provider_label(llm: Any, result: Any) -> str:
    """'mock' in Demo Mode, 'gemini' when the model wrote it, 'basic' when it was prepared directly from the records."""
    label = getattr(llm, "label_for", None)
    return label(result) if callable(label) else getattr(llm, "provider_name", "mock")


# ═══════════════════════════════════════════════════════
#  Phase A
# ═══════════════════════════════════════════════════════

async def generate_consultation_summary(
    session: AsyncSession,
    consultation_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID] = None,
    guidance_notes: Optional[str] = None,
    actor: Any = None,
) -> dict[str, Any]:
    """
    Phase A (Step 2): Generate a coherent draft narrative summary for advocate review.
    Does NOT dump fragmented facts before the advocate approves the summary.
    """
    consultation, case, segments, seg_dicts = await _load_consultation_segments(
        session, consultation_id
    )
    if not has_usable_transcript(segments):
        raise EmptyTranscriptError("Nothing was captured in this session, so there is nothing to summarise.")
    llm = get_llm_provider()

    for seg in segments:
        search_text = seg.edited_text or seg.translated_text or seg.original_text
        if (
            seg.embedding is None
            and "[OFF THE RECORD" not in search_text.upper()
            and search_text.strip().lower() != "(no speech detected)"
        ):
            seg.embedding = await llm.embed_text(search_text)

    case_context = {
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "case_type": case.case_type,
        "client_name": case.client.name if case.client else None,
        "language": case.language,
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }

    coherent: CoherentCaseSummary = await llm.generate_case_summary(
        seg_dicts, case_context=case_context, guidance_notes=guidance_notes
    )

    # Reuse the existing brief when regenerating (one summary per consultation), else create the draft brief.
    existing_res = await session.execute(
        select(Brief)
        .where(Brief.consultation_id == consultation.id)
        .order_by(Brief.created_at.asc())
    )
    brief = existing_res.scalars().first()
    meta = _consult_meta(consultation)
    if brief is None:
        brief = Brief(
            case_id=case.id,
            consultation_id=consultation.id,
            summary=coherent.narrative_summary,
            summary_status="draft",
            parties=coherent.parties_overview,
            structured_snapshot={"summary_sections": coherent.model_dump()},
        )
        session.add(brief)
        await session.flush()
        await record_version(
            session,
            case_id=case.id,
            entity_type="consultation_summary",
            entity_id=brief.id,
            data=snapshot(brief, SUMMARY_FIELDS),
            action="created",
            actor=None,
            source="ai",
            meta=meta,
        )
    else:
        before = snapshot(brief, SUMMARY_FIELDS)
        brief.summary = coherent.narrative_summary
        brief.summary_status = "draft"
        brief.parties = coherent.parties_overview
        snap = dict(brief.structured_snapshot or {})
        snap["summary_sections"] = coherent.model_dump()
        brief.structured_snapshot = snap
        actor_obj = actor
        await record_version(
            session,
            case_id=case.id,
            entity_type="consultation_summary",
            entity_id=brief.id,
            data=snapshot(brief, SUMMARY_FIELDS),
            previous=before,
            action="regenerated",
            actor=actor_obj,
            source="ai",
            note=(guidance_notes or "").strip() or None,
            meta=meta,
            skip_if_unchanged=False,
        )

    consultation.status = ConsultationStatus.COMPLETED
    consultation.processing_error = None
    if consultation.ended_at is None:
        consultation.ended_at = datetime.now(timezone.utc)

    session.add(
        AuditLog(
            user_id=actor_user_id or consultation.advocate_id,
            case_id=case.id,
            action="summary_generated",
            details={
                "consultation_id": str(consultation.id),
                "brief_id": str(brief.id),
                "entity_id": str(brief.id),
                "provider": _provider_label(llm, coherent),
                **({"guidance": guidance_notes[:200]} if guidance_notes else {}),
            },
        )
    )
    await session.commit()
    await session.refresh(brief)

    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": _provider_label(llm, coherent),
        "degraded": bool(getattr(coherent, "degraded", False)),
        "brief_id": str(brief.id),
        "consultation_id": str(consultation.id),
        "summary_status": brief.summary_status,
        "summary": brief.summary,
        "summary_sections": coherent.model_dump(),
        "parties": brief.parties or [],
    }


# ═══════════════════════════════════════════════════════
#  Phase B
# ═══════════════════════════════════════════════════════

async def confirm_summary_and_extract_snapshot(
    session: AsyncSession,
    brief_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    edited_summary: Optional[str] = None,
    actor: Any = None,
    source: str = "manual",
    note: Optional[str] = None,
) -> dict[str, Any]:
    """
    Phase B (Step 3 -> Step 4): Lawyer confirms (optionally edited) summary,
    unlocking automatic extraction of the 12-part Case Snapshot, Facts, Timeline, and Tasks.
    Safe to repeat: nothing is duplicated and reviewed facts are never replaced.
    """
    b_res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = b_res.scalar_one_or_none()
    if brief is None:
        raise ValueError(f"Brief {brief_id} not found")

    consultation, case, segments, seg_dicts = await _load_consultation_segments(
        session, brief.consultation_id
    )
    meta = _consult_meta(consultation)

    summary_before = snapshot(brief, SUMMARY_FIELDS)
    summary_changed = False
    if edited_summary and edited_summary.strip() and edited_summary.strip() != brief.summary:
        summary_changed = True
        brief.summary = edited_summary.strip()
        snap = dict(brief.structured_snapshot or {})
        sections = dict(snap.get("summary_sections") or {})
        if sections:
            sections["narrative_summary"] = brief.summary
            snap["summary_sections"] = sections
            brief.structured_snapshot = snap
        await record_version(
            session,
            case_id=case.id,
            entity_type="consultation_summary",
            entity_id=brief.id,
            data=snapshot(brief, SUMMARY_FIELDS),
            previous=summary_before,
            action="edited",
            actor=actor,
            source=source if source in {"manual", "voice", "selection_edit"} else "manual",
            note=note,
        )
        summary_before = snapshot(brief, SUMMARY_FIELDS)

    stored_snapshot = (brief.structured_snapshot or {}).get("snapshot")
    if brief.summary_status == "confirmed" and stored_snapshot and not summary_changed:
        # Confirming again with nothing changed: keep what is there (including any edits the advocate
        # made to the snapshot), add nothing and run nothing.
        fact_total = (
            await session.execute(select(func.count()).select_from(CaseFact).where(CaseFact.brief_id == brief.id))
        ).scalar_one()
        return {
            "ai_label": AI_ASSISTED_LABEL,
            "provider": "saved",
            "brief_id": str(brief.id),
            "summary_status": brief.summary_status,
            "summary": brief.summary,
            "snapshot": stored_snapshot,
            "facts_count": int(fact_total),
            "new_facts_count": 0,
            "dates_count": 0,
            "suggested_tasks_count": 0,
            "already_confirmed": True,
        }

    llm = get_llm_provider()
    case_context = {
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "case_type": case.case_type,
        "client_name": case.client.name if case.client else None,
        "language": case.language,
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }

    snap_obj: CaseSnapshotExtraction = await llm.extract_case_snapshot(
        approved_summary=brief.summary,
        segments=seg_dicts,
        case_context=case_context,
    )

    previous_snapshot = (brief.structured_snapshot or {}).get("snapshot")
    brief.summary_status = "confirmed"
    brief.confirmed_by = actor_user_id
    brief.confirmed_at = datetime.now(timezone.utc)
    brief.parties = snap_obj.parties_involved
    # Documents the team already ticked off (received / not needed) stay ticked off when the snapshot is prepared again.
    new_snapshot = carry_over(snap_obj.model_dump(), previous_snapshot)
    brief.missing_documents = still_missing(new_snapshot.get(EVIDENCE_KEY), new_snapshot.get(COLLECTED_KEY))
    brief.missing_information = snap_obj.missing_information
    brief.follow_up_questions = snap_obj.follow_up_questions
    brief.suggested_tasks = snap_obj.suggested_tasks
    existing_snap = dict(brief.structured_snapshot or {})
    existing_snap["snapshot"] = new_snapshot
    brief.structured_snapshot = existing_snap

    await record_version(
        session,
        case_id=case.id,
        entity_type="consultation_summary",
        entity_id=brief.id,
        data=snapshot(brief, SUMMARY_FIELDS),
        previous=summary_before,
        action="confirmed",
        actor=actor,
        source="manual",
        note=note,
        skip_if_unchanged=False,
        meta=meta,
    )
    await record_version(
        session,
        case_id=case.id,
        entity_type="snapshot",
        entity_id=brief.id,
        data=new_snapshot,
        previous=previous_snapshot,
        action="regenerated" if previous_snapshot else "created",
        actor=actor if previous_snapshot else None,
        source="ai",
        meta=meta,
        skip_if_unchanged=False,
    )

    # ── Facts: idempotent, provenance checked against the real transcript ──────────────────
    existing_res = await session.execute(
        select(CaseFact).where(CaseFact.case_id == case.id, CaseFact.brief_id == brief.id)
    )
    existing = list(existing_res.scalars().all())
    badges = await history_badges(session, "fact", [f.id for f in existing]) if existing else {}
    existing_keys: dict[tuple[str, str], CaseFact] = {}
    for f in existing:
        existing_keys[_norm_key(f.category, f.statement)] = f
        original = (badges.get(str(f.id), {}).get("original") or {}).get("statement")
        if original:
            existing_keys.setdefault(_norm_key(f.category, original), f)

    candidates: list[tuple[FactCategory, Any, bool]] = []
    for cat, items in (
        (FactCategory.CLAIM, snap_obj.main_allegations_and_claims),
        (FactCategory.FACT, snap_obj.key_facts),
        (FactCategory.EVIDENCE, snap_obj.important_evidence_and_documents),
    ):
        for item in items:
            candidates.append((cat, item, False))
    for party_str in snap_obj.parties_involved:
        candidates.append((FactCategory.PARTY, party_str, True))

    kept_ids: set[uuid.UUID] = set()
    created_facts: list[CaseFact] = []
    seen_new: set[tuple[str, str]] = set()
    skipped_existing = 0
    for cat, item, is_party in candidates:
        statement = (item if is_party else item.statement).strip()
        if not statement:
            continue
        if not is_party and _is_question(statement):
            continue  # a question put to the client is not something the record can assert
        key = _norm_key(cat, statement)
        match = existing_keys.get(key)
        if match is not None:
            kept_ids.add(match.id)
            skipped_existing += 1
            continue
        if key in seen_new:  # the model repeated itself
            continue
        seen_new.add(key)
        cited = None if is_party else (item.source_segment_id or None)
        seg, _score = resolve_provenance(statement, cited, segments, is_party=is_party)
        basis = "explicitly_mentioned" if is_party else item.source_basis
        if seg is None:
            if basis == "explicitly_mentioned":
                basis = "ai_inferred"
            confidence = ConfidenceLevel.LOW
        else:
            confidence = ConfidenceLevel.HIGH if basis == "explicitly_mentioned" else ConfidenceLevel.MEDIUM
        fact = CaseFact(
            case_id=case.id,
            brief_id=brief.id,
            consultation_id=consultation.id,
            category=cat,
            statement=statement,
            source_segment_id=seg.source_segment_id if seg else None,
            start_time=seg.start_time if seg else None,
            end_time=seg.end_time if seg else None,
            confidence=confidence,
            source_basis=basis,
            needs_verification=_needs_verification(statement, cat, basis, seg is not None),
            verification_status=VerificationStatus.UNVERIFIED,
        )
        session.add(fact)
        created_facts.append(fact)
    await session.flush()
    for fact in created_facts:
        await record_version(
            session,
            case_id=case.id,
            entity_type="fact",
            entity_id=fact.id,
            data=snapshot(fact, FACT_FIELDS),
            action="created",
            actor=None,
            source="ai",
            meta=meta,
        )

    # Stale suggestions from the previous run (unverified, never edited, no longer suggested) are removed.
    removed_stale = 0
    for f in existing:
        if f.id in kept_ids or f.verification_status != VerificationStatus.UNVERIFIED:
            continue
        b = badges.get(str(f.id), {})
        if b.get("edited"):
            continue
        data = snapshot(f, FACT_FIELDS)
        await record_version(
            session,
            case_id=case.id,
            entity_type="fact",
            entity_id=f.id,
            data=data,
            previous=data,
            action="deleted",
            actor=actor,
            source="system",
            note="Replaced when the summary was confirmed again",
            meta={"reason": "replaced"},
            skip_if_unchanged=False,
        )
        await session.delete(f)
        removed_stale += 1

    # ── Candidate timeline events: replace this consultation's candidates, never duplicate ─────
    await session.execute(
        delete(TimelineEvent).where(
            TimelineEvent.case_id == case.id,
            TimelineEvent.consultation_id == consultation.id,
            TimelineEvent.source_type == "candidate",
        )
    )
    ev_existing = await session.execute(
        select(TimelineEvent.date_text, TimelineEvent.description).where(TimelineEvent.case_id == case.id)
    )
    seen_events = {(_title_key(d), _title_key(t)) for d, t in ev_existing.all()}
    created_events: list[TimelineEvent] = []
    for ed in snap_obj.important_dates_and_timeline:
        key = (_title_key(ed.date_text), _title_key(ed.description))
        if key in seen_events:
            continue
        seen_events.add(key)
        parsed = dates_svc.parse_date_text(ed.date_text)
        ev_seg, _ = resolve_provenance(ed.description, ed.source_segment_id or None, segments)
        ev = TimelineEvent(
            case_id=case.id,
            date_text=(ed.date_text or "")[:100],
            event_date=parsed.date if parsed else None,
            description=ed.description,
            is_approximate=bool(ed.is_approximate or (parsed is not None and parsed.precision != "day")),
            source_segment_id=ev_seg.source_segment_id if ev_seg else None,
            consultation_id=consultation.id,
            source_type="candidate",
        )
        session.add(ev)
        created_events.append(ev)

    # ── Proposed tasks: skip titles that already exist on the case ────────────────────────────
    task_existing = await session.execute(select(Task.title).where(Task.case_id == case.id))
    seen_titles = {_title_key(t) for (t,) in task_existing.all()}
    created_tasks: list[Task] = []
    for task_title in snap_obj.suggested_tasks:
        tkey = _title_key(task_title)
        if not tkey or tkey in seen_titles:
            continue
        seen_titles.add(tkey)
        t = Task(
            case_id=case.id,
            title=task_title,
            description="Suggested from the confirmed case snapshot; awaiting advocate confirmation.",
            status=TaskStatus.PENDING,
            priority=TaskPriority.MEDIUM,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=False,
        )
        session.add(t)
        created_tasks.append(t)
    await session.flush()
    for t in created_tasks:
        await record_version(
            session,
            case_id=case.id,
            entity_type="task",
            entity_id=t.id,
            data=snapshot(t, TASK_FIELDS),
            action="created",
            actor=None,
            source="ai",
            meta=meta,
        )

    session.add(
        AuditLog(
            user_id=actor_user_id,
            case_id=case.id,
            action="summary_confirmed_snapshot_extracted",
            details={
                "consultation_id": str(consultation.id),
                "brief_id": str(brief.id),
                "entity_id": str(brief.id),
                "facts_extracted": len(created_facts),
                "facts_already_present": skipped_existing,
                "stale_suggestions_removed": removed_stale,
                "dates_extracted": len(created_events),
                "tasks_suggested": len(created_tasks),
                "provider": _provider_label(llm, snap_obj),
            },
        )
    )
    await session.commit()
    await session.refresh(brief)

    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": _provider_label(llm, snap_obj),
        "degraded": bool(getattr(snap_obj, "degraded", False)),
        "brief_id": str(brief.id),
        "summary_status": brief.summary_status,
        "summary": brief.summary,
        "snapshot": snap_obj.model_dump(),
        "facts_count": len(created_facts) + skipped_existing,
        "new_facts_count": len(created_facts),
        "dates_count": len(created_events),
        "suggested_tasks_count": len(created_tasks),
    }


# Backward-compatible entry point (used if legacy stop or tests call it)
async def process_consultation_pipeline(
    session: AsyncSession,
    consultation_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID] = None,
) -> dict[str, Any]:
    """Generate coherent draft summary first (Step 2) so lawyer reviews & confirms before snapshot extraction."""
    return await generate_consultation_summary(
        session=session,
        consultation_id=consultation_id,
        actor_user_id=actor_user_id,
    )
