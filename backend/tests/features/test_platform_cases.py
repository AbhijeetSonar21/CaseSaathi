"""
Platform tests: case details (PATCH), lifecycle role gates, permanent delete keeps the audit trail,
audit-flood throttle, create-case validation.

HTTP tests against the running API (inside the container: http://localhost:8000). Skipped when it is
not reachable. Each test creates its own throwaway case and removes it afterwards.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid

import httpx
import pytest

BASE = os.environ.get("CS_API_BASE", "http://localhost:8000")
SENIOR = "adv.sharma@casesaathi.in"
JUNIOR = "jr.verma@casesaathi.in"
PARALEGAL = "clerk.nair@casesaathi.in"


def _api_up() -> bool:
    try:
        return httpx.get(f"{BASE}/api/health", timeout=3).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="API is not reachable")

_TOKENS: dict[str, str] = {}
_IDS: dict[str, str] = {}


def H(email: str) -> dict:
    if email not in _TOKENS:
        r = httpx.post(f"{BASE}/api/auth/demo-login", json={"email": email}, timeout=15)
        assert r.status_code == 200, r.text
        _TOKENS[email] = r.json()["access_token"]
        _IDS[email] = r.json()["user"]["id"]
    return {"Authorization": f"Bearer {_TOKENS[email]}"}


def uid(email: str) -> str:
    H(email)
    return _IDS[email]


def call(method: str, path: str, who: str = SENIOR, **kw) -> httpx.Response:
    return httpx.request(method, f"{BASE}{path}", headers=H(who), timeout=30, **kw)


def db_fetch(sql: str, *args):
    """Direct read of the app database (to check version rows). Returns None when it can't connect."""
    import asyncpg

    url = os.environ.get("CS_APP_DATABASE_URL") or os.environ.get("DATABASE_URL", "")
    dsn = re.sub(r"^postgresql\+asyncpg", "postgresql", url)
    dsn = re.sub(r"/[^/?]+$", "/casesaathi", dsn)

    async def _run():
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetch(sql, *args)
        finally:
            await conn.close()

    try:
        return asyncio.run(_run())
    except Exception:
        return None


@pytest.fixture(scope="module", autouse=True)
def _purge_leftover_test_cases():
    """Remove any TEST/PLAT/* case left behind (also by a failed earlier run) before and after the module."""

    def purge():
        for bucket in ("all", "trash"):
            r = call("GET", f"/api/cases?bucket={bucket}")
            if r.status_code != 200:
                continue
            for c in r.json():
                if c["case_number"].startswith("TEST/PLAT/"):
                    call("POST", f"/api/cases/{c['id']}/trash")
                    call("DELETE", f"/api/cases/{c['id']}/permanent")

    purge()
    yield
    purge()


@pytest.fixture
def case():
    """Throwaway case: senior leads, junior + paralegal on the team. Removed afterwards."""
    number = f"TEST/PLAT/{uuid.uuid4().hex[:8].upper()}"
    r = call(
        "POST",
        "/api/cases",
        json={
            "case_number": number,
            "title": "Platform Test Matter",
            "court": "Pune Civil Court",
            "case_type": "Civil",
            "language": "mr",
            "client_name": "Test Client",
            "client_phone": "9000000001",
            "participant_ids": [uid(JUNIOR)],
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    cid = data["id"]
    r = call("POST", f"/api/cases/{cid}/participants", json={"user_id": uid(PARALEGAL), "role": "paralegal"})
    assert r.status_code == 200, r.text
    yield {"id": cid, "number": number, "data": data}
    # cleanup (idempotent): trash then permanently delete
    call("POST", f"/api/cases/{cid}/trash")
    call("DELETE", f"/api/cases/{cid}/permanent")


# ─────────────────────────── PATCH /api/cases/{id} ───────────────────────────


def test_patch_case_as_senior_and_junior(case):
    cid = case["id"]
    r = call("PATCH", f"/api/cases/{cid}", json={"judge": "Hon'ble Judge A. Kulkarni", "court": "Pune District Court"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["judge"] == "Hon'ble Judge A. Kulkarni"
    assert body["court"] == "Pune District Court"
    assert body["title"] == "Platform Test Matter"  # untouched

    r = call("PATCH", f"/api/cases/{cid}", who=JUNIOR, json={"title": "Platform Test Matter (revised)", "language": "Hindi"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Platform Test Matter (revised)"
    assert r.json()["language"] == "hi"  # registry code, not the typed word

    # null clears optional fields
    r = call("PATCH", f"/api/cases/{cid}", json={"judge": None, "next_hearing_date": "2031-05-04"})
    assert r.status_code == 200
    assert r.json()["judge"] is None and r.json()["next_hearing_date"] == "2031-05-04"


def test_patch_case_forbidden_for_paralegal(case):
    r = call("PATCH", f"/api/cases/{case['id']}", who=PARALEGAL, json={"title": "Nope"})
    assert r.status_code == 403
    assert "Paralegals" in r.json()["detail"]


def test_patch_case_validation(case):
    cid = case["id"]
    # duplicate number: case-insensitive, trimmed, against a seeded case
    r = call("PATCH", f"/api/cases/{cid}", json={"case_number": "  rcs/2026/412 "})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]
    # unknown language
    r = call("PATCH", f"/api/cases/{cid}", json={"language": "Klingon"})
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    r = call("PATCH", f"/api/cases/{cid}", json={"client_language": "xx"})
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    # required fields can't be emptied
    r = call("PATCH", f"/api/cases/{cid}", json={"title": "   "})
    assert r.status_code == 400
    # client contact normalisation and validation
    r = call("PATCH", f"/api/cases/{cid}", json={"client_phone": "98765 43210", "client_email": "client@example.com", "client_language": "te-IN"})
    assert r.status_code == 200, r.text
    client = r.json()["client"]
    assert client["phone"] == "+919876543210"
    assert client["email"] == "client@example.com"
    assert client["language"] == "te"
    r = call("PATCH", f"/api/cases/{cid}", json={"client_phone": "123"})
    assert r.status_code == 400
    r = call("PATCH", f"/api/cases/{cid}", json={"client_email": "not-an-email"})
    assert r.status_code == 400
    # renaming to a new unique number works
    new_number = f"TEST/PLAT/{uuid.uuid4().hex[:8].upper()}"
    r = call("PATCH", f"/api/cases/{cid}", json={"case_number": new_number})
    assert r.status_code == 200 and r.json()["case_number"] == new_number


def test_patch_case_records_versions_and_audit(case):
    cid = case["id"]
    r = call("PATCH", f"/api/cases/{cid}", json={"judge": "Hon'ble Judge B. Joshi", "source": "voice", "note": "dictated"})
    assert r.status_code == 200, r.text
    # audit has names of changed fields, never client contact values
    audit = call("GET", f"/api/cases/{cid}/audit").json()
    updated = [a for a in audit if a["action"] == "case_updated"]
    assert updated and "judge" in updated[0]["details"]["changed_fields"]
    rows = db_fetch(
        "SELECT version, action, source, actor_name, changed_fields FROM record_versions "
        "WHERE entity_type='case' AND entity_id=$1 ORDER BY version",
        uuid.UUID(cid),
    )
    if rows is None:
        pytest.skip("database not reachable for the version check")
    actions = [r["action"] for r in rows]
    assert "created" in actions and "edited" in actions
    edited = [r for r in rows if r["action"] == "edited"][-1]
    assert edited["source"] == "voice"
    assert edited["actor_name"] == "Adv. Priya Sharma"


# ─────────────────────────── lifecycle role gates ───────────────────────────


def test_lifecycle_gates(case):
    cid = case["id"]
    for verb in ("close", "reopen", "trash", "restore"):
        r = call("POST", f"/api/cases/{cid}/{verb}", who=PARALEGAL)
        assert r.status_code == 403, f"{verb}: {r.status_code} {r.text}"
    # junior can close and reopen
    assert call("POST", f"/api/cases/{cid}/close", who=JUNIOR).json()["status"] == "closed"
    assert call("POST", f"/api/cases/{cid}/reopen", who=JUNIOR).json()["status"] == "active"
    # trash first, then a junior still can't erase it permanently
    assert call("POST", f"/api/cases/{cid}/trash", who=JUNIOR).status_code == 200
    r = call("DELETE", f"/api/cases/{cid}/permanent", who=JUNIOR)
    assert r.status_code == 403
    assert r.json()["detail"] == "Your role can't permanently delete cases. Ask a senior advocate."
    r = call("DELETE", f"/api/cases/{cid}/permanent", who=PARALEGAL)
    assert r.status_code == 403
    # restore works for a junior
    assert call("POST", f"/api/cases/{cid}/restore", who=JUNIOR).json()["deleted_at"] is None


def test_lifecycle_versions(case):
    cid = case["id"]
    call("POST", f"/api/cases/{cid}/close")
    call("POST", f"/api/cases/{cid}/reopen")
    call("POST", f"/api/cases/{cid}/trash")
    call("POST", f"/api/cases/{cid}/restore")
    rows = db_fetch(
        "SELECT action, data FROM record_versions WHERE entity_type='case' AND entity_id=$1 ORDER BY version",
        uuid.UUID(cid),
    )
    if rows is None:
        pytest.skip("database not reachable for the version check")
    actions = [r["action"] for r in rows]
    assert actions.count("status_changed") >= 2
    assert "deleted" in actions and "restored" in actions


def test_permanent_delete_keeps_audit_trail(case):
    cid, number = case["id"], case["number"]
    # something to erase: a task and a hearing
    assert call("POST", f"/api/cases/{cid}/tasks", json={"title": "Erase me"}).status_code in (200, 201)
    assert call("POST", f"/api/cases/{cid}/trash").status_code == 200
    r = call("DELETE", f"/api/cases/{cid}/permanent")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "permanently_deleted" and body["case_number"] == number
    assert body["erased"]["tasks"] == 1
    # the case is gone ...
    assert call("GET", f"/api/cases/{cid}").status_code == 404
    # ... but the audit trail survives: the summary row, and the earlier rows are detached, not deleted
    audit = call("GET", "/api/audit?limit=250").json()
    summary = [a for a in audit if a["action"] == "case_permanently_deleted" and a["details"].get("case_number") == number]
    assert len(summary) == 1
    assert summary[0]["details"]["title"] == "Platform Test Matter"
    assert "erased" in summary[0]["details"]
    created_rows = db_fetch("SELECT count(*) AS n FROM audit_logs WHERE action='case_created' AND details->>'case_number'=$1", number)
    if created_rows is not None:
        assert created_rows[0]["n"] == 1
    versions = db_fetch("SELECT count(*) AS n FROM record_versions WHERE case_id=$1", uuid.UUID(cid))
    if versions is not None:
        assert versions[0]["n"] == 0  # the case's version history goes with the case


# ─────────────────────────── audit flood ───────────────────────────


def test_case_viewed_is_throttled(case):
    cid = case["id"]
    for _ in range(4):
        assert call("GET", f"/api/cases/{cid}").status_code == 200
    audit = call("GET", f"/api/cases/{cid}/audit").json()
    views = [a for a in audit if a["action"] == "case_viewed" and a["user_name"] == "Adv. Priya Sharma"]
    assert len(views) <= 1
    # another user gets their own (single) row
    for _ in range(3):
        call("GET", f"/api/cases/{cid}", who=JUNIOR)
    audit = call("GET", f"/api/cases/{cid}/audit").json()
    assert len([a for a in audit if a["action"] == "case_viewed" and a["user_name"] == "Adv. Rahul Verma"]) <= 1


# ─────────────────────────── create validation ───────────────────────────


def test_create_case_validation():
    base = {"title": "T", "court": "C", "client_name": "X", "case_number": f"TEST/PLAT/{uuid.uuid4().hex[:8]}"}
    r = call("POST", "/api/cases", json={**base, "language": "Klingon"})
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    r = call("POST", "/api/cases", json={**base, "client_email": "nope"})
    assert r.status_code == 400
    r = call("POST", "/api/cases", json={**base, "client_phone": "12345"})
    assert r.status_code == 400
    r = call("POST", "/api/cases", json={**base, "participant_ids": ["not-a-uuid"]})
    assert r.status_code == 400 and "Unknown team member" in r.json()["detail"]
    r = call("POST", "/api/cases", json={**base, "participant_ids": [str(uuid.uuid4())]})
    assert r.status_code == 400
    r = call("POST", "/api/cases", json={**base, "title": "x" * 600})
    assert r.status_code == 422
    # duplicate number is case-insensitive
    r = call("POST", "/api/cases", json={**base, "case_number": "rcs/2026/412"})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]


def test_create_case_normalises(case):
    # the fixture case was created with a bare 10-digit number and language "mr"
    client = case["data"]["client"]
    assert client["phone"] == "+919000000001"
    assert case["data"]["language"] == "mr"
    assert client["language"] == "mr"  # defaults to the case language


def test_participant_ids_validated():
    r = call("POST", f"/api/cases/{uuid.uuid4()}/participants", json={"user_id": "not-a-uuid"})
    assert r.status_code == 422
