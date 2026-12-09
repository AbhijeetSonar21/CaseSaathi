"""
CaseSaathi Auth Router — JWT login, 1-click demo login, registration,
and Senior Advocate team onboarding with unique email & phone validation.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from config import settings
from database import get_session
from models import AuditLog, Case, CaseParticipant, User, UserRole
from services import permissions
from services.languages import normalize_language

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

DEMO_EMAILS = {
    "adv.sharma@casesaathi.in",
    "jr.verma@casesaathi.in",
    "clerk.nair@casesaathi.in",
}

MAX_PASSWORD_BYTES = 72  # bcrypt ignores everything after 72 bytes, so longer passwords are refused


def _check_password_bytes(value: str) -> str:
    if len((value or "").encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError("Password must be at most 72 characters")
    return value


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=255)  # accepts email or phone number
    password: str = Field(..., max_length=200)


class DemoLoginRequest(BaseModel):
    email: str


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: str = Field(..., max_length=255)
    phone: str = Field(..., max_length=40)
    password: str = Field(..., min_length=6, max_length=128)
    role: UserRole = UserRole.JUNIOR_ADVOCATE
    preferred_language: str = Field(default="en", max_length=40)

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, value: str) -> str:
        return _check_password_bytes(value)


class CreateTeamUserRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: str = Field(..., max_length=255)
    phone: str = Field(..., max_length=40)
    password: str = Field(..., min_length=6, max_length=128)
    role: UserRole = UserRole.JUNIOR_ADVOCATE
    preferred_language: str = Field(default="en", max_length=40)
    assign_case_id: Optional[str] = Field(default=None, max_length=64)

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, value: str) -> str:
        return _check_password_bytes(value)


class UpdateProfileRequest(BaseModel):
    """Everything optional. `reading_language` may be null or "" to clear it (falls back to preferred_language)."""

    preferred_language: Optional[str] = Field(default=None, max_length=40)
    reading_language: Optional[str] = Field(default=None, max_length=40)
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=40)


# ── Helpers: language, sign-in throttle ────────────────

def _language_or_400(raw: Optional[str], default: str = "en") -> str:
    """Registry code for `raw`; `default` when blank; 400 "Unsupported language" otherwise."""
    if raw is None or not str(raw).strip():
        return default
    code = normalize_language(raw)
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported language")
    return code


def effective_reading_language(user: User) -> str:
    """Language the user reads translated case content in."""
    return (
        normalize_language(getattr(user, "reading_language", None))
        or normalize_language(user.preferred_language)
        or "en"
    )


# In-memory sign-in failure log (per process). Keys: "<identifier>|<ip>" and "<identifier>".
_login_failures: dict[str, list[float]] = {}
_dummy_hash: Optional[str] = None


def _throttle_keys(identifier: str, request: Request) -> list[str]:
    ip = request.client.host if request.client else "unknown"
    ident = identifier.strip().lower()[:255]
    return [f"{ident}|{ip}", ident]


def _recent_failures(key: str, now: float) -> list[float]:
    window = float(settings.LOGIN_LOCKOUT_SECONDS)
    recent = [t for t in _login_failures.get(key, []) if now - t < window]
    if recent:
        _login_failures[key] = recent
    else:
        _login_failures.pop(key, None)
    return recent


def _login_locked(keys: list[str]) -> bool:
    now = time.monotonic()
    return any(len(_recent_failures(k, now)) >= settings.LOGIN_MAX_FAILURES for k in keys)


def _register_login_failure(keys: list[str]) -> None:
    now = time.monotonic()
    for k in keys:
        _login_failures.setdefault(k, []).append(now)
    if len(_login_failures) > 5000:  # keep the table bounded
        for k in list(_login_failures)[:1000]:
            _login_failures.pop(k, None)


def _clear_login_failures(keys: list[str]) -> None:
    for k in keys:
        _login_failures.pop(k, None)


def _dummy_verify(password: str) -> None:
    """Spend the same time as a real check so unknown accounts can't be told apart by timing."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("casesaathi-dummy-password")
    verify_password(password, _dummy_hash)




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
            "reading_language": user.reading_language,
            "effective_reading_language": effective_reading_language(user),
            "capabilities": permissions.capabilities_of(user),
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
    throttle_keys = _throttle_keys(identifier, request)
    if _login_locked(throttle_keys):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-in attempts. Try again in a few minutes.",
        )
    if len(payload.password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must be at most 72 characters")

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

    if user is None:
        _dummy_verify(payload.password)
    if user is None or not verify_password(payload.password, user.password_hash):
        _register_login_failure(throttle_keys)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/phone or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )
    _clear_login_failures(throttle_keys)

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
    await permissions.ensure_loaded()
    return _user_payload(user, token)


@router.post("/demo-login")
async def demo_login(
    payload: DemoLoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """One-click demo login for the 3 seeded legal roles (switch off with DEMO_LOGIN_ENABLED=false)."""
    if not settings.DEMO_LOGIN_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="One-click demo sign-in is turned off on this server",
        )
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
    await permissions.ensure_loaded()
    return _user_payload(user, token)


def _me_payload(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "phone": user.phone,
        "full_name": user.full_name,
        "role": user.role.value,
        "preferred_language": user.preferred_language,
        "reading_language": user.reading_language,
        "effective_reading_language": effective_reading_language(user),
        "capabilities": permissions.capabilities_of(user),
        "demo_mode": settings.is_demo_mode,
        "speech_provider": settings.speech_provider_name,
        "llm_provider": settings.llm_provider_name,
        # Every engine runs on this computer (nothing is sent to an outside service).
        "on_device": settings.local_only,
        # Cloud engines first, with this computer taking over when they are busy or out of quota.
        "on_device_backup": (settings.has_gemini or settings.has_sarvam) and (settings.has_local_llm or settings.has_local_speech),
    }


@router.get("/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Return current authenticated user profile and active AI provider status."""
    return _me_payload(current_user)


@router.patch("/me")
async def update_me(
    payload: UpdateProfileRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Update the signed-in user's profile: name, phone, interface language and reading language."""
    sent = payload.model_fields_set
    changed: list[str] = []

    if "preferred_language" in sent:
        if payload.preferred_language is None or not payload.preferred_language.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported language")
        code = _language_or_400(payload.preferred_language)
        if code != current_user.preferred_language:
            current_user.preferred_language = code
            changed.append("preferred_language")
    if "reading_language" in sent:
        raw = payload.reading_language
        code = None if raw is None or not raw.strip() else _language_or_400(raw)
        if code != current_user.reading_language:
            current_user.reading_language = code
            changed.append("reading_language")
    if "full_name" in sent and payload.full_name is not None:
        name = payload.full_name.strip()
        if len(name) < 2:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter your full name")
        if name != current_user.full_name:
            current_user.full_name = name
            changed.append("full_name")
    if "phone" in sent and payload.phone is not None:
        phone = _normalize_phone(payload.phone)
        if phone != current_user.phone:
            clash = await session.execute(
                select(User.id).where(User.phone == phone, User.id != current_user.id).limit(1)
            )
            if clash.scalar_one_or_none() is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="An account with this phone number already exists",
                )
            current_user.phone = phone
            changed.append("phone")

    if changed:
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="profile_updated",
                details={"changed_fields": changed},
                ip_address=request.client.host if request.client else None,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="An account with this phone number already exists",
            )
    return _me_payload(current_user)


@router.get("/users")
async def list_firm_users(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Directory for case participant & task assignment.

    Senior advocates see every active user (they onboard and assign team members). Everyone else sees
    only themselves and the people they share at least one (non-trashed) case with.
    """
    query = select(User).where(User.is_active.is_(True))
    if not (permissions.can(current_user, "manage_team_accounts") or permissions.can(current_user, "manage_case_team")):
        my_cases = (
            select(CaseParticipant.case_id)
            .join(Case, Case.id == CaseParticipant.case_id)
            .where(CaseParticipant.user_id == current_user.id, Case.deleted_at.is_(None))
        )
        teammates = select(CaseParticipant.user_id).where(CaseParticipant.case_id.in_(my_cases))
        query = query.where(or_(User.id == current_user.id, User.id.in_(teammates)))
    res = await session.execute(query.order_by(User.full_name))
    users = res.scalars().all()
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "phone": u.phone,
            "full_name": u.full_name,
            "role": u.role.value,
            "preferred_language": u.preferred_language,
            "reading_language": u.reading_language,
            "effective_reading_language": effective_reading_language(u),
        }
        for u in users
    ]


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Self-service registration enforcing unique email and phone credentials.

    Senior advocate accounts are not self-service (unless ALLOW_SELF_REGISTER_SENIOR is set):
    an existing senior advocate onboards them through POST /api/auth/users.
    """
    if payload.role == UserRole.SENIOR_ADVOCATE and not settings.ALLOW_SELF_REGISTER_SENIOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Senior advocate accounts are created by an existing senior advocate",
        )
    language = _language_or_400(payload.preferred_language)
    email, phone = await _validate_unique_credentials(
        session, payload.email, payload.phone
    )

    user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        preferred_language=language,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email or phone number already exists",
        )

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
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email or phone number already exists",
        )
    await permissions.ensure_loaded()
    return _user_payload(user, token)


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_team_member(
    payload: CreateTeamUserRequest,
    request: Request,
    current_user: User = Depends(permissions.require("manage_team_accounts")),
    session: AsyncSession = Depends(get_session),
):
    """Senior Advocate creates a new team member with unique email & phone credentials."""
    language = _language_or_400(payload.preferred_language)
    assigned_case_uuid: Optional[uuid.UUID] = None
    if payload.assign_case_id:
        try:
            assigned_case_uuid = uuid.UUID(payload.assign_case_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid case ID")
    email, phone = await _validate_unique_credentials(
        session, payload.email, payload.phone
    )

    new_user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        preferred_language=language,
    )
    session.add(new_user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email or phone number already exists",
        )

    if assigned_case_uuid is not None:
        # Not a participant (or no such case): the same 403 either way, so case ids can't be probed.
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
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email or phone number already exists",
        )

    return {
        "id": str(new_user.id),
        "email": new_user.email,
        "phone": new_user.phone,
        "full_name": new_user.full_name,
        "role": new_user.role.value,
        "preferred_language": new_user.preferred_language,
        "assigned_case_id": str(assigned_case_uuid) if assigned_case_uuid else None,
    }
