"""
CaseSaathi Audit Router — the access and change trail (PRD FR-4).

  GET /api/audit                      firm-wide trail for the cases you are on (filters, search, paging)
  GET /api/cases/{id}/audit           one case
  GET /api/audit/export.csv           same filters, as a spreadsheet (also /api/cases/{id}/audit/export.csv)

Rows are append-only (database guard) and survive the permanent deletion of their case: the case number and
title are stamped into the row first. Cases in the Trash do not appear here. Senior advocates see full details;
other roles see the plain-language line and non-sensitive details only (no emails, phone numbers, question
text or IP addresses).
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import Text, and_, cast, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import AuditLog, Case, CaseParticipant, User
from routers.history import parse_bound
from services.access import verify_case_access
from services.audit_trail import (
    action_label,
    audit_action_filter,
    audit_entity_filter,
    audit_entity_id,
    audit_entity_type,
    describe_audit,
    log_event,
    log_view_once,
)
from services.dates import format_ist, today_ist
from services.permissions import can

router = APIRouter(tags=["Audit"])

_SENSITIVE_KEYS = {
    "email",
    "phone",
    "question",
    "target_user_email",
    "target_email",
    "statement",
    "password",
    "guidance",
}


def _safe_details(details: Optional[dict], senior: bool) -> dict:
    d = dict(details or {})
    if senior:
        return d
    return {k: v for k, v in d.items() if k not in _SENSITIVE_KEYS}


def _case_ref(entry: AuditLog, case: Optional[Case]) -> tuple[Optional[str], Optional[str], bool]:
    """(case_number, title, erased) for a row, also when the case itself is gone."""
    if case is not None:
        return case.case_number, case.title, False
    d = entry.details or {}
    ref = d.get("case_ref") or {}
    return (
        ref.get("case_number") or d.get("case_number"),
        ref.get("title") or d.get("title"),
        bool(ref.get("erased")) or entry.action in {"case_permanently_deleted", "case_data_erased"},
    )


def _serialize(entry: AuditLog, user: Optional[User], case: Optional[Case], viewer_is_senior: bool) -> dict:
    number, title, erased = _case_ref(entry, case)
    details = entry.details or {}
    name = user.full_name if user else None
    return {
        "id": str(entry.id),
        "user_id": str(entry.user_id),
        "user_name": name or "System",
        "user_email": (user.email if user else "") if viewer_is_senior else "",
        "user_role": user.role.value if user else "",
        "case_id": str(entry.case_id) if entry.case_id else None,
        "case_number": number,
        "case_title": title,
        "case_erased": erased,
        "action": entry.action,
        "action_label": action_label(entry.action),
        "description": describe_audit(entry.action, details, name, number),
        "entity_type": audit_entity_type(entry.action, details),
        "entity_id": audit_entity_id(details),
        "details": _safe_details(details, viewer_is_senior),
        "ip_address": entry.ip_address if viewer_is_senior else None,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


async def _visible_filter(session: AsyncSession, viewer: User):
    """SQL condition: which audit rows this person may see (before the optional user filters)."""
    accessible = select(CaseParticipant.case_id).where(CaseParticipant.user_id == viewer.id)
    conds = [
        and_(AuditLog.case_id.in_(accessible), Case.deleted_at.is_(None)),
        and_(AuditLog.user_id == viewer.id, or_(AuditLog.case_id.is_(None), Case.deleted_at.is_(None))),
    ]
    if can(viewer, "view_full_audit"):
        # Court formats belong to the firm, not to one case: senior advocates see who uploaded, changed or deleted them.
        conds.append(and_(AuditLog.case_id.is_(None), or_(AuditLog.action.like("template\\_%", escape="\\"), AuditLog.action == "roles_changed")))
        # Rows of cases that were permanently erased stay visible to the seniors who worked on them.
        mine = (
            select(AuditLog.details[("case_ref", "id")].as_string())
            .where(AuditLog.user_id == viewer.id, AuditLog.case_id.is_(None))
            .where(AuditLog.details[("case_ref", "id")].as_string().is_not(None))
        )
        conds.append(
            and_(
                AuditLog.case_id.is_(None),
                AuditLog.details[("case_ref", "id")].as_string().in_(mine),
            )
        )
    return or_(*conds)


def _build_query(
    viewer_filter,
    *,
    case_id: Optional[uuid.UUID],
    actor: Optional[str],
    action: Optional[str],
    t_from: Optional[datetime],
    t_to: Optional[datetime],
    q: Optional[str],
    entity_type: Optional[str] = None,
):
    base = (
        select(AuditLog, User, Case)
        .join(User, User.id == AuditLog.user_id)
        .outerjoin(Case, Case.id == AuditLog.case_id)
        .where(viewer_filter)
    )
    if case_id:
        base = base.where(AuditLog.case_id == case_id)
    if actor:
        try:
            base = base.where(AuditLog.user_id == uuid.UUID(actor))
        except ValueError:
            base = base.where(User.full_name.ilike(f"%{actor.strip()}%"))
    if action:
        base = base.where(audit_action_filter(action))
    if entity_type:
        base = base.where(audit_entity_filter(entity_type))
    if t_from:
        base = base.where(AuditLog.created_at >= t_from)
    if t_to:
        base = base.where(AuditLog.created_at < t_to)
    if q:
        like = f"%{q.strip()}%"
        base = base.where(
            or_(
                AuditLog.action.ilike(like),
                cast(AuditLog.details, Text).ilike(like),
                User.full_name.ilike(like),
                Case.case_number.ilike(like),
                Case.title.ilike(like),
            )
        )
    return base


async def _run(
    session: AsyncSession,
    viewer: User,
    *,
    case_id: Optional[uuid.UUID],
    actor: Optional[str],
    action: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    q: Optional[str],
    limit: int,
    offset: int,
    entity_type: Optional[str] = None,
) -> tuple[list[dict], int]:
    viewer_filter = await _visible_filter(session, viewer)
    base = _build_query(
        viewer_filter,
        case_id=case_id,
        actor=actor,
        action=action,
        t_from=parse_bound(date_from, end=False),
        t_to=parse_bound(date_to, end=True),
        q=q,
        entity_type=entity_type,
    )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await session.execute(base.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset))
    ).all()
    senior = can(viewer, "view_full_audit")
    return [_serialize(a, u, c, senior) for a, u, c in rows], int(total)


@router.get("/api/audit")
async def list_audit_logs(
    response: Response,
    request: Request,
    case_id: Optional[uuid.UUID] = None,
    actor: Optional[str] = Query(default=None, description="Person (name or id)"),
    entity_type: Optional[str] = Query(default=None, description="Kind of record (fact, task, legal_doc ...)"),
    action: Optional[str] = Query(default=None, description="A kind of change (edited, created ...) or one exact action key"),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200, description="Search text"),
    limit: int = Query(default=100, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The trail for the cases you are on (plus your own sign-ins). Total count is in the X-Total-Count header."""
    if case_id:
        await verify_case_access(session, case_id, current_user)
    items, total = await _run(
        session, current_user, case_id=case_id, actor=actor, action=action,
        date_from=date_from, date_to=date_to, q=q, limit=limit, offset=offset, entity_type=entity_type,
    )
    response.headers["X-Total-Count"] = str(total)
    if await log_view_once(
        session, user_id=current_user.id, action="audit_viewed", case_id=case_id,
        entity_id=case_id or "firm", request=request,
    ):
        await session.commit()
    return items


@router.get("/api/cases/{case_id}/audit")
async def list_case_audit_logs(
    case_id: uuid.UUID,
    response: Response,
    request: Request,
    actor: Optional[str] = None,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The trail of one case."""
    await verify_case_access(session, case_id, current_user)
    items, total = await _run(
        session, current_user, case_id=case_id, actor=actor, action=action,
        date_from=date_from, date_to=date_to, q=q, limit=limit, offset=offset, entity_type=entity_type,
    )
    response.headers["X-Total-Count"] = str(total)
    if await log_view_once(
        session, user_id=current_user.id, action="audit_viewed", case_id=case_id,
        entity_id=case_id, request=request,
    ):
        await session.commit()
    return items


# ═══════════════════════════════════════════════════════
#  CSV export
# ═══════════════════════════════════════════════════════

def _csv_cell(value: Any) -> str:
    s = "" if value is None else str(value)
    # Spreadsheet formula injection guard: a leading = + - @ would be run as a formula.
    return "'" + s if s[:1] in {"=", "+", "-", "@", "\t", "\r"} else s


async def _export(
    session: AsyncSession,
    request: Request,
    viewer: User,
    *,
    case_id: Optional[uuid.UUID],
    actor: Optional[str],
    action: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    q: Optional[str],
    entity_type: Optional[str] = None,
) -> Response:
    items, total = await _run(
        session, viewer, case_id=case_id, actor=actor, action=action,
        date_from=date_from, date_to=date_to, q=q, limit=5000, offset=0, entity_type=entity_type,
    )
    senior = can(viewer, "view_full_audit")
    buf = io.StringIO()
    writer = csv.writer(buf)
    head = ["Time (IST)", "Person", "Role", "Case number", "Case", "What happened", "Action"]
    if senior:
        head += ["IP address", "Details"]
    writer.writerow(head)
    import json as _json

    for it in items:
        when = ""
        if it["created_at"]:
            when = format_ist(datetime.fromisoformat(it["created_at"]), "%Y-%m-%d %H:%M:%S")
        row = [
            when,
            it["user_name"],
            it["user_role"].replace("_", " "),
            it["case_number"] or "",
            it["case_title"] or "",
            it["description"],
            it["action_label"],
        ]
        if senior:
            row += [it["ip_address"] or "", _json.dumps(it["details"], ensure_ascii=False, default=str)]
        writer.writerow([_csv_cell(c) for c in row])

    await log_event(
        session,
        user_id=viewer.id,
        action="audit_exported",
        case_id=case_id,
        details={"rows": len(items), "scope": "case" if case_id else "firm"},
        request=request,
    )
    await session.commit()
    scope = "case" if case_id else "all-cases"
    filename = f"audit-trail_{scope}_{today_ist().isoformat()}.csv"
    body = "﻿" + buf.getvalue()  # BOM so Excel reads Hindi / Marathi / Telugu text correctly
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Total-Count": str(total),
        },
    )


@router.get("/api/audit/export.csv")
async def export_audit_csv(
    request: Request,
    case_id: Optional[uuid.UUID] = None,
    actor: Optional[str] = None,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Download the filtered trail as a CSV file (same filters as the list and the Activity feed)."""
    if case_id:
        await verify_case_access(session, case_id, current_user)
    return await _export(
        session, request, current_user, case_id=case_id, actor=actor, action=action,
        date_from=date_from, date_to=date_to, q=q, entity_type=entity_type,
    )


@router.get("/api/cases/{case_id}/audit/export.csv")
async def export_case_audit_csv(
    case_id: uuid.UUID,
    request: Request,
    actor: Optional[str] = None,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    q: Optional[str] = Query(default=None, max_length=200),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    await verify_case_access(session, case_id, current_user)
    return await _export(
        session, request, current_user, case_id=case_id, actor=actor, action=action,
        date_from=date_from, date_to=date_to, q=q, entity_type=entity_type,
    )
