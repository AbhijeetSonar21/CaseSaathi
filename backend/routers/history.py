"""
CaseSaathi History Router: who changed what, when, how and why; compare versions; restore an earlier version.

  GET  /api/cases/{case_id}/history                                     versions, newest first
  GET  /api/cases/{case_id}/history/{entity_type}/{entity_id}/{version} one version + the one before it
  POST /api/cases/{case_id}/history/{entity_type}/{entity_id}/restore   bring an earlier version back (writes a new version)
  GET  /api/cases/{case_id}/activity                                    merged change + event feed for the case

Version rows are append-only. Restoring never deletes anything: it writes a new "restored" version on top.
Case access is enforced on every route and every query is filtered by the case in the URL, so one case's
history can never be read through another case.
"""

from __future__ import annotations

import base64
import uuid
from datetime import date, datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Text, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    AuditLog,
    Brief,
    Case,
    CaseFact,
    Consultation,
    FactCategory,
    RecordVersion,
    Task,
    TaskPriority,
    TaskStatus,
    TranscriptSegment,
    User,
    VerificationStatus,
)
from services import dates as dates_svc
from services.access import verify_case_access
from services.audit_trail import (
    ACCESS_ACTIONS,
    ACTIVITY_ACTIONS,
    action_label,
    audit_action_filter,
    audit_action_kind,
    audit_entity_filter,
    audit_entity_id,
    audit_entity_type,
    describe_audit,
    log_event,
    log_view_once,
)
from services.permissions import can, role_value
from services.versioning import (
    ENTITY_LABELS,
    ENTITY_TYPES,
    FACT_FIELDS,
    SEGMENT_FIELDS,
    SOURCE_LABELS,
    SUMMARY_FIELDS,
    TASK_FIELDS,
    changed_labels,
    describe_version,
    diff_versions,
    entity_label,
    field_meta,
    record_version,
    snapshot,
)

router = APIRouter(tags=["History"])


class RestoreRequest(BaseModel):
    version: int = Field(ge=1)
    note: Optional[str] = Field(default=None, max_length=1000)


# ═══════════════════════════════════════════════════════
#  Serialisation
# ═══════════════════════════════════════════════════════

async def _actor_roles(session: AsyncSession, versions: list[RecordVersion]) -> dict[uuid.UUID, str]:
    ids = {v.actor_id for v in versions if v.actor_id}
    if not ids:
        return {}
    res = await session.execute(select(User.id, User.role).where(User.id.in_(ids)))
    return {uid: getattr(role, "value", role) for uid, role in res.all()}


async def _latest_map(session: AsyncSession, versions: list[RecordVersion]) -> dict[tuple[str, uuid.UUID], int]:
    keys = {(v.entity_type, v.entity_id) for v in versions}
    if not keys:
        return {}
    res = await session.execute(
        select(RecordVersion.entity_type, RecordVersion.entity_id, func.max(RecordVersion.version))
        .where(RecordVersion.entity_id.in_({k[1] for k in keys}))
        .group_by(RecordVersion.entity_type, RecordVersion.entity_id)
    )
    return {(t, i): m for t, i, m in res.all()}


async def _previous_map(
    session: AsyncSession, versions: list[RecordVersion]
) -> dict[tuple[str, uuid.UUID, int], RecordVersion]:
    """The version before each given version (from the same list when present, else one query)."""
    have = {(v.entity_type, v.entity_id, v.version): v for v in versions}
    out: dict[tuple[str, uuid.UUID, int], RecordVersion] = {}
    missing: list[tuple[str, uuid.UUID, int]] = []
    for v in versions:
        if v.version <= 1:
            continue
        key = (v.entity_type, v.entity_id, v.version - 1)
        if key in have:
            out[(v.entity_type, v.entity_id, v.version)] = have[key]
        else:
            missing.append(key)
    if missing:
        conds = [
            and_(RecordVersion.entity_type == t, RecordVersion.entity_id == i, RecordVersion.version == n)
            for t, i, n in missing
        ]
        res = await session.execute(select(RecordVersion).where(or_(*conds)))
        found = {(r.entity_type, r.entity_id, r.version): r for r in res.scalars().all()}
        for v in versions:
            key = (v.entity_type, v.entity_id, v.version - 1)
            if v.version > 1 and key in found:
                out[(v.entity_type, v.entity_id, v.version)] = found[key]
    return out


def _can_restore_type(user: User, entity_type: str) -> bool:
    if entity_type not in RESTORERS:
        return False
    if can(user, "restore_history"):
        return True
    return entity_type in {"fact", "task", "transcript_segment", "consultation_summary"}


def version_item(
    v: RecordVersion,
    *,
    roles: dict[uuid.UUID, str],
    latest: dict[tuple[str, uuid.UUID], int],
    previous: dict[tuple[str, uuid.UUID, int], RecordVersion],
    user: User,
    include_changes: bool = True,
) -> dict:
    desc = describe_version(v)
    prev = previous.get((v.entity_type, v.entity_id, v.version))
    is_current = latest.get((v.entity_type, v.entity_id)) == v.version
    labels, hidden = field_meta(v.entity_type, list(v.changed_fields or []) + list((v.data or {}).keys()))
    item = {
        "id": str(v.id),
        "case_id": str(v.case_id),
        "version": v.version,
        "entity_type": v.entity_type,
        "entity_type_label": ENTITY_LABELS.get(v.entity_type, v.entity_type),
        "entity_id": str(v.entity_id),
        "entity_label": entity_label(v.entity_type, v.data),
        "action": v.action,
        "source": v.source,
        "source_label": SOURCE_LABELS.get(v.source, v.source),
        "actor_id": str(v.actor_id) if v.actor_id else None,
        "actor_name": v.actor_name,
        "actor_role": roles.get(v.actor_id) if v.actor_id else None,
        "data": v.data,
        "changed_fields": v.changed_fields or [],
        "changed_labels": changed_labels(v.entity_type, v.changed_fields),
        "field_labels": labels,
        "hidden_fields": hidden,
        "note": v.note,
        "meta": v.meta or {},
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "summary": desc["summary"],
        "headline": desc["headline"],
        "is_current": is_current,
        "can_restore": bool(not is_current and _can_restore_type(user, v.entity_type)),
    }
    if include_changes:
        item["changes"] = diff_versions(prev.data if prev else None, v.data, v.entity_type) if prev else []
    return item


async def _items(session: AsyncSession, versions: list[RecordVersion], user: User, include_changes=True) -> list[dict]:
    roles = await _actor_roles(session, versions)
    latest = await _latest_map(session, versions)
    prev = await _previous_map(session, versions) if include_changes else {}
    return [
        version_item(v, roles=roles, latest=latest, previous=prev, user=user, include_changes=include_changes)
        for v in versions
    ]


def _check_entity_type(entity_type: str) -> None:
    if entity_type not in ENTITY_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown record type. Use one of: {', '.join(sorted(ENTITY_TYPES))}",
        )


# ═══════════════════════════════════════════════════════
#  History list / one version
# ═══════════════════════════════════════════════════════

@router.get("/api/cases/{case_id}/history")
async def list_history(
    case_id: uuid.UUID,
    request: Request,
    entity_type: Optional[str] = None,
    entity_id: Optional[uuid.UUID] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Versions (newest first), for one record or the whole case."""
    await verify_case_access(session, case_id, current_user)
    if entity_type:
        _check_entity_type(entity_type)
    stmt = select(RecordVersion).where(RecordVersion.case_id == case_id)
    count_stmt = select(func.count()).select_from(RecordVersion).where(RecordVersion.case_id == case_id)
    if entity_type:
        stmt = stmt.where(RecordVersion.entity_type == entity_type)
        count_stmt = count_stmt.where(RecordVersion.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(RecordVersion.entity_id == entity_id)
        count_stmt = count_stmt.where(RecordVersion.entity_id == entity_id)
    total = (await session.execute(count_stmt)).scalar_one()
    stmt = (
        stmt.order_by(RecordVersion.created_at.desc(), RecordVersion.entity_id, RecordVersion.version.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    items = await _items(session, rows, current_user)

    if await log_view_once(
        session,
        user_id=current_user.id,
        action="history_viewed",
        case_id=case_id,
        entity_id=entity_id or case_id,
        details={"entity_type": entity_type},
        request=request,
    ):
        await session.commit()
    return {"versions": items, "total": total, "limit": limit, "offset": offset}


@router.get("/api/cases/{case_id}/history/{entity_type}/{entity_id}/{version}")
async def get_version(
    case_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    version: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """One version plus the version before it, for side-by-side comparison."""
    await verify_case_access(session, case_id, current_user)
    _check_entity_type(entity_type)
    res = await session.execute(
        select(RecordVersion).where(
            RecordVersion.case_id == case_id,
            RecordVersion.entity_type == entity_type,
            RecordVersion.entity_id == entity_id,
            RecordVersion.version.in_([version, version - 1]),
        )
    )
    rows = {r.version: r for r in res.scalars().all()}
    target = rows.get(version)
    if target is None:
        raise HTTPException(status_code=404, detail="That version was not found")
    prev = rows.get(version - 1) if version > 1 else None
    ordered = [target] + ([prev] if prev else [])
    items = await _items(session, ordered, current_user)
    return {"version": items[0], "previous": items[1] if prev else None}


# ═══════════════════════════════════════════════════════
#  Restore
# ═══════════════════════════════════════════════════════

class RestoreOutcome:
    def __init__(self, record: Any, version_row: RecordVersion, serialized: dict, message: str, details: dict):
        self.record = record
        self.version_row = version_row
        self.serialized = serialized
        self.message = message
        self.details = details


Restorer = Callable[..., Awaitable[RestoreOutcome]]
RESTORERS: dict[str, Restorer] = {}


def register_restorer(entity_type: str, handler: Restorer) -> None:
    """Other routers can plug in restore support for their own record types."""
    RESTORERS[entity_type] = handler


def _combine_notes(user_note: Optional[str], system_note: Optional[str]) -> Optional[str]:
    parts = [p.strip() for p in (user_note, system_note) if p and p.strip()]
    return "; ".join(parts) or None


async def _restore_fact(session, case, entity_id, target, user, note) -> RestoreOutcome:
    from routers.facts import can_edit_fact, demote_events, serialize_fact_one

    data = target.data or {}
    res = await session.execute(select(CaseFact).where(CaseFact.id == entity_id, CaseFact.case_id == case.id))
    fact = res.scalar_one_or_none()
    recreated = False
    if fact is None:
        latest = (
            await session.execute(
                select(RecordVersion)
                .where(RecordVersion.entity_type == "fact", RecordVersion.entity_id == entity_id)
                .order_by(RecordVersion.version.desc())
                .limit(1)
            )
        ).scalars().first()
        if latest is None or latest.action != "deleted":
            raise HTTPException(status_code=404, detail="This fact no longer exists")
        fact = CaseFact(
            id=entity_id,
            case_id=case.id,
            brief_id=uuid.UUID(data["brief_id"]) if data.get("brief_id") else None,
            consultation_id=uuid.UUID(data["consultation_id"]) if data.get("consultation_id") else None,
            category=FactCategory(data.get("category", "fact")),
            statement=data.get("statement") or "",
            source_segment_id=data.get("source_segment_id"),
            start_time=data.get("start_time"),
            end_time=data.get("end_time"),
            source_basis=data.get("source_basis") or "explicitly_mentioned",
            needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        if fact.brief_id:
            exists_brief = await session.execute(select(Brief.id).where(Brief.id == fact.brief_id))
            if exists_brief.first() is None:
                fact.brief_id = None
        session.add(fact)
        await session.flush()
        recreated = True
        before = None
    else:
        if not can_edit_fact(user, fact):
            raise HTTPException(
                status_code=403,
                detail="Verified facts can only be restored by an advocate.",
            )
        before = snapshot(fact, FACT_FIELDS)

    old_statement = fact.statement
    new_statement = (data.get("statement") or "").strip()
    new_category = FactCategory(data.get("category", fact.category.value))
    wording_changed = recreated or new_statement != fact.statement or new_category != fact.category
    target_status = data.get("verification_status", "unverified")
    current_status = fact.verification_status

    if not recreated and not wording_changed and target_status == current_status.value:
        raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")

    fact.statement = new_statement or fact.statement
    fact.category = new_category
    if wording_changed or target_status == "verified":
        new_status = VerificationStatus.UNVERIFIED
    else:
        new_status = VerificationStatus(target_status)
    status_reset = (not recreated) and current_status == VerificationStatus.VERIFIED and new_status != current_status
    if new_status == VerificationStatus.REJECTED:
        fact.verified_by, fact.verified_at = user.id, datetime.now(timezone.utc)
    else:
        fact.verified_by, fact.verified_at = None, None
    fact.verification_status = new_status
    if current_status == VerificationStatus.VERIFIED and new_status != VerificationStatus.VERIFIED:
        await demote_events(session, fact, old_statement)

    reason = None
    if status_reset or (target_status == "verified" and new_status == VerificationStatus.UNVERIFIED):
        reason = f"Restored to version {target.version}; the fact needs verification again."
    elif recreated:
        reason = f"Brought back from version {target.version} after it was removed."
    meta = {"restored_from_version": target.version}
    if status_reset or reason:
        meta["status_reset"] = bool(status_reset)
        meta["status_reset_reason"] = reason
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="fact",
        entity_id=fact.id,
        data=snapshot(fact, FACT_FIELDS),
        previous=before,
        action="restored",
        actor=user,
        source="restore",
        note=_combine_notes(note, reason),
        meta=meta,
        skip_if_unchanged=False,
    )
    await session.flush()
    serialized = await serialize_fact_one(session, fact)
    msg = (
        f"Restored version {target.version}. The fact needs verification again."
        if status_reset
        else f"Restored version {target.version}."
    )
    return RestoreOutcome(fact, row, serialized, msg, {"status_reset": status_reset, "recreated": recreated})


async def _restore_task(session, case, entity_id, target, user, note) -> RestoreOutcome:
    from routers.tasks import serialize_tasks

    data = target.data or {}
    res = await session.execute(select(Task).where(Task.id == entity_id, Task.case_id == case.id))
    task = res.scalar_one_or_none()
    recreated = False
    if task is None:
        latest = (
            await session.execute(
                select(RecordVersion)
                .where(RecordVersion.entity_type == "task", RecordVersion.entity_id == entity_id)
                .order_by(RecordVersion.version.desc())
                .limit(1)
            )
        ).scalars().first()
        if latest is None or latest.action != "deleted":
            raise HTTPException(status_code=404, detail="This task no longer exists")
        task = Task(id=entity_id, case_id=case.id, title=data.get("title") or "Task")
        session.add(task)
        recreated = True
        before = None
    else:
        before = snapshot(task, TASK_FIELDS)

    def _d(v):
        return date.fromisoformat(v) if v else None

    task.title = data.get("title") or task.title
    task.description = data.get("description")
    task.due_date = _d(data.get("due_date"))
    task.priority = TaskPriority(data.get("priority", "medium"))
    task.status = TaskStatus(data.get("status", "pending"))
    task.ai_confirmed = bool(data.get("ai_confirmed", True))
    if data.get("assigned_to"):
        task.assigned_to = uuid.UUID(data["assigned_to"])
    else:
        task.assigned_to = None
    if recreated:
        from models import TaskSource

        task.source = TaskSource(data.get("source", "manual"))
    await session.flush()
    if before is not None and snapshot(task, TASK_FIELDS) == before:
        raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="task",
        entity_id=task.id,
        data=snapshot(task, TASK_FIELDS),
        previous=before,
        action="restored",
        actor=user,
        source="restore",
        note=note,
        meta={"restored_from_version": target.version},
        skip_if_unchanged=False,
    )
    await session.refresh(task)
    return RestoreOutcome(
        task, row, (await serialize_tasks(session, [task]))[0], f"Restored version {target.version}.", {"recreated": recreated}
    )


async def _load_brief(session, case, entity_id) -> Brief:
    res = await session.execute(select(Brief).where(Brief.id == entity_id, Brief.case_id == case.id))
    brief = res.scalar_one_or_none()
    if brief is None:
        raise HTTPException(status_code=404, detail="Summary not found")
    return brief


async def _restore_summary(session, case, entity_id, target, user, note) -> RestoreOutcome:
    from routers.consultations import _serialize_brief_summary

    brief = await _load_brief(session, case, entity_id)
    data = target.data or {}
    new_text = (data.get("summary") or "").strip()
    if not new_text:
        raise HTTPException(status_code=400, detail="That version has no text to restore")
    if new_text == brief.summary:
        raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
    before = snapshot(brief, SUMMARY_FIELDS)
    status_reset = brief.summary_status == "confirmed"
    brief.summary = new_text
    if status_reset:
        brief.summary_status = "draft"
        brief.confirmed_at = None
    snap = dict(brief.structured_snapshot or {})
    sections = dict(snap.get("summary_sections") or {})
    if sections:
        sections["narrative_summary"] = new_text
        snap["summary_sections"] = sections
        brief.structured_snapshot = snap
    reason = (
        f"Restored to version {target.version}; the summary needs to be confirmed again."
        if status_reset
        else None
    )
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="consultation_summary",
        entity_id=brief.id,
        data=snapshot(brief, SUMMARY_FIELDS),
        previous=before,
        action="restored",
        actor=user,
        source="restore",
        note=_combine_notes(note, reason),
        meta={"restored_from_version": target.version, "status_reset": status_reset, "status_reset_reason": reason},
        skip_if_unchanged=False,
    )
    await session.flush()
    msg = f"Restored version {target.version}." + (" Confirm the summary again to refresh the facts." if status_reset else "")
    return RestoreOutcome(brief, row, _serialize_brief_summary(brief), msg, {"status_reset": status_reset})


async def _restore_snapshot(session, case, entity_id, target, user, note) -> RestoreOutcome:
    from routers.consultations import _serialize_brief_summary

    if not can(user, "confirm_summaries"):
        raise HTTPException(status_code=403, detail="Your role can't restore the case snapshot. Ask an advocate.")
    brief = await _load_brief(session, case, entity_id)
    data = target.data or {}
    if not data or not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="That version has nothing to restore")
    current = (brief.structured_snapshot or {}).get("snapshot")
    if current == data:
        raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
    snap = dict(brief.structured_snapshot or {})
    snap["snapshot"] = data
    brief.structured_snapshot = snap
    if "parties_involved" in data:
        brief.parties = data["parties_involved"]
    if "missing_information" in data:
        brief.missing_information = data["missing_information"]
    if "follow_up_questions" in data:
        brief.follow_up_questions = data["follow_up_questions"]
    if "suggested_tasks" in data:
        brief.suggested_tasks = data["suggested_tasks"]
    if "important_evidence_and_documents" in data:
        from services.missing_documents import COLLECTED_KEY, still_missing

        brief.missing_documents = still_missing(data["important_evidence_and_documents"], data.get(COLLECTED_KEY))
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="snapshot",
        entity_id=brief.id,
        data=data,
        previous=current,
        action="restored",
        actor=user,
        source="restore",
        note=note,
        meta={"restored_from_version": target.version},
        skip_if_unchanged=False,
    )
    await session.flush()
    return RestoreOutcome(brief, row, _serialize_brief_summary(brief), f"Restored version {target.version}.", {})


async def _restore_segment(session, case, entity_id, target, user, note) -> RestoreOutcome:
    from providers.llm import get_llm_provider
    from routers.consultations import _serialize_segment

    res = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(TranscriptSegment.id == entity_id, Consultation.case_id == case.id)
    )
    seg = res.scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=404, detail="Transcript line not found")
    data = target.data or {}
    new_edit = data.get("edited_text") or None
    if (seg.edited_text or None) == new_edit:
        raise HTTPException(status_code=409, detail="This is already the current version. Nothing to restore.")
    before = snapshot(seg, SEGMENT_FIELDS)
    seg.edited_text = new_edit
    try:
        llm = get_llm_provider()
        text = seg.edited_text or seg.translated_text or seg.original_text
        if "[OFF THE RECORD" not in (seg.original_text or "").upper():
            seg.embedding = await llm.embed_text(text)
    except Exception:
        pass
    row = await record_version(
        session,
        case_id=case.id,
        entity_type="transcript_segment",
        entity_id=seg.id,
        data=snapshot(seg, SEGMENT_FIELDS),
        previous=before,
        action="restored",
        actor=user,
        source="restore",
        note=note,
        meta={"restored_from_version": target.version},
        skip_if_unchanged=False,
    )
    await session.flush()
    return RestoreOutcome(seg, row, _serialize_segment(seg), f"Restored version {target.version}.", {})


RESTORERS.update(
    {
        "fact": _restore_fact,
        "task": _restore_task,
        "consultation_summary": _restore_summary,
        "snapshot": _restore_snapshot,
        "transcript_segment": _restore_segment,
    }
)


@router.post("/api/cases/{case_id}/history/{entity_type}/{entity_id}/restore")
async def restore_version(
    case_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    payload: RestoreRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Restore an earlier version. A new "restored" version is written on top; nothing is erased.

    Whoever can edit the record can restore it. A verified fact restored to different wording goes back to
    "unverified" (an advocate must verify it again) and the reason is written into the history.
    """
    case = await verify_case_access(session, case_id, current_user)
    _check_entity_type(entity_type)
    handler = RESTORERS.get(entity_type)
    if handler is None:
        raise HTTPException(
            status_code=400,
            detail="Earlier versions of this kind of record can't be restored from here yet.",
        )
    res = await session.execute(
        select(RecordVersion).where(
            RecordVersion.case_id == case_id,
            RecordVersion.entity_type == entity_type,
            RecordVersion.entity_id == entity_id,
            RecordVersion.version == payload.version,
        )
    )
    target = res.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="That version was not found")

    outcome = await handler(session, case, entity_id, target, current_user, (payload.note or "").strip() or None)
    await log_event(
        session,
        user_id=current_user.id,
        action="record_restored",
        case_id=case_id,
        details={
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "entity_label": ENTITY_LABELS.get(entity_type, entity_type).lower(),
            "restored_version": payload.version,
            "new_version": outcome.version_row.version if outcome.version_row else None,
            **outcome.details,
        },
        request=request,
    )
    await session.commit()
    items = await _items(session, [outcome.version_row], current_user)
    return {
        "restored": items[0],
        "record": outcome.serialized,
        "message": outcome.message,
        "status_reset": bool(outcome.details.get("status_reset")),
    }


# ═══════════════════════════════════════════════════════
#  Activity feed (versions + audit events)
# ═══════════════════════════════════════════════════════

def _encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{row_id}".encode()).decode()


def _decode_cursor(cursor: Optional[str]) -> Optional[tuple[datetime, uuid.UUID]]:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        ts, rid = raw.split("|", 1)
        return datetime.fromisoformat(ts), uuid.UUID(rid)
    except Exception:
        raise HTTPException(status_code=400, detail="That page marker is not valid. Reload the activity list.")


def parse_bound(value: Optional[str], *, end: bool) -> Optional[datetime]:
    """'2026-12-03' = that IST day (start, or end of day when end=True); full timestamps are used as given."""
    if not value:
        return None
    try:
        if len(value) <= 10:
            d = date.fromisoformat(value)
            start, stop = dates_svc.ist_day_bounds_utc(d)
            return stop if end else start
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must look like 2026-12-03 (or a full date and time).")


def _entity_action_filter(entity_type: str):
    return audit_entity_filter(entity_type)


def _actor_filter(actor: str, *, audit: bool):
    try:
        uid = uuid.UUID(actor)
        return (AuditLog.user_id == uid) if audit else (RecordVersion.actor_id == uid)
    except ValueError:
        like = f"%{actor.strip()}%"
        if audit:
            return AuditLog.user_id.in_(select(User.id).where(User.full_name.ilike(like)))
        return RecordVersion.actor_name.ilike(like)


def _csv_cell(value: Any) -> str:
    text_value = "" if value is None else str(value)
    # Spreadsheet programs run text that starts with = + - @ as a formula; keep it as plain text.
    return "'" + text_value if text_value[:1] in {"=", "+", "-", "@", "\t", "\r"} else text_value


async def _activity_page(
    session: AsyncSession,
    case: Case,
    *,
    actor: Optional[str],
    entity_type: Optional[str],
    action: Optional[str],
    t_from: Optional[datetime],
    t_to: Optional[datetime],
    q: Optional[str],
    include_views: bool,
    after: Optional[tuple[datetime, uuid.UUID]],
    limit: int,
    with_changes: bool = False,
) -> tuple[list[dict], bool, Optional[str]]:
    """One page of the merged feed: (items, has_more, next_cursor)."""
    case_id = case.id

    # ---- version rows ---------------------------------------------------------------
    vq = select(RecordVersion).where(
        RecordVersion.case_id == case_id,
        func.coalesce(RecordVersion.meta["bulk"].as_string(), "false") != "true",
        func.coalesce(RecordVersion.meta["baseline"].as_string(), "false") != "true",
    )
    if entity_type:
        vq = vq.where(RecordVersion.entity_type == entity_type)
    if action:
        vq = vq.where(RecordVersion.action == action)
    if actor:
        vq = vq.where(_actor_filter(actor, audit=False))
    if t_from:
        vq = vq.where(RecordVersion.created_at >= t_from)
    if t_to:
        vq = vq.where(RecordVersion.created_at < t_to)
    if q:
        like = f"%{q.strip()}%"
        vq = vq.where(
            or_(
                RecordVersion.actor_name.ilike(like),
                RecordVersion.note.ilike(like),
                cast(RecordVersion.data, Text).ilike(like),
            )
        )
    if after:
        vq = vq.where(
            or_(
                RecordVersion.created_at < after[0],
                and_(RecordVersion.created_at == after[0], RecordVersion.id < after[1]),
            )
        )
    vq = vq.order_by(RecordVersion.created_at.desc(), RecordVersion.id.desc()).limit(limit + 1)
    version_rows = list((await session.execute(vq)).scalars().all())

    # ---- audit rows -----------------------------------------------------------------
    covered = exists().where(
        RecordVersion.case_id == AuditLog.case_id,
        RecordVersion.created_at == AuditLog.created_at,
    )
    aq = select(AuditLog).where(
        AuditLog.case_id == case_id,
        or_(~covered, AuditLog.action == "facts_bulk_verified"),
    )
    if not include_views:
        aq = aq.where(AuditLog.action.notin_(ACCESS_ACTIONS))
    if entity_type:
        aq = aq.where(_entity_action_filter(entity_type))
    if action:
        aq = aq.where(audit_action_filter(action))
    if actor:
        aq = aq.where(_actor_filter(actor, audit=True))
    if t_from:
        aq = aq.where(AuditLog.created_at >= t_from)
    if t_to:
        aq = aq.where(AuditLog.created_at < t_to)
    if q:
        like = f"%{q.strip()}%"
        aq = aq.where(or_(AuditLog.action.ilike(like), cast(AuditLog.details, Text).ilike(like)))
    if after:
        aq = aq.where(
            or_(
                AuditLog.created_at < after[0],
                and_(AuditLog.created_at == after[0], AuditLog.id < after[1]),
            )
        )
    aq = aq.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)
    audit_rows = list((await session.execute(aq)).scalars().all())

    # ---- merge ----------------------------------------------------------------------
    merged: list[tuple[datetime, str, str, Any]] = []
    for v in version_rows:
        merged.append((v.created_at, str(v.id), "version", v))
    for a in audit_rows:
        merged.append((a.created_at, str(a.id), "audit", a))
    merged.sort(key=lambda t: (t[0], t[1]), reverse=True)
    has_more = len(merged) > limit
    page = merged[:limit]

    user_ids = {r.actor_id for _, _, k, r in page if k == "version" and r.actor_id} | {
        r.user_id for _, _, k, r in page if k == "audit"
    }
    users: dict[uuid.UUID, tuple[str, str]] = {}
    if user_ids:
        ures = await session.execute(select(User.id, User.full_name, User.role).where(User.id.in_(user_ids)))
        users = {uid: (nm, getattr(rl, "value", rl)) for uid, nm, rl in ures.all()}

    previous: dict = {}
    if with_changes:
        previous = await _previous_map(session, [r for _, _, k, r in page if k == "version"])

    items = []
    for created_at, _rid, kind, row in page:
        if kind == "version":
            desc = describe_version(row)
            nm = row.actor_name or (users.get(row.actor_id, (None, None))[0] if row.actor_id else None)
            item = {
                "id": str(row.id),
                "kind": "version",
                "at": row.created_at.isoformat(),
                "actor_id": str(row.actor_id) if row.actor_id else None,
                "actor_name": nm or ("CaseSaathi" if row.source == "ai" else None),
                "actor_role": users.get(row.actor_id, (None, None))[1] if row.actor_id else None,
                "entity_type": row.entity_type,
                "entity_id": str(row.entity_id),
                "entity_label": entity_label(row.entity_type, row.data),
                "action": row.action,
                "action_kind": row.action,
                "action_label": ACTIVITY_ACTIONS.get(row.action, row.action.replace("_", " ").capitalize()),
                "source": row.source,
                "source_label": SOURCE_LABELS.get(row.source, row.source),
                "version": row.version,
                "note": row.note,
                "summary": desc["summary"],
                "headline": desc["headline"],
                "changed_labels": changed_labels(row.entity_type, row.changed_fields),
                "case_id": str(case_id),
            }
            if with_changes:
                prev = previous.get((row.entity_type, row.entity_id, row.version))
                item["changes"] = diff_versions(prev.data if prev else None, row.data, row.entity_type) if prev else []
            items.append(item)
        else:
            nm, role = users.get(row.user_id, (None, None))
            details = row.details or {}
            items.append(
                {
                    "id": str(row.id),
                    "kind": "audit",
                    "at": row.created_at.isoformat(),
                    "actor_id": str(row.user_id),
                    "actor_name": nm,
                    "actor_role": role,
                    "entity_type": audit_entity_type(row.action, details),
                    "entity_id": audit_entity_id(details),
                    "entity_label": None,
                    "action": row.action,
                    "action_kind": audit_action_kind(row.action),
                    "action_label": action_label(row.action),
                    "source": None,
                    "source_label": None,
                    "version": None,
                    "note": (details.get("reason") or None),
                    "summary": describe_audit(row.action, details, nm, case.case_number),
                    "headline": None,
                    "changed_labels": [],
                    "case_id": str(case_id),
                }
            )
    next_cursor = _encode_cursor(page[-1][0], uuid.UUID(page[-1][1])) if has_more and page else None
    return items, has_more, next_cursor


def _check_activity_filters(entity_type: Optional[str]) -> None:
    if entity_type:
        _check_entity_type(entity_type)


@router.get("/api/activity/options")
async def activity_filter_options(current_user: User = Depends(get_current_user)):
    """The words the Activity and Audit filters accept: record types and kinds of change, with plain labels."""
    return {
        "entity_types": [
            {"value": key, "label": label}
            for key, label in ENTITY_LABELS.items()
            if key in ENTITY_TYPES
        ],
        "actions": [{"value": key, "label": label} for key, label in ACTIVITY_ACTIONS.items()],
    }


@router.get("/api/cases/{case_id}/activity")
async def case_activity(
    case_id: uuid.UUID,
    actor: Optional[str] = Query(default=None, description="Person (name or id)"),
    entity_type: Optional[str] = None,
    action: Optional[str] = Query(
        default=None,
        description="A kind of change (edited, created, verified, restored, deleted ...) or one exact audit action key",
    ),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200),
    include_views: bool = False,
    cursor: Optional[str] = None,
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The case's Activity log: every change and key event, newest first, in plain language.

    Changes made together (e.g. "verify all") appear as one line. Reading events (opened, downloaded) are
    left out unless include_views=true; they remain in the Audit trail. The `action` filter takes the plain
    kinds listed by GET /api/activity/options and applies to every row, versioned or not.
    """
    case = await verify_case_access(session, case_id, current_user)
    _check_activity_filters(entity_type)
    items, _more, next_cursor = await _activity_page(
        session,
        case,
        actor=actor,
        entity_type=entity_type,
        action=action,
        t_from=parse_bound(date_from, end=False),
        t_to=parse_bound(date_to, end=True),
        q=q,
        include_views=include_views,
        after=_decode_cursor(cursor),
        limit=limit,
    )
    return {"items": items, "next_cursor": next_cursor}


ACTIVITY_EXPORT_MAX = 5000


@router.get("/api/cases/{case_id}/activity/export.csv")
async def export_case_activity_csv(
    case_id: uuid.UUID,
    request: Request,
    actor: Optional[str] = None,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200),
    include_views: bool = False,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The Activity feed as a spreadsheet, with the same filters. Includes what each change replaced."""
    import csv
    import io

    from fastapi.responses import Response

    case = await verify_case_access(session, case_id, current_user)
    _check_activity_filters(entity_type)
    t_from = parse_bound(date_from, end=False)
    t_to = parse_bound(date_to, end=True)
    rows: list[dict] = []
    after = None
    while len(rows) < ACTIVITY_EXPORT_MAX:
        items, has_more, nxt = await _activity_page(
            session, case, actor=actor, entity_type=entity_type, action=action, t_from=t_from, t_to=t_to,
            q=q, include_views=include_views, after=after, limit=200, with_changes=True,
        )
        rows.extend(items)
        if not has_more or not nxt:
            break
        after = _decode_cursor(nxt)
    rows = rows[:ACTIVITY_EXPORT_MAX]

    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(["Time (IST)", "Person", "Role", "Record type", "Record", "What happened", "How", "Why", "Version", "Before and after"])
    for it in rows:
        at = datetime.fromisoformat(it["at"])
        changes = it.get("changes") or []
        before_after = " | ".join(
            f"{c['label']}: {_short(c.get('before'))} -> {_short(c.get('after'))}" for c in changes
        )
        w.writerow(
            [
                _csv_cell(dates_svc.format_ist(at, "%Y-%m-%d %H:%M:%S")),
                _csv_cell(it.get("actor_name") or ""),
                _csv_cell((it.get("actor_role") or "").replace("_", " ")),
                _csv_cell(ENTITY_LABELS.get(it.get("entity_type") or "", it.get("entity_type") or "")),
                _csv_cell(it.get("entity_label") or ""),
                _csv_cell(it.get("summary") or ""),
                _csv_cell(it.get("source_label") or ""),
                _csv_cell(it.get("note") or ""),
                it.get("version") or "",
                _csv_cell(before_after),
            ]
        )
    if await log_view_once(
        session, user_id=current_user.id, action="audit_exported", case_id=case_id, entity_id=f"{case_id}:activity",
        details={"rows": len(rows), "kind": "activity"}, request=request,
    ):
        await session.commit()
    name = f"activity_{case.case_number.replace('/', '-')}_{dates_svc.today_ist().isoformat()}.csv"
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


def _short(value: Any, limit: int = 400) -> str:
    text_value = "" if value is None else (value if isinstance(value, str) else str(value))
    text_value = " ".join(text_value.split())
    return text_value if len(text_value) <= limit else text_value[: limit - 1] + "…"
