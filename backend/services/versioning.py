"""
Version history for user-editable case records.

Every write path that changes a fact, summary, snapshot, draft, handover, client
update, task, hearing, case details or transcript segment calls
`record_version(...)` in the same transaction as the change. The caller commits.

    from services.versioning import record_version, snapshot

    before = snapshot(fact, FACT_FIELDS)
    fact.statement = new_text
    await record_version(
        session, case_id=fact.case_id, entity_type="fact", entity_id=fact.id,
        data=snapshot(fact, FACT_FIELDS), previous=before,
        action="edited", source="voice", actor=current_user,
    )

If the record has no history yet (seeded data, or created before versioning
existed), passing `previous` first writes that state as version 1 ("created"), so
the original wording is never lost.

Version rows are append-only. The only way they disappear is the permanent
deletion of the whole case (the database cascades), which writes an audit row first.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models import RecordVersion

ENTITY_TYPES = {
    "fact",
    "consultation_summary",
    "snapshot",
    "transcript_segment",
    "legal_doc",
    "handover",
    "client_update",
    "task",
    "hearing",
    "case",
    "document",
    "timeline_event",
    "template",
}

ACTIONS = {
    "created",
    "edited",
    "verified",
    "rejected",
    "approved",
    "confirmed",
    "reopened",
    "released",
    "acknowledged",
    "finalized",
    "status_changed",
    "regenerated",
    "translated",
    "restored",
    "deleted",
}

SOURCES = {"manual", "voice", "ai", "selection_edit", "restore", "system", "import"}

# Fields snapshotted per entity type (user-facing state only; no embeddings or blobs).
FACT_FIELDS = [
    "statement",
    "category",
    "confidence",
    "source_basis",
    "needs_verification",
    "verification_status",
    "source_segment_id",
    "start_time",
    "end_time",
    "brief_id",
    "consultation_id",
]
TASK_FIELDS = ["title", "description", "due_date", "priority", "status", "assigned_to", "source", "ai_confirmed"]
HANDOVER_FIELDS = ["senior_instructions", "status", "junior_id"]
CLIENT_UPDATE_FIELDS = ["content", "language", "status"]
LEGAL_DOC_FIELDS = ["title", "content", "doc_type", "status", "missing_placeholders"]
CASE_FIELDS = ["title", "case_number", "court", "case_type", "judge", "language", "status", "next_hearing_date"]
SUMMARY_FIELDS = ["summary", "summary_status"]
SEGMENT_FIELDS = ["source_segment_id", "speaker", "language", "original_text", "translated_text", "edited_text"]


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)


def snapshot(obj: Any, fields: Iterable[str]) -> dict:
    """JSON-safe dict of the given attributes (missing attributes are skipped)."""
    out: dict[str, Any] = {}
    for name in fields:
        if hasattr(obj, name):
            out[name] = _jsonable(getattr(obj, name))
    return out


def changed_keys(before: Optional[dict], after: dict) -> list[str]:
    if not before:
        return sorted(after.keys())
    keys = set(before) | set(after)
    return sorted(k for k in keys if _jsonable(before.get(k)) != _jsonable(after.get(k)))


async def _latest(session: AsyncSession, entity_type: str, entity_id: uuid.UUID) -> Optional[RecordVersion]:
    res = await session.execute(
        select(RecordVersion)
        .where(RecordVersion.entity_type == entity_type, RecordVersion.entity_id == entity_id)
        .order_by(RecordVersion.version.desc())
        .limit(1)
    )
    return res.scalars().first()


def _actor_fields(actor: Any) -> tuple[Optional[uuid.UUID], Optional[str]]:
    if actor is None:
        return None, None
    return getattr(actor, "id", None), getattr(actor, "full_name", None)


async def lock_entity(session: AsyncSession, entity_type: str, entity_id: uuid.UUID) -> None:
    """Serialise concurrent writers of one record's history (released at commit/rollback)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"rv:{entity_type}:{entity_id}"},
    )


async def record_version(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    data: dict,
    action: str,
    actor: Any = None,
    source: str = "manual",
    note: Optional[str] = None,
    previous: Optional[dict] = None,
    baseline_source: str = "system",
    baseline_actor: Any = None,
    skip_if_unchanged: bool = True,
    meta: Optional[dict] = None,
    created_at: Optional[datetime] = None,
) -> Optional[RecordVersion]:
    """Append a version. Returns the new row, or None when nothing changed.

    - `data`: state after the change (use snapshot()).
    - `previous`: state before the change; used to write a baseline version when
      the record has no history yet and to compute changed_fields.
    - `note`: why: the instruction used for an AI rewrite, a rejection reason, etc.
    - `meta`: extra context for the history screen (consultation date, restored version, ...).
    - `created_at`: only for seeding / importing historical changes.
    """
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"unknown entity_type {entity_type!r}")
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")

    await lock_entity(session, entity_type, entity_id)

    data = _jsonable(data)
    latest = await _latest(session, entity_type, entity_id)
    next_version = (latest.version + 1) if latest else 1

    if latest is None and previous is not None and action != "created":
        b_id, b_name = _actor_fields(baseline_actor)
        session.add(
            RecordVersion(
                case_id=case_id,
                entity_type=entity_type,
                entity_id=entity_id,
                version=1,
                action="created",
                source=baseline_source,
                actor_id=b_id,
                actor_name=b_name,
                data=_jsonable(previous),
                changed_fields=None,
                note=None,
                meta={"baseline": True},
            )
        )
        next_version = 2
        compare_to: Optional[dict] = _jsonable(previous)
    else:
        compare_to = _jsonable(previous) if previous is not None else (latest.data if latest else None)

    changed = changed_keys(compare_to, data) if compare_to is not None else sorted(data.keys())
    if skip_if_unchanged and compare_to is not None and not changed and action == "edited":
        return None

    a_id, a_name = _actor_fields(actor)
    row = RecordVersion(
        case_id=case_id,
        entity_type=entity_type,
        entity_id=entity_id,
        version=next_version,
        action=action,
        source=source,
        actor_id=a_id,
        actor_name=a_name,
        data=data,
        changed_fields=changed or None,
        note=(note or None),
        meta=_jsonable(meta) if meta else None,
    )
    if created_at is not None:
        row.created_at = created_at
    session.add(row)
    await session.flush()
    return row


async def list_versions(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    entity_type: Optional[str] = None,
    entity_id: Optional[uuid.UUID] = None,
    limit: int = 200,
) -> list[RecordVersion]:
    """Versions for one record (newest first), or the whole case's change log."""
    stmt = select(RecordVersion).where(RecordVersion.case_id == case_id)
    if entity_type:
        stmt = stmt.where(RecordVersion.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(RecordVersion.entity_id == entity_id)
    stmt = stmt.order_by(RecordVersion.created_at.desc(), RecordVersion.version.desc()).limit(limit)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def version_count(session: AsyncSession, entity_type: str, entity_ids: list[uuid.UUID]) -> dict[str, int]:
    """Map entity_id -> number of versions (for "Edited · 3 versions" badges)."""
    if not entity_ids:
        return {}
    res = await session.execute(
        select(RecordVersion.entity_id, func.count())
        .where(RecordVersion.entity_type == entity_type, RecordVersion.entity_id.in_(entity_ids))
        .group_by(RecordVersion.entity_id)
    )
    return {str(eid): int(n) for eid, n in res.all()}


async def history_badges(
    session: AsyncSession, entity_type: str, entity_ids: list[uuid.UUID]
) -> dict[str, dict]:
    """Per-record summary for list screens: "Edited by X · 2h ago · 3 versions".

    Records with no stored history map to nothing; callers should treat that as
    version_count = 1, never changed.
    """
    if not entity_ids:
        return {}
    res = await session.execute(
        select(RecordVersion)
        .where(RecordVersion.entity_type == entity_type, RecordVersion.entity_id.in_(entity_ids))
        .order_by(RecordVersion.entity_id, RecordVersion.version.desc())
    )
    out: dict[str, dict] = {}
    for v in res.scalars().all():
        key = str(v.entity_id)
        entry = out.get(key)
        if entry is None:
            out[key] = {
                "version_count": v.version,
                "last_changed_by": v.actor_name,
                "last_changed_by_id": str(v.actor_id) if v.actor_id else None,
                "last_changed_at": v.created_at.isoformat() if v.created_at else None,
                "last_action": v.action,
                "last_change_source": v.source,
                "edited": v.action in {"edited", "restored", "regenerated", "translated"},
                "original": None,
            }
            entry = out[key]
        else:
            if v.action in {"edited", "restored", "regenerated", "translated"}:
                entry["edited"] = True
        if v.version == 1:
            entry["original"] = v.data
    return out


def empty_badge() -> dict:
    return {
        "version_count": 1,
        "last_changed_by": None,
        "last_changed_by_id": None,
        "last_changed_at": None,
        "last_action": None,
        "last_change_source": None,
        "edited": False,
        "original": None,
    }


def serialize_version(v: RecordVersion) -> dict:
    labels, hidden = field_meta(v.entity_type, list(v.changed_fields or []) + list((v.data or {}).keys()))
    return {
        "id": str(v.id),
        "case_id": str(v.case_id),
        "entity_type": v.entity_type,
        "entity_id": str(v.entity_id),
        "version": v.version,
        "action": v.action,
        "source": v.source,
        "actor_id": str(v.actor_id) if v.actor_id else None,
        "actor_name": v.actor_name,
        "data": v.data,
        "changed_fields": v.changed_fields or [],
        "changed_labels": changed_labels(v.entity_type, v.changed_fields),
        "field_labels": labels,
        "hidden_fields": hidden,
        "note": v.note,
        "meta": v.meta or {},
        "created_at": v.created_at.isoformat() if v.created_at else None,
    }


# ═══════════════════════════════════════════════════════
#  PLAIN-LANGUAGE DESCRIPTIONS
# ═══════════════════════════════════════════════════════

SOURCE_LABELS = {
    "manual": "Typed",
    "voice": "Dictated",
    "ai": "Suggested by CaseSaathi",
    "selection_edit": "Quick rewrite",
    "restore": "Restored",
    "system": "Automatic",
    "import": "Imported",
}

ENTITY_LABELS = {
    "fact": "Fact",
    "consultation_summary": "Consultation summary",
    "snapshot": "Case snapshot",
    "transcript_segment": "Transcript line",
    "legal_doc": "Draft document",
    "handover": "Handover",
    "client_update": "Client update",
    "task": "Task",
    "hearing": "Hearing",
    "case": "Case details",
    "document": "Document",
    "timeline_event": "Timeline event",
    "template": "Court format",
}

_FIELD_LABELS = {
    "statement": "statement",
    "category": "category",
    "confidence": "confidence",
    "source_basis": "source",
    "verification_status": "verification status",
    "title": "title",
    "description": "description",
    "due_date": "due date",
    "priority": "priority",
    "status": "status",
    "assigned_to": "assignee",
    "ai_confirmed": "confirmation",
    "summary": "summary",
    "summary_status": "status",
    "senior_instructions": "instructions",
    "junior_id": "recipient",
    "content": "text",
    "language": "language",
    "doc_type": "document type",
    "missing_placeholders": "open placeholders",
    "edited_text": "corrected text",
    "original_text": "original text",
    "translated_text": "translation",
    "court": "court",
    "judge": "judge",
    "case_type": "case type",
    "case_number": "case number",
    "next_hearing_date": "next hearing date",
}

# Internal or structural fields. They are stored (a restore needs them) but never named in a sentence,
# a label list or a field-by-field comparison, and the screen hides them generically via `hidden_fields`.
HIDDEN_FIELDS_ALL = {
    "needs_verification",
    "source_segment_id",
    "start_time",
    "end_time",
    "brief_id",
    "consultation_id",
    "speaker",
    "source",
    "confidence",
    "source_basis",
    "ir",
    "compiled",
    "embedding",
    "spec",
}
HIDDEN_FIELDS_BY_ENTITY = {
    "legal_doc": {"missing_placeholders"},  # follows from the text: filling a blank is an edit of the text
}

# Plain label for a field, per record type, where the generic word would be vague or technical.
ENTITY_FIELD_LABELS = {
    "legal_doc": {
        "title": "title",
        "content": "document text",
        "doc_type": "document type",
        "status": "status",
        "language": "language",
        "template_id": "court format",
    },
    "client_update": {"content": "message", "language": "language", "status": "status"},
    "handover": {
        "senior_instructions": "instructions",
        "junior_id": "recipient",
        "status": "status",
        "language": "language",
        "case_background": "case background",
    },
    "consultation_summary": {"summary": "summary", "summary_status": "status"},
    "transcript_segment": {
        "edited_text": "corrected text",
        "original_text": "recorded text",
        "translated_text": "translation",
        "language": "language",
    },
    "template": {"name": "name", "description": "description", "doc_type": "document type", "language": "language", "status": "review status"},
    "snapshot": {
        "case_title": "case title",
        "case_type": "case type",
        "current_case_status": "case stage",
        "parties_involved": "parties",
        "key_facts": "key facts",
        "main_allegations_and_claims": "claims and allegations",
        "important_evidence_and_documents": "evidence and documents",
        "important_dates_and_timeline": "dates",
        "key_legal_issues": "legal issues",
        "missing_information": "points still to confirm",
        "follow_up_questions": "questions for the client",
        "suggested_tasks": "suggested next steps",
        "documents_collected": "documents collected",
    },
}

# The word to use for the whole record when only internal fields changed ("edited the document").
_ENTITY_NOUN = {
    "fact": "fact",
    "task": "task",
    "consultation_summary": "summary",
    "snapshot": "case snapshot",
    "transcript_segment": "transcript line",
    "legal_doc": "document",
    "handover": "handover",
    "client_update": "update",
    "case": "case details",
    "hearing": "hearing",
    "document": "document",
    "timeline_event": "timeline event",
    "template": "court format",
}

_STATUS_WORDS = {
    "pending": "Pending",
    "in_progress": "In progress",
    "completed": "Completed",
    "draft": "Draft",
    "confirmed": "Confirmed",
    "finalized": "Finalized",
    "released": "Released",
    "acknowledged": "Acknowledged",
    "approved": "Approved",
    "sent": "Sent",
    "unverified": "Not yet verified",
    "verified": "Verified",
    "rejected": "Rejected",
}


def field_label(field: str, entity_type: Optional[str] = None) -> str:
    """Plain label for a field. Never returns a raw internal name for a hidden field's sibling."""
    if entity_type and field in ENTITY_FIELD_LABELS.get(entity_type, {}):
        return ENTITY_FIELD_LABELS[entity_type][field]
    return _FIELD_LABELS.get(field, field.replace("_", " "))


def hidden_fields_for(entity_type: Optional[str]) -> list[str]:
    return sorted(HIDDEN_FIELDS_ALL | HIDDEN_FIELDS_BY_ENTITY.get(entity_type or "", set()))


def is_hidden_field(field: str, entity_type: Optional[str] = None) -> bool:
    return field in HIDDEN_FIELDS_ALL or field in HIDDEN_FIELDS_BY_ENTITY.get(entity_type or "", set())


def field_meta(entity_type: Optional[str], fields: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """({field: plain label} for the visible fields given, [hidden field names for this record type])."""
    labels: dict[str, str] = {}
    for f in fields:
        if f and not is_hidden_field(f, entity_type) and f not in labels:
            labels[f] = field_label(f, entity_type)
    return labels, hidden_fields_for(entity_type)


def changed_labels(entity_type: Optional[str], changed: Optional[Iterable[str]]) -> list[str]:
    """Plain labels of the visible fields in `changed`, without repeats (["document text", "court format"])."""
    out: list[str] = []
    for c in changed or []:
        if is_hidden_field(c, entity_type):
            continue
        label = field_label(c, entity_type)
        if label not in out:
            out.append(label)
    return out


def _join(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def format_short_date(iso: Optional[str], today: Optional[date] = None) -> Optional[str]:
    """'2026-12-03' -> '3 Dec' (adds the year when it is not the current year)."""
    if not iso:
        return None
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return None
    today = today or date.today()
    base = f"{d.day} {d.strftime('%b')}"
    return base if d.year == today.year else f"{base} {d.year}"


def _fields_phrase(entity_type: str, changed: list[str]) -> str:
    labels = changed_labels(entity_type, changed)
    if not labels:
        return "the " + _ENTITY_NOUN.get(entity_type, "record")
    return "the " + _join(labels)


def _suffix(source: str) -> str:
    return {
        "manual": " · typed",
        "voice": " · dictated",
        "selection_edit": " · quick rewrite",
    }.get(source, "")


def entity_label(entity_type: str, data: Optional[dict]) -> str:
    """Short human label for the record a version belongs to."""
    data = data or {}
    if entity_type == "fact":
        text_ = str(data.get("statement") or "").strip()
        return (text_[:90] + "…") if len(text_) > 90 else text_ or "Fact"
    if entity_type == "task":
        return str(data.get("title") or "Task")
    if entity_type == "legal_doc":
        return str(data.get("title") or "Draft document")
    if entity_type == "transcript_segment":
        sid = data.get("source_segment_id")
        return f"Transcript line {sid}" if sid else "Transcript line"
    if entity_type == "consultation_summary":
        return "Consultation summary"
    if entity_type == "snapshot":
        return "Case snapshot"
    if entity_type == "handover":
        return "Handover instructions"
    if entity_type == "client_update":
        return "Client update"
    if entity_type == "case":
        return str(data.get("title") or "Case details")
    return ENTITY_LABELS.get(entity_type, entity_type.replace("_", " ").title())


def describe_change(
    *,
    entity_type: str,
    action: str,
    source: str,
    actor_name: Optional[str],
    changed_fields: Optional[list],
    note: Optional[str] = None,
    meta: Optional[dict] = None,
    version: Optional[int] = None,
    data: Optional[dict] = None,
    today: Optional[date] = None,
) -> dict:
    """Plain-English description of one change.

    Returns {"headline": "...", "summary": "..."}; the summary includes who did it
    ("Adv. Rahul Verma edited the statement · dictated"), the headline does not
    ("Edited the statement · dictated"). Never mentions models or AI jargon;
    "CaseSaathi" is the product name.
    """
    meta = meta or {}
    changed = list(changed_fields or [])
    who = actor_name or ("CaseSaathi" if source == "ai" else "Someone")
    noun = ENTITY_LABELS.get(entity_type, "record").lower()
    from_consult = format_short_date(meta.get("consultation_date"), today)
    consult_phrase = f"the consultation on {from_consult}" if from_consult else "the consultation"

    def passive(verb: str, extra: str = "") -> dict:
        return {"headline": f"{verb}{extra}", "summary": f"{verb} by {who}{extra}"}

    def active(phrase: str) -> dict:
        # phrase is a verb phrase starting lower case: "edited the statement · typed"
        return {"headline": phrase[:1].upper() + phrase[1:], "summary": f"{who} {phrase}"}

    if meta.get("baseline") or (action == "created" and source in {"system", "import"} and not actor_name):
        return {
            "headline": "Original version",
            "summary": "Original wording on file (before changes were tracked)",
        }

    if action == "created":
        if source == "ai":
            if entity_type == "consultation_summary":
                line = f"Draft written by CaseSaathi from {consult_phrase}"
            elif entity_type == "snapshot":
                line = "Case snapshot prepared by CaseSaathi from the confirmed summary"
            elif entity_type == "legal_doc":
                line = "Draft written by CaseSaathi from the verified case records"
            elif entity_type in {"handover", "client_update"}:
                line = f"{ENTITY_LABELS[entity_type]} drafted by CaseSaathi from the case records"
            else:
                line = f"Suggested by CaseSaathi from {consult_phrase}"
            return {"headline": line, "summary": line}
        verb = {
            "fact": "added this fact",
            "task": "created this task",
            "legal_doc": "created this draft",
            "handover": "created this handover",
            "client_update": "created this update",
            "hearing": "recorded this hearing",
            "timeline_event": "added this event",
            "case": "created this case",
        }.get(entity_type, f"created this {noun}")
        return active(verb + _suffix(source))

    if action == "verified":
        edited = "statement" in changed or "category" in changed
        if edited:
            return {
                "headline": "Edited and verified",
                "summary": f"Edited and verified by {who}",
            }
        if meta.get("bulk"):
            return {"headline": "Verified together with other facts", "summary": f"Verified by {who} · with other facts"}
        return passive("Verified")

    if action == "rejected":
        return passive("Rejected")

    if action == "reopened":
        return {
            "headline": "Sent back for verification",
            "summary": f"Sent back for verification by {who}",
        }

    if action == "confirmed":
        return passive("Confirmed")

    if action == "approved":
        return passive("Approved")

    if action == "released":
        return passive("Released")

    if action == "acknowledged":
        return passive("Acknowledged")

    if action == "finalized":
        return passive("Finalized")

    if action == "restored":
        ver = meta.get("restored_from_version")
        base = f"restored version {ver}" if ver else "restored an earlier version"
        extra = " · needs verification again" if meta.get("status_reset") else ""
        return {
            "headline": (base[:1].upper() + base[1:]) + extra,
            "summary": f"{who} {base}{extra}",
        }

    if action == "regenerated":
        if source == "ai":
            line = "Rewritten by CaseSaathi" + (f" at {actor_name}'s request" if actor_name else "")
            return {"headline": "Rewritten by CaseSaathi", "summary": line}
        return active("regenerated this " + noun)

    if action == "translated":
        lang = meta.get("language_name") or meta.get("language")
        tail = f" into {lang}" if lang else ""
        return active(f"translated this {noun}{tail}")

    if action == "deleted":
        if meta.get("reason") == "noise":
            return {
                "headline": "Removed as unclear or too short",
                "summary": f"Removed by {who} as unclear or too short",
            }
        if entity_type == "task":
            return active("deleted this task")
        return active(f"removed this {noun}")

    if action == "status_changed":
        new_status = (data or {}).get("status")
        word = _STATUS_WORDS.get(str(new_status), str(new_status or "").replace("_", " "))
        if entity_type == "task" and new_status:
            return active(f"marked the task as {word.lower()}")
        return active(f"changed the status to {word.lower()}" if new_status else "changed the status")

    # edited (default)
    if entity_type == "task" and changed == ["status"]:
        new_status = (data or {}).get("status")
        word = _STATUS_WORDS.get(str(new_status), str(new_status or "").replace("_", " "))
        return active(f"marked the task as {word.lower()}")
    if entity_type == "task" and "ai_confirmed" in changed and len(changed) <= 2:
        return {"headline": "Confirmed", "summary": f"Confirmed by {who}"}
    if entity_type == "transcript_segment":
        return active("corrected the transcript" + _suffix(source))
    if source == "ai":
        return active(f"changed {_fields_phrase(entity_type, changed)} using a suggestion from CaseSaathi")
    return active(f"edited {_fields_phrase(entity_type, changed)}" + _suffix(source))


def describe_version(v: RecordVersion | dict, today: Optional[date] = None) -> dict:
    """describe_change() for a stored version row (ORM object or serialized dict)."""
    if isinstance(v, dict):
        g = v.get
    else:
        d = serialize_version(v)
        g = d.get
    return describe_change(
        entity_type=g("entity_type"),
        action=g("action"),
        source=g("source") or "manual",
        actor_name=g("actor_name"),
        changed_fields=g("changed_fields") or [],
        note=g("note"),
        meta=g("meta") or {},
        version=g("version"),
        data=g("data") or {},
        today=today,
    )


def diff_versions(before: Optional[dict], after: Optional[dict], entity_type: Optional[str] = None) -> list[dict]:
    """Field-by-field comparison: [{field, label, before, after}] for the visible fields that differ."""
    before = before or {}
    after = after or {}
    out: list[dict] = []
    for key in sorted(set(before) | set(after)):
        if is_hidden_field(key, entity_type):
            continue
        if _jsonable(before.get(key)) != _jsonable(after.get(key)):
            out.append(
                {
                    "field": key,
                    "label": field_label(key, entity_type),
                    "before": before.get(key),
                    "after": after.get(key),
                }
            )
    return out
