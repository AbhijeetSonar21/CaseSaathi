"""
Team & roles: what each role may do.

  * the standard access reproduces what the app has always allowed (representative actions per role)
  * changing the saved choices changes access straight away, and back again
  * the lock-out guard, who may change the choices, the audit entry, reset to defaults, persistence

In-process, Demo Mode, on a throw-away case that is erased at the end. The saved choices are put back to the
standard access after every test, because the rest of the suite relies on it.
"""

from __future__ import annotations

import pathlib
import re
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from services import permissions as P

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROLES_URL = "/api/workspace/roles"


async def call(ctx, method: str, path: str, user: str = "sharma", **kw):
    kw.setdefault("timeout", 120)
    return await ctx.client.request(method, path, headers=ctx.headers(user), **kw)


async def put_matrix(ctx, matrix: dict, user: str = "sharma"):
    return await call(ctx, "PUT", ROLES_URL, user, json={"matrix": matrix})


def holds(role: str, *extra: str, without: tuple = ()) -> list[str]:
    keys = set(P.DEFAULTS[role]) | set(extra)
    return [c.key for c in P.CAPABILITIES if c.key in keys and c.key not in without]


@pytest_asyncio.fixture(autouse=True, loop_scope="session")
async def standard_access(ctx):
    """Every test starts and ends on the standard access."""
    await call(ctx, "POST", f"{ROLES_URL}/reset")
    yield
    r = await call(ctx, "POST", f"{ROLES_URL}/reset")
    assert r.status_code == 200 and r.json()["customised"] is False


async def make_case(ctx, tag: str) -> str:
    from seed import USER_NAIR_ID, USER_VERMA_ID

    body = {
        "case_number": f"RBAC/{tag}/{uuid.uuid4().hex[:6]}",
        "title": f"Roles check {tag}",
        "court": "District Court, Pune",
        "client_name": "Test Client",
        "language": "en",
        "participant_ids": [str(USER_VERMA_ID), str(USER_NAIR_ID)],
    }
    r = await call(ctx, "POST", "/api/cases", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def erase_case(ctx, cid: str) -> None:
    await call(ctx, "POST", f"/api/cases/{cid}/trash")
    await call(ctx, "DELETE", f"/api/cases/{cid}/permanent")


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def room(ctx):
    """A throw-away case with the three seeded people on it, a handful of unverified facts and one verified."""
    cid = await make_case(ctx, "main")
    facts = []
    for n in range(6):
        r = await call(ctx, "POST", f"/api/cases/{cid}/facts", json={"statement": f"The client signed agreement number {n + 1} on 4 March 2026."})
        assert r.status_code == 201, r.text
        facts.append(r.json()["id"])
    v = await call(ctx, "POST", f"/api/facts/{facts[0]}/verify", json={"action": "approve"})
    assert v.status_code == 200, v.text
    yield {"cid": cid, "facts": facts}
    await call(ctx, "POST", f"{ROLES_URL}/reset")
    await erase_case(ctx, cid)


# ───────────────────────────── the standard access ─────────────────────────────


async def test_the_standard_access_is_what_the_app_always_allowed(ctx):
    seen = {}
    for user, role in (("sharma", "senior_advocate"), ("verma", "junior_advocate"), ("nair", "paralegal")):
        body = (await call(ctx, "GET", ROLES_URL, user)).json()
        seen[role] = body
        assert body["customised"] is False
        assert body["matrix"] == body["defaults"] == {r: [c.key for c in P.CAPABILITIES if c.key in P.DEFAULTS[r]] for r in P.ROLES}
        assert body["mine"]["role"] == role
        me = (await call(ctx, "GET", "/api/auth/me", user)).json()
        assert me["capabilities"] == body["mine"]["capabilities"]
        assert (await call(ctx, "GET", f"{ROLES_URL}/me", user)).json() == body["mine"]
        assert body["can_edit"] is (role == "senior_advocate")
    # the senior can do everything, except acknowledge a handover (that is for the junior it was handed to)
    assert set(seen["senior_advocate"]["matrix"]["senior_advocate"]) == {c.key for c in P.CAPABILITIES} - {"acknowledge_handovers"}

    junior, paralegal = set(P.DEFAULTS["junior_advocate"]), set(P.DEFAULTS["paralegal"])
    for denied in ("approve_client_updates", "write_handovers", "manage_case_team", "erase_cases", "change_processing", "manage_roles", "view_full_audit",
                   "manage_court_formats", "manage_team_accounts"):
        assert denied not in junior and denied not in paralegal
    for advocates_only in ("verify_facts", "confirm_summaries", "finalize_drafts", "delete_documents", "delete_hearings", "edit_cases", "trash_cases",
                           "write_client_updates", "send_client_updates", "restore_history"):
        assert advocates_only in junior and advocates_only not in paralegal
    for everyone in ("create_cases", "record_consultations", "upload_documents", "manage_tasks", "manage_hearings", "create_drafts", "export_drafts"):
        assert everyone in junior and everyone in paralegal
    assert "acknowledge_handovers" in junior and "acknowledge_handovers" not in paralegal and "acknowledge_handovers" not in P.DEFAULTS["senior_advocate"]


async def test_catalogue_is_complete_and_every_permission_is_enforced_somewhere():
    assert len({c.key for c in P.CAPABILITIES}) == len(P.CAPABILITIES)
    groups = {k for k, _l, _d in P.GROUPS}
    for c in P.CAPABILITIES:
        assert c.group in groups and c.label and c.description and c.action
        assert c.default_roles <= set(P.ROLES) and c.locked_roles <= c.default_roles
    used = set()
    pattern = re.compile(r'''(?:require|check|can|_need|permissions\.check|permissions\.can|permissions\.require)\(\s*(?:[a-z_\.]+,\s*)?["']([a-z_]+)["']''')
    for path in list((ROOT / "routers").glob("*.py")) + [ROOT / "auth.py"]:
        for m in pattern.finditer(path.read_text()):
            used.add(m.group(1))
    assert used - set(P.BY_KEY) == set(), f"unknown permissions named in code: {used - set(P.BY_KEY)}"
    assert set(P.BY_KEY) - used == set(), f"permissions nothing enforces: {set(P.BY_KEY) - used}"


async def test_default_access_per_role(ctx, room):
    cid, facts = room["cid"], room["facts"]
    today = date.today()
    results: list[str] = []

    async def expect(want: int, user: str, method: str, path: str, **kw):
        r = await call(ctx, method, path, user, **kw)
        if r.status_code != want:
            results.append(f"{user} {method} {path} -> {r.status_code} (wanted {want}): {r.text[:140]}")
        return r

    # facts: advocates verify, the paralegal can only suggest
    await expect(403, "nair", "POST", f"/api/facts/{facts[1]}/verify", json={"action": "approve"})
    await expect(403, "nair", "POST", f"/api/cases/{cid}/facts/bulk-verify", json={"action": "approve_all_unverified"})
    await expect(200, "verma", "POST", f"/api/facts/{facts[1]}/verify", json={"action": "approve"})
    await expect(200, "nair", "PATCH", f"/api/facts/{facts[2]}", json={"statement": "Edited by the paralegal as a suggestion."})
    await expect(403, "nair", "PATCH", f"/api/facts/{facts[0]}", json={"statement": "A verified fact the paralegal may not change."})
    # court calendar and tasks: everyone
    h = await expect(201, "nair", "POST", f"/api/cases/{cid}/hearings", json={"hearing_date": (today + timedelta(days=30)).isoformat()})
    await expect(201, "nair", "POST", f"/api/cases/{cid}/tasks", json={"title": "File the vakalatnama"})
    if h.status_code == 201:
        await expect(403, "nair", "DELETE", f"/api/hearings/{h.json()['id']}")
        await expect(200, "verma", "DELETE", f"/api/hearings/{h.json()['id']}")
    # the case team and the firm: seniors only
    await expect(403, "verma", "POST", f"/api/cases/{cid}/participants", json={"user_id": str(uuid.uuid4())})
    await expect(403, "nair", "DELETE", f"/api/cases/{cid}/participants/{uuid.uuid4()}")
    await expect(403, "verma", "PUT", "/api/workspace/processing", json={"mode": "demo"})
    await expect(403, "nair", "PUT", "/api/workspace/processing", json={"mode": "demo"})
    await expect(403, "verma", "POST", "/api/auth/users", json={})
    # case lifecycle
    await expect(403, "nair", "PATCH", f"/api/cases/{cid}", json={"judge": "Hon. Test"})
    await expect(403, "nair", "POST", f"/api/cases/{cid}/close")
    await expect(200, "verma", "POST", f"/api/cases/{cid}/close")
    await expect(403, "nair", "POST", f"/api/cases/{cid}/reopen")
    await expect(200, "verma", "POST", f"/api/cases/{cid}/reopen")
    await expect(403, "nair", "POST", f"/api/cases/{cid}/trash")
    # client updates: a junior writes, only a senior approves
    u = await expect(200, "verma", "POST", f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})
    await expect(403, "nair", "POST", f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})
    if u.status_code == 200:
        uid = u.json()["id"]
        r = await expect(403, "verma", "POST", f"/api/client-updates/{uid}/approve", json={})
        assert r.json()["detail"] == "Your role can't approve client updates. Ask a senior advocate."
        assert uid not in [x["id"] for x in (await call(ctx, "GET", f"/api/cases/{cid}/client-updates", "nair")).json()]  # drafts stay with advocates
        await expect(200, "sharma", "POST", f"/api/client-updates/{uid}/approve", json={})
        await expect(403, "nair", "POST", f"/api/client-updates/{uid}/mark-sent", json={"channel": "whatsapp"})
        await expect(200, "verma", "POST", f"/api/client-updates/{uid}/mark-sent", json={"channel": "whatsapp"})
    # handovers: a senior writes, a junior acknowledges
    await expect(403, "verma", "POST", f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "Check the stamp duty."})
    await expect(403, "nair", "POST", f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "Check the stamp duty."})
    # court drafts: everyone drafts and exports, advocates finalise
    d = await expect(201, "nair", "POST", f"/api/cases/{cid}/legal-docs/generate", json={"doc_type": "affidavit"})
    if d.status_code == 201:
        did = d.json()["id"]
        await expect(403, "nair", "POST", f"/api/cases/{cid}/legal-docs/{did}/finalize", json={"acknowledge_all": True})
        await expect(200, "nair", "GET", f"/api/cases/{cid}/legal-docs/{did}/export?format=txt")
        await expect(200, "nair", "DELETE", f"/api/cases/{cid}/legal-docs/{did}")
    # documents: anyone uploads; the paralegal removes only her own recent upload
    up = await expect(201, "sharma", "POST", f"/api/cases/{cid}/documents", files={"file": ("senior-note.txt", b"Sale deed registered on 4 March 2026.", "text/plain")})
    mine = await expect(201, "nair", "POST", f"/api/cases/{cid}/documents", files={"file": ("my-copy.txt", b"Copy of the receipt dated 5 March 2026.", "text/plain")})
    if up.status_code == 201:
        await expect(403, "nair", "DELETE", f"/api/documents/{up.json()['id']}")
        await expect(200, "verma", "DELETE", f"/api/documents/{up.json()['id']}")
    if mine.status_code == 201:
        await expect(200, "nair", "DELETE", f"/api/documents/{mine.json()['id']}")
    # recording a consultation: everyone
    await expect(201, "nair", "POST", f"/api/cases/{cid}/consultations", json={"session_type": "dictation"})
    assert not results, "\n".join(results)


async def test_audit_detail_is_for_those_who_may_see_it(ctx, room):
    senior_rows = (await call(ctx, "GET", "/api/audit?limit=20", "sharma")).json()
    junior_rows = (await call(ctx, "GET", "/api/audit?limit=20", "verma")).json()
    rows = lambda body: body["items"] if isinstance(body, dict) else body  # noqa: E731
    assert any(r["user_email"] for r in rows(senior_rows))
    assert all(r["user_email"] == "" and r["ip_address"] is None for r in rows(junior_rows))


# ───────────────────────────── changing the choices ─────────────────────────────


async def test_allowing_the_paralegal_to_verify_facts_lets_her_verify(ctx, room):
    fid = room["facts"][3]
    assert (await call(ctx, "POST", f"/api/facts/{fid}/verify", "nair", json={"action": "approve"})).status_code == 403
    r = await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts")})
    assert r.status_code == 200, r.text
    assert r.json()["customised"] is True and r.json()["changed"] == 1 and "verify_facts" in r.json()["matrix"]["paralegal"]
    assert (await call(ctx, "GET", "/api/auth/me", "nair")).json()["capabilities"].count("verify_facts") == 1
    assert (await call(ctx, "POST", f"/api/facts/{fid}/verify", "nair", json={"action": "approve"})).status_code == 200
    # a verified fact is now hers to edit too
    assert (await call(ctx, "PATCH", f"/api/facts/{fid}", "nair", json={"statement": "Corrected wording."})).status_code == 200
    # and back
    assert (await call(ctx, "POST", f"{ROLES_URL}/reset")).status_code == 200
    assert (await call(ctx, "POST", f"/api/facts/{room['facts'][4]}/verify", "nair", json={"action": "approve"})).status_code == 403


async def test_denying_the_junior_drafting_stops_drafting_with_a_plain_message(ctx, room):
    cid = room["cid"]
    r = await put_matrix(ctx, {"junior_advocate": holds("junior_advocate", without=("create_drafts",))})
    assert r.status_code == 200, r.text
    denied = await call(ctx, "POST", f"/api/cases/{cid}/legal-docs/generate", "verma", json={"doc_type": "affidavit"})
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Your role can't create or edit court drafts. Ask a senior advocate or a paralegal."
    ok = await call(ctx, "POST", f"/api/cases/{cid}/legal-docs/generate", "sharma", json={"doc_type": "affidavit"})
    assert ok.status_code == 201  # the senior is untouched
    await put_matrix(ctx, {"junior_advocate": holds("junior_advocate")})
    again = await call(ctx, "POST", f"/api/cases/{cid}/legal-docs/generate", "verma", json={"doc_type": "affidavit"})
    assert again.status_code == 201
    for doc in (ok.json()["id"], again.json()["id"]):
        await call(ctx, "DELETE", f"/api/cases/{cid}/legal-docs/{doc}")


async def test_a_junior_can_be_allowed_to_approve_and_a_paralegal_can_lose_tasks(ctx, room):
    cid = room["cid"]
    u = (await call(ctx, "POST", f"/api/cases/{cid}/client-updates/generate", "sharma", json={"language": "en"})).json()
    assert (await call(ctx, "POST", f"/api/client-updates/{u['id']}/approve", "verma", json={})).status_code == 403
    assert (await put_matrix(ctx, {"junior_advocate": holds("junior_advocate", "approve_client_updates")})).status_code == 200
    assert (await call(ctx, "POST", f"/api/client-updates/{u['id']}/approve", "verma", json={})).status_code == 200

    assert (await put_matrix(ctx, {"paralegal": holds("paralegal", without=("manage_tasks",))})).status_code == 200
    r = await call(ctx, "POST", f"/api/cases/{cid}/tasks", "nair", json={"title": "Collect the 7/12 extract"})
    assert r.status_code == 403 and r.json()["detail"] == "Your role can't manage tasks. Ask an advocate."
    assert (await call(ctx, "POST", f"/api/cases/{cid}/tasks", "verma", json={"title": "Collect the 7/12 extract"})).status_code == 201


async def test_document_deletion_follows_the_choice_but_people_can_always_undo_their_own_upload(ctx, room):
    cid = room["cid"]
    doc = (await call(ctx, "POST", f"/api/cases/{cid}/documents", "sharma", files={"file": ("a.txt", b"Notice dated 1 April 2026.", "text/plain")})).json()
    r = await call(ctx, "DELETE", f"/api/documents/{doc['id']}", "nair")
    assert r.status_code == 403 and "uploaded in the last 24 hours" in r.json()["detail"]
    await put_matrix(ctx, {"paralegal": holds("paralegal", "delete_documents")})
    assert (await call(ctx, "DELETE", f"/api/documents/{doc['id']}", "nair")).status_code == 200
    await put_matrix(ctx, {"junior_advocate": holds("junior_advocate", without=("delete_documents",))})
    doc2 = (await call(ctx, "POST", f"/api/cases/{cid}/documents", "sharma", files={"file": ("b.txt", b"Receipt dated 2 April 2026.", "text/plain")})).json()
    assert (await call(ctx, "DELETE", f"/api/documents/{doc2['id']}", "verma")).status_code == 403
    own = (await call(ctx, "POST", f"/api/cases/{cid}/documents", "verma", files={"file": ("c.txt", b"Receipt dated 3 April 2026.", "text/plain")})).json()
    assert (await call(ctx, "DELETE", f"/api/documents/{own['id']}", "verma")).status_code == 200
    await put_matrix(ctx, {"junior_advocate": holds("junior_advocate")})
    assert (await call(ctx, "DELETE", f"/api/documents/{doc2['id']}", "verma")).status_code == 200


async def test_case_lifecycle_and_audit_detail_follow_the_choices(ctx):
    cid = await make_case(ctx, "life")
    try:
        await put_matrix(ctx, {"paralegal": holds("paralegal", "edit_cases", "trash_cases")})
        assert (await call(ctx, "POST", f"/api/cases/{cid}/close", "nair")).status_code == 200
        assert (await call(ctx, "POST", f"/api/cases/{cid}/reopen", "nair")).status_code == 200
        assert (await call(ctx, "POST", f"/api/cases/{cid}/trash", "nair")).status_code == 200
        r = await call(ctx, "DELETE", f"/api/cases/{cid}/permanent", "nair")
        assert r.status_code == 403 and r.json()["detail"] == "Your role can't permanently delete cases. Ask a senior advocate."
        assert (await call(ctx, "POST", f"/api/cases/{cid}/restore", "nair")).status_code == 200
        # full audit detail for a junior who is given it
        await put_matrix(ctx, {"junior_advocate": holds("junior_advocate", "view_full_audit")})
        body = (await call(ctx, "GET", "/api/audit?limit=10", "verma")).json()
        items = body["items"] if isinstance(body, dict) else body
        assert any(i["user_email"] for i in items)
    finally:
        await call(ctx, "POST", f"{ROLES_URL}/reset")
        await erase_case(ctx, cid)


# ───────────────────────────── guard rails ─────────────────────────────


async def test_senior_advocates_cannot_lock_themselves_out(ctx):
    before = (await call(ctx, "GET", ROLES_URL)).json()["matrix"]
    r = await put_matrix(ctx, {"senior_advocate": holds("senior_advocate", without=("manage_roles",))})
    assert r.status_code == 400 and "manage roles" in r.json()["detail"].lower()
    assert (await call(ctx, "GET", ROLES_URL)).json()["matrix"] == before
    # a senior who loses other things is fine, and still manages roles
    r = await put_matrix(ctx, {"senior_advocate": holds("senior_advocate", without=("erase_cases",))})
    assert r.status_code == 200 and "manage_roles" in r.json()["matrix"]["senior_advocate"] and "erase_cases" not in r.json()["matrix"]["senior_advocate"]
    # nothing in the saved rows can take it away either
    from database import async_session_factory
    from models import RolePermission

    async with async_session_factory() as s:
        s.add(RolePermission(role="senior_advocate", capability="manage_roles", allowed=False))
        await s.commit()
    try:
        await P.load()
        assert "manage_roles" in P.current_matrix()["senior_advocate"]
    finally:
        async with async_session_factory() as s:
            row = await s.get(RolePermission, ("senior_advocate", "manage_roles"))
            if row:
                await s.delete(row)
                await s.commit()


async def test_bad_requests_change_nothing(ctx):
    before = (await call(ctx, "GET", ROLES_URL)).json()["matrix"]
    assert (await put_matrix(ctx, {"paralegal": ["verify_facts", "fly_a_plane"]})).status_code == 400
    assert (await put_matrix(ctx, {"clerk": ["verify_facts"]})).status_code == 400
    assert (await call(ctx, "PUT", ROLES_URL, json={"matrix": "all"})).status_code == 422
    assert (await call(ctx, "GET", ROLES_URL)).json()["matrix"] == before


async def test_only_someone_with_manage_roles_can_change_them(ctx):
    for user in ("verma", "nair"):
        r = await put_matrix(ctx, {"paralegal": holds("paralegal", "manage_roles")}, user)
        assert r.status_code == 403 and r.json()["detail"] == "Your role can't change what each role can do. Ask a senior advocate."
        assert (await call(ctx, "POST", f"{ROLES_URL}/reset", user)).status_code == 403
        assert (await call(ctx, "GET", ROLES_URL, user)).status_code == 200  # everyone can read it
    assert (await call(ctx, "GET", ROLES_URL)).json()["customised"] is False
    assert (await ctx.client.get(ROLES_URL)).status_code == 401
    # ... and the right can be handed to someone, who can then use it
    assert (await put_matrix(ctx, {"junior_advocate": holds("junior_advocate", "manage_roles")})).status_code == 200
    r = await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts")}, "verma")
    assert r.status_code == 200
    assert (await call(ctx, "GET", ROLES_URL, "verma")).json()["can_edit"] is True


async def test_changes_are_written_to_the_audit_trail_with_readable_words(ctx):
    r = await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts"), "junior_advocate": holds("junior_advocate", without=("delete_hearings",))})
    assert r.status_code == 200 and r.json()["changed"] == 2
    body = (await call(ctx, "GET", "/api/audit?action=roles_changed&limit=5")).json()
    items = body["items"] if isinstance(body, dict) else body
    assert items, "no roles_changed entry"
    top = items[0]
    assert top["action"] == "roles_changed" and top["action_label"] == "Roles & permissions changed"
    assert top["user_name"] == "Adv. Priya Sharma" or "Sharma" in top["user_name"]
    assert "paralegals can now verify facts" in top["description"] and "junior advocates can no longer delete hearings" in top["description"]
    assert {c["capability"] for c in top["details"]["changes"]} == {"verify_facts", "delete_hearings"}
    # saving the same thing again is not a change, so nothing more is recorded
    count = len(items)
    again = await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts"), "junior_advocate": holds("junior_advocate", without=("delete_hearings",))})
    assert again.json()["changed"] == 0
    body2 = (await call(ctx, "GET", "/api/audit?action=roles_changed&limit=5")).json()
    assert len(body2["items"] if isinstance(body2, dict) else body2) == count
    # people without full audit detail do not see it
    nair = (await call(ctx, "GET", "/api/audit?action=roles_changed&limit=5", "nair")).json()
    assert not (nair["items"] if isinstance(nair, dict) else nair)


async def test_reset_returns_to_the_standard_access_and_empties_the_saved_choices(ctx):
    await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts", "erase_cases"), "junior_advocate": holds("junior_advocate", without=("verify_facts",))})
    from database import async_session_factory
    from models import RolePermission

    async with async_session_factory() as s:
        assert (await s.execute(select(func.count()).select_from(RolePermission))).scalar_one() == 3
    r = await call(ctx, "POST", f"{ROLES_URL}/reset")
    body = r.json()
    assert r.status_code == 200 and body["customised"] is False and body["changed"] == 3 and body["matrix"] == body["defaults"]
    async with async_session_factory() as s:
        assert (await s.execute(select(func.count()).select_from(RolePermission))).scalar_one() == 0
    audit = (await call(ctx, "GET", "/api/audit?action=roles_changed&limit=1")).json()
    first = (audit["items"] if isinstance(audit, dict) else audit)[0]
    assert first["details"]["reset"] is True and "reset roles and permissions" in first["description"]


async def test_choices_survive_a_restart(ctx):
    await put_matrix(ctx, {"paralegal": holds("paralegal", "verify_facts")})
    P.reset_cache()  # what a fresh process starts with
    body = (await call(ctx, "GET", ROLES_URL)).json()
    assert "verify_facts" in body["matrix"]["paralegal"] and body["customised"] is True and body["updated_by"]
    assert (await call(ctx, "GET", "/api/auth/me", "nair")).json()["capabilities"].count("verify_facts") == 1


async def test_messages_say_who_to_ask():
    assert P.denied_message("approve_client_updates") == "Your role can't approve client updates. Ask a senior advocate."
    assert P.denied_message("verify_facts") == "Your role can't verify facts. Ask an advocate."
    assert P.who_can("acknowledge_handovers") == "a junior advocate"
