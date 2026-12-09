"""
Fixtures for the court-document tests. They build on the shared `ctx` fixture (tests/conftest.py):
throw-away database, seeded demo cases, in-process app, Demo Mode by default.

Run:  docker compose ... exec -T backend python -m pytest tests/documents -q
"""

from __future__ import annotations

import io
import os
import re
import sys

import pytest
import pytest_asyncio

BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)


class Api:
    """Thin wrapper around the in-process client with the seeded users' tokens."""

    def __init__(self, ctx):
        self.ctx = ctx

    async def call(self, method: str, path: str, user: str = "sharma", **kw):
        kw.setdefault("timeout", 180)
        return await self.ctx.client.request(method, path, headers=self.ctx.headers(user), **kw)

    async def get(self, path, user="sharma", **kw):
        return await self.call("GET", path, user, **kw)

    async def post(self, path, user="sharma", **kw):
        return await self.call("POST", path, user, **kw)

    async def patch(self, path, user="sharma", **kw):
        return await self.call("PATCH", path, user, **kw)

    async def delete(self, path, user="sharma", **kw):
        return await self.call("DELETE", path, user, **kw)

    def case(self, key: str) -> str:
        return str(self.ctx.case_ids[key])

    async def generate(self, case_key: str, doc_type: str = "affidavit", user: str = "sharma", **body):
        r = await self.post(f"/api/cases/{self.case(case_key)}/legal-docs/generate", user, json={"doc_type": doc_type, **body})
        assert r.status_code == 201, f"generate {doc_type} -> {r.status_code}: {r.text[:400]}"
        return r.json()

    def url(self, case_key: str, doc_id: str, tail: str = "") -> str:
        return f"/api/cases/{self.case(case_key)}/legal-docs/{doc_id}{tail}"


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def api(ctx):
    from database import async_session_factory
    from seed_templates import run_seed_templates

    async with async_session_factory() as session:
        await run_seed_templates(session)
    return Api(ctx)


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def pdf_pages(data: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(data)).pages)


def pdf_fonts(data: bytes) -> set[str]:
    from pypdf import PdfReader

    names: set[str] = set()
    for page in PdfReader(io.BytesIO(data)).pages:
        res = page.get("/Resources") or {}
        fonts = (res.get("/Font") if hasattr(res, "get") else None) or {}
        for f in fonts.values():
            obj = f.get_object()
            names.add(str(obj.get("/BaseFont", "")))
    return names


def docx_text(data: bytes) -> str:
    from docx import Document

    d = Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                parts.append(c.text)
    return "\n".join(parts)


def has_script(text: str, lo: int, hi: int) -> bool:
    return any(lo <= ord(c) <= hi for c in text)


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()
