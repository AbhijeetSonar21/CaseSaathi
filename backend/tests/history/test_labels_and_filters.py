"""Plain labels (no internal field names), court-format audit lines, the Activity "action" filter on every row,
the audit filters and CSV that match the Activity feed, and handovers / client updates in the feed."""

from __future__ import annotations

import csv
import io
import uuid

import pytest
from sqlalchemy import select

from database import async_session_factory
from models import User
from services import versioning as V
from services.audit_trail import log_event

from .conftest import SHARMA_ID, VERMA_ID

pytestmark = pytest.mark.asyncio(loop_scope="session")

INTERNAL = ("ir", "template_id", "missing_placeholders", "source_basis", "compiled", "needs_verification")


def _words(text: str) -> set[str]:
    return {w.strip(".,;:()'\"").lower() for w in text.replace("_", " _ ").split()}


# ── 1. Labels ────────────────────────────────────────────────────────────────────────────────

async def test_a_draft_edit_never_names_internal_fields():
    every_field = ["content", "doc_type", "ir", "language", "missing_placeholders", "status", "template_id", "title"]
    d = V.describe_change(entity_type="legal_doc", action="edited", source="manual", actor_name="Adv. A",
                          changed_fields=every_field)
    assert d["summary"] == "Adv. A edited the document text, document type, language, status, court format and title · typed"
    for token in ("ir", "template_id", "missing", "placeholders"):
        assert token not in _words(d["summary"]), d["summary"]

    only_internal = V.describe_change(entity_type="legal_doc", action="edited", source="manual", actor_name="Adv. A",
                                      changed_fields=["ir", "missing_placeholders"])
    assert only_internal["summary"] == "Adv. A edited the document · typed"
    assert only_internal["headline"] == "Edited the document · typed"

    court = V.describe_change(entity_type="legal_doc", action="edited", source="voice", actor_name="Adv. A",
                              changed_fields=["template_id", "ir"])
    assert court["summary"] == "Adv. A edited the court format · dictated"


async def test_labels_are_plain_and_hidden_fields_are_listed():
    assert V.field_label("content", "legal_doc") == "document text"
    assert V.field_label("template_id", "legal_doc") == "court format"
    assert V.field_label("content", "client_update") == "message"
    assert V.field_label("senior_instructions", "handover") == "instructions"
    assert V.field_label("junior_id", "handover") == "recipient"
    for f in ("ir", "compiled", "missing_placeholders"):
        assert V.is_hidden_field(f, "legal_doc")
    assert "ir" in V.hidden_fields_for("legal_doc") and "missing_placeholders" in V.hidden_fields_for("legal_doc")
    labels, hidden = V.field_meta("legal_doc", ["content", "ir", "template_id", "language"])
    assert labels == {"content": "document text", "template_id": "court format", "language": "language"}
    assert "ir" in hidden
    assert V.changed_labels("legal_doc", ["ir", "content", "template_id", "content"]) == ["document text", "court format"]
    diff = V.diff_versions({"content": "a", "ir": {"x": 1}, "language": "en"}, {"content": "b", "ir": {"x": 2}, "language": "en"}, "legal_doc")
    assert [c["field"] for c in diff] == ["content"] and diff[0]["label"] == "document text"


async def _sharma():
    async with async_session_factory() as s:
        return (await s.execute(select(User).where(User.id == uuid.UUID(SHARMA_ID)))).scalar_one()


async def _write_draft_versions(case_id, entity_id):
    state = lambda **k: {"title": "Notice", "doc_type": "legal_notice", "status": "draft", "language": "en",
                         "template_id": None, "content": "Hello", "missing_placeholders": [], "ir": {"blocks": [1]}, **k}
    async with async_session_factory() as s:
        sharma = await s.get(User, uuid.UUID(SHARMA_ID))
        first = state()
        await V.record_version(s, case_id=case_id, entity_type="legal_doc", entity_id=entity_id, data=first,
                               action="created", actor=sharma, source="ai")
        second = state(content="Hello there", ir={"blocks": [1, 2]}, missing_placeholders=["[DATE]"])
        await V.record_version(s, case_id=case_id, entity_type="legal_doc", entity_id=entity_id, data=second,
                               previous=first, action="edited", actor=sharma, source="voice")
        third = {**second, "language": "mr", "template_id": str(uuid.uuid4()), "ir": {"blocks": [1, 2, 3]}}
        await V.record_version(s, case_id=case_id, entity_type="legal_doc", entity_id=entity_id, data=third,
                               previous=second, action="edited", actor=sharma, source="manual")
        await s.commit()


async def test_versions_and_feed_carry_plain_labels_only(api, case_a):
    draft_id = uuid.uuid4()
    await _write_draft_versions(uuid.UUID(str(case_a.id)), draft_id)

    body = await api.ok("GET", f"/api/cases/{case_a.id}/history", params={"entity_type": "legal_doc", "entity_id": str(draft_id)})
    newest, middle = body["versions"][0], body["versions"][1]
    assert newest["summary"] == "Adv. Priya Sharma edited the language and court format · typed"
    assert middle["summary"] == "Adv. Priya Sharma edited the document text · dictated"
    assert newest["changed_labels"] == ["language", "court format"]
    assert newest["field_labels"]["template_id"] == "court format" and "ir" not in newest["field_labels"]
    assert "ir" in newest["hidden_fields"] and "missing_placeholders" in newest["hidden_fields"]
    assert {c["field"] for c in newest["changes"]} == {"language", "template_id"}
    assert [c["field"] for c in middle["changes"]] == ["content"]

    one = await api.ok("GET", f"/api/cases/{case_a.id}/history/legal_doc/{draft_id}/3")
    assert one["version"]["changed_labels"] == ["language", "court format"] and "ir" in one["version"]["hidden_fields"]

    feed = await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"entity_type": "legal_doc"})
    lines = [i["summary"] for i in feed["items"]]
    assert "Adv. Priya Sharma edited the language and court format · typed" in lines
    for item in feed["items"]:
        assert item["changed_labels"] == [x for x in item["changed_labels"] if x not in INTERNAL]
        for token in INTERNAL:
            assert token not in _words(item["summary"]) and token not in _words(item["headline"] or "")


# ── 2. Court-format audit lines ──────────────────────────────────────────────────────────────

async def _log(user_id, action, *, case_id=None, details=None):
    async with async_session_factory() as s:
        await log_event(s, user_id=uuid.UUID(user_id), action=action, case_id=case_id, details=details)
        await s.commit()


async def test_court_format_events_read_in_plain_language(api):
    name = f"Pune civil affidavit {uuid.uuid4().hex[:4]}"
    await _log(SHARMA_ID, "template_uploaded", details={"template_id": str(uuid.uuid4()), "name": name, "format": "docx"})
    await _log(SHARMA_ID, "template_updated", details={"template_id": str(uuid.uuid4()), "name": name, "changed": ["name", "spec", "status"]})
    await _log(SHARMA_ID, "template_deleted", details={"template_id": str(uuid.uuid4()), "name": name, "drafts_using": 0})

    r = await api.call("GET", "/api/audit", params={"q": name, "limit": 50})
    assert r.status_code == 200
    by_action = {i["action"]: i for i in r.json()}
    assert by_action["template_uploaded"]["description"] == f"Adv. Priya Sharma uploaded court format “{name}”"
    assert by_action["template_updated"]["description"] == f"Adv. Priya Sharma updated court format “{name}” (name, layout and review status)"
    assert by_action["template_deleted"]["description"] == f"Adv. Priya Sharma deleted court format “{name}”"
    assert by_action["template_uploaded"]["action_label"] == "Court format uploaded"
    assert by_action["template_updated"]["action_label"] == "Court format updated"
    assert by_action["template_deleted"]["action_label"] == "Court format deleted"
    assert {i["entity_type"] for i in by_action.values()} == {"template"}
    for item in by_action.values():
        assert "spec" not in item["description"].split()

    # filter by record type and by plain kind
    r = await api.call("GET", "/api/audit", params={"entity_type": "template", "q": name})
    assert {i["action"] for i in r.json()} == {"template_uploaded", "template_updated", "template_deleted"}
    r = await api.call("GET", "/api/audit", params={"entity_type": "template", "action": "deleted", "q": name})
    assert [i["action"] for i in r.json()] == ["template_deleted"]

    # firm-level court-format events are for senior advocates; the junior advocate does not see them
    r = await api.call("GET", "/api/audit", "verma", params={"q": name})
    assert r.json() == []


# ── 3. The action filter reaches audit-only rows; CSV matches the feed's filters ───────────────

async def test_activity_action_filter_applies_to_every_row(api, case_a):
    cid = uuid.UUID(str(case_a.id))
    tag = uuid.uuid4().hex[:6]
    fact = await api.add_fact(case_a.id, f"Filter fact {tag}")
    await _log(SHARMA_ID, "hearing_created", case_id=cid, details={"hearing_id": str(uuid.uuid4()), "hearing_date": "2030-01-15", "status": "scheduled", "tag": tag})
    await _log(VERMA_ID, "hearing_deleted", case_id=cid, details={"hearing_id": str(uuid.uuid4()), "hearing_date": "2030-01-15", "tag": tag})

    async def feed(**params):
        return (await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"limit": 100, **params}))["items"]

    created = await feed(action="created")
    kinds = {(i["kind"], i["action"]) for i in created}
    assert ("version", "created") in kinds and ("audit", "hearing_created") in kinds
    assert ("audit", "hearing_deleted") not in kinds
    assert all(i["action_kind"] == "created" for i in created)

    deleted = await feed(action="deleted")
    assert [i["action"] for i in deleted if i["kind"] == "audit"] == ["hearing_deleted"]
    assert all(i["kind"] == "audit" or i["action"] == "deleted" for i in deleted)

    exact = await feed(action="hearing_deleted")
    assert [i["action"] for i in exact] == ["hearing_deleted"]

    hearings = await feed(entity_type="hearing")
    assert {i["action"] for i in hearings} == {"hearing_created", "hearing_deleted"}
    assert hearings[0]["summary"].startswith("Adv. Rahul Verma removed a hearing on 15 Jan 2030")
    assert any(i["summary"] == f"Adv. Priya Sharma added a hearing on 15 Jan 2030 in {case_a.number}" for i in hearings)

    by_person = await feed(actor="Verma", action="deleted")
    assert [i["action"] for i in by_person] == ["hearing_deleted"]
    assert all(i["entity_id"] != fact["id"] for i in by_person)
    in_range = await feed(action="deleted", **{"from": "2020-01-01", "to": "2099-12-31"})
    assert in_range and await feed(action="deleted", **{"to": "2001-01-01"}) == []


async def test_activity_options_list_the_allowed_values(api):
    body = await api.ok("GET", "/api/activity/options")
    actions = {a["value"]: a["label"] for a in body["actions"]}
    assert {"created", "edited", "verified", "restored", "deleted"} <= set(actions)
    assert all(actions.values())
    types = {t["value"]: t["label"] for t in body["entity_types"]}
    assert types["template"] == "Court format" and types["legal_doc"] == "Draft document" and types["fact"] == "Fact"


async def test_audit_list_and_csv_take_the_same_filters_as_the_feed(api, case_a):
    cid = uuid.UUID(str(case_a.id))
    tag = uuid.uuid4().hex[:6]
    await _log(SHARMA_ID, "hearing_created", case_id=cid, details={"hearing_id": str(uuid.uuid4()), "hearing_date": "2030-02-01", "tag": tag})
    await _log(VERMA_ID, "hearing_deleted", case_id=cid, details={"hearing_id": str(uuid.uuid4()), "hearing_date": "2030-02-01", "tag": tag})
    await api.add_fact(case_a.id, f"CSV filter fact {tag}")

    base = f"/api/cases/{case_a.id}/audit"
    rows = (await api.ok("GET", base, params={"entity_type": "hearing", "limit": 250}))
    assert {r["action"] for r in rows} == {"hearing_created", "hearing_deleted"}
    rows = await api.ok("GET", base, params={"action": "created", "limit": 250})
    assert "hearing_created" in {r["action"] for r in rows} and "hearing_deleted" not in {r["action"] for r in rows}

    async def csv_rows(**params):
        r = await api.call("GET", f"{base}/export.csv", params=params)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        text = r.content.decode("utf-8")
        assert text.startswith("﻿")
        return list(csv.reader(io.StringIO(text.lstrip("﻿"))))

    table = await csv_rows(entity_type="hearing", action="deleted", q=tag)
    assert table[0][:7] == ["Time (IST)", "Person", "Role", "Case number", "Case", "What happened", "Action"]
    assert len(table) == 2 and table[1][1] == "Adv. Rahul Verma" and table[1][6] == "Hearing removed"
    assert table[1][5] == f"Adv. Rahul Verma removed a hearing on 1 Feb 2030 in {case_a.number}"

    by_person = await csv_rows(entity_type="hearing", actor="Priya", q=tag)
    assert [row[6] for row in by_person[1:]] == ["Hearing added"]
    assert len(await csv_rows(entity_type="hearing", q=tag, **{"from": "2099-01-01"})) == 1
    assert len(await csv_rows(entity_type="hearing", q=tag, **{"from": "2020-01-01", "to": "2099-12-31"})) == 3
    firm = await api.call("GET", "/api/audit/export.csv", params={"case_id": str(case_a.id), "entity_type": "hearing", "action": "created", "q": tag})
    assert firm.status_code == 200 and len(list(csv.reader(io.StringIO(firm.content.decode().lstrip("﻿"))))) == 2


async def test_activity_csv_has_before_and_after(api, case_a):
    tag = uuid.uuid4().hex[:6]
    fact = await api.add_fact(case_a.id, f"The notice was served on 1 May ({tag})")
    await api.ok("PATCH", f"/api/facts/{fact['id']}", "verma", json={
        "statement": f"The notice was served on 3 May ({tag})", "source": "voice", "note": "Client corrected the date"})

    r = await api.call("GET", f"/api/cases/{case_a.id}/activity/export.csv", params={"entity_type": "fact", "action": "edited", "q": tag})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    table = list(csv.reader(io.StringIO(r.content.decode("utf-8").lstrip("﻿"))))
    assert table[0] == ["Time (IST)", "Person", "Role", "Record type", "Record", "What happened", "How", "Why", "Version", "Before and after"]
    assert len(table) == 2
    row = table[1]
    assert row[1] == "Adv. Rahul Verma" and row[2] == "junior advocate" and row[3] == "Fact"
    assert row[5] == "Adv. Rahul Verma edited the statement · dictated" and row[6] == "Dictated"
    assert row[7] == "Client corrected the date" and row[8] == "2"
    assert row[9] == f"statement: The notice was served on 1 May ({tag}) -> The notice was served on 3 May ({tag})"
    # no other person's changes leak into a filtered export, and a stranger cannot download it
    assert len(list(csv.reader(io.StringIO((await api.call("GET", f"/api/cases/{case_a.id}/activity/export.csv", params={"actor": "Nair", "q": tag})).content.decode().lstrip("﻿"))))) == 1
    other = await api.call("GET", f"/api/cases/{uuid.uuid4()}/activity/export.csv")
    assert other.status_code in (403, 404)


# ── 4. Handovers and client updates appear in the feed like everything else ────────────────────

async def test_handovers_and_client_updates_show_up_in_the_feed(api, case_a):
    h = await api.ok("POST", f"/api/cases/{case_a.id}/handovers/generate", json={
        "senior_instructions": "Please file the reply by Friday.", "junior_id": VERMA_ID})
    await api.ok("PATCH", f"/api/handovers/{h['id']}", json={"senior_instructions": "Please file the reply by Monday.", "source": "voice", "note": "Hearing moved"})
    await api.ok("POST", f"/api/handovers/{h['id']}/release", json={})

    fact = await api.add_fact(case_a.id, "The reply to the legal notice is due before the next hearing")
    await api.ok("POST", f"/api/facts/{fact['id']}/verify", json={"action": "approve"})
    u = await api.ok("POST", f"/api/cases/{case_a.id}/client-updates/generate", json={})
    await api.ok("PATCH", f"/api/client-updates/{u['id']}", json={"content": u["content"] + " Please bring the sale deed.", "source": "selection_edit"})
    await api.ok("POST", f"/api/client-updates/{u['id']}/approve", json={})

    feed = (await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"limit": 100}))["items"]
    handover = [i for i in feed if i["entity_type"] == "handover"]
    update = [i for i in feed if i["entity_type"] == "client_update"]
    assert {i["action"] for i in handover} >= {"created", "edited", "released"}
    assert {i["action"] for i in update} >= {"created", "edited", "approved"}
    lines = {i["summary"] for i in handover + update}
    assert "Adv. Priya Sharma edited the instructions · dictated" in lines
    assert "Released by Adv. Priya Sharma" in lines
    assert "Adv. Priya Sharma edited the message · quick rewrite" in lines
    assert "Approved by Adv. Priya Sharma" in lines
    for item in handover + update:
        assert item["kind"] == "version" and item["entity_label"] and item["action_label"]
        for token in INTERNAL + ("senior_instructions", "junior_id"):
            assert token not in _words(item["summary"])
    # the same changes are not repeated as separate audit lines
    assert not [i for i in feed if i["kind"] == "audit" and i["action"] in {"handover_edited", "client_update_edited"}]

    # filters work on them, and the history sheet carries their plain labels
    edited = (await api.ok("GET", f"/api/cases/{case_a.id}/activity", params={"entity_type": "handover", "action": "edited"}))["items"]
    assert [i["summary"] for i in edited] == ["Adv. Priya Sharma edited the instructions · dictated"]
    hist = await api.history(case_a.id, "handover", h["id"])
    assert hist[0]["is_current"] and not hist[0]["can_restore"]
    assert hist[0]["field_labels"]["status"] == "status" and "ir" not in hist[0]["field_labels"]
    first = next(v for v in hist if v["version"] == 1)
    assert first["can_restore"] is True
    out = await api.ok("POST", f"/api/cases/{case_a.id}/history/handover/{h['id']}/restore", json={"version": 1})
    assert out["restored"]["summary"] == "Adv. Priya Sharma restored version 1"
    assert out["restored"]["entity_type"] == "handover"
