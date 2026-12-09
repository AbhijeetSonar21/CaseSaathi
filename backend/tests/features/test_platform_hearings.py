"""
Platform tests: hearings (manual create / edit / delete, confirm flow, date rules, case next-date sync, versions).

HTTP tests against the running API (inside the container: http://localhost:8000).
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import date, timedelta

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


def iso(d: date) -> str:
    return d.isoformat()


def ist_today() -> date:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


@pytest.fixture(scope="module", autouse=True)
def _purge_leftovers():
    def purge():
        for bucket in ("all", "trash"):
            r = call("GET", f"/api/cases?bucket={bucket}")
            if r.status_code == 200:
                for c in r.json():
                    if c["case_number"].startswith("TEST/HEAR/"):
                        call("POST", f"/api/cases/{c['id']}/trash")
                        call("DELETE", f"/api/cases/{c['id']}/permanent")

    purge()
    yield
    purge()


@pytest.fixture
def case():
    number = f"TEST/HEAR/{uuid.uuid4().hex[:8].upper()}"
    r = call(
        "POST",
        "/api/cases",
        json={"case_number": number, "title": "Hearing Test Matter", "court": "Pune Civil Court", "client_name": "Hearing Client", "participant_ids": [uid(JUNIOR)]},
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert call("POST", f"/api/cases/{cid}/participants", json={"user_id": uid(PARALEGAL), "role": "paralegal"}).status_code == 200
    yield cid
    call("POST", f"/api/cases/{cid}/trash")
    call("DELETE", f"/api/cases/{cid}/permanent")


def case_next(cid: str):
    return call("GET", f"/api/cases/{cid}").json()["next_hearing_date"]


# ─────────────────────────── manual create / edit / delete ───────────────────────────


def test_create_hearing_sets_case_next_date_and_records_version(case):
    future = ist_today() + timedelta(days=20)
    r = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(future), "purpose": "Framing of issues", "source": "voice", "note": "dictated"})
    assert r.status_code == 201, r.text
    h = r.json()
    assert h["status"] == "scheduled"
    assert h["notes"] == "Framing of issues"
    assert h["case_next_hearing_date"] == iso(future)
    assert case_next(case) == iso(future)

    rows = db_fetch(
        "SELECT action, source, actor_name FROM record_versions WHERE entity_type='hearing' AND entity_id=$1",
        uuid.UUID(h["id"]),
    )
    if rows is not None:
        assert rows and rows[0]["action"] == "created" and rows[0]["source"] == "voice"
        assert rows[0]["actor_name"] == "Adv. Priya Sharma"

    # an earlier scheduled date pulls the case date earlier; a later one does not push it
    earlier = ist_today() + timedelta(days=5)
    r = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(earlier)})
    assert r.status_code == 201 and case_next(case) == iso(earlier)
    later = ist_today() + timedelta(days=60)
    call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(later)})
    assert case_next(case) == iso(earlier)


def test_paralegal_can_add_but_not_delete(case):
    d = ist_today() + timedelta(days=9)
    r = call("POST", f"/api/cases/{case}/hearings", who=PARALEGAL, json={"hearing_date": iso(d), "purpose": "Evidence"})
    assert r.status_code == 201, r.text
    hid = r.json()["id"]
    assert call("DELETE", f"/api/hearings/{hid}", who=PARALEGAL).status_code == 403
    assert call("DELETE", f"/api/hearings/{hid}", who=JUNIOR).status_code == 200


def test_patch_hearing_and_date_rules(case):
    d = ist_today() + timedelta(days=12)
    hid = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(d)}).json()["id"]

    r = call("PATCH", f"/api/hearings/{hid}", who=PARALEGAL, json={"orders_passed": "Reply to be filed", "court_directions": ["File reply in 2 weeks", " "]})
    assert r.status_code == 200, r.text
    assert r.json()["orders_passed"] == "Reply to be filed"
    assert r.json()["court_directions"] == ["File reply in 2 weeks"]

    # next date before the hearing date is refused, on edit and on create
    r = call("PATCH", f"/api/hearings/{hid}", json={"next_hearing_date": iso(d - timedelta(days=1))})
    assert r.status_code == 400
    assert r.json()["detail"] == "The next hearing date must be on or after the hearing date"
    r = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(d), "next_hearing_date": iso(d - timedelta(days=3))})
    assert r.status_code == 400

    # moving the hearing moves the case date with it
    moved = d + timedelta(days=4)
    r = call("PATCH", f"/api/hearings/{hid}", json={"hearing_date": iso(moved), "source": "selection_edit"})
    assert r.status_code == 200
    assert r.json()["case_next_hearing_date"] == iso(moved)
    assert case_next(case) == iso(moved)

    # completing it clears the upcoming date (nothing else is scheduled)
    r = call("PATCH", f"/api/hearings/{hid}", json={"status": "completed"})
    assert r.status_code == 200 and r.json()["case_next_hearing_date"] is None

    # unknown id
    assert call("PATCH", f"/api/hearings/{uuid.uuid4()}", json={"notes": "x"}).status_code == 404
    assert call("DELETE", f"/api/hearings/{uuid.uuid4()}").status_code == 404

    rows = db_fetch(
        "SELECT action, source FROM record_versions WHERE entity_type='hearing' AND entity_id=$1 ORDER BY version",
        uuid.UUID(hid),
    )
    if rows is not None:
        assert [r["action"] for r in rows][0] == "created"
        assert "edited" in [r["action"] for r in rows]
        assert "selection_edit" in [r["source"] for r in rows]


def test_delete_hearing_moves_case_date_to_the_next_one(case):
    first = ist_today() + timedelta(days=6)
    second = ist_today() + timedelta(days=30)
    h1 = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(first)}).json()["id"]
    call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(second)})
    assert case_next(case) == iso(first)
    r = call("DELETE", f"/api/hearings/{h1}")
    assert r.status_code == 200 and r.json()["case_next_hearing_date"] == iso(second)
    assert case_next(case) == iso(second)
    listed = call("GET", f"/api/cases/{case}/hearings").json()
    assert [h["hearing_date"] for h in listed] == [iso(second)]
    rows = db_fetch("SELECT action FROM record_versions WHERE entity_type='hearing' AND entity_id=$1", uuid.UUID(h1))
    if rows is not None:
        assert "deleted" in [r["action"] for r in rows]


def test_hearing_belongs_to_its_case_only(case):
    """Another user without access to the case cannot touch its hearings."""
    d = ist_today() + timedelta(days=15)
    hid = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(d)}).json()["id"]
    # register a stranger (junior, no cases)
    email = f"plat.{uuid.uuid4().hex[:10]}@example.com"
    r = httpx.post(
        f"{BASE}/api/auth/register",
        json={"full_name": "Stranger Test", "email": email, "phone": "9" + str(uuid.uuid4().int)[:9], "password": "demo1234"},
        timeout=30,
    )
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert httpx.patch(f"{BASE}/api/hearings/{hid}", headers=h, json={"notes": "hijack"}).status_code == 403
    assert httpx.delete(f"{BASE}/api/hearings/{hid}", headers=h).status_code == 403
    assert httpx.get(f"{BASE}/api/cases/{case}/hearings", headers=h).status_code == 403


# ─────────────────────────── confirm flow ───────────────────────────


def test_confirm_validates_and_is_idempotent(case):
    today = ist_today()
    nxt = today + timedelta(days=14)
    body = {
        "court_directions": ["Submit 7/12 extract within 10 days"],
        "next_hearing_date": iso(nxt),
        "orders_passed": "Time granted to file reply",
        "arguments_made": ["Defendant sought time"],
        "pending_tasks": ["Collect certified 7/12 extract"],
        "notes": "dictated after hearing",
        "source": "voice",
    }
    # next date before the hearing date is refused
    r = call("POST", f"/api/cases/{case}/hearings/confirm", json={**body, "hearing_date": iso(today), "next_hearing_date": iso(today - timedelta(days=2))})
    assert r.status_code == 400 and r.json()["detail"] == "The next hearing date must be on or after the hearing date"

    r1 = call("POST", f"/api/cases/{case}/hearings/confirm", json=body)
    assert r1.status_code == 200, r1.text
    first = r1.json()
    assert first["status"] == "confirmed" and first["duplicate"] is False
    assert len(first["created_task_ids"]) == 1
    assert first["next_hearing_date"] == iso(nxt)
    # task due: two days before the next hearing (never before the hearing itself)
    tasks = call("GET", f"/api/cases/{case}/tasks").json()
    assert len(tasks) == 1 and tasks[0]["due_date"] == iso(nxt - timedelta(days=2))

    # identical re-post: nothing new
    r2 = call("POST", f"/api/cases/{case}/hearings/confirm", json=body)
    assert r2.status_code == 200
    second = r2.json()
    assert second["duplicate"] is True and second["hearing_id"] == first["hearing_id"] and second["created_task_ids"] == []
    hearings = call("GET", f"/api/cases/{case}/hearings").json()
    assert len(hearings) == 2  # the completed hearing and ONE scheduled upcoming entry
    assert sorted(h["status"] for h in hearings) == ["completed", "scheduled"]
    assert len(call("GET", f"/api/cases/{case}/tasks").json()) == 1

    rows = db_fetch("SELECT action, source FROM record_versions WHERE entity_type='hearing' AND entity_id=$1", uuid.UUID(first["hearing_id"]))
    if rows is not None:
        assert rows[0]["action"] == "created" and rows[0]["source"] == "voice"


def test_confirm_reuses_scheduled_entry_and_adjourns_earlier_ones(case):
    today = ist_today()
    earlier = today - timedelta(days=10)
    # an old scheduled entry that never got recorded, and one scheduled for today
    old_id = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(earlier), "status": "scheduled"}).json()["id"]
    today_id = call("POST", f"/api/cases/{case}/hearings", json={"hearing_date": iso(today)}).json()["id"]
    r = call("POST", f"/api/cases/{case}/hearings/confirm", json={"orders_passed": "Adjourned for evidence", "next_hearing_date": iso(today + timedelta(days=21))})
    assert r.status_code == 200, r.text
    assert r.json()["hearing_id"] == today_id  # reused, not duplicated
    by_id = {h["id"]: h for h in call("GET", f"/api/cases/{case}/hearings").json()}
    assert by_id[old_id]["status"] == "adjourned"
    assert by_id[today_id]["status"] == "completed" and by_id[today_id]["orders_passed"] == "Adjourned for evidence"
    assert len(by_id) == 3  # old (adjourned), today (completed), upcoming (scheduled)
    # confirming again with the same next date does not add another scheduled row
    r = call("POST", f"/api/cases/{case}/hearings/confirm", json={"hearing_date": iso(today), "orders_passed": "Second sitting recorded", "next_hearing_date": iso(today + timedelta(days=21))})
    assert r.status_code == 200
    scheduled = [h for h in call("GET", f"/api/cases/{case}/hearings").json() if h["status"] == "scheduled"]
    assert len(scheduled) == 1
