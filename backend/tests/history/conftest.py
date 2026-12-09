"""
Fixtures for the records & history tests.

They use the shared `ctx` fixture (tests/conftest.py): the app is called in-process against a throw-away
database in Demo Mode. Every module that changes records works in its own freshly created case, which
is trashed and permanently erased at the end, so the seeded demo cases (used by the search tests) are
never modified.

Run:  docker compose exec -T backend python -m pytest tests/history -q
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any, Optional

import pytest_asyncio

SHARMA_ID = "a0000000-0000-0000-0000-000000000001"
VERMA_ID = "a0000000-0000-0000-0000-000000000002"
NAIR_ID = "a0000000-0000-0000-0000-000000000003"


class Api:
    """Thin wrapper around the in-process client."""

    def __init__(self, ctx):
        self.ctx = ctx

    async def call(self, method: str, path: str, user: str = "sharma", *, json: Any = None, params: Optional[dict] = None,
                   files: Any = None, data: Any = None, headers: Optional[dict] = None):
        return await self.ctx.client.request(
            method, path, json=json, params=params, files=files, data=data,
            headers={**self.ctx.headers(user), **(headers or {})}, timeout=120,
        )

    async def ok(self, method: str, path: str, user: str = "sharma", *, status: int = 200, **kw):
        r = await self.call(method, path, user, **kw)
        assert r.status_code == status, f"{method} {path} as {user} -> {r.status_code}: {r.text[:500]}"
        ctype = r.headers.get("content-type", "")
        return r.json() if r.content and "json" in ctype else r

    async def fail(self, method: str, path: str, user: str = "sharma", *, status: int, **kw) -> dict:
        r = await self.call(method, path, user, **kw)
        assert r.status_code == status, f"{method} {path} as {user} -> {r.status_code} (wanted {status}): {r.text[:500]}"
        try:
            return r.json()
        except Exception:
            return {}

    # ---- records -----------------------------------------------------------------
    async def add_fact(self, case_id, statement: str, user: str = "sharma", **extra) -> dict:
        return await self.ok("POST", f"/api/cases/{case_id}/facts", user, status=201, json={"statement": statement, **extra})

    async def history(self, case_id, entity_type: str, entity_id, user: str = "sharma") -> list[dict]:
        body = await self.ok("GET", f"/api/cases/{case_id}/history", user,
                             params={"entity_type": entity_type, "entity_id": str(entity_id), "limit": 200})
        return body["versions"]

    async def add_task(self, case_id, title: str, user: str = "sharma", **extra) -> dict:
        return await self.ok("POST", f"/api/cases/{case_id}/tasks", user, status=201, json={"title": title, **extra})

    async def dictation_session(self, case_id, lines: list[tuple[str, str]], user: str = "sharma") -> dict:
        c = await self.ok("POST", f"/api/cases/{case_id}/consultations", user, status=201, json={"session_type": "dictation"})
        for i, (speaker, text) in enumerate(lines):
            await self.ok("POST", f"/api/consultations/{c['id']}/segments", user, json={
                "original_text": text, "speaker": speaker, "language": "EN",
                "start_time": i * 6.0, "end_time": i * 6.0 + 5.0,
            })
        return c


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def api(ctx) -> Api:
    return Api(ctx)


async def _make_case(api: Api, label: str) -> SimpleNamespace:
    number = f"HIST/{label}/{uuid.uuid4().hex[:6]}"
    body = await api.ok("POST", "/api/cases", status=201, json={
        "case_number": number,
        "title": f"History test {label}",
        "court": "Pune Civil Court",
        "case_type": "Civil",
        "language": "en",
        "client_name": f"Client {label}",
        "participant_ids": [VERMA_ID, NAIR_ID],
    })
    cid = body.get("id") or body.get("case", {}).get("id")
    return SimpleNamespace(id=cid, number=number, title=f"History test {label}")


async def _drop_case(api: Api, case: SimpleNamespace) -> None:
    await api.call("POST", f"/api/cases/{case.id}/trash")
    await api.call("DELETE", f"/api/cases/{case.id}/permanent")


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def case_a(api):
    case = await _make_case(api, "A")
    yield case
    await _drop_case(api, case)


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def case_b(api):
    case = await _make_case(api, "B")
    yield case
    await _drop_case(api, case)
