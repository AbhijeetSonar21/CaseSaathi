"""
Who can do what.

Every action a person might be stopped from doing is a named capability ("verify facts", "approve client updates").
The Team & roles page (see routers/roles.py) decides, per role, which capabilities are on. The built-in DEFAULTS
reproduce the access the app has always had, so a workspace that never opens that page behaves exactly as before.

  can(user, "verify_facts")                          -> bool, from the saved choices (cached in memory)
  Depends(require("approve_client_updates"))         -> the signed-in user, or a plain-language 403
  matrix_snapshot()/save_matrix()/reset_matrix()      -> used by the roles screen

Verification is an advocate decision (PRD FR-17): by default senior and junior advocates verify, reject and re-open
facts and confirm summaries. Paralegals may suggest: they can add facts, edit unverified facts and correct transcript
lines, but nothing they do marks a record verified. A firm can change that here; the choices are saved in
`role_permissions` (only the differences from the defaults) and every change is written to the audit trail.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from fastapi import Depends, HTTPException, status

logger = logging.getLogger("casesaathi.permissions")

SENIOR = "senior_advocate"
JUNIOR = "junior_advocate"
PARALEGAL = "paralegal"

ROLES: tuple[str, ...] = (SENIOR, JUNIOR, PARALEGAL)
ROLE_LABELS = {SENIOR: "Senior advocate", JUNIOR: "Junior advocate", PARALEGAL: "Paralegal"}
ROLE_BLURBS = {
    SENIOR: "Runs the practice and the final say on what is approved.",
    JUNIOR: "Works on cases day to day, under a senior advocate.",
    PARALEGAL: "Keeps the files, the court calendar and the task list in order.",
}
# Spoken in an error: "Ask {a senior advocate}".
_ROLE_ASK = {SENIOR: "a senior advocate", JUNIOR: "a junior advocate", PARALEGAL: "a paralegal"}

ADVOCATE_ROLES = {SENIOR, JUNIOR}

ALL = frozenset(ROLES)
ADVOCATES = frozenset(ADVOCATE_ROLES)
SENIOR_ONLY = frozenset({SENIOR})


@dataclass(frozen=True)
class Capability:
    key: str
    label: str
    description: str
    group: str
    # Finishes "Your role can't ...": "approve client updates".
    action: str
    default_roles: frozenset
    # Roles that can never lose it (so the workspace can't lock itself out).
    locked_roles: frozenset = frozenset()
    # Plain warning shown before a risky choice is saved (turning it on for another role).
    risk: str = ""


GROUPS: tuple[tuple[str, str, str], ...] = (
    ("cases", "Cases", "Opening, changing and closing a case."),
    ("case_file", "Case file", "What goes into a case and who confirms it."),
    ("court", "Court", "Hearings, court documents and court formats."),
    ("team", "Team & client", "Who works on a case, and what reaches the client."),
    ("workspace", "Workspace", "Settings that cover the whole practice."),
)

CAPABILITIES: tuple[Capability, ...] = (
    # ── Cases ──────────────────────────────────────────────────────────────
    Capability("create_cases", "Create cases", "Open a new case and become part of its team.", "cases",
               "create cases", ALL),
    Capability("edit_cases", "Edit, close and reopen cases", "Change case details and the client's contact details, close a case or reopen it.",
               "cases", "change, close or reopen cases", ADVOCATES),
    Capability("trash_cases", "Move cases to the Trash and restore them", "Send a case to the Trash Bin and bring it back.",
               "cases", "move cases to the Trash Bin or restore them", ADVOCATES),
    Capability("erase_cases", "Erase a case for good", "Permanently delete a case from the Trash, with all its records and files. This cannot be undone.",
               "cases", "permanently delete cases", SENIOR_ONLY,
               risk="Erasing a case removes every record and file in it for good."),
    # ── Case file ──────────────────────────────────────────────────────────
    Capability("record_consultations", "Record consultations", "Start a consultation, record or upload its audio and correct what was said.",
               "case_file", "record consultations", ALL),
    Capability("confirm_summaries", "Confirm summaries and case snapshots", "Confirm a consultation summary, and edit it or the case snapshot once it is confirmed.",
               "case_file", "confirm summaries or edit the case snapshot", ADVOCATES,
               risk="A confirmed summary is treated as the advocate's own word."),
    Capability("verify_facts", "Verify facts", "Verify, reject or re-open a fact, edit verified facts and clear unclear ones. Without this, edits are only suggestions.",
               "case_file", "verify facts", ADVOCATES,
               risk="Verified facts are what court drafts and client updates are written from."),
    Capability("upload_documents", "Upload documents", "Add files to a case.", "case_file", "upload documents", ALL),
    Capability("delete_documents", "Delete any document", "Remove any document from a case. Without this, a person can still remove a file they uploaded in the last 24 hours.",
               "case_file", "delete documents", ADVOCATES),
    Capability("research_web", "Research on the web", "Search the web for reported judgments and public legal sources about a matter. Only the kind of matter and its issues are sent, never names or case numbers.",
               "case_file", "research on the web", ADVOCATES),
    Capability("manage_tasks", "Manage tasks", "Add, assign, edit, complete and remove tasks.", "case_file", "manage tasks", ALL),
    Capability("restore_history", "Restore earlier versions", "Bring back an earlier version of a draft, snapshot, hearing, document or other record from its history. Without this, facts, tasks, transcript lines and summaries can still be restored.",
               "case_file", "restore earlier versions of records", ADVOCATES),
    # ── Court ──────────────────────────────────────────────────────────────
    Capability("manage_hearings", "Add and edit hearings", "Record hearings, court directions and next dates.", "court", "add or edit hearings", ALL),
    Capability("delete_hearings", "Delete hearings", "Remove a hearing from the court calendar.", "court", "delete hearings", ADVOCATES),
    Capability("create_drafts", "Create and edit court drafts", "Prepare, edit, rewrite and translate court documents, and remove drafts.",
               "court", "create or edit court drafts", ALL),
    Capability("finalize_drafts", "Finalise court drafts", "Mark a draft final, or reopen a finalised one for changes.",
               "court", "finalise court drafts", ADVOCATES,
               risk="A finalised draft is the version that gets filed."),
    Capability("export_drafts", "Export drafts to Word or PDF", "Download a court document as Word, PDF, text or web page.",
               "court", "export court drafts", ALL),
    Capability("manage_court_formats", "Manage the firm's court formats", "Change or delete formats uploaded by others and choose the firm's default format. Everyone can manage the formats they uploaded.",
               "court", "manage the firm's court formats", SENIOR_ONLY),
    # ── Team & client ──────────────────────────────────────────────────────
    Capability("manage_case_team", "Manage the case team", "Add people to a case, change their part, or remove them. Also lets this role see everyone in the practice.",
               "team", "change who is on a case", SENIOR_ONLY),
    Capability("write_client_updates", "Write client updates", "Write, edit and translate updates for the client. Others only see updates once approved.",
               "team", "write client updates", ADVOCATES),
    Capability("approve_client_updates", "Approve client updates", "Approve an update so it can be shared with the client.",
               "team", "approve client updates", SENIOR_ONLY,
               risk="An approved update can be shared with the client as it is."),
    Capability("send_client_updates", "Mark updates as sent", "Record that an approved update was shared with the client.",
               "team", "send client updates", ADVOCATES),
    Capability("write_handovers", "Write and release handovers", "Prepare a handover for a junior advocate and release it.",
               "team", "write or release handovers", SENIOR_ONLY),
    Capability("acknowledge_handovers", "Acknowledge handovers", "Confirm that a handover addressed to you has been read.",
               "team", "acknowledge handovers", frozenset({JUNIOR})),
    # ── Workspace ──────────────────────────────────────────────────────────
    Capability("view_full_audit", "See the full audit trail", "Names, email addresses, IP addresses and details of every entry, plus practice-wide activity such as court formats. Everyone can see the basic trail of their own cases.",
               "workspace", "see the full audit trail", SENIOR_ONLY),
    Capability("change_processing", "Change where the assistant runs", "Choose between the cloud, this computer and Demo Mode.",
               "workspace", "change where the assistant runs", SENIOR_ONLY),
    Capability("manage_team_accounts", "Add people to the workspace", "Create accounts for new team members.",
               "workspace", "add people to the workspace", SENIOR_ONLY),
    Capability("manage_roles", "Manage roles", "Change this page: what each role can do.",
               "workspace", "change what each role can do", SENIOR_ONLY, locked_roles=SENIOR_ONLY,
               risk="Anyone with this can change what every role is allowed to do."),
)

BY_KEY: dict[str, Capability] = {c.key: c for c in CAPABILITIES}
DEFAULTS: dict[str, frozenset] = {r: frozenset(c.key for c in CAPABILITIES if r in c.default_roles) for r in ROLES}
LOCKED: dict[str, frozenset] = {r: frozenset(c.key for c in CAPABILITIES if r in c.locked_roles) for r in ROLES}

# How long a process trusts what it loaded before asking the database again (a save refreshes it at once).
_TTL_S = 30.0
_matrix: Optional[dict[str, frozenset]] = None
_loaded_at: float = 0.0
_meta: dict[str, Any] = {"customised": False, "updated_at": None, "updated_by": None}


# ─────────────────────────────────────────────────────────────────────────────
# Reading
# ─────────────────────────────────────────────────────────────────────────────


def role_value(user: Any) -> str:
    role = getattr(user, "role", None)
    return getattr(role, "value", role) or ""


def is_advocate(user: Any) -> bool:
    return role_value(user) in ADVOCATE_ROLES


def is_senior(user: Any) -> bool:
    return role_value(user) == SENIOR


def current_matrix() -> dict[str, frozenset]:
    return _matrix if _matrix is not None else dict(DEFAULTS)


def can(user: Any, capability: str) -> bool:
    """Whether the user's role is allowed to do this right now."""
    if capability not in BY_KEY:
        raise KeyError(f"Unknown capability: {capability}")
    return capability in current_matrix().get(role_value(user), frozenset())


def capabilities_of(user: Any) -> list[str]:
    """The capabilities this user holds, in display order (sent to the app so it can disable what is not allowed)."""
    held = current_matrix().get(role_value(user), frozenset())
    return [c.key for c in CAPABILITIES if c.key in held]


def sees_client_update_drafts(user: Any) -> bool:
    """Drafts of client updates are for the people who write, approve or send them; everyone else sees approved and sent ones."""
    return can(user, "write_client_updates") or can(user, "approve_client_updates") or can(user, "send_client_updates")


def roles_with(capability: str) -> list[str]:
    m = current_matrix()
    return [r for r in ROLES if capability in m.get(r, frozenset())]


def _ask_phrase(roles: list[str]) -> str:
    held = set(roles)
    if not held:
        return ""
    if held == ADVOCATES:
        return "an advocate"
    return " or ".join(_ROLE_ASK[r] for r in ROLES if r in held)


def who_can(capability: str) -> str:
    """"an advocate", "a senior advocate" ... : who to ask for this (empty when no role has it)."""
    return _ask_phrase(roles_with(capability))


def denied_message(capability: str) -> str:
    cap = BY_KEY[capability]
    ask = _ask_phrase(roles_with(capability))
    if not ask:
        return f"Your role can't {cap.action}. No role has this permission right now. A senior advocate can change that in Team & roles."
    return f"Your role can't {cap.action}. Ask {ask}."


def forbid(capability: str, message: Optional[str] = None) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message or denied_message(capability))


def check(user: Any, capability: str, message: Optional[str] = None) -> None:
    """Raise a plain 403 unless the user's role has the capability. For checks inside an endpoint body."""
    if not can(user, capability):
        raise forbid(capability, message)


def require_advocate(user: Any, action: str = "do this") -> None:
    """Kept for older call sites: advocates only, whatever the saved choices say."""
    if not is_advocate(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only an advocate can {action}. You can suggest changes for an advocate to review.",
        )


def require(capability: str):
    """FastAPI dependency: the signed-in user if their role has the capability, otherwise a plain 403.

    Usage:  current_user: User = Depends(require("approve_client_updates"))
    """
    if capability not in BY_KEY:
        raise KeyError(f"Unknown capability: {capability}")

    from auth import get_current_user  # late: auth imports this module while it loads

    async def _checker(current_user=Depends(get_current_user)):
        check(current_user, capability)
        return current_user

    _checker.__name__ = f"require_{capability}"
    return _checker


# ─────────────────────────────────────────────────────────────────────────────
# Loading and saving
# ─────────────────────────────────────────────────────────────────────────────


def _build(overrides: Iterable[tuple[str, str, bool]]) -> dict[str, frozenset]:
    built = {r: set(DEFAULTS[r]) for r in ROLES}
    for role, cap, allowed in overrides:
        if role not in built or cap not in BY_KEY:
            continue  # a role or capability that no longer exists
        (built[role].add if allowed else built[role].discard)(cap)
    for role, keys in LOCKED.items():  # locked choices can't be lost, whatever is stored
        built[role] |= keys
    return {r: frozenset(v) for r, v in built.items()}


def _diff(matrix: dict[str, frozenset]) -> list[tuple[str, str, bool]]:
    """What differs from the defaults, as rows to store."""
    out = []
    for r in ROLES:
        for c in CAPABILITIES:
            has = c.key in matrix.get(r, frozenset())
            if has != (c.key in DEFAULTS[r]):
                out.append((r, c.key, has))
    return out


def differs_from_defaults(matrix: dict[str, frozenset]) -> bool:
    return bool(_diff(matrix))


async def load(session=None) -> dict[str, frozenset]:
    """Read the saved choices into memory (defaults when nothing is saved, or the table is not there yet)."""
    global _matrix, _loaded_at, _meta
    from sqlalchemy import select

    from database import async_session_factory
    from models import RolePermission, User

    async def _read(s):
        rows = (await s.execute(select(RolePermission))).scalars().all()
        who = None
        latest = max((r.updated_at for r in rows if r.updated_at), default=None)
        last = max(rows, key=lambda r: r.updated_at.timestamp() if r.updated_at else 0.0) if rows else None
        if last is not None and last.updated_by:
            u = await s.get(User, last.updated_by)
            who = u.full_name if u else None
        return rows, latest, who

    try:
        if session is not None:
            rows, latest, who = await _read(session)
        else:
            async with async_session_factory() as s:
                rows, latest, who = await _read(s)
    except Exception as exc:  # never lock people out because the table is missing or the database blinked
        logger.warning("saved roles not loaded, using the defaults: %s", type(exc).__name__)
        if _matrix is None:
            _matrix = dict(DEFAULTS)
        _loaded_at = time.monotonic()
        return _matrix
    _matrix = _build((r.role, r.capability, bool(r.allowed)) for r in rows)
    _meta = {"customised": bool(rows), "updated_at": latest.isoformat() if latest else None, "updated_by": who}
    _loaded_at = time.monotonic()
    return _matrix


async def ensure_loaded() -> None:
    if _matrix is None or time.monotonic() - _loaded_at > _TTL_S:
        await load()


def reset_cache() -> None:
    """Forget what was loaded (the next request reads the database again). Used by tests."""
    global _matrix, _loaded_at, _meta
    _matrix, _loaded_at = None, 0.0
    _meta = {"customised": False, "updated_at": None, "updated_by": None}


class InvalidMatrix(ValueError):
    pass


def validate(proposed: dict[str, Iterable[str]], current: Optional[dict[str, frozenset]] = None) -> dict[str, frozenset]:
    """The full matrix after applying `proposed` (roles not mentioned keep what they have). Raises InvalidMatrix."""
    base = dict(current if current is not None else current_matrix())
    for role, keys in proposed.items():
        if role not in ROLES:
            raise InvalidMatrix("That role doesn't exist.")
        keys = list(keys)
        unknown = [k for k in keys if k not in BY_KEY]
        if unknown:
            raise InvalidMatrix("One of the permissions you chose doesn't exist.")
        base[role] = frozenset(keys)
    for role, locked in LOCKED.items():
        missing = locked - base.get(role, frozenset())
        if missing:
            labels = ", ".join(BY_KEY[k].label.lower() for k in sorted(missing))
            raise InvalidMatrix(f"{ROLE_LABELS[role]}s always keep \"{labels}\", so the workspace can't be locked out.")
    return {r: frozenset(base.get(r, frozenset())) for r in ROLES}


def changes_between(before: dict[str, frozenset], after: dict[str, frozenset]) -> list[dict]:
    out = []
    for c in CAPABILITIES:
        for r in ROLES:
            was, now = c.key in before.get(r, frozenset()), c.key in after.get(r, frozenset())
            if was != now:
                out.append({"capability": c.key, "capability_label": c.label, "role": r, "role_label": ROLE_LABELS[r], "allowed": now})
    return out


async def save_matrix(session, new_matrix: dict[str, frozenset], user_id) -> list[dict]:
    """Store the choices (only the differences from the defaults), refresh the memory copy, return what changed.
    The caller commits."""
    from sqlalchemy import delete

    from models import RolePermission

    before = current_matrix()
    changes = changes_between(before, new_matrix)
    await session.execute(delete(RolePermission))
    for role, cap, allowed in _diff(new_matrix):
        session.add(RolePermission(role=role, capability=cap, allowed=allowed, updated_by=user_id))
    return changes


def adopt(new_matrix: dict[str, frozenset], *, customised: bool, updated_by: Optional[str]) -> None:
    """Use the choices that were just committed (called after the commit, so a failed save changes nothing)."""
    global _matrix, _loaded_at, _meta
    from datetime import datetime, timezone

    _matrix = {r: frozenset(new_matrix.get(r, frozenset())) for r in ROLES}
    _loaded_at = time.monotonic()
    _meta = {"customised": customised, "updated_at": datetime.now(timezone.utc).isoformat() if customised else None, "updated_by": updated_by if customised else None}


def meta() -> dict[str, Any]:
    return dict(_meta)
