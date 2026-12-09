"""
CaseSaathi FastAPI Main Application.

Mounts all REST routers, WebSocket handler, CORS middleware, and health/status endpoints.
"""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from routers import (
    ai_tools,
    audit,
    auth,
    case_map,
    cases,
    client_updates,
    consultations,
    document_viewer,
    documents,
    facts,
    handover,
    hearings,
    history,
    home,
    insights,
    legal_docs,
    qa,
    roles,
    tasks,
    templates,
    translate,
    workspace,
)


async def _warm_search_index() -> None:
    """Build or refresh the per-case search index in the background so the first question of a session is fast.
    Questions work without it (each case is synced on first use); this only removes the wait."""
    try:
        from services import retrieval

        await asyncio.sleep(2)
        await retrieval.sync_all_cases()
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # never block or break start-up
        print(f"  ! Search index warm-up skipped: {type(exc).__name__}: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from services.ai_gateway import embedding_backend

    await workspace.on_startup()  # which engines are installed, and the saved Cloud / This computer / Demo choice

    if settings.is_demo_mode:
        mode_label = "DEMO MODE (sample content)"
    elif settings.local_only:
        mode_label = "ON-DEVICE MODE (every engine runs on this computer)"
    elif settings.has_local_llm or settings.has_local_speech:
        mode_label = "LIVE AI MODE (cloud first, on-device backup)"
    else:
        mode_label = "LIVE AI MODE (cloud)"
    print(f"CaseSaathi API starting in {mode_label}")
    print(
        f"  engines: writing={settings.llm_provider_name} speech={settings.speech_provider_name} "
        f"search={embedding_backend()} "
        f"reading={'gemini' if settings.has_gemini else ''}{'+local' if settings.has_local_ocr else ''}"
    )
    warm = asyncio.create_task(_warm_search_index())
    checking = asyncio.create_task(workspace.keep_checking())
    yield
    warm.cancel()
    checking.cancel()


app = FastAPI(
    title="CaseSaathi API",
    description="Multilingual, voice-first legal workspace for Indian advocates",
    version="1.0.0",
    lifespan=lifespan,
)

def _cors_origins() -> list[str]:
    """Local defaults plus CORS_ORIGINS / CORS_EXTRA_ORIGINS (comma-separated) from the environment."""
    origins = ["http://localhost:3000", "http://127.0.0.1:3000"]
    for var in ("CORS_ORIGINS", "CORS_EXTRA_ORIGINS"):
        for item in os.environ.get(var, "").split(","):
            item = item.strip().rstrip("/")
            if item and item != "*" and item not in origins:
                origins.append(item)
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "Content-Disposition"],
)


@app.get("/api/health")
async def health():
    """Public health check. Deliberately minimal: provider details are only on the signed-in GET /api/auth/me."""
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "demo_mode": settings.is_demo_mode,
        # Lets the sign-in page show the one-click demo accounts without probing the demo-login endpoint.
        "demo_login": bool(settings.DEMO_LOGIN_ENABLED),
    }


@app.get("/api/status")
async def system_status():
    """Alias of /api/health (status and Demo Mode flag only)."""
    return await health()


# Mount all routers
app.include_router(translate.router)  # /api/languages first: static, public, no dependencies
app.include_router(ai_tools.router)
app.include_router(auth.router)
app.include_router(cases.router)
app.include_router(case_map.router)
app.include_router(consultations.router)
app.include_router(facts.router)
app.include_router(hearings.router)
app.include_router(tasks.router)
app.include_router(qa.router)
app.include_router(handover.router)
app.include_router(legal_docs.router)
app.include_router(templates.router)
app.include_router(document_viewer.router)
app.include_router(documents.router)
app.include_router(client_updates.router)
app.include_router(audit.router)
app.include_router(history.router)
app.include_router(insights.router)
app.include_router(home.router)
app.include_router(workspace.router)
app.include_router(roles.router)
