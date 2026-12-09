"""
Test harness for search, grounded answers, summaries and provider robustness.

Modes
  CS_AI_MODE=demo  (default) forces the deterministic Mock providers whatever keys the container has.
  CS_AI_MODE=live  uses the real Gemini key from the environment (calls are cached on disk, see CS_AI_CACHE_DIR).

Everything runs against a throw-away database (casesaathi_test) on the stack's own Postgres, seeded with the
four demo cases. The ASGI app is called in-process, so no running server is needed.

Run (from the repo dir, with your own compose project):
  $C exec -T backend python -m pytest tests -q                      # Demo Mode
  $C exec -T -e CS_AI_MODE=live backend python -m pytest tests -q   # live Gemini
  CS_EVAL_LABEL=baseline|final names the results file in tests/results/.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import sys
import time
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

MODE = os.environ.get("CS_AI_MODE", "demo").lower()
LABEL = os.environ.get("CS_EVAL_LABEL", "adhoc")
CONTRACT = os.environ.get("CS_CONTRACT", "strict")  # strict | legacy (pre-rework response shape)
TEST_DB = os.environ.get("CS_TEST_DB", "casesaathi_test")

_base_url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://casesaathi:casesaathi@db:5432/casesaathi")
_test_url = re.sub(r"/[^/?]+$", f"/{TEST_DB}", _base_url)
os.environ["DATABASE_URL"] = _test_url
_LOCAL_VARS = ("LOCAL_LLM_URL", "LOCAL_LLM_MODEL", "LOCAL_EMBEDDING_URL", "LOCAL_EMBEDDING_MODEL", "LOCAL_TRANSLATE_MODEL", "LOCAL_SPEECH_URL", "LOCAL_OCR")
if MODE == "demo":
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["SARVAM_API_KEY"] = ""
    os.environ["AI_MODE"] = "auto"
    for _v in _LOCAL_VARS:  # Demo Mode means no engine at all, on-device ones included
        os.environ[_v] = "false" if _v == "LOCAL_OCR" else ""
if MODE == "live":
    os.environ["AI_MODE"] = "cloud"  # the cloud engines are what a live run measures
    os.environ.setdefault("CS_AI_CACHE_DIR", str(BACKEND_DIR / "tests" / ".ai_cache"))
if MODE == "local":
    os.environ["AI_MODE"] = "local"  # on-device engines only, even when cloud keys are set
    os.environ.setdefault("CS_AI_CACHE_DIR", str(BACKEND_DIR / "tests" / ".ai_cache"))

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from tests import helpers  # noqa: E402


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "live" in item.keywords and MODE not in ("live", "local"):
            item.add_marker(pytest.mark.skip(reason="needs real engines (CS_AI_MODE=live or local)"))
        if "cloud_only" in item.keywords and MODE != "live":
            item.add_marker(pytest.mark.skip(reason="needs the cloud engines (CS_AI_MODE=live)"))
        if "local_only" in item.keywords and MODE != "local":
            item.add_marker(pytest.mark.skip(reason="needs the on-device engines (CS_AI_MODE=local)"))
        if "demo_only" in item.keywords and MODE != "demo":
            item.add_marker(pytest.mark.skip(reason="Demo Mode only"))
    # Tests marked `pristine` read the seeded records as seeded (the database is shared by the whole session, and
    # other tests add documents, regenerate handovers and so on), so they run first. The sort is stable.
    items.sort(key=lambda i: 0 if "pristine" in i.keywords else 1)


async def _recreate_database() -> None:
    import asyncpg

    dsn = _base_url.replace("postgresql+asyncpg://", "postgresql://")
    admin_dsn = re.sub(r"/[^/?]+$", "/postgres", dsn)
    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


class Ctx:
    """Handles shared by tests."""

    def __init__(self) -> None:
        self.client: httpx.AsyncClient
        self.tokens: dict[str, str] = {}
        self.case_ids: dict[str, uuid.UUID] = {}
        self.mode = MODE
        self.contract = CONTRACT
        self.sources: dict[str, dict] = {}  # case key -> {record_id: SourceRecord}
        self.next_hearing: dict[str, object] = {}

    def headers(self, user: str = "sharma") -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    async def ask(self, case_key: str, question: str, *, user: str = "sharma", scope: str = "case",
                  history: list | None = None) -> tuple[dict, float]:
        cid = self.case_ids[case_key] if case_key in self.case_ids else case_key
        path = f"/api/cases/{cid}/qa" if scope == "case" else f"/api/cases/{cid}/handovers/qa"
        body: dict = {"question": question}
        if history:
            body["history"] = history
        t0 = time.perf_counter()
        r = await self.client.post(path, json=body, headers=self.headers(user), timeout=120)
        dt = time.perf_counter() - t0
        assert r.status_code == 200, f"{path} -> {r.status_code}: {r.text[:300]}"
        return r.json(), dt


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def ctx():
    from sqlalchemy import select

    await _recreate_database()

    import init_db
    from database import async_session_factory, engine
    import models  # noqa: F401
    from seed import CASE_PATIL_ID, CASE_REDDY_ID, run_seed
    from seed_extra import CASE_JOSHI_ID, CASE_MEHTA_ID

    await init_db.create_tables()
    async with async_session_factory() as session:
        await run_seed(session)

    c = Ctx()
    c.case_ids = {"patil": CASE_PATIL_ID, "reddy": CASE_REDDY_ID, "joshi": CASE_JOSHI_ID, "mehta": CASE_MEHTA_ID}

    # Build the search index the way the app does at start-up (new retrieval module; absent in the baseline code).
    try:
        from services import retrieval  # type: ignore

        async with async_session_factory() as session:
            await retrieval.sync_all_cases(session)
    except ImportError:
        pass

    from main import app

    c.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    for key, email in {"sharma": "adv.sharma@casesaathi.in", "verma": "jr.verma@casesaathi.in", "nair": "clerk.nair@casesaathi.in"}.items():
        r = await c.client.post("/api/auth/demo-login", json={"email": email})
        assert r.status_code == 200, r.text
        c.tokens[key] = r.json()["access_token"]

    async with async_session_factory() as session:
        from models import Case

        for key, cid in c.case_ids.items():
            c.sources[key] = await helpers.load_case_sources(session, cid)
            case = (await session.execute(select(Case).where(Case.id == cid))).scalar_one()
            c.next_hearing[key] = case.next_hearing_date
    yield c
    await c.client.aclose()
    await engine.dispose()


@pytest.fixture
def case_ctx_for(ctx):
    def _f(case_key: str) -> dict:
        return {"next_hearing": ctx.next_hearing.get(case_key)}

    return _f


def pytest_sessionfinish(session, exitstatus):
    if not helpers.RESULTS or not os.environ.get("CS_EVAL_LABEL"):  # only named evaluation runs keep a results file
        return
    out_dir = BACKEND_DIR / "tests" / "results"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"{MODE}-{LABEL}.json"
    helpers.write_results(str(path), {"mode": MODE, "label": LABEL, "contract": CONTRACT, "finished": time.strftime("%Y-%m-%d %H:%M:%S")})


# ───────────────────────── scripted answer model ─────────────────────────

class ScriptedModels:
    """A stand-in for the Gemini client: answers the grounded Q&A call from a function of the evidence list ({id: label}),
    and fails every other call (the pipeline must cope), so tests can feed the pipeline any model output they like."""

    _EV_LINE = re.compile(r"^\[(E\d+)\] (.+)$", re.M)

    def __init__(self, script):
        self.script = script
        self.prompts: list[str] = []

    async def generate_content(self, *, model, contents, config):
        from types import SimpleNamespace

        system = str(getattr(config, "system_instruction", "") or "")
        if "research assistant of an Indian advocate" not in system:
            raise RuntimeError("503 UNAVAILABLE: only the answer call is scripted")
        prompt = contents if isinstance(contents, str) else json.dumps(contents)
        self.prompts.append(prompt)
        evidence = {m.group(1): m.group(2) for m in self._EV_LINE.finditer(prompt)}
        return SimpleNamespace(text=json.dumps(self.script(evidence)), parsed=None)

    async def embed_content(self, *, model, contents, config):
        raise RuntimeError("503 UNAVAILABLE: embeddings are not scripted")


@pytest.fixture
def scripted(monkeypatch):
    """scripted(fn) installs a fake live model whose answer is fn(evidence) as a dict (found, answer, quotes, follow_ups)."""
    from types import SimpleNamespace

    from config import settings
    from services import ai_gateway as gw

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "model-a")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "model-a")
    monkeypatch.setattr(gw, "_cache_dir", lambda kind: None)
    monkeypatch.setattr(gw, "PURPOSE_TIMEOUT_S", {**gw.PURPOSE_TIMEOUT_S, "query_rewrite": 3, "grade": 3, "verify": 3})
    gw.reset_state()
    gw._embed_cache_clear()
    gw._embed_limiter_reset()

    def make(script):
        models = ScriptedModels(script)
        monkeypatch.setattr(gw, "_get_client", lambda: SimpleNamespace(aio=SimpleNamespace(models=models)))
        return models

    yield make
    gw.reset_state()
