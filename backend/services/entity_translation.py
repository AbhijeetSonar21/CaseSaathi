"""
Translate one stored record of a case into another language ("Read in: తెలుగు").

Each handler loads the record with an explicit `case_id` predicate (a record id from another case is a
404, never content), assembles the readable fields, and translates them through `services.translation`.
Nothing here writes to the database: translating is a read. Results are cached by text, so a second view
is instant.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    Brief,
    Case,
    CaseFact,
    ClientUpdate,
    Consultation,
    GeneratedDocument,
    Handover,
    HandoverStatus,
    Hearing,
    TimelineEvent,
    TranscriptSegment,
    User,
)
from services import languages as L
from services import translation as T
from services.permissions import role_value

ENTITY_TYPES = (
    "consultation_summary",
    "snapshot",
    "transcript",
    "fact",
    "handover",
    "client_update",
    "legal_doc",
    "hearing",
    "timeline",
)


@dataclass
class EntityResult:
    entity_type: str
    entity_id: Optional[str]
    target_language: str
    source_language: str
    fields: dict
    needs_review: bool = False
    preview: bool = False
    translated_strings: int = 0


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found in this case")


def _party_names(case: Case, briefs: list[Brief]) -> list[str]:
    names: list[str] = []
    if case.client and case.client.name:
        names.append(case.client.name)
    for b in briefs:
        for p in b.parties or []:
            if isinstance(p, str):
                name = re.split(r"\s*[\(—–-]\s*", p, maxsplit=1)[0].strip()
                if 2 < len(name) < 60:
                    names.append(name)
    return list(dict.fromkeys(names))[:12]


async def _case_names(session: AsyncSession, case: Case) -> list[str]:
    res = await session.execute(select(Brief).where(Brief.case_id == case.id).order_by(Brief.created_at.desc()).limit(3))
    return _party_names(case, list(res.scalars().all()))


async def _structure(src: Any, target: str, names: list[str], source_language: Optional[str] = None):
    out, meta = await T.translate_structure(src, target, source_language=source_language, glossary_names=names)
    return out, meta


def _finish(entity_type, entity_id, target, fields, metas, fallback_source) -> EntityResult:
    metas = [m for m in metas if m is not None]
    source = next((m.source_language for m in metas if m.source_language and m.source_language != target), None)
    return EntityResult(
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        target_language=target,
        source_language=source or fallback_source or target,
        fields=fields,
        needs_review=any(m.needs_review for m in metas),
        preview=any(m.preview for m in metas),
        translated_strings=sum(m.count for m in metas),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Handlers
# ─────────────────────────────────────────────────────────────────────────────


async def _brief_for(session: AsyncSession, case: Case, entity_id: Optional[uuid.UUID]) -> Brief:
    q = select(Brief).where(Brief.case_id == case.id)
    if entity_id:
        q = q.where((Brief.id == entity_id) | (Brief.consultation_id == entity_id))
    row = (await session.execute(q.order_by(Brief.created_at.desc()))).scalars().first()
    if row is None:
        raise _not_found("Case summary")
    return row


async def _summary(session, case, entity_id, target, names):
    brief = await _brief_for(session, case, entity_id)
    snap = brief.structured_snapshot or {}
    src = {
        "summary": brief.summary,
        "summary_sections": snap.get("summary_sections"),
        "parties": brief.parties or [],
        "missing_documents": brief.missing_documents or [],
        "missing_information": brief.missing_information or [],
        "follow_up_questions": brief.follow_up_questions or [],
        "suggested_tasks": brief.suggested_tasks or [],
    }
    src = {k: v for k, v in src.items() if v}
    out, meta = await _structure(src, target, names)
    return _finish("consultation_summary", brief.id, target, out, [meta], None)


async def _snapshot(session, case, entity_id, target, names):
    brief = await _brief_for(session, case, entity_id)
    snapshot = (brief.structured_snapshot or {}).get("snapshot")
    if not isinstance(snapshot, dict) or not snapshot:
        raise HTTPException(status_code=409, detail="The case snapshot has not been prepared yet. Confirm the summary first.")
    out, meta = await _structure(snapshot, target, names)
    return _finish("snapshot", brief.id, target, out, [meta], None)


async def _transcript(session, case, entity_id, target, names):
    q = select(Consultation).where(Consultation.case_id == case.id)
    if entity_id:
        q = q.where(Consultation.id == entity_id)
    consult = (await session.execute(q.order_by(Consultation.started_at.desc()))).scalars().first()
    if consult is None:
        raise _not_found("Transcript")
    res = await session.execute(
        select(TranscriptSegment).where(TranscriptSegment.consultation_id == consult.id).order_by(TranscriptSegment.segment_index)
    )
    segments = list(res.scalars().all())
    try:
        from routers.consultations import _is_off_record_text
    except Exception:  # pragma: no cover
        _is_off_record_text = lambda _t: False  # noqa: E731
    by_lang: dict[str, list[TranscriptSegment]] = {}
    for s in segments:
        if _is_off_record_text(s.original_text):
            continue
        by_lang.setdefault(L.normalize_language(s.language, default="") or "", []).append(s)
    translated: dict[uuid.UUID, str] = {}
    metas = []
    sources = []
    for lang, segs in by_lang.items():
        texts = [(s.edited_text or s.original_text) for s in segs]
        outcomes = await T.translate_texts(texts, target, source_language=lang or None, glossary_names=names)
        for s, o in zip(segs, outcomes):
            translated[s.id] = o.text
        meta = T.StructureMeta(source_language=lang or outcomes[0].source_language, target_language=target, count=len(texts))
        meta.needs_review = any(o.needs_review for o in outcomes)
        meta.preview = any(o.preview for o in outcomes)
        metas.append(meta)
        sources.append(meta.source_language)
    fields = {
        "segments": [
            {
                "id": str(s.id),
                "segment_index": s.segment_index,
                "speaker": s.speaker,
                "text": translated.get(s.id, s.edited_text or s.original_text),
                "original_text": s.edited_text or s.original_text,
            }
            for s in segments
        ]
    }
    return _finish("transcript", consult.id, target, fields, metas, sources[0] if sources else None)


async def _fact(session, case, entity_id, target, names):
    q = select(CaseFact).where(CaseFact.case_id == case.id)
    if entity_id:
        facts = list((await session.execute(q.where(CaseFact.id == entity_id))).scalars().all())
        if not facts:
            raise _not_found("Fact")
    else:
        facts = list((await session.execute(q.order_by(CaseFact.created_at))).scalars().all())
    outcomes = await T.translate_texts([f.statement for f in facts], target, glossary_names=names)
    meta = T.StructureMeta(
        source_language=next((o.source_language for o in outcomes if o.changed), target), target_language=target, count=len(outcomes)
    )
    meta.needs_review = any(o.needs_review for o in outcomes)
    meta.preview = any(o.preview for o in outcomes)
    if entity_id:
        return _finish("fact", entity_id, target, {"statement": outcomes[0].text}, [meta], None)
    fields = {"facts": [{"id": str(f.id), "statement": o.text} for f, o in zip(facts, outcomes)]}
    return _finish("fact", None, target, fields, [meta], None)


async def _handover(session, case, entity_id, target, names, user: User):
    q = select(Handover).where(Handover.case_id == case.id)
    if entity_id:
        q = q.where(Handover.id == entity_id)
    candidates = list((await session.execute(q.order_by(Handover.created_at.desc()))).scalars().all())
    # same visibility as the handover screens: a draft belongs to its author; a junior sees what was handed to them
    h = next(
        (
            c
            for c in candidates
            if (c.senior_id == user.id if c.status == HandoverStatus.DRAFT else (role_value(user) != "junior_advocate" or c.junior_id in (None, user.id)))
        ),
        None,
    )
    if h is None:
        raise _not_found("Handover")
    src: dict[str, Any] = {}
    if h.senior_instructions:
        src["senior_instructions"] = h.senior_instructions
    if h.case_background:
        src["case_background"] = h.case_background
    own_lang = L.normalize_language(h.language)
    metas = []
    fields: dict[str, Any] = {}
    # The senior's own words keep their stored language as the source (a Marathi note read in Telugu).
    out, meta = await _structure(src, target, names, source_language=own_lang)
    fields.update(out)
    metas.append(meta)
    compiled = h.compiled or {}
    extra = {k: compiled[k] for k in ("pending_items", "key_parties", "critical_notes") if compiled.get(k)}
    if extra:
        ex_out, ex_meta = await _structure(extra, target, names)
        fields.update(ex_out)
        metas.append(ex_meta)
    # The case package (facts, dates, tasks) that travels with the handover.
    from routers.handover import _build_case_package_data

    # a released handover shows the package as it was when the senior released it
    package = h.released_package if (h.status != HandoverStatus.DRAFT and h.released_package) else await _build_case_package_data(session, case.id, user)
    package = {k: v for k, v in package.items() if k in {"verified_facts", "timeline_events", "missing_documents", "pending_tasks", "parties", "hearings"}}
    pkg_out, pkg_meta = await _structure(package, target, names)
    fields["package"] = pkg_out
    metas.append(pkg_meta)
    return _finish("handover", h.id, target, fields, metas, own_lang)


async def _client_update(session, case, entity_id, target, names):
    q = select(ClientUpdate).where(ClientUpdate.case_id == case.id)
    if entity_id:
        q = q.where(ClientUpdate.id == entity_id)
    u = (await session.execute(q.order_by(ClientUpdate.created_at.desc()))).scalars().first()
    if u is None:
        raise _not_found("Client update")
    own = L.normalize_language(u.language)
    out, meta = await _structure({"content": u.content}, target, names, source_language=own)
    return _finish("client_update", u.id, target, out, [meta], own)


async def _legal_doc(session, case, entity_id, target, names):
    if not entity_id:
        raise HTTPException(status_code=400, detail="Choose which draft to translate.")
    doc = (
        await session.execute(select(GeneratedDocument).where(GeneratedDocument.case_id == case.id, GeneratedDocument.id == entity_id))
    ).scalars().first()
    if doc is None:
        raise _not_found("Draft")
    own = L.normalize_language(doc.language)
    out, meta = await _structure({"title": doc.title, "content": doc.content}, target, names, source_language=own)
    return _finish("legal_doc", doc.id, target, out, [meta], own)


def _hearing_src(h: Hearing) -> dict:
    return {
        k: v
        for k, v in {
            "court_directions": h.court_directions or [],
            "orders_passed": h.orders_passed,
            "arguments_made": h.arguments_made or [],
            "pending_tasks": h.pending_tasks or [],
            "notes": h.notes,
        }.items()
        if v
    }


async def _hearing(session, case, entity_id, target, names):
    q = select(Hearing).where(Hearing.case_id == case.id)
    if entity_id:
        h = (await session.execute(q.where(Hearing.id == entity_id))).scalars().first()
        if h is None:
            raise _not_found("Hearing")
        out, meta = await _structure(_hearing_src(h), target, names)
        return _finish("hearing", h.id, target, out, [meta], None)
    hearings = list((await session.execute(q.order_by(Hearing.hearing_date))).scalars().all())
    out, meta = await _structure([{"id": str(h.id), **_hearing_src(h)} for h in hearings], target, names)
    return _finish("hearing", None, target, {"hearings": out}, [meta], None)


async def _timeline(session, case, entity_id, target, names):
    q = select(TimelineEvent).where(TimelineEvent.case_id == case.id, TimelineEvent.source_type != "candidate")
    if entity_id:
        ev = (await session.execute(q.where(TimelineEvent.id == entity_id))).scalars().first()
        if ev is None:
            raise _not_found("Timeline event")
        out, meta = await _structure({"date_text": ev.date_text, "description": ev.description}, target, names)
        return _finish("timeline", ev.id, target, out, [meta], None)
    events = list((await session.execute(q.order_by(TimelineEvent.event_date.asc().nullslast(), TimelineEvent.created_at))).scalars().all())
    out, meta = await _structure([{"id": str(e.id), "date_text": e.date_text, "description": e.description} for e in events], target, names)
    return _finish("timeline", None, target, {"events": out}, [meta], None)


async def translate_entity(
    session: AsyncSession,
    case: Case,
    user: User,
    entity_type: str,
    entity_id: Optional[uuid.UUID],
    target_language: str,
) -> EntityResult:
    target = L.normalize_language(target_language)
    if not target:
        raise HTTPException(status_code=400, detail="That language isn't supported yet.")
    L_obj = L.get_language(target)
    if L_obj is None or not L_obj.supports_translation:
        raise HTTPException(status_code=400, detail=f"Translation into {L_obj.name if L_obj else target_language} isn't available yet.")
    if entity_type not in ENTITY_TYPES:
        raise HTTPException(status_code=400, detail="This kind of record can't be translated.")
    names = await _case_names(session, case)
    if entity_type == "consultation_summary":
        return await _summary(session, case, entity_id, target, names)
    if entity_type == "snapshot":
        return await _snapshot(session, case, entity_id, target, names)
    if entity_type == "transcript":
        return await _transcript(session, case, entity_id, target, names)
    if entity_type == "fact":
        return await _fact(session, case, entity_id, target, names)
    if entity_type == "handover":
        return await _handover(session, case, entity_id, target, names, user)
    if entity_type == "client_update":
        return await _client_update(session, case, entity_id, target, names)
    if entity_type == "legal_doc":
        return await _legal_doc(session, case, entity_id, target, names)
    if entity_type == "hearing":
        return await _hearing(session, case, entity_id, target, names)
    return await _timeline(session, case, entity_id, target, names)
