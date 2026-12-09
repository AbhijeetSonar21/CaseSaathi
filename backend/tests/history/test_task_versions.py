"""Tasks: create, edit, status change and delete are versioned; trashed cases drop out of the task list."""

from __future__ import annotations

import pytest

from .conftest import _drop_case, _make_case

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_task_trail(api, case_a):
    task = await api.add_task(case_a.id, "Collect the 7/12 extract", due_date="2031-03-10", priority="medium")
    tid = task["id"]
    assert task["version_count"] == 1

    await api.ok("PATCH", f"/api/tasks/{tid}", json={"due_date": "2031-03-17", "source": "voice", "note": "Tehsildar is on leave"})
    await api.ok("PATCH", f"/api/tasks/{tid}", "verma", json={"status": "in_progress"})
    await api.ok("PATCH", f"/api/tasks/{tid}", json={"title": "Collect the certified 7/12 extract"})

    versions = await api.history(case_a.id, "task", tid)
    assert [v["action"] for v in reversed(versions)] == ["created", "edited", "status_changed", "edited"]
    due = [v for v in versions if v["changed_fields"] == ["due_date"]][0]
    assert due["source"] == "voice" and due["note"] == "Tehsildar is on leave"
    assert due["changes"][0]["before"] == "2031-03-10" and due["changes"][0]["after"] == "2031-03-17"
    status_change = [v for v in versions if v["action"] == "status_changed"][0]
    assert status_change["actor_name"] == "Adv. Rahul Verma"
    assert "in progress" in status_change["summary"].lower() or "status" in status_change["summary"].lower()


async def test_task_noop_and_clears(api, case_a):
    task = await api.add_task(case_a.id, "Draft the reply", due_date="2031-04-01")
    tid = task["id"]
    await api.ok("PATCH", f"/api/tasks/{tid}", json={"title": "Draft the reply", "priority": "medium"})
    assert len(await api.history(case_a.id, "task", tid)) == 1
    out = await api.ok("PATCH", f"/api/tasks/{tid}", json={"clear_due_date": True})
    assert out["due_date"] is None
    latest = (await api.history(case_a.id, "task", tid))[0]
    assert latest["changed_fields"] == ["due_date"]


async def test_assignee_must_be_on_the_case(api, case_a):
    task = await api.add_task(case_a.id, "Assign check")
    # a user who is not on the case cannot be assigned
    bogus = "00000000-0000-0000-0000-00000000dead"
    r = await api.call("PATCH", f"/api/tasks/{task['id']}", json={"assigned_to": bogus})
    assert r.status_code in (400, 404, 422)
    ok = await api.ok("PATCH", f"/api/tasks/{task['id']}", json={"assigned_to": "a0000000-0000-0000-0000-000000000002"})
    assert ok["assigned_to_name"] == "Adv. Rahul Verma"


async def test_delete_keeps_the_task_in_history(api, case_a):
    task = await api.add_task(case_a.id, "Task that is deleted")
    await api.ok("DELETE", f"/api/tasks/{task['id']}")
    tasks = await api.ok("GET", f"/api/cases/{case_a.id}/tasks")
    assert task["id"] not in [t["id"] for t in tasks]
    versions = await api.history(case_a.id, "task", task["id"])
    assert versions[0]["action"] == "deleted"
    assert versions[0]["data"]["title"] == "Task that is deleted"


async def test_task_list_badges(api, case_a):
    task = await api.add_task(case_a.id, "Badge task")
    await api.ok("PATCH", f"/api/tasks/{task['id']}", "nair", json={"priority": "high"})
    tasks = {t["id"]: t for t in await api.ok("GET", f"/api/cases/{case_a.id}/tasks")}
    t = tasks[task["id"]]
    assert t["version_count"] == 2 and t["last_changed_by"] == "Anjali Nair"
    assert t["last_changed_at"] and t["last_change_source"] == "manual"


async def test_trashed_cases_leave_the_task_list(api):
    case = await _make_case(api, "T")
    try:
        task = await api.add_task(case.id, "Task in a soon-to-be trashed case")
        before = await api.ok("GET", "/api/tasks")
        assert task["id"] in [t["id"] for t in before]
        await api.ok("POST", f"/api/cases/{case.id}/trash")
        after = await api.ok("GET", "/api/tasks")
        assert task["id"] not in [t["id"] for t in after]
        await api.ok("POST", f"/api/cases/{case.id}/restore")
        again = await api.ok("GET", "/api/tasks")
        assert task["id"] in [t["id"] for t in again]
    finally:
        await _drop_case(api, case)


async def test_overdue_uses_india_date(api, case_a):
    overdue = await api.add_task(case_a.id, "Overdue task", due_date="2020-01-01")
    future = await api.add_task(case_a.id, "Future task", due_date="2099-01-01")
    done = await api.add_task(case_a.id, "Finished old task", due_date="2020-01-01")
    await api.ok("PATCH", f"/api/tasks/{done['id']}", json={"status": "completed"})
    tasks = {t["id"]: t for t in await api.ok("GET", f"/api/cases/{case_a.id}/tasks")}
    assert tasks[overdue["id"]]["is_overdue"] is True
    assert tasks[future["id"]]["is_overdue"] is False
    assert tasks[done["id"]]["is_overdue"] is False
