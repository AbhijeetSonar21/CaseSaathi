"""Audit trail: filters, plain-language lines, CSV, view throttle, append-only rows that outlive their case."""

from __future__ import annotations

import csv
import io
import uuid

import pytest
from sqlalchemy import text

from database import async_session_factory

from .conftest import _drop_case, _make_case

pytestmark = pytest.mark.asyncio(loop_scope="session")

JARGON = ("llm", "rag ", "embedding", "gemini", "sarvam", "gateway", "vector", "similarity")


async def _total(api, path, user="sharma", **params) -> tuple[list[dict], int]:
    r = await api.call("GET", path, user, params=params)
    assert r.status_code == 200, r.text
    return r.json(), int(r.headers["x-total-count"])


async def test_filters_and_paging(api, case_a):
    f1 = await api.add_fact(case_a.id, "Audit filter fact one")
    await api.ok("PATCH", f"/api/facts/{f1['id']}", "verma", json={"statement": "Audit filter fact one, edited"})
    await api.add_task(case_a.id, "Audit filter task")

    items, total = await _total(api, f"/api/cases/{case_a.id}/audit", limit=250)
    assert total == len(items) >= 4 and all(i["case_id"] == str(case_a.id) for i in items)

    created, n = await _total(api, f"/api/cases/{case_a.id}/audit", action="fact_created")
    assert created and all(i["action"] == "fact_created" for i in created) and n == len(created)

    by_verma, _ = await _total(api, f"/api/cases/{case_a.id}/audit", actor="Verma")
    assert by_verma and {i["user_name"] for i in by_verma} == {"Adv. Rahul Verma"}
    by_id, _ = await _total(api, f"/api/cases/{case_a.id}/audit", actor="a0000000-0000-0000-0000-000000000002")
    assert {i["id"] for i in by_id} == {i["id"] for i in by_verma}

    found, _ = await _total(api, f"/api/cases/{case_a.id}/audit", q="Audit filter task")
    assert found and any(i["action"] == "task_created" for i in found)
    none, n0 = await _total(api, f"/api/cases/{case_a.id}/audit", q="no-such-text-anywhere-xyz")
    assert none == [] and n0 == 0

    today_rows, _ = await _total(api, f"/api/cases/{case_a.id}/audit", **{"from": "2020-01-01", "to": "2099-12-31"})
    assert today_rows
    future, nf = await _total(api, f"/api/cases/{case_a.id}/audit", **{"from": "2099-01-01"})
    assert future == [] and nf == 0
    past, npast = await _total(api, f"/api/cases/{case_a.id}/audit", **{"to": "2001-01-01"})
    assert past == [] and npast == 0

    page1, t1 = await _total(api, f"/api/cases/{case_a.id}/audit", limit=2, offset=0)
    page2, t2 = await _total(api, f"/api/cases/{case_a.id}/audit", limit=2, offset=2)
    assert len(page1) == 2 and t1 == t2 and not ({i["id"] for i in page1} & {i["id"] for i in page2})
    r = await api.call("GET", f"/api/cases/{case_a.id}/audit", params={"limit": 0})
    assert r.status_code == 422
    r = await api.call("GET", f"/api/cases/{case_a.id}/audit", params={"limit": 1000})
    assert r.status_code == 422


async def test_every_line_is_plain_language(api, case_a):
    await api.add_fact(case_a.id, "Plain language fact")
    c = await api.dictation_session(case_a.id, [("Client", "Something was said in this session.")])
    await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    items, _ = await _total(api, f"/api/cases/{case_a.id}/audit", limit=250)
    assert items
    for i in items:
        desc = i["description"]
        assert desc and desc[0].isupper() or desc[0].isalpha()
        low = desc.lower() + " " + i["action_label"].lower()
        assert not any(j in low for j in JARGON), desc
        assert "_" not in i["action_label"]
    sample = {i["action"]: i["description"] for i in items}
    assert sample["fact_created"].startswith("Adv. Priya Sharma added a fact in ")


async def test_non_seniors_do_not_see_addresses_or_emails(api, case_a):
    await api.add_fact(case_a.id, "Redaction fact", "nair")
    senior, _ = await _total(api, f"/api/cases/{case_a.id}/audit", limit=250)
    para, _ = await _total(api, f"/api/cases/{case_a.id}/audit", "nair", limit=250)
    assert any(i["user_email"] for i in senior)
    assert all(i["user_email"] == "" and not i["ip_address"] for i in para)


async def test_csv_export(api, case_a):
    await api.add_fact(case_a.id, "CSV fact")
    r = await api.call("GET", f"/api/cases/{case_a.id}/audit/export.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    body = r.content.decode("utf-8")
    assert body.startswith("﻿"), "BOM so spreadsheets read Indian scripts correctly"
    rows = list(csv.reader(io.StringIO(body.lstrip("﻿"))))
    assert rows[0][:7] == ["Time (IST)", "Person", "Role", "Case number", "Case", "What happened", "Action"]
    assert len(rows) - 1 == int(r.headers["x-total-count"])
    assert any("added a fact" in row[5] for row in rows[1:])
    # the export is itself on the record
    items, _ = await _total(api, f"/api/cases/{case_a.id}/audit", action="audit_exported")
    assert items and "exported the audit trail" in items[0]["description"]
    # a paralegal's file has no IP / detail columns
    r2 = await api.call("GET", f"/api/cases/{case_a.id}/audit/export.csv", "nair")
    head = next(csv.reader(io.StringIO(r2.content.decode("utf-8").lstrip("﻿"))))
    assert "IP address" not in head and "Details" not in head
    # firm-wide export with a case filter
    r3 = await api.call("GET", "/api/audit/export.csv", params={"case_id": str(case_a.id), "action": "fact_created"})
    assert r3.status_code == 200
    rows3 = list(csv.reader(io.StringIO(r3.content.decode("utf-8").lstrip("﻿"))))
    assert len(rows3) > 1 and all(r_[6] == "Fact added" for r_ in rows3[1:])


async def test_csv_cells_cannot_run_as_formulas():
    from routers.audit import _csv_cell

    for evil in ("=1+1", "+cmd", "-2+3", "@SUM(A1)"):
        assert _csv_cell(evil).startswith("'")
    assert _csv_cell("normal") == "normal" and _csv_cell(None) == ""


async def test_views_are_logged_once_per_hour(api, case_a):
    c = await api.dictation_session(case_a.id, [("Client", "View logging line.")])
    for _ in range(3):
        await api.ok("GET", f"/api/consultations/{c['id']}")
    for _ in range(3):
        await api.ok("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript")
    rows, _ = await _total(api, f"/api/cases/{case_a.id}/audit", action="transcript_viewed", limit=250, q=c["id"])
    assert len(rows) == 1, "reading the same transcript repeatedly adds one line per hour, not one per refresh"
    # downloads: once per format, and different people each get their own line
    for _ in range(2):
        r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript/export", params={"format": "txt"})
        assert r.status_code == 200
    await api.call("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript/export", "verma", params={"format": "txt"})
    exp, _ = await _total(api, f"/api/cases/{case_a.id}/audit", action="transcript_exported", limit=250, q=c["id"])
    assert sorted(i["user_name"] for i in exp) == ["Adv. Priya Sharma", "Adv. Rahul Verma"]


async def test_audit_rows_are_append_only(api, case_a):
    await api.add_fact(case_a.id, "Append only")
    rows, _ = await _total(api, f"/api/cases/{case_a.id}/audit", limit=1)
    audit_id = rows[0]["id"]
    async with async_session_factory() as s:
        res = await s.execute(text("DELETE FROM audit_logs WHERE id = :i"), {"i": audit_id})
        await s.commit()
        assert res.rowcount == 0, "deleting an audit row must do nothing"
    async with async_session_factory() as s:
        with pytest.raises(Exception):
            await s.execute(text("UPDATE audit_logs SET action = 'tampered' WHERE id = :i"), {"i": audit_id})
            await s.commit()
    again, _ = await _total(api, f"/api/cases/{case_a.id}/audit", limit=250)
    assert audit_id in [i["id"] for i in again]


async def test_audit_survives_permanent_deletion_of_the_case(api):
    case = await _make_case(api, "ERASE")
    fact = await api.add_fact(case.id, "A fact that will be erased with its case")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", json={"statement": "A fact that will be erased, edited"})
    before, _ = await _total(api, f"/api/cases/{case.id}/audit", limit=250)
    assert before
    ids_before = {i["id"] for i in before}

    await api.ok("POST", f"/api/cases/{case.id}/trash")
    await api.ok("DELETE", f"/api/cases/{case.id}/permanent")

    # the case, its facts and its change history are gone ...
    async with async_session_factory() as s:
        n_versions = (await s.execute(text("SELECT count(*) FROM record_versions WHERE case_id = :c"), {"c": case.id})).scalar_one()
        n_facts = (await s.execute(text("SELECT count(*) FROM case_facts WHERE case_id = :c"), {"c": case.id})).scalar_one()
        n_audit = (await s.execute(text("SELECT count(*) FROM audit_logs WHERE id = ANY(:ids)"), {"ids": list(ids_before)})).scalar_one()
    assert n_versions == 0 and n_facts == 0
    # ... but every audit row is still there
    assert n_audit == len(ids_before)

    # and the firm-wide trail still tells the story, with the case number that was erased
    items, _ = await _total(api, "/api/audit", q=case.number, limit=250)
    assert {i["id"] for i in items} >= ids_before
    assert all(i["case_erased"] is True and i["case_id"] is None for i in items if i["id"] in ids_before)
    assert all(i["case_number"] == case.number for i in items if i["id"] in ids_before)
    erased = [i for i in items if i["action"] in {"case_permanently_deleted", "case_data_erased"}]
    assert erased, "one summary line says what was erased"
    assert case.number in erased[0]["description"]
    # a team member who is not a senior advocate does not see the erased case's rows
    para, _ = await _total(api, "/api/audit", "nair", q=case.number, limit=250)
    assert not ({i["id"] for i in para} & ids_before)


async def test_trashed_cases_leave_the_firm_trail(api):
    case = await _make_case(api, "TRASH")
    try:
        await api.add_fact(case.id, "Trash trail fact")
        items, _ = await _total(api, "/api/audit", q=case.number, limit=250)
        assert items
        await api.ok("POST", f"/api/cases/{case.id}/trash")
        gone, _ = await _total(api, "/api/audit", q=case.number, limit=250)
        assert all(i["case_id"] != str(case.id) for i in gone)
        await api.ok("POST", f"/api/cases/{case.id}/restore")
        back, _ = await _total(api, "/api/audit", q=case.number, limit=250)
        assert back
    finally:
        await _drop_case(api, case)
