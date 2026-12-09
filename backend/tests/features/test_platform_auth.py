"""
Platform tests: profile (PATCH /api/auth/me), registration policy, sign-in throttle, user directory scoping,
public health payload.

HTTP tests against the running API (inside the container: http://localhost:8000).
"""

from __future__ import annotations

import os
import random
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


def H(email: str) -> dict:
    if email not in _TOKENS:
        r = httpx.post(f"{BASE}/api/auth/demo-login", json={"email": email}, timeout=15)
        assert r.status_code == 200, r.text
        _TOKENS[email] = r.json()["access_token"]
    return {"Authorization": f"Bearer {_TOKENS[email]}"}


def call(method: str, path: str, who: str = SENIOR, **kw) -> httpx.Response:
    return httpx.request(method, f"{BASE}{path}", headers=H(who), timeout=30, **kw)


def _fresh_phone() -> str:
    return "9" + "".join(random.choice("0123456789") for _ in range(9))


def register(role: str = "junior_advocate", language: str = "en") -> tuple[httpx.Response, dict]:
    email = f"plat.{uuid.uuid4().hex[:10]}@example.com"
    body = {
        "full_name": "Platform Tester",
        "email": email,
        "phone": _fresh_phone(),
        "password": "demo1234",
        "role": role,
        "preferred_language": language,
    }
    return httpx.post(f"{BASE}/api/auth/register", json=body, timeout=30), body


@pytest.fixture
def new_junior():
    r, body = register()
    assert r.status_code == 201, r.text
    data = r.json()
    return {"token": data["access_token"], "user": data["user"], "body": body, "headers": {"Authorization": f"Bearer {data['access_token']}"}}


# ─────────────────────────── health ───────────────────────────


def test_public_health_is_minimal():
    for path in ("/api/health", "/api/status"):
        r = httpx.get(f"{BASE}{path}", timeout=10)
        assert r.status_code == 200
        assert set(r.json()) == {"status", "app", "demo_mode", "demo_login"}  # demo_login: lets the sign-in page show the one-click accounts


def test_me_still_carries_provider_details():
    body = call("GET", "/api/auth/me").json()
    assert {"speech_provider", "llm_provider", "demo_mode"} <= set(body)
    assert "reading_language" in body and "effective_reading_language" in body


# ─────────────────────────── PATCH /api/auth/me ───────────────────────────


def test_patch_me_languages_and_profile(new_junior):
    h = new_junior["headers"]
    assert new_junior["user"]["effective_reading_language"] == "en"

    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"preferred_language": "Marathi"})
    assert r.status_code == 200, r.text
    assert r.json()["preferred_language"] == "mr"
    assert r.json()["effective_reading_language"] == "mr"  # falls back to the preferred language

    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"reading_language": "te-IN"})
    assert r.json()["reading_language"] == "te"
    assert r.json()["effective_reading_language"] == "te"

    # clearing the reading language falls back again
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"reading_language": None})
    assert r.json()["reading_language"] is None
    assert r.json()["effective_reading_language"] == "mr"
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"reading_language": "or"})
    assert r.json()["reading_language"] == "od"  # alias -> canonical code
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"reading_language": ""})
    assert r.json()["reading_language"] is None

    new_phone = _fresh_phone()
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"full_name": "Adv. Platform Tester", "phone": f"{new_phone[:5]} {new_phone[5:]}"})
    assert r.status_code == 200, r.text
    assert r.json()["full_name"] == "Adv. Platform Tester"
    assert r.json()["phone"] == f"+91{new_phone}"

    # persisted
    me = httpx.get(f"{BASE}/api/auth/me", headers=h).json()
    assert me["preferred_language"] == "mr" and me["full_name"] == "Adv. Platform Tester"


def test_patch_me_validation(new_junior):
    h = new_junior["headers"]
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"preferred_language": "Klingon"})
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"reading_language": "zz"})
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"preferred_language": None})
    assert r.status_code == 400
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"phone": "12345"})
    assert r.status_code == 400
    # a number that belongs to a demo user is refused
    r = httpx.patch(f"{BASE}/api/auth/me", headers=h, json={"phone": "9820000001"})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]
    # requires sign-in
    assert httpx.patch(f"{BASE}/api/auth/me", json={"preferred_language": "hi"}).status_code == 401


def test_user_payloads_include_reading_language(new_junior):
    assert new_junior["user"]["reading_language"] is None
    users = call("GET", "/api/auth/users").json()
    assert all("effective_reading_language" in u for u in users)


# ─────────────────────────── registration policy ───────────────────────────


def test_self_registration_cannot_pick_senior():
    r, _ = register(role="senior_advocate")
    assert r.status_code == 403
    assert r.json()["detail"] == "Senior advocate accounts are created by an existing senior advocate"
    for role in ("junior_advocate", "paralegal"):
        r, _ = register(role=role)
        assert r.status_code == 201, r.text


def test_register_validates_language_and_password():
    r, _ = register(language="Klingon")
    assert r.status_code == 400 and r.json()["detail"] == "Unsupported language"
    r, body = register(language="Telugu")
    assert r.status_code == 201 and r.json()["user"]["preferred_language"] == "te"
    # password longer than 72 bytes is refused (bcrypt would silently ignore the rest)
    email = f"plat.{uuid.uuid4().hex[:10]}@example.com"
    r = httpx.post(
        f"{BASE}/api/auth/register",
        json={"full_name": "Long Password", "email": email, "phone": _fresh_phone(), "password": "x" * 80},
        timeout=30,
    )
    assert r.status_code == 422


def test_senior_can_still_onboard_a_senior():
    email = f"plat.{uuid.uuid4().hex[:10]}@example.com"
    r = call(
        "POST",
        "/api/auth/users",
        json={
            "full_name": "Second Senior",
            "email": email,
            "phone": _fresh_phone(),
            "password": "demo1234",
            "role": "senior_advocate",
            "preferred_language": "Hindi",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["preferred_language"] == "hi"
    r = call("POST", "/api/auth/users", who=JUNIOR, json={"full_name": "X Y", "email": "x@y.in", "phone": "9000000009", "password": "demo1234"})
    assert r.status_code == 403


def test_duplicate_email_is_a_clean_400(new_junior):
    body = dict(new_junior["body"], phone=_fresh_phone())
    r = httpx.post(f"{BASE}/api/auth/register", json=body, timeout=30)
    assert r.status_code == 400 and "already exists" in r.json()["detail"]


# ─────────────────────────── sign-in throttle ───────────────────────────


def test_login_throttle_locks_a_throwaway_identifier_only():
    ident = f"nobody.{uuid.uuid4().hex[:10]}@example.com"
    codes = []
    for _ in range(25):
        r = httpx.post(f"{BASE}/api/auth/login", json={"email": ident, "password": "wrong-password"}, timeout=30)
        codes.append(r.status_code)
        if r.status_code == 429:
            assert r.json()["detail"] == "Too many sign-in attempts. Try again in a few minutes."
            break
    assert codes[0] == 401
    assert 429 in codes, f"never throttled: {codes}"
    assert codes.index(429) >= 3  # a few honest mistakes are fine
    # a correct password for the throttled identifier does not get around the lock either, and
    # the real accounts are not affected
    for email in (SENIOR, JUNIOR, PARALEGAL):
        r = httpx.post(f"{BASE}/api/auth/login", json={"email": email, "password": "demo123"}, timeout=30)
        assert r.status_code == 200


def test_successful_login_clears_failures():
    r, body = register()
    assert r.status_code == 201
    for _ in range(3):
        assert httpx.post(f"{BASE}/api/auth/login", json={"email": body["email"], "password": "bad-pass"}, timeout=30).status_code == 401
    assert httpx.post(f"{BASE}/api/auth/login", json={"email": body["email"], "password": body["password"]}, timeout=30).status_code == 200
    # counter reset: more failures are allowed again without hitting the lock immediately
    for _ in range(3):
        assert httpx.post(f"{BASE}/api/auth/login", json={"email": body["email"], "password": "bad-pass"}, timeout=30).status_code == 401


def test_login_rejects_overlong_password():
    r = httpx.post(f"{BASE}/api/auth/login", json={"email": SENIOR, "password": "p" * 90}, timeout=30)
    assert r.status_code == 400
    assert httpx.post(f"{BASE}/api/auth/login", json={"email": SENIOR, "password": "demo123"}, timeout=30).status_code == 200


# ─────────────────────────── directory scoping ───────────────────────────


def test_directory_is_scoped_for_non_seniors(new_junior):
    h = new_junior["headers"]
    users = httpx.get(f"{BASE}/api/auth/users", headers=h, timeout=30).json()
    assert [u["id"] for u in users] == [new_junior["user"]["id"]]
    # seniors still see everyone (they onboard and assign)
    senior_view = call("GET", "/api/auth/users").json()
    assert len(senior_view) >= 4
    emails = {u["email"] for u in senior_view}
    assert {SENIOR, JUNIOR, PARALEGAL} <= emails
    # a seeded junior sees the teammates on their cases, not strangers
    junior_view = call("GET", "/api/auth/users", who=JUNIOR).json()
    junior_emails = {u["email"] for u in junior_view}
    assert {SENIOR, JUNIOR, PARALEGAL} <= junior_emails
    assert new_junior["body"]["email"] not in junior_emails


def test_demo_login_still_works_and_is_audited():
    r = httpx.post(f"{BASE}/api/auth/demo-login", json={"email": SENIOR}, timeout=15)
    assert r.status_code == 200
    assert r.json()["user"]["effective_reading_language"]
    audit = call("GET", "/api/audit?limit=50").json()
    assert any(a["action"] == "user_login" and a["details"].get("method") == "demo_quick_login" for a in audit)
    # not a demo account
    r = httpx.post(f"{BASE}/api/auth/demo-login", json={"email": "someone@example.com"}, timeout=15)
    assert r.status_code == 400


def test_demo_login_can_be_switched_off(monkeypatch):
    """DEMO_LOGIN_ENABLED=false closes the password-less door (checked in-process; no database access needed)."""
    import asyncio

    from config import settings
    import main

    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", False)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
            return await c.post("/api/auth/demo-login", json={"email": SENIOR})

    r = asyncio.run(go())
    assert r.status_code == 403
    assert r.json()["detail"] == "One-click demo sign-in is turned off on this server"
