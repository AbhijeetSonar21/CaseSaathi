"""
CaseSaathi Home Router: the "Today" page across every case the person is on.

  GET /api/home

One request gives the home page what no single case endpoint can: everything that is waiting for a decision
(draft client updates, drafts, summaries to confirm, facts to verify, handovers to release), the handovers
released to this person that they have not read yet, and what the rest of the team did recently.
Everything is scoped to the cases the person is a participant on; trashed and closed cases are left out.
The page decides what to show per role; this endpoint only reports what exists.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import (
    AuditLog,
    Brief,
    Case,
    CaseFact,
    CaseParticipant,
    CaseStatus,
    ClientUpdate,
    GeneratedDocument,
    Handover,
    HandoverStatus,
    UpdateStatus,
    User,
    VerificationStatus,
)
from routers.audit import _visible_filter
from services.audit_trail import describe_audit
from services.dates import today_ist

router = APIRouter(tags=["Home"])

# Actions that say something about the work itself. Sign-ins, page views and downloads are left out.
_TEAM_ACTIONS = {
    "case_created",
    "consultation_completed",
    "consultation_stopped",
    "summary_confirmed_snapshot_extracted",
    "fact_created",
    "fact_verified",
    "fact_rejected",
    "facts_verified",
    "facts_bulk_verified",
    "hearing_created",
    "hearing_updated",
    "task_created",
    "task_updated",
    "handover_generated",
    "handover_released",
    "handover_acknowledged",
    "document_uploaded",
    "client_update_generated",
    "client_update_approved",
    "client_update_sent",
    "legal_doc_generated",
    "legal_doc_finalized",
    "missing_document_received",
    "template_uploaded",
}


def _snip(text: Optional[str], n: int = 140) -> str:
    s = " ".join((text or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


@router.get("/api/home")
async def home(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    today = today_ist()
    me = current_user.id

    cases_res = await session.execute(
        select(Case)
        .join(CaseParticipant, CaseParticipant.case_id == Case.id)
        .where(CaseParticipant.user_id == me, Case.deleted_at.is_(None), Case.status == CaseStatus.ACTIVE)
    )
    cases = {c.id: c for c in cases_res.scalars().all()}
    ids = list(cases)

    def ref(case_id: Any) -> dict:
        c = cases[case_id]
        return {"case_id": str(c.id), "case_number": c.case_number, "case_title": c.title}

    waiting: list[dict] = []
    handovers: list[dict] = []

    if ids:
        # Consultation summaries written but not confirmed yet.
        for b in (await session.execute(select(Brief).where(Brief.case_id.in_(ids), Brief.summary_status == "draft"))).scalars():
            waiting.append({
                "kind": "summary", "id": str(b.id), "tab": "consultations", "title": "Consultation summary to confirm",
                "detail": _snip(b.summary), "at": _iso(b.created_at), "mine": False, **ref(b.case_id),
            })

        # Drafts still being prepared.
        for d in (await session.execute(
            select(GeneratedDocument).where(GeneratedDocument.case_id.in_(ids), GeneratedDocument.status == "draft")
        )).scalars():
            waiting.append({
                "kind": "draft", "id": str(d.id), "tab": "drafting", "title": d.title or "Draft",
                "detail": "Draft waiting to be finalised", "at": _iso(d.updated_at or d.created_at),
                "mine": d.created_by == me, **ref(d.case_id),
            })

        # Client updates written but not approved.
        for u in (await session.execute(
            select(ClientUpdate).where(ClientUpdate.case_id.in_(ids), ClientUpdate.status == UpdateStatus.DRAFT)
        )).scalars():
            waiting.append({
                "kind": "client_update", "id": str(u.id), "tab": "client_updates", "title": "Client update to approve",
                "detail": _snip(u.content), "at": _iso(u.created_at), "language": u.language, "mine": False, **ref(u.case_id),
            })

        # Facts waiting for an advocate to verify, one line per case.
        fact_rows = await session.execute(
            select(CaseFact.case_id, func.count(CaseFact.id))
            .where(CaseFact.case_id.in_(ids), CaseFact.verification_status == VerificationStatus.UNVERIFIED)
            .group_by(CaseFact.case_id)
        )
        for case_id, n in fact_rows.all():
            waiting.append({
                "kind": "facts", "id": str(case_id), "tab": "facts", "count": int(n),
                "title": f"{n} fact{'s' if n != 1 else ''} to verify", "detail": "Check each against its source",
                "at": None, "mine": False, **ref(case_id),
            })

        # Handovers: a senior's drafts to release, and the ones released to this person.
        for h in (await session.execute(select(Handover).where(Handover.case_id.in_(ids)))).scalars():
            base = {"id": str(h.id), "tab": "handover", **ref(h.case_id)}
            if h.status == HandoverStatus.DRAFT and h.senior_id == me:
                waiting.append({
                    **base, "kind": "handover", "title": "Handover to release",
                    "detail": _snip(h.senior_instructions) or "Add your instructions, then release", "at": _iso(h.created_at), "mine": True,
                })
            if h.status == HandoverStatus.RELEASED and h.junior_id == me:
                handovers.append({
                    **base, "title": "Handover to read",
                    "detail": _snip(h.senior_instructions) or "Read the background and acknowledge it",
                    "released_at": _iso(h.released_at),
                })

    # What the rest of the team did lately (never the person's own actions, never page views).
    recent: list[dict] = []
    viewer_filter = await _visible_filter(session, current_user)
    since = datetime.now(timezone.utc) - timedelta(days=14)
    rows = await session.execute(
        select(AuditLog, User, Case)
        .join(User, User.id == AuditLog.user_id)
        .outerjoin(Case, Case.id == AuditLog.case_id)
        .where(viewer_filter, AuditLog.user_id != me, AuditLog.action.in_(_TEAM_ACTIONS), AuditLog.created_at >= since)
        .order_by(AuditLog.created_at.desc())
        .limit(8)
    )
    for a, u, c in rows.all():
        number = c.case_number if c else None
        recent.append({
            "id": str(a.id),
            "who": u.full_name,
            "role": u.role.value,
            "what": describe_audit(a.action, a.details or {}, u.full_name, number),
            "case_id": str(c.id) if c else None,
            "case_number": number,
            "case_title": c.title if c else None,
            "at": _iso(a.created_at),
        })

    return {"today": today.isoformat(), "waiting": waiting, "handovers": handovers, "recent": recent}
