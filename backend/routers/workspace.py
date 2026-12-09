"""
Where the assistant runs, chosen in the app after `docker compose up`:

  cloud   the cloud services (needs the keys in .env); this computer is the automatic backup once it is set up
  local   this computer only; case records never leave it (one-time download of the on-device engines)
  demo    sample content, no service needed

  GET  /api/workspace/processing          current choice, what is available, set-up progress
  PUT  /api/workspace/processing          {"mode": "cloud" | "local" | "demo"}            (senior advocates)
  POST /api/workspace/processing/setup    {"switch": true}  download the on-device engines, then switch to them

The choice is saved (it outlives restarts) and recorded in the audit trail. Until one is made, AI_MODE decides
(default auto: cloud with keys, otherwise this computer when it is set up, otherwise Demo Mode).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from auth import get_current_user
from config import LOCAL_READY, settings
from database import async_session_factory
from models import AppSetting, AuditLog, User
from providers import local_ai
from services import permissions

logger = logging.getLogger("casesaathi.workspace")
router = APIRouter(prefix="/api/workspace", tags=["workspace"])

KEY = "processing"
PROBE_EVERY_S = 30.0
SETUP_SPEECH_WAIT_S = 900.0
_STARTUP_MODE = (settings.AI_MODE or "auto").strip().lower()

_last_probe: dict[str, Any] = {}
_setup: dict[str, Any] = {"state": "idle", "step": "", "percent": 0, "error": ""}
_setup_task: Optional[asyncio.Task] = None


# ─────────────────────────────────────────────────────────────────────────────
# State
# ─────────────────────────────────────────────────────────────────────────────


def cloud_configured() -> bool:
    return bool(settings.GEMINI_API_KEY.strip() or settings.SARVAM_API_KEY.strip())


def local_configured() -> bool:
    return bool(settings.LOCAL_LLM_URL.strip() and settings.LOCAL_LLM_MODEL.strip())


def local_installed() -> bool:
    return LOCAL_READY.get("writer") is True and (not settings.LOCAL_EMBEDDING_MODEL.strip() or LOCAL_READY.get("search") is True)


def current_choice() -> str:
    mode = settings.ai_mode
    if mode in ("local", "demo"):
        return mode
    if settings.is_demo_mode:
        return "demo"
    return "local" if settings.local_only else "cloud"  # auto without keys runs on this computer once it is set up


def apply(choice: str) -> None:
    """cloud -> cloud first with this computer as the backup once set up (cloud only when started with AI_MODE=cloud)."""
    if choice in ("local", "demo"):
        settings.AI_MODE = choice
    else:
        settings.AI_MODE = "cloud" if _STARTUP_MODE == "cloud" else "auto"


async def refresh() -> dict:
    """Re-check the on-device engines now."""
    global _last_probe
    if local_configured() or settings.LOCAL_SPEECH_URL.strip():
        _last_probe = await local_ai.probe()
    else:
        _last_probe = {"runner_reachable": False, "manageable": False, "writer": False, "search": False, "speech": False}
        LOCAL_READY.update(writer=False, search=False, speech=False)
    return _last_probe


def _local_reason() -> str:
    if not local_configured():
        return "Not set up on this installation."
    if not _last_probe.get("runner_reachable"):
        return "Turn on Docker Model Runner in Docker Desktop (Settings → AI), then try again."
    if local_installed():
        return ""
    if not _last_probe.get("manageable"):
        return "Install the on-device engines in your runner first."
    return "One-time download of about 6 GB."


def state(user: Optional[User] = None) -> dict:
    installed = local_installed()
    return {
        "mode": current_choice(),
        "can_change": bool(user and permissions.can(user, "change_processing")),
        "options": {
            "cloud": {"available": cloud_configured(), "note": "" if cloud_configured() else "Add the service keys to .env to use this."},
            "local": {
                "available": local_configured() and bool(_last_probe.get("runner_reachable")),
                "installed": installed,
                "can_install": bool(_last_probe.get("manageable")),
                "note": _local_reason(),
            },
            "demo": {"available": True, "note": ""},
        },
        "local_backup": settings.ai_mode == "auto" and installed,
        "local_answering": settings.ai_mode != "local" or bool(_last_probe.get("runner_reachable")),
        "setup": dict(_setup),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Start-up and background check
# ─────────────────────────────────────────────────────────────────────────────


async def on_startup() -> None:
    """Check the engines, re-apply the saved choice and warm the on-device engines when they are in use."""
    try:
        await asyncio.wait_for(refresh(), timeout=6.0)
    except Exception:
        pass
    try:
        async with async_session_factory() as session:
            row = await session.get(AppSetting, KEY)
        if row and row.value in ("cloud", "local", "demo"):
            if row.value != "cloud" or cloud_configured():
                apply(row.value)
    except Exception as exc:  # the table appears with the first start-up; never block start-up on it
        logger.warning("saved processing choice not loaded: %s", type(exc).__name__)
    if settings.ai_mode in ("local", "auto") and local_installed():
        asyncio.create_task(_warm_local())


async def _warm_local() -> None:
    await local_ai.configure_writer()
    await local_ai.prepare_speech()


async def keep_checking() -> None:
    """Background loop: keep LOCAL_READY current, so a runner that is stopped or set up later is noticed."""
    while True:
        await asyncio.sleep(PROBE_EVERY_S)
        try:
            await refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Changing it
# ─────────────────────────────────────────────────────────────────────────────


async def _save(choice: str, user_id: Optional[uuid.UUID], ip: Optional[str]) -> None:
    before = current_choice()
    async with async_session_factory() as session:
        row = await session.get(AppSetting, KEY)
        if row is None:
            session.add(AppSetting(key=KEY, value=choice, updated_by=user_id))
        else:
            row.value, row.updated_by = choice, user_id
        if before != choice and user_id is not None:
            session.add(AuditLog(user_id=user_id, action="processing_changed", details={"from": before, "to": choice}, ip_address=ip))
        await session.commit()
    apply(choice)
    if before != choice:
        from main import _warm_search_index  # re-index search for the engine now in use, in the background

        asyncio.create_task(_warm_search_index())


def _require_senior(user: User) -> None:
    permissions.check(user, "change_processing", "Only a senior advocate can change where the assistant runs." if permissions.roles_with("change_processing") == [permissions.SENIOR] else None)


class ProcessingChoice(BaseModel):
    mode: Literal["cloud", "local", "demo"]


class SetupRequest(BaseModel):
    switch: bool = True


@router.get("/processing")
async def get_processing(user: User = Depends(get_current_user)) -> dict:
    try:
        await asyncio.wait_for(refresh(), timeout=5.0)
    except Exception:
        pass
    return state(user)


@router.put("/processing")
async def set_processing(
    payload: ProcessingChoice,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict:
    _require_senior(user)
    if payload.mode == "cloud" and not cloud_configured():
        raise HTTPException(409, "Add the service keys to .env to use the cloud.")
    if payload.mode == "local":
        await refresh()
        if not local_installed():
            raise HTTPException(409, "Set up this computer first: " + (_local_reason() or "the on-device engines are not installed."))
    await _save(payload.mode, user.id, request.client.host if request.client else None)
    if payload.mode == "local":
        asyncio.create_task(_warm_local())
    return state(user)


async def _run_setup(switch: bool, user_id: uuid.UUID, ip: Optional[str]) -> None:
    steps = [
        ("writer", "Downloading the writing engine", settings.LOCAL_LLM_MODEL, 80),
        ("search", "Downloading the search engine", settings.LOCAL_EMBEDDING_MODEL, 8),
    ]
    done = 0

    def progress(weight: int, label: str):
        def _f(fraction: float) -> None:
            _setup.update(step=label, percent=min(99, int(done + weight * fraction)))

        return _f

    try:
        _setup.update(state="running", error="", percent=0, step="Starting")
        for _key, label, model, weight in steps:
            if model.strip():
                _setup.update(step=label)
                await local_ai.pull(model, progress(weight, label))
            done += weight
        await local_ai.configure_writer()
        _setup.update(step="Preparing speech for Hindi, Marathi, Telugu and English", percent=done)
        await local_ai.prepare_speech(wait_s=SETUP_SPEECH_WAIT_S, on_progress=progress(12, "Preparing speech for Hindi, Marathi, Telugu and English"))
        await refresh()
        if not local_installed():
            raise local_ai.LocalUnavailable("the engines downloaded but are not answering yet")
        if switch:
            await _save("local", user_id, ip)
        _setup.update(state="done", step="Ready", percent=100)
    except asyncio.CancelledError:
        _setup.update(state="failed", error="Set-up was interrupted.")
        raise
    except Exception as exc:
        logger.warning("on-device set-up failed: %s", exc)
        _setup.update(state="failed", error="The download stopped. Check the internet connection and free disk space, then try again.")


@router.post("/processing/setup")
async def setup_local(payload: SetupRequest, request: Request, user: User = Depends(get_current_user)) -> dict:
    """Download the on-device engines once (through Docker Model Runner), then switch to them when asked."""
    global _setup_task
    _require_senior(user)
    await refresh()
    if not local_configured() or not _last_probe.get("runner_reachable"):
        raise HTTPException(409, _local_reason())
    if not _last_probe.get("manageable") and not local_installed():
        raise HTTPException(409, _local_reason())
    if _setup_task is None or _setup_task.done():
        _setup.update(state="running", error="", percent=0, step="Starting")  # before replying, so the page starts polling
        _setup_task = asyncio.create_task(_run_setup(payload.switch, user.id, request.client.host if request.client else None))
    return state(user)
