"""
CaseSaathi Stage 3: Two-Phase Human-in-the-Loop Categorizer & Persistence Service.

Phase A (`generate_consultation_summary`):
  - Runs when consultation stops.
  - Embeds transcript segments for Q&A and asks Stage 2 for ONE coherent legal narrative summary.
  - Saves Brief with `summary_status="draft"` — does NOT dump fragmented facts yet.

Phase B (`confirm_summary_and_extract_snapshot`):
  - Runs ONLY AFTER the lawyer reviews, edits (optional), and confirms the summary.
  - Extracts the 12-part structured Case Snapshot (`CaseSnapshotExtraction`) distinguishing:
    explicitly_mentioned | ai_inferred | missing_needs_confirmation.
  - Persists structured `CaseFact`s (unverified), candidate `TimelineEvent`s, and proposed `Task`s.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import delete, select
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

AI_ASSISTED_LABEL = "AI-assisted: advocate to verify"


def _parse_approximate_date(date_text: str) -> Optional[date]:
    """Parse partial dates like '2021', 'March 2022', or '2024-05-10' into a sortable Date."""
    cleaned = (date_text or "").strip()
    iso_m = re.match(r"^(20\d{2})-(\d{2})-(\d{2})$", cleaned)
    if iso_m:
        try:
            return date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
        except ValueError:
            return None

    months = {
        "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
        "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
        "august": 8, "aug": 8, "september": 9, "sep": 9, "october": 10, "oct": 10,
        "november": 11, "nov": 11, "december": 12, "dec": 12,
    }
    my_m = re.search(r"(" + "|".join(months.keys()) + r")\s+(19\d{2}|20\d{2})", cleaned.lower())
    if my_m:
        return date(int(my_m.group(2)), months[my_m.group(1)], 15)

    yr_m = re.search(r"\b(19\d{2}|20\d{2})\b", cleaned)
    if yr_m:
        return date(int(yr_m.group(1)), 1, 1)

    return None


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


async def generate_consultation_summary(
    session: AsyncSession,
    consultation_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID] = None,
    guidance_notes: Optional[str] = None,
) -> dict[str, Any]:
    """
    Phase A (Step 2): Generate a coherent draft narrative summary for advocate review.
    Does NOT dump fragmented facts before the advocate approves the summary.
    """
    consultation, case, segments, seg_dicts = await _load_consultation_segments(
        session, consultation_id
    )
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

    # Reuse existing draft brief if regenerating, else create a new draft brief
    existing_res = await session.execute(
        select(Brief)
        .where(Brief.consultation_id == consultation.id)
        .order_by(Brief.created_at.desc())
    )
    brief = existing_res.scalar_one_or_none()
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
    else:
        brief.summary = coherent.narrative_summary
        brief.summary_status = "draft"
        brief.parties = coherent.parties_overview
        brief.structured_snapshot = {"summary_sections": coherent.model_dump()}

    consultation.status = ConsultationStatus.COMPLETED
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
                "provider": llm.provider_name,
            },
        )
    )
    await session.commit()
    await session.refresh(brief)

    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": llm.provider_name,
        "brief_id": str(brief.id),
        "consultation_id": str(consultation.id),
        "summary_status": brief.summary_status,
        "summary": brief.summary,
        "summary_sections": coherent.model_dump(),
        "parties": brief.parties or [],
    }


async def confirm_summary_and_extract_snapshot(
    session: AsyncSession,
    brief_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    edited_summary: Optional[str] = None,
) -> dict[str, Any]:
    """
    Phase B (Step 3 -> Step 4): Lawyer confirms (optionally edited) summary,
    unlocking automatic extraction of the 12-part Case Snapshot, Facts, Timeline, and Tasks.
    """
    b_res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = b_res.scalar_one_or_none()
    if brief is None:
        raise ValueError(f"Brief {brief_id} not found")

    if edited_summary and edited_summary.strip():
        brief.summary = edited_summary.strip()

    consultation, case, _, seg_dicts = await _load_consultation_segments(
        session, brief.consultation_id
    )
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

    snapshot: CaseSnapshotExtraction = await llm.extract_case_snapshot(
        approved_summary=brief.summary,
        segments=seg_dicts,
        case_context=case_context,
    )

    brief.summary_status = "confirmed"
    brief.confirmed_by = actor_user_id
    brief.confirmed_at = datetime.now(timezone.utc)
    brief.parties = snapshot.parties_involved
    brief.missing_documents = [
        item.statement
        for item in snapshot.important_evidence_and_documents
        if item.source_basis == "missing_needs_confirmation"
    ]
    brief.missing_information = snapshot.missing_information
    brief.follow_up_questions = snapshot.follow_up_questions
    brief.suggested_tasks = snapshot.suggested_tasks
    existing_snap = dict(brief.structured_snapshot or {})
    existing_snap["snapshot"] = snapshot.model_dump()
    brief.structured_snapshot = existing_snap

    # Clear unverified facts previously attached to this brief if re-confirming
    await session.execute(
        delete(CaseFact).where(
            CaseFact.brief_id == brief.id,
            CaseFact.verification_status == VerificationStatus.UNVERIFIED,
        )
    )

    # Persist structured CaseFacts mapped from the 12-part Snapshot
    created_facts: list[CaseFact] = []
    fact_sources: list[tuple[FactCategory, list[Any]]] = [
        (FactCategory.CLAIM, snapshot.main_allegations_and_claims),
        (FactCategory.FACT, snapshot.key_facts),
        (FactCategory.EVIDENCE, snapshot.important_evidence_and_documents),
    ]
    for cat, items in fact_sources:
        for item in items:
            conf_level = (
                ConfidenceLevel.HIGH
                if item.source_basis == "explicitly_mentioned"
                else ConfidenceLevel.MEDIUM
            )
            fact = CaseFact(
                case_id=case.id,
                brief_id=brief.id,
                category=cat,
                statement=item.statement,
                source_segment_id=item.source_segment_id or "seg_01",
                start_time=item.start_time,
                end_time=item.end_time,
                confidence=conf_level,
                source_basis=item.source_basis,
                needs_verification=True,
                verification_status=VerificationStatus.UNVERIFIED,
            )
            session.add(fact)
            created_facts.append(fact)

    for party_str in snapshot.parties_involved:
        fact = CaseFact(
            case_id=case.id,
            brief_id=brief.id,
            category=FactCategory.PARTY,
            statement=party_str,
            source_segment_id=seg_dicts[0].get("source_segment_id", "seg_01") if seg_dicts else "seg_01",
            start_time=0.0,
            end_time=5.0,
            confidence=ConfidenceLevel.HIGH,
            source_basis="explicitly_mentioned",
            needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        session.add(fact)
        created_facts.append(fact)

    # Candidate timeline events
    created_events: list[TimelineEvent] = []
    for ed in snapshot.important_dates_and_timeline:
        ev = TimelineEvent(
            case_id=case.id,
            date_text=ed.date_text,
            event_date=_parse_approximate_date(ed.date_text),
            description=ed.description,
            is_approximate=ed.is_approximate,
            source_segment_id=ed.source_segment_id,
            source_type="candidate",
        )
        session.add(ev)
        created_events.append(ev)

    # Proposed AI tasks awaiting 1-click confirmation
    created_tasks: list[Task] = []
    for task_title in snapshot.suggested_tasks:
        t = Task(
            case_id=case.id,
            title=task_title,
            description="Suggested from confirmed case snapshot — awaiting advocate confirmation.",
            status=TaskStatus.PENDING,
            priority=TaskPriority.MEDIUM,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=False,
        )
        session.add(t)
        created_tasks.append(t)

    session.add(
        AuditLog(
            user_id=actor_user_id,
            case_id=case.id,
            action="summary_confirmed_snapshot_extracted",
            details={
                "consultation_id": str(consultation.id),
                "brief_id": str(brief.id),
                "facts_extracted": len(created_facts),
                "dates_extracted": len(created_events),
                "tasks_suggested": len(created_tasks),
                "provider": llm.provider_name,
            },
        )
    )
    await session.commit()
    await session.refresh(brief)

    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": llm.provider_name,
        "brief_id": str(brief.id),
        "summary_status": brief.summary_status,
        "summary": brief.summary,
        "snapshot": snapshot.model_dump(),
        "facts_count": len(created_facts),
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
