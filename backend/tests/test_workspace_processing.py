"""Choosing where the assistant runs in the app: Cloud, This computer (with its one-time set-up) or Demo."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from config import LOCAL_READY, settings

pytestmark = pytest.mark.asyncio(loop_scope="session")

PATH = "/api/workspace/processing"


def _h(ctx, who: str) -> dict:
    return {"Authorization": f"Bearer {ctx.tokens[who]}"}


class Runner:
    """Stand-in for Docker Model Runner + the speech service, as seen through providers.local_ai."""

    def __init__(self, *, reachable: bool = True, installed: bool = True):
        self.reachable = reachable
        self.installed = installed
        self.pulled: list[str] = []
        self.configured = 0
        self.speech_prepared = 0

    async def probe(self) -> dict:
        ok = self.reachable and self.installed
        LOCAL_READY.update(writer=ok, search=ok, speech=self.reachable)
        return {"runner_reachable": self.reachable, "manageable": self.reachable, "writer": ok, "search": ok, "speech": self.reachable}

    async def pull(self, model: str, on_progress=None) -> None:
        for f in (0.5, 1.0):
            if on_progress:
                on_progress(f)
        self.pulled.append(model)
        if len(self.pulled) >= 2:
            self.installed = True

    async def configure_writer(self) -> None:
        self.configured += 1

    async def prepare_speech(self, languages=None, wait_s: float = 0.0, on_progress=None) -> bool:
        self.speech_prepared += 1
        if on_progress:
            on_progress(1.0)
        return True


@pytest.fixture
def workspace_env(monkeypatch):
    """Keys and an on-device runner configured; returns a factory for the runner's state."""
    import main
    from providers import local_ai
    from routers import workspace

    async def _no_reindex() -> None:
        return None

    saved_ready = dict(LOCAL_READY)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "LOCAL_LLM_URL", "http://runner.test/engines/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "writer")
    monkeypatch.setattr(settings, "LOCAL_EMBEDDING_MODEL", "search")
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    monkeypatch.setattr(settings, "AI_MODE", "auto")
    monkeypatch.setattr(workspace, "_STARTUP_MODE", "auto")
    monkeypatch.setattr(workspace, "_setup", {"state": "idle", "step": "", "percent": 0, "error": ""})
    monkeypatch.setattr(main, "_warm_search_index", _no_reindex)

    def make(**kw) -> Runner:
        r = Runner(**kw)
        for name in ("probe", "pull", "configure_writer", "prepare_speech"):
            monkeypatch.setattr(local_ai, name, getattr(r, name))
        return r

    yield make
    LOCAL_READY.update(saved_ready)


async def _audit_changes() -> list[tuple[str, str]]:
    from database import async_session_factory
    from models import AuditLog

    async with async_session_factory() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == "processing_changed").order_by(AuditLog.created_at))).scalars().all()
    return [(r.details["from"], r.details["to"]) for r in rows]


async def test_state_lists_three_choices(ctx, workspace_env):
    workspace_env()
    body = (await ctx.client.get(PATH, headers=_h(ctx, "sharma"))).json()
    assert body["mode"] == "cloud" and body["can_change"] is True
    assert body["options"]["cloud"]["available"] and body["options"]["demo"]["available"]
    assert body["options"]["local"] == {**body["options"]["local"], "available": True, "installed": True}
    assert body["local_backup"] is True
    junior = (await ctx.client.get(PATH, headers=_h(ctx, "verma"))).json()
    assert junior["can_change"] is False


async def test_only_a_senior_advocate_can_switch(ctx, workspace_env):
    workspace_env()
    for path, body in ((PATH, {"mode": "local"}), (f"{PATH}/setup", {"switch": True})):
        r = await (ctx.client.put if path == PATH else ctx.client.post)(path, json=body, headers=_h(ctx, "verma"))
        assert r.status_code == 403
    assert settings.ai_mode == "auto"


async def test_switching_between_cloud_this_computer_and_demo(ctx, workspace_env):
    workspace_env()
    before = len(await _audit_changes())

    r = await ctx.client.put(PATH, json={"mode": "local"}, headers=_h(ctx, "sharma"))
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "local" and settings.local_only and not settings.has_gemini
    me = (await ctx.client.get("/api/auth/me", headers=_h(ctx, "sharma"))).json()
    assert me["on_device"] is True

    r = await ctx.client.put(PATH, json={"mode": "demo"}, headers=_h(ctx, "sharma"))
    assert r.json()["mode"] == "demo" and settings.is_demo_mode
    status = (await ctx.client.get("/api/status")).json()
    assert status.get("demo_mode") is True

    r = await ctx.client.put(PATH, json={"mode": "cloud"}, headers=_h(ctx, "sharma"))
    assert r.json()["mode"] == "cloud" and r.json()["local_backup"] is True
    assert settings.ai_mode == "auto" and settings.has_gemini and not settings.is_demo_mode

    assert (await _audit_changes())[before:] == [("cloud", "local"), ("local", "demo"), ("demo", "cloud")]


async def test_cloud_needs_keys_and_demo_always_works(ctx, workspace_env, monkeypatch):
    workspace_env()
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "")
    body = (await ctx.client.get(PATH, headers=_h(ctx, "sharma"))).json()
    assert body["options"]["cloud"]["available"] is False and ".env" in body["options"]["cloud"]["note"]
    assert body["mode"] == "local"  # no keys, this computer set up: that is where it runs
    r = await ctx.client.put(PATH, json={"mode": "cloud"}, headers=_h(ctx, "sharma"))
    assert r.status_code == 409
    r = await ctx.client.put(PATH, json={"mode": "demo"}, headers=_h(ctx, "sharma"))
    assert r.status_code == 200 and settings.is_demo_mode


async def test_this_computer_is_set_up_once_then_switched_to(ctx, workspace_env, monkeypatch):
    from routers import workspace

    runner = workspace_env(installed=False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "")

    body = (await ctx.client.get(PATH, headers=_h(ctx, "sharma"))).json()
    assert body["mode"] == "demo"  # nothing installed, no keys: Demo Mode, not half on this computer
    local = body["options"]["local"]
    assert local["available"] and not local["installed"] and local["can_install"] and "6 GB" in local["note"]
    assert (await ctx.client.put(PATH, json={"mode": "local"}, headers=_h(ctx, "sharma"))).status_code == 409

    r = await ctx.client.post(f"{PATH}/setup", json={"switch": True}, headers=_h(ctx, "sharma"))
    assert r.status_code == 200, r.text
    assert r.json()["setup"]["state"] == "running"  # the page polls only while it says so
    await asyncio.wait_for(workspace._setup_task, timeout=10)

    body = (await ctx.client.get(PATH, headers=_h(ctx, "sharma"))).json()
    assert body["setup"]["state"] == "done" and body["setup"]["percent"] == 100
    assert body["mode"] == "local" and body["options"]["local"]["installed"]
    assert runner.pulled == ["writer", "search"] and runner.configured >= 1 and runner.speech_prepared >= 1
    assert settings.has_local_llm and settings.has_local_speech and not settings.is_demo_mode


async def test_without_the_runner_this_computer_explains_what_to_turn_on(ctx, workspace_env):
    workspace_env(reachable=False, installed=False)
    body = (await ctx.client.get(PATH, headers=_h(ctx, "sharma"))).json()
    local = body["options"]["local"]
    assert local["available"] is False and "Docker Desktop" in local["note"]
    r = await ctx.client.post(f"{PATH}/setup", json={"switch": True}, headers=_h(ctx, "sharma"))
    assert r.status_code == 409
    assert settings.ai_mode == "auto" and not settings.has_local_llm  # cloud keeps working, no backup tried


async def test_saved_choice_is_applied_at_start_up(ctx, workspace_env):
    from database import async_session_factory
    from models import AppSetting
    from routers import workspace

    workspace_env()
    async with async_session_factory() as session:
        row = await session.get(AppSetting, "processing")
        if row is None:
            session.add(AppSetting(key="processing", value="local"))
        else:
            row.value = "local"
        await session.commit()
    await workspace.on_startup()
    assert settings.ai_mode == "local"
