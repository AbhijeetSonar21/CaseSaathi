"""
CaseSaathi FastAPI Main Application.

Mounts all REST routers, WebSocket handler, CORS middleware, and health/status endpoints.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from routers import (
    audit,
    auth,
    cases,
    client_updates,
    consultations,
    documents,
    facts,
    handover,
    hearings,
    legal_docs,
    qa,
    tasks,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode_label = "DEMO MODE (Mock Speech & Mock LLM)" if settings.is_demo_mode else "LIVE AI MODE"
    print(f"CaseSaathi API starting in {mode_label}")
    yield


app = FastAPI(
    title="CaseSaathi API",
    description="Multilingual, voice-first legal workspace for Indian advocates",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    """Health check + active provider status."""
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "demo_mode": settings.is_demo_mode,
        "speech_provider": settings.speech_provider_name,
        "llm_provider": settings.llm_provider_name,
        "has_sarvam": settings.has_sarvam,
        "has_gemini": settings.has_gemini,
    }


@app.get("/api/status")
async def system_status():
    """Alias for system provider & Demo Mode status."""
    return await health()


# Mount all routers
app.include_router(auth.router)
app.include_router(cases.router)
app.include_router(consultations.router)
app.include_router(facts.router)
app.include_router(hearings.router)
app.include_router(tasks.router)
app.include_router(qa.router)
app.include_router(handover.router)
app.include_router(legal_docs.router)
app.include_router(documents.router)
app.include_router(client_updates.router)
app.include_router(audit.router)
