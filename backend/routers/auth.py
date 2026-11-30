"""
CaseSaathi Auth Router — JWT login, 1-click demo login, registration,
and Senior Advocate team onboarding with unique email & phone validation.
"""

from __future__ import annotations

import re
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_role,
    verify_password,
)
from config import settings
from database import get_session
from models import AuditLog, CaseParticipant, User, UserRole

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

DEMO_EMAILS = {
    "adv.sharma@casesaathi.in",
    "jr.verma@casesaathi.in",
    "clerk.nair@casesaathi.in",
}


class LoginRequest(BaseModel):
    email: str  # accepts email or phone number
    password: str


class DemoLoginRequest(BaseModel):
    email: str


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: str
    phone: str
    password: str = Field(..., min_length=6, max_length=128)
    role: UserRole = UserRole.JUNIOR_ADVOCATE
    preferred_language: str = "en"


class CreateTeamUserRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: str
    phone: str
    password: str = Field(..., min_length=6, max_length=128)
    role: UserRole = UserRole.JUNIOR_ADVOCATE
    preferred_language: str = "en"
    assign_case_id: Optional[str] = None


def _normalize_phone(raw_phone: str) -> str:
    """Normalize mobile number into +91XXXXXXXXXX requiring strictly 10 digits (or +91 + 10 digits)."""
    digits_only = re.sub(r"\D", "", raw_phone or "")
    if len(digits_only) == 10:
        return f"+91{digits_only}"
    if len(digits_only) == 12 and digits_only.startswith("91"):
        return f"+{digits_only}"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Mobile number must be exactly 10 digits",
    )


async def _validate_unique_credentials(
    session: AsyncSession,
    raw_email: str,
    raw_phone: str,
) -> tuple[str, str]:
    """Ensure email and phone are valid, distinct from each other, and unique across all users."""
    email = (raw_email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valid email address is required",
        )

    phone = _normalize_phone(raw_phone)
    if email == phone.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email and phone number cannot be the same",
        )

    existing_email = await session.execute(select(User).where(User.email == email))
    if existing_email.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists",
        )

    existing_phone = await session.execute(select(User).where(User.phone == phone))
    if existing_phone.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this phone number already exists",
        )

    return email, phone


def _user_payload(user: User, token: str) -> dict:
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "phone": user.phone,
            "full_name": user.full_name,
            "role": user.role.value,
            "preferred_language": user.preferred_language,
        },
        "demo_mode": settings.is_demo_mode,
    }


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Authenticate via email (or phone number) and password, returning a JWT Bearer token."""
    identifier = payload.email.strip().lower()
    maybe_phone: Optional[str] = None
    if "@" not in identifier:
        digits = re.sub(r"\D", "", identifier)
        if len(digits) == 10:
            maybe_phone = f"+91{digits}"
        elif len(digits) >= 10:
            maybe_phone = f"+{digits}"

    cond = (
        or_(User.email == identifier, User.phone == maybe_phone)
        if maybe_phone
        else (User.email == identifier)
    )
    res = await session.execute(select(User).where(cond))
    user = res.scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/phone or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )

    token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        role=user.role.value,
    )
    session.add(
        AuditLog(
            user_id=user.id,
            action="user_login",
            details={"method": "password", "email": user.email},
            ip_address=request.client.host if request.client else None,
        )
    )
    await session.commit()
    return _user_payload(user, token)


@router.post("/demo-login")
async def demo_login(
    payload: DemoLoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """One-click demo login for the 3 seeded legal roles."""
    email = payload.email.strip().lower()
    if email not in DEMO_EMAILS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is not a configured demo account",
        )

    res = await session.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo user not found in database",
        )

    token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        role=user.role.value,
    )
    session.add(
        AuditLog(
            user_id=user.id,
            action="user_login",
            details={"method": "demo_quick_login", "email": user.email},
            ip_address=request.client.host if request.client else None,
        )
    )
    await session.commit()
    return _user_payload(user, token)


@router.get("/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Return current authenticated user profile and active AI provider status."""
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "phone": current_user.phone,
        "full_name": current_user.full_name,
        "role": current_user.role.value,
        "preferred_language": current_user.preferred_language,
        "demo_mode": settings.is_demo_mode,
        "speech_provider": settings.speech_provider_name,
        "llm_provider": settings.llm_provider_name,
    }


@router.get("/users")
async def list_firm_users(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List active firm users for case participant & task assignment."""
    res = await session.execute(
        select(User).where(User.is_active.is_(True)).order_by(User.full_name)
    )
    users = res.scalars().all()
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "phone": u.phone,
            "full_name": u.full_name,
            "role": u.role.value,
            "preferred_language": u.preferred_language,
        }
        for u in users
    ]


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Self-service registration enforcing unique email and phone credentials."""
    email, phone = await _validate_unique_credentials(
        session, payload.email, payload.phone
    )

    user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        preferred_language=payload.preferred_language.lower()[:10],
    )
    session.add(user)
    await session.flush()

    token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        role=user.role.value,
    )
    session.add(
        AuditLog(
            user_id=user.id,
            action="user_registered",
            details={"email": user.email, "phone": user.phone, "role": user.role.value},
            ip_address=request.client.host if request.client else None,
        )
    )
    await session.commit()
    return _user_payload(user, token)


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_team_member(
    payload: CreateTeamUserRequest,
    request: Request,
    current_user: User = Depends(require_role("senior_advocate")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate creates a new team member with unique email & phone credentials."""
    email, phone = await _validate_unique_credentials(
        session, payload.email, payload.phone
    )

    new_user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        preferred_language=payload.preferred_language.lower()[:10],
    )
    session.add(new_user)
    await session.flush()

    assigned_case_uuid: Optional[uuid.UUID] = None
    if payload.assign_case_id:
        try:
            assigned_case_uuid = uuid.UUID(payload.assign_case_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid case ID")

        part_check = await session.execute(
            select(CaseParticipant).where(
                CaseParticipant.case_id == assigned_case_uuid,
                CaseParticipant.user_id == current_user.id,
            )
        )
        if part_check.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=403,
                detail="You can only assign team members to cases you participate in",
            )

        case_role = (
            "paralegal"
            if payload.role == UserRole.PARALEGAL
            else "assisting_advocate"
        )
        session.add(
            CaseParticipant(
                case_id=assigned_case_uuid,
                user_id=new_user.id,
                role=case_role,
            )
        )

    session.add(
        AuditLog(
            user_id=current_user.id,
            case_id=assigned_case_uuid,
            action="team_member_created",
            details={
                "created_user_id": str(new_user.id),
                "email": new_user.email,
                "phone": new_user.phone,
                "role": new_user.role.value,
                "assigned_case_id": str(assigned_case_uuid) if assigned_case_uuid else None,
            },
            ip_address=request.client.host if request.client else None,
        )
    )
    await session.commit()

    return {
        "id": str(new_user.id),
        "email": new_user.email,
        "phone": new_user.phone,
        "full_name": new_user.full_name,
        "role": new_user.role.value,
        "preferred_language": new_user.preferred_language,
        "assigned_case_id": str(assigned_case_uuid) if assigned_case_uuid else None,
    }
