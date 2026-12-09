"""
Role rules for the records pipeline.

Verification is an advocate decision (PRD FR-17): senior and junior advocates verify,
reject and re-open facts and confirm summaries. Paralegals may suggest: they can add facts,
edit unverified facts and correct transcript lines, but nothing they do marks a record verified.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status

ADVOCATE_ROLES = {"senior_advocate", "junior_advocate"}


def role_value(user: Any) -> str:
    role = getattr(user, "role", None)
    return getattr(role, "value", role) or ""


def is_advocate(user: Any) -> bool:
    return role_value(user) in ADVOCATE_ROLES


def is_senior(user: Any) -> bool:
    return role_value(user) == "senior_advocate"


def require_advocate(user: Any, action: str = "do this") -> None:
    if not is_advocate(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only an advocate can {action}. You can suggest changes for an advocate to review.",
        )
