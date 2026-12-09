"""
Team & roles: what each role may do, changed in the app.

  GET  /api/workspace/roles         the choices, the list of permissions and who holds what (any signed-in user)
  PUT  /api/workspace/roles         {"matrix": {"paralegal": ["verify_facts", ...]}}  save (needs "manage roles")
  POST /api/workspace/roles/reset   back to the standard access                         (needs "manage roles")
  GET  /api/workspace/roles/me      the signed-in user's own permissions

Saved choices are kept in `role_permissions` (only the differences from the defaults), applied at once and recorded in
the audit trail as "roles_changed". Senior advocates always keep "manage roles".
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_session
from models import AuditLog, User
from services import permissions as P

router = APIRouter(prefix="/api/workspace/roles", tags=["roles"])


class SaveRoles(BaseModel):
    # role -> every permission that role should have afterwards. Roles left out stay as they are.
    matrix: dict[str, list[str]] = Field(default_factory=dict)


def _view(user: User) -> dict:
    matrix = P.current_matrix()
    meta = P.meta()
    return {
        "roles": [{"key": r, "label": P.ROLE_LABELS[r], "description": P.ROLE_BLURBS[r]} for r in P.ROLES],
        "groups": [{"key": k, "label": label, "description": desc} for k, label, desc in P.GROUPS],
        "capabilities": [
            {
                "key": c.key,
                "label": c.label,
                "description": c.description,
                "group": c.group,
                "default_roles": [r for r in P.ROLES if r in c.default_roles],
                "locked_roles": [r for r in P.ROLES if r in c.locked_roles],
                "risk": c.risk,
            }
            for c in P.CAPABILITIES
        ],
        "matrix": {r: [c.key for c in P.CAPABILITIES if c.key in matrix[r]] for r in P.ROLES},
        "defaults": {r: [c.key for c in P.CAPABILITIES if c.key in P.DEFAULTS[r]] for r in P.ROLES},
        "customised": bool(meta.get("customised")),
        "updated_at": meta.get("updated_at"),
        "updated_by": meta.get("updated_by"),
        "can_edit": P.can(user, "manage_roles"),
        "mine": {"role": P.role_value(user), "capabilities": P.capabilities_of(user)},
    }


@router.get("")
async def get_roles(user: User = Depends(get_current_user)) -> dict:
    return _view(user)


@router.get("/me")
async def my_permissions(user: User = Depends(get_current_user)) -> dict:
    return {"role": P.role_value(user), "capabilities": P.capabilities_of(user)}


async def _commit(session: AsyncSession, request: Request, user: User, new_matrix: dict, *, reset: bool) -> dict:
    changes = await P.save_matrix(session, new_matrix, user.id)
    if changes:
        session.add(
            AuditLog(
                user_id=user.id,
                action="roles_changed",
                details={"changes": changes, "count": len(changes), "reset": reset},
                ip_address=request.client.host if request.client else None,
            )
        )
    await session.commit()
    P.adopt(new_matrix, customised=P.differs_from_defaults(new_matrix), updated_by=user.full_name)
    out = _view(user)
    out["changed"] = len(changes)
    return out


@router.put("")
async def save_roles(
    payload: SaveRoles,
    request: Request,
    user: User = Depends(P.require("manage_roles")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        proposed = P.validate(payload.matrix)
    except P.InvalidMatrix as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await _commit(session, request, user, proposed, reset=False)


@router.post("/reset")
async def reset_roles(
    request: Request,
    user: User = Depends(P.require("manage_roles")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await _commit(session, request, user, dict(P.DEFAULTS), reset=True)
