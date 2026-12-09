"""
Audit helpers: event logging, view de-duplication, plain-language descriptions and erasure summaries.

`log_audit` in services/access.py stays the low-level append. This module adds:
  * log_event()        : append with request IP handling
  * log_view_once()    : record a view/download/export at most once per user per record per hour (FR-4)
  * describe_audit()   : one plain-English sentence per audit row ("Adv. Priya Sharma verified a fact")
  * record_case_erasure(): the audit row written just before a case is permanently deleted

Audit rows are append-only (database guard) and survive the deletion of their case.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import AuditLog
from services.versioning import changed_labels, format_short_date

# Actions that read or export records but do not change anything.
ACCESS_ACTIONS = {
    "case_viewed",
    "transcript_viewed",
    "transcript_exported",
    "history_viewed",
    "audit_viewed",
    "audit_exported",
    "document_viewed",
    "document_downloaded",
    "legal_doc_exported",
    "audio_playback",
    "case_qa_queried",
    "handover_qa_queried",
    "user_login",
    "user_logout",
    "login_failed",
}

ACTION_LABELS = {
    "processing_changed": "Processing location changed",
    "roles_changed": "Roles & permissions changed",
    "user_login": "Signed in",
    "login_failed": "Failed sign-in",
    "user_registered": "Account created",
    "team_member_created": "Team member added",
    "case_created": "Case created",
    "case_viewed": "Case opened",
    "permission_changed": "Access changed",
    "case_closed": "Case closed",
    "case_reopened": "Case reopened",
    "case_trashed": "Case moved to Trash",
    "case_restored": "Case restored",
    "case_permanently_deleted": "Case permanently deleted",
    "case_data_erased": "Case records erased",
    "consultation_started": "Consultation started",
    "consultation_stopped": "Consultation ended",
    "consultation_abandoned": "Consultation cancelled",
    "consent_recorded": "Consent recorded",
    "summary_generated": "Summary prepared",
    "summary_failed": "Summary could not be prepared",
    "summary_edited": "Summary edited",
    "summary_confirmed_snapshot_extracted": "Summary confirmed",
    "snapshot_edited": "Snapshot edited",
    "audio_playback": "Recording played",
    "audio_uploaded": "Audio added",
    "transcript_viewed": "Transcript opened",
    "transcript_exported": "Transcript downloaded",
    "segment_edited": "Transcript corrected",
    "off_the_record_toggled": "Off the record changed",
    "fact_created": "Fact added",
    "fact_edited": "Fact edited",
    "fact_verified": "Fact verified",
    "fact_rejected": "Fact rejected",
    "fact_reopened": "Fact sent back for verification",
    "facts_bulk_verified": "Facts verified together",
    "facts_noise_cleared": "Unclear facts removed",
    "record_restored": "Earlier version restored",
    "history_viewed": "Change history opened",
    "hearing_updated": "Hearing recorded",
    "task_created": "Task created",
    "task_updated": "Task changed",
    "task_deleted": "Task deleted",
    "case_qa_queried": "Question asked",
    "handover_generated": "Handover drafted",
    "handover_released": "Handover released",
    "handover_acknowledged": "Handover acknowledged",
    "handover_qa_queried": "Handover question asked",
    "document_uploaded": "Document uploaded",
    "document_downloaded": "Document downloaded",
    "client_update_generated": "Client update drafted",
    "client_update_approved": "Client update approved",
    "legal_doc_generated": "Draft created",
    "legal_doc_updated": "Draft edited",
    "legal_doc_finalized": "Draft finalized",
    "legal_doc_deleted": "Draft deleted",
    "legal_doc_exported": "Draft exported",
    "audit_viewed": "Audit trail opened",
    "audit_exported": "Audit trail exported",
    "case_updated": "Case details changed",
    "profile_updated": "Profile changed",
    "hearing_created": "Hearing added",
    "hearing_edited": "Hearing changed",
    "hearing_deleted": "Hearing removed",
    "document_deleted": "Document deleted",
    "document_viewed": "Document opened",
    "handover_edited": "Handover edited",
    "handover_regenerated": "Handover rewritten",
    "client_update_edited": "Client update edited",
    "client_update_sent": "Client update sent",
    "template_uploaded": "Court format uploaded",
    "template_updated": "Court format updated",
    "template_deleted": "Court format deleted",
    "missing_document_received": "Document marked received",
    "missing_document_not_needed": "Document marked not needed",
    "missing_document_reopened": "Document put back on the list",
}

# The plain "kind" of change behind each audit action. The Activity filter offers these words, so one choice
# ("Edited") finds both the versioned changes and the audit-only ones.
ACTIVITY_ACTIONS = {
    "created": "Added or created",
    "edited": "Edited",
    "verified": "Verified",
    "rejected": "Rejected",
    "reopened": "Sent back for verification",
    "confirmed": "Confirmed",
    "approved": "Approved",
    "released": "Released",
    "acknowledged": "Acknowledged",
    "finalized": "Finalized",
    "status_changed": "Status changed",
    "regenerated": "Rewritten by CaseSaathi",
    "translated": "Translated",
    "restored": "Restored",
    "deleted": "Deleted or removed",
}

AUDIT_ACTION_KIND = {
    "case_created": "created",
    "case_updated": "edited",
    "case_closed": "status_changed",
    "case_reopened": "status_changed",
    "case_trashed": "deleted",
    "case_restored": "restored",
    "case_permanently_deleted": "deleted",
    "case_data_erased": "deleted",
    "consultation_started": "created",
    "summary_generated": "created",
    "summary_edited": "edited",
    "summary_confirmed_snapshot_extracted": "confirmed",
    "snapshot_edited": "edited",
    "segment_edited": "edited",
    "fact_created": "created",
    "fact_edited": "edited",
    "fact_verified": "verified",
    "facts_bulk_verified": "verified",
    "fact_rejected": "rejected",
    "fact_reopened": "reopened",
    "facts_noise_cleared": "deleted",
    "record_restored": "restored",
    "hearing_created": "created",
    "hearing_updated": "edited",
    "hearing_edited": "edited",
    "hearing_deleted": "deleted",
    "task_created": "created",
    "task_updated": "edited",
    "task_deleted": "deleted",
    "handover_generated": "created",
    "handover_edited": "edited",
    "handover_regenerated": "regenerated",
    "handover_released": "released",
    "handover_acknowledged": "acknowledged",
    "document_uploaded": "created",
    "document_deleted": "deleted",
    "client_update_generated": "created",
    "client_update_edited": "edited",
    "client_update_approved": "approved",
    "legal_doc_generated": "created",
    "legal_doc_updated": "edited",
    "legal_doc_finalized": "finalized",
    "legal_doc_deleted": "deleted",
    "template_uploaded": "created",
    "template_updated": "edited",
    "template_deleted": "deleted",
    "missing_document_received": "edited",
    "missing_document_not_needed": "edited",
    "missing_document_reopened": "edited",
    "permission_changed": "edited",
    "team_member_created": "created",
    "profile_updated": "edited",
    "roles_changed": "edited",
}


def audit_entity_filter(entity_type: str):
    """SQL condition: audit rows about one kind of record (matched by action prefix or the stored record type)."""
    from sqlalchemy import or_

    conds = [AuditLog.action.like(prefix + "%") for prefix, ent in _PREFIX_ENTITY if ent == entity_type]
    conds.append(AuditLog.details["entity_type"].as_string() == entity_type)
    return or_(*conds)


def audit_action_filter(action: str):
    """SQL condition for the Activity/Audit "action" filter.

    `action` is either a plain kind from ACTIVITY_ACTIONS ("edited", "verified", "deleted" ...), which matches
    every audit action of that kind, or one exact audit action key ("fact_verified", "case_viewed" ...).
    """
    from sqlalchemy import or_

    keys = audit_actions_of_kind(action)
    conds = [AuditLog.action == action]
    if keys:
        conds.append(AuditLog.action.in_(keys))
    return or_(*conds)


def audit_actions_of_kind(kind: str) -> list[str]:
    return sorted(a for a, k in AUDIT_ACTION_KIND.items() if k == kind)


def audit_action_kind(action: str) -> Optional[str]:
    return AUDIT_ACTION_KIND.get(action)

_PREFIX_ENTITY = [
    ("facts_", "fact"),
    ("fact_", "fact"),
    ("task_", "task"),
    ("summary_", "consultation_summary"),
    ("snapshot_", "snapshot"),
    ("missing_document_", "snapshot"),
    ("segment_", "transcript_segment"),
    ("transcript_", "consultation"),
    ("legal_doc_", "legal_doc"),
    ("template_", "template"),
    ("handover_", "handover"),
    ("client_update_", "client_update"),
    ("consultation_", "consultation"),
    ("consent_", "consultation"),
    ("audio_", "consultation"),
    ("off_the_record", "consultation"),
    ("document_", "document"),
    ("hearing_", "hearing"),
    ("case_", "case"),
    ("permission_", "case"),
]

_ID_KEYS = [
    "entity_id",
    "fact_id",
    "task_id",
    "brief_id",
    "segment_id",
    "generated_doc_id",
    "handover_id",
    "template_id",
    "update_id",
    "client_update_id",
    "document_id",
    "hearing_id",
    "consultation_id",
]


def audit_entity_type(action: str, details: Optional[dict]) -> Optional[str]:
    details = details or {}
    if action == "record_restored" and details.get("entity_type"):
        return str(details["entity_type"])
    if details.get("entity_type"):
        return str(details["entity_type"])
    for prefix, ent in _PREFIX_ENTITY:
        if action.startswith(prefix):
            return ent
    return None


def audit_entity_id(details: Optional[dict]) -> Optional[str]:
    details = details or {}
    for key in _ID_KEYS:
        if details.get(key):
            return str(details[key])
    return None


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action) or action.replace("_", " ").capitalize()


def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _session_word(session_type: Optional[str]) -> str:
    return {
        "dictation": "dictation",
        "live_no_audio": "live (no audio kept)",
        "full_recording": "full recording",
    }.get(session_type or "", "consultation")


def describe_audit(
    action: str,
    details: Optional[dict],
    actor_name: Optional[str],
    case_number: Optional[str] = None,
) -> str:
    """One plain sentence. Never includes AI jargon; the product name is fine."""
    d = details or {}
    who = actor_name or "Someone"
    on_case = f" in {case_number}" if case_number else ""
    case_part = f" {case_number}" if case_number else ""

    if action == "user_login":
        return f"{who} signed in"
    if action == "login_failed":
        return "A sign-in attempt failed"
    if action == "user_registered":
        return f"{who} created an account"
    if action == "team_member_created":
        return f"{who} added a team member{on_case}"
    if action == "case_created":
        return f"{who} created the case{case_part}"
    if action == "case_viewed":
        return f"{who} opened the case{case_part}"
    if action == "permission_changed":
        op = d.get("operation")
        if op == "remove_participant":
            return f"{who} removed a team member from the case{case_part}"
        role = str(d.get("assigned_role") or "team member").replace("_", " ")
        who2 = d.get("target_user_name") or "a team member"
        return f"{who} gave {who2} access to the case{case_part} as {role}"
    if action == "case_closed":
        return f"{who} closed the case{case_part}"
    if action == "case_reopened":
        return f"{who} reopened the case{case_part}"
    if action == "case_trashed":
        num = case_number or d.get("case_number")
        return f"{who} moved the case{(' ' + str(num)) if num else ''} to the Trash"
    if action == "case_restored":
        return f"{who} restored the case{case_part} from the Trash"
    if action in {"case_permanently_deleted", "case_data_erased"}:
        num = d.get("case_number") or (d.get("case_ref") or {}).get("case_number") or case_number
        base = f"{who} permanently erased the case {num}" if num else f"{who} permanently erased a case"
        erased = d.get("erased")
        if isinstance(erased, dict) and erased:
            bits = [f"{n} {label}" for label, n in erased.items() if n]
            if bits:
                base += " (" + ", ".join(bits) + ")"
        return base
    if action == "consultation_started":
        return f"{who} started a {_session_word(d.get('session_type'))} session{on_case}"
    if action == "consultation_stopped":
        return f"{who} ended a consultation session{on_case}"
    if action == "consultation_abandoned":
        return f"{who} cancelled a consultation session{on_case}"
    if action == "consent_recorded":
        status = d.get("consent_status") or "recorded"
        return f"{who} recorded the client's consent as {status}{on_case}"
    if action == "summary_generated":
        return f"CaseSaathi prepared a draft summary{on_case}"
    if action == "summary_failed":
        return f"The summary could not be prepared{on_case}"
    if action == "summary_edited":
        return f"{who} edited the consultation summary{on_case}"
    if action == "summary_confirmed_snapshot_extracted":
        return f"{who} confirmed the summary and prepared the case snapshot{on_case}"
    if action == "snapshot_edited":
        return f"{who} edited the case snapshot{on_case}"
    if action == "audio_playback":
        return f"{who} played a session recording{on_case}"
    if action == "audio_uploaded":
        return f"{who} added audio to a session{on_case}"
    if action == "transcript_viewed":
        return f"{who} opened a transcript{on_case}"
    if action == "transcript_exported":
        fmt = str(d.get("format") or "").upper()
        return f"{who} downloaded a transcript{(' as ' + fmt) if fmt else ''}{on_case}"
    if action == "segment_edited":
        return f"{who} corrected a line of the transcript{on_case}"
    if action == "off_the_record_toggled":
        return f"{who} {'paused' if d.get('enabled') else 'resumed'} capture (off the record){on_case}"
    if action == "fact_created":
        return f"{who} added a fact{on_case}"
    if action == "fact_edited":
        return f"{who} edited a fact{on_case}"
    if action == "fact_verified":
        return f"{who} verified a fact{on_case}"
    if action == "fact_rejected":
        reason = str(d.get("reason") or "").strip()
        return f"{who} rejected a fact{on_case}" + (f": {reason[:120]}" if reason else "")
    if action == "fact_reopened":
        return f"{who} sent a fact back for verification{on_case}"
    if action == "facts_bulk_verified":
        n = int(d.get("approved_count") or 0)
        return f"{who} verified {_plural(n, 'fact')} together{on_case}"
    if action == "facts_noise_cleared":
        n = int(d.get("removed") or 0)
        return f"{who} removed {_plural(n, 'unclear fact')}{on_case}"
    if action == "record_restored":
        ent = str(d.get("entity_label") or d.get("entity_type") or "record").replace("_", " ")
        ver = d.get("restored_version")
        return f"{who} restored {'version ' + str(ver) + ' of ' if ver else 'an earlier version of '}the {ent}{on_case}"
    if action == "history_viewed":
        return f"{who} opened the change history{on_case}"
    if action == "hearing_updated":
        return f"{who} recorded a hearing{on_case}"
    if action == "task_created":
        title = str(d.get("title") or "").strip()
        return f"{who} created a task{on_case}" + (f": {title[:100]}" if title else "")
    if action == "task_updated":
        return f"{who} changed a task{on_case}"
    if action == "task_deleted":
        title = str(d.get("title") or "").strip()
        return f"{who} deleted a task{on_case}" + (f": {title[:100]}" if title else "")
    if action == "case_qa_queried":
        return f"{who} asked a question about the case{case_part}"
    if action == "handover_generated":
        return f"{who} drafted a handover{on_case}"
    if action == "handover_released":
        return f"{who} released a handover{on_case}"
    if action == "handover_acknowledged":
        return f"{who} acknowledged a handover{on_case}"
    if action == "handover_qa_queried":
        return f"{who} asked a handover question{on_case}"
    if action == "document_uploaded":
        name = d.get("filename")
        return f"{who} uploaded {('“' + str(name) + '”') if name else 'a document'}{on_case}"
    if action == "document_downloaded":
        name = d.get("filename")
        return f"{who} downloaded {('“' + str(name) + '”') if name else 'a document'}{on_case}"
    if action == "client_update_generated":
        return f"{who} drafted a client update{on_case}"
    if action == "client_update_approved":
        return f"{who} approved a client update{on_case}"
    if action == "legal_doc_generated":
        return f"{who} created a draft document{on_case}"
    if action == "legal_doc_updated":
        return f"{who} edited a draft document{on_case}"
    if action == "legal_doc_finalized":
        return f"{who} finalized a draft document{on_case}"
    if action == "legal_doc_deleted":
        return f"{who} deleted a draft document{on_case}"
    if action == "legal_doc_exported":
        fmt = str(d.get("format") or "").upper()
        return f"{who} exported a draft document{(' as ' + fmt) if fmt else ''}{on_case}"
    if action == "audit_viewed":
        return f"{who} opened the audit trail{on_case}"
    if action == "audit_exported":
        return f"{who} exported the audit trail{on_case}"
    if action == "roles_changed":
        if d.get("reset"):
            return f"{who} reset roles and permissions to the standard access"
        bits = []
        for ch in (d.get("changes") or [])[:3]:
            verb = "can now" if ch.get("allowed") else "can no longer"
            bits.append(f"{str(ch.get('role_label') or 'A role').lower()}s {verb} {str(ch.get('capability_label') or 'do this').lower()}")
        more = max(0, len(d.get("changes") or []) - 3)
        text = "; ".join(bits) or "what each role can do"
        return f"{who} changed roles and permissions: {text}" + (f" (and {more} more)" if more else "")
    if action in {"template_uploaded", "template_updated", "template_deleted"}:
        name = str(d.get("name") or "").strip()
        quoted = f" “{name}”" if name else ""
        if action == "template_uploaded":
            return f"{who} uploaded court format{quoted}"
        if action == "template_deleted":
            return f"{who} deleted court format{quoted}"
        what = _template_changes(d.get("changed"))
        return f"{who} updated court format{quoted}{(' (' + what + ')') if what else ''}"
    if action == "case_updated":
        what = changed_labels("case", d.get("changed_fields"))
        return f"{who} changed the {_and(what)} of the case{case_part}" if what else f"{who} changed the case details{on_case}"
    if action == "profile_updated":
        return f"{who} changed their profile"
    if action in {"hearing_created", "hearing_edited", "hearing_deleted"}:
        day = format_short_date(str(d.get("hearing_date") or "")[:10] or None)
        when = f" on {day}" if day else ""
        if action == "hearing_created":
            return f"{who} added a hearing{when}{on_case}"
        if action == "hearing_deleted":
            return f"{who} removed a hearing{when}{on_case}"
        what = changed_labels("hearing", d.get("changed_fields"))
        return f"{who} changed the {_and(what)} of a hearing{on_case}" if what else f"{who} changed a hearing{on_case}"
    if action == "document_deleted":
        name = d.get("filename")
        return f"{who} deleted {('“' + str(name) + '”') if name else 'a document'}{on_case}"
    if action == "document_viewed":
        name = d.get("filename")
        return f"{who} opened {('“' + str(name) + '”') if name else 'a document'}{on_case}"
    if action == "handover_edited":
        return f"{who} edited a handover{on_case}"
    if action == "handover_regenerated":
        return f"{who} rebuilt the background of a handover{on_case}"
    if action == "client_update_edited":
        return f"{who} edited a client update{on_case}"
    if action == "client_update_sent":
        return f"{who} sent a client update{on_case}"
    if action in {"missing_document_received", "missing_document_not_needed", "missing_document_reopened"}:
        item = str(d.get("item") or "").strip()
        what = f"“{item[:120]}”" if item else "a document"
        if action == "missing_document_reopened":
            return f"{who} put {what} back on the list to collect{on_case}"
        if action == "missing_document_not_needed":
            return f"{who} marked {what} as not needed{on_case}"
        name = str(d.get("document_name") or "").strip()
        return f"{who} marked {what} as received{(' (' + name + ')') if name else ''}{on_case}"
    return f"{who}: {action_label(action).lower()}{on_case}"


_TEMPLATE_CHANGE_WORDS = {
    "name": "name",
    "description": "description",
    "doc_type": "document type",
    "language": "language",
    "spec": "layout",
    "status": "review status",
}


def _template_changes(changed: Any) -> str:
    words: list[str] = []
    for c in changed or []:
        w = _TEMPLATE_CHANGE_WORDS.get(str(c))
        if w and w not in words:
            words.append(w)
    return _and(words)


def _and(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def client_ip(request: Any) -> Optional[str]:
    try:
        return request.client.host if request is not None and request.client else None
    except Exception:
        return None


async def log_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    action: str,
    case_id: Optional[uuid.UUID] = None,
    details: Optional[dict] = None,
    request: Any = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        case_id=case_id,
        action=action,
        details=details,
        ip_address=client_ip(request),
    )
    session.add(entry)
    return entry


async def log_view_once(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    action: str,
    case_id: Optional[uuid.UUID],
    entity_id: Optional[uuid.UUID | str] = None,
    details: Optional[dict] = None,
    request: Any = None,
    window_seconds: Optional[int] = None,
) -> bool:
    """Log a view/download/export unless the same user already did within the window.

    Returns True when a row was added (the caller commits). Keeps FR-4 ("every view") without
    flooding the trail when a screen refreshes.
    """
    window = window_seconds if window_seconds is not None else settings.AUDIT_VIEW_DEDUPE_SECONDS
    since = datetime.now(timezone.utc) - timedelta(seconds=window)
    stmt = select(func.count()).select_from(AuditLog).where(
        AuditLog.user_id == user_id,
        AuditLog.action == action,
        AuditLog.created_at > since,
    )
    stmt = stmt.where(AuditLog.case_id == case_id) if case_id else stmt.where(AuditLog.case_id.is_(None))
    if entity_id is not None:
        stmt = stmt.where(AuditLog.details["entity_id"].as_string() == str(entity_id))
    already = (await session.execute(stmt)).scalar_one()
    if already:
        return False
    payload = dict(details or {})
    if entity_id is not None:
        payload["entity_id"] = str(entity_id)
    session.add(
        AuditLog(user_id=user_id, case_id=case_id, action=action, details=payload, ip_address=client_ip(request))
    )
    return True


async def record_case_erasure(
    session: AsyncSession,
    *,
    case: Any,
    user_id: uuid.UUID,
    request: Any = None,
) -> AuditLog:
    """Write ONE audit row summarising what a permanent deletion erases (call BEFORE deleting the case).

    Version history rows cascade away with the case, audit rows do not: this row says what was lost.
    The row is linked to the case, so the database stamps the case number/title into it and then
    detaches it when the case row is removed.
    """
    counts: dict[str, int] = {}
    queries = {
        "facts": "SELECT count(*) FROM case_facts WHERE case_id = :c",
        "tasks": "SELECT count(*) FROM tasks WHERE case_id = :c",
        "consultations": "SELECT count(*) FROM consultations WHERE case_id = :c",
        "transcript lines": (
            "SELECT count(*) FROM transcript_segments s JOIN consultations c ON c.id = s.consultation_id WHERE c.case_id = :c"
        ),
        "documents": "SELECT count(*) FROM documents WHERE case_id = :c",
        "drafts": "SELECT count(*) FROM generated_documents WHERE case_id = :c",
        "handovers": "SELECT count(*) FROM handovers WHERE case_id = :c",
        "client updates": "SELECT count(*) FROM client_updates WHERE case_id = :c",
        "history entries": "SELECT count(*) FROM record_versions WHERE case_id = :c",
    }
    for label, sql in queries.items():
        try:
            counts[label] = int((await session.execute(text(sql), {"c": case.id})).scalar_one())
        except Exception:
            counts[label] = 0
    entry = AuditLog(
        user_id=user_id,
        case_id=case.id,
        action="case_data_erased",
        details={
            "case_number": case.case_number,
            "title": case.title,
            "erased": counts,
            "note": "Version history for this case was erased with it; this audit row remains.",
        },
        ip_address=client_ip(request),
    )
    session.add(entry)
    await session.flush()
    return entry
