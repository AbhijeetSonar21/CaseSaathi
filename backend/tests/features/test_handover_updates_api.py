"""
Handover and client-update API (in-process, throwaway database, Demo Mode):

  * client updates: dates written as the client reads them, signed by the advocate, who approved and shared it
    (names, time, channel), lifecycle rules, every change versioned with its source, history restore
  * handovers: language stored, instructions and background editable and versioned, who released and who
    acknowledged (names), privacy of drafts, restore
  * small additive fields: health flag, participants on the case list, voice fill aliases
"""

from __future__ import annotations

import re
import uuid
from datetime import date

import pytest
from sqlalchemy import select

from services import client_update_text as CT
from tests import helpers

pytestmark = [pytest.mark.demo_only, pytest.mark.usefixtures("leave_the_seed_as_found")]

ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def _first_hearing(ctx, key: str) -> date:
    d = ctx.next_hearing[key]
    assert d is not None, f"seed has no next hearing for {key}"
    return d


async def _post(ctx, path, user="sharma", **kw):
    return await ctx.client.post(path, headers=ctx.headers(user), timeout=120, **kw)


async def _patch(ctx, path, user="sharma", **kw):
    return await ctx.client.patch(path, headers=ctx.headers(user), timeout=120, **kw)


async def _get(ctx, path, user="sharma", **kw):
    return await ctx.client.get(path, headers=ctx.headers(user), timeout=120, **kw)


async def _versions(entity_type: str, entity_id: str):
    from database import async_session_factory
    from models import RecordVersion

    async with async_session_factory() as s:
        rows = (
            await s.execute(
                select(RecordVersion).where(RecordVersion.entity_type == entity_type, RecordVersion.entity_id == uuid.UUID(entity_id)).order_by(RecordVersion.version)
            )
        ).scalars().all()
        return [(r.version, r.action, r.source, r.note) for r in rows]


# ───────────────────────────── client updates ─────────────────────────────


async def test_english_update_has_a_written_date_and_the_advocates_name(ctx):
    cid = ctx.case_ids["patil"]
    r = await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})
    assert r.status_code == 200, r.text
    u = r.json()
    text = u["content"]
    d = _first_hearing(ctx, "patil")
    assert not ISO.search(text), text
    assert CT.format_date(d, "en") in text
    assert text.rstrip().endswith("— Adv. Priya Sharma")
    low = text.lower()
    assert "caseSaathi advocate office".lower() not in low and "advocate office" not in low
    assert u["status"] == "draft" and u["language"] == "en"


@pytest.mark.parametrize("lang, signature", [("hi", "— अधिवक्ता प्रिया शर्मा"), ("mr", "— अ‍ॅड. प्रिया शर्मा"), ("te", "— న్యాయవాది ప్రియ శర్మ"), ("ta", "— வழக்கறிஞர் பிரியா சர்மா")])
async def test_native_update_has_a_written_date_and_a_native_signature(ctx, lang, signature):
    cid = ctx.case_ids["patil"]
    r = await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": lang})
    assert r.status_code == 200, r.text
    u = r.json()
    text = u["content"]
    d = _first_hearing(ctx, "patil")
    assert not ISO.search(text), text
    assert u["language"] == lang
    digits = helpers.ascii_digits(text)
    assert re.search(rf"\b{d.day}\b", digits) and str(d.year) in digits, text  # the date is there, in words and digits
    assert text.rstrip().endswith(signature), text[-120:]
    for generic in ("CaseSaathi", "केससाथी", "కేస్‌సాథీ", "கேஸ்சாதி", "Advocate Office"):
        assert generic not in text, generic


async def test_a_language_demo_mode_cannot_write_still_has_no_iso_date_and_the_right_signature(ctx):
    cid = ctx.case_ids["patil"]
    r = await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "gu"})
    assert r.status_code == 200, r.text
    text = r.json()["content"]
    assert not ISO.search(text)
    assert text.rstrip().endswith("— Adv. Priya Sharma") or "— અધિવક્તા" in text or "— એડવોકેટ" in text


async def test_lifecycle_names_times_and_channel(ctx):
    cid = ctx.case_ids["patil"]
    u = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})).json()
    assert u["approved_by"] is None and u["approved_by_name"] is None and u["shared_at"] is None and u["shared_via"] is None

    # edits are versioned with where they came from
    edited = (await _patch(ctx, f"/api/client-updates/{u['id']}", json={"content": u["content"] + "\nPlease bring the original sale deed.", "source": "voice", "note": "spoken"})).json()
    assert "original sale deed" in edited["content"]

    approved = (await _post(ctx, f"/api/client-updates/{u['id']}/approve", json={})).json()
    assert approved["status"] == "approved"
    assert approved["approved_by_name"] == "Adv. Priya Sharma" and approved["approved_at"]
    assert approved["whatsapp_url"] and approved["share_unlocked"] is True

    # sharing records who, when and how
    sent = (await _post(ctx, f"/api/client-updates/{u['id']}/mark-sent", json={"channel": "whatsapp"})).json()
    assert sent["status"] == "sent" and sent["shared_via"] == "whatsapp" and sent["sent_via"] == "whatsapp"
    assert sent["shared_at"] and sent["shared_at"] == sent["sent_at"]
    assert sent["sent_by_name"] == "Adv. Priya Sharma" and sent["shared_by_name"] == "Adv. Priya Sharma"
    again = (await _post(ctx, f"/api/client-updates/{u['id']}/mark-sent", json={"channel": "copy"})).json()
    assert again["shared_via"] == "whatsapp" and again["shared_at"] == sent["shared_at"]  # sharing is recorded once

    # a body is optional
    u2 = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})).json()
    await _post(ctx, f"/api/client-updates/{u2['id']}/approve", json={})
    s2 = await _post(ctx, f"/api/client-updates/{u2['id']}/mark-sent")
    assert s2.status_code == 200 and s2.json()["shared_via"] == "other"
    bad = await _post(ctx, f"/api/client-updates/{u2['id']}/mark-sent", json={"channel": "carrier-pigeon"})
    assert bad.status_code == 422

    # a sent update is final
    r = await _patch(ctx, f"/api/client-updates/{u['id']}", json={"content": "changed"})
    assert r.status_code == 409 and "already sent" in r.json()["detail"]

    versions = await _versions("client_update", u["id"])
    actions = [v[1] for v in versions]
    assert actions[0] == "created" and "edited" in actions and "approved" in actions and "status_changed" in actions
    edit = next(v for v in versions if v[1] == "edited")
    assert edit[2] == "voice" and edit[3] == "spoken"
    assert any(v[1] == "status_changed" and "whatsapp" in (v[3] or "") for v in versions)


async def test_editing_an_approved_update_sends_it_back_to_draft_and_it_can_be_restored(ctx):
    cid = ctx.case_ids["patil"]
    u = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})).json()
    original = u["content"]
    await _post(ctx, f"/api/client-updates/{u['id']}/approve", json={})
    r = (await _patch(ctx, f"/api/client-updates/{u['id']}", json={"content": original.replace("Dear", "Respected"), "source": "selection_edit"})).json()
    assert r["status"] == "draft" and r["approved_by"] is None and r["approved_by_name"] is None and r["approval_reset"] is True

    hist = await _versions("client_update", u["id"])
    first = hist[0][0]
    rr = await _post(ctx, f"/api/cases/{cid}/history/client_update/{u['id']}/restore", json={"version": first})
    assert rr.status_code == 200, rr.text
    assert rr.json()["record"]["content"] == original
    assert (await _versions("client_update", u["id"]))[-1][1] == "restored"


async def test_the_approving_advocate_signs_a_message_a_colleague_wrote(ctx):
    cid = ctx.case_ids["patil"]
    drafted = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", user="verma", json={"language": "en"})).json()
    assert drafted["content"].rstrip().endswith("— Adv. Rahul Verma")
    approved = (await _post(ctx, f"/api/client-updates/{drafted['id']}/approve", json={})).json()
    assert approved["content"].rstrip().endswith("— Adv. Priya Sharma")
    assert approved["content"].count("— Adv.") == 1
    # an edit made while approving is the approver's own text and is kept as written
    d2 = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", user="verma", json={"language": "en"})).json()
    a2 = (await _post(ctx, f"/api/client-updates/{d2['id']}/approve", json={"content": "Hello, short note.\n\n— Adv. Priya Sharma"})).json()
    assert a2["content"] == "Hello, short note.\n\n— Adv. Priya Sharma"


async def test_paralegal_cannot_see_drafts_or_share(ctx):
    cid = ctx.case_ids["patil"]
    u = (await _post(ctx, f"/api/cases/{cid}/client-updates/generate", json={"language": "en"})).json()
    rows = (await _get(ctx, f"/api/cases/{cid}/client-updates", user="nair")).json()
    assert u["id"] not in [x["id"] for x in rows]
    r = await _post(ctx, f"/api/client-updates/{u['id']}/mark-sent", user="nair", json={"channel": "copy"})
    assert r.status_code in (403, 404)


async def test_list_carries_the_names_and_shared_fields(ctx):
    cid = ctx.case_ids["patil"]
    rows = (await _get(ctx, f"/api/cases/{cid}/client-updates")).json()
    shared = [x for x in rows if x["status"] == "sent"]
    assert shared, "an earlier test shares one"
    for x in shared:
        assert x["shared_at"] and x["shared_via"] and x["sent_by_name"]
    for x in rows:
        assert {"approved_by_name", "shared_at", "shared_via", "language", "approved_at"} <= set(x)


# ───────────────────────────── handovers ─────────────────────────────


async def _junior_id(ctx) -> str:
    me = (await _get(ctx, "/api/auth/me", user="verma")).json()
    return me["id"]


async def test_handover_stores_language_and_has_no_iso_dates(ctx):
    cid = ctx.case_ids["patil"]
    junior = await _junior_id(ctx)
    r = await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "उद्या सुनावणी आहे. कागदपत्रे तयार ठेवा.", "junior_id": junior, "language": "mr"})
    assert r.status_code == 200, r.text
    h = r.json()
    assert h["language"] == "mr" and h["status"] == "draft"
    assert h["junior_name"] == "Adv. Rahul Verma" and h["recipient_name"] == "Adv. Rahul Verma"
    assert h["released_by"] is None and h["released_by_name"] is None and h["acknowledged_by"] is None
    blob = " ".join([h["case_background"] or ""] + h["pending_items"] + h["critical_notes"] + h["key_parties"])
    assert not ISO.search(blob), blob
    # the language is detected from the script when it is not given
    h2 = (await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "రేపు విచారణ ఉంది. పత్రాలు సిద్ధం చేయండి."})).json()
    assert h2["language"] == "te"


async def test_handover_edit_with_background_is_versioned_and_restorable(ctx):
    cid = ctx.case_ids["patil"]
    h = (await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "Call the client first.", "language": "en"})).json()
    old_bg = h["case_background"]
    r = await _patch(ctx, f"/api/handovers/{h['id']}", json={"senior_instructions": "Call the client first. Then check the 7/12.", "case_background": "Edited background for the junior.", "source": "selection_edit", "note": "made it shorter"})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["case_background"] == "Edited background for the junior." and "7/12" in e["senior_instructions"] and e["language"] == "en"

    versions = await _versions("handover", h["id"])
    assert versions[0][1] == "created" and versions[-1][1] == "edited"
    assert versions[-1][2] == "selection_edit" and versions[-1][3] == "made it shorter"

    rr = await _post(ctx, f"/api/cases/{cid}/history/handover/{h['id']}/restore", json={"version": versions[0][0]})
    assert rr.status_code == 200, rr.text
    back = rr.json()["record"]
    assert back["senior_instructions"] == "Call the client first." and back["case_background"] == old_bg


async def test_release_and_acknowledge_name_who_and_when(ctx):
    cid = ctx.case_ids["reddy"]
    junior = await _junior_id(ctx)
    h = (await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "Prepare the rent ledger.", "language": "en"})).json()

    # a draft belongs to its author: the junior cannot see it
    seen = (await _get(ctx, f"/api/cases/{cid}/handovers", user="verma")).json()
    assert h["id"] not in [x["id"] for x in seen]
    assert (await _get(ctx, f"/api/handovers/{h['id']}", user="verma")).status_code == 404

    # releasing needs a junior
    no_junior = await _post(ctx, f"/api/handovers/{h['id']}/release", json={})
    assert no_junior.status_code == 400 and "junior" in no_junior.json()["detail"].lower()

    rel = (await _post(ctx, f"/api/handovers/{h['id']}/release", json={"junior_id": junior})).json()
    assert rel["status"] == "released" and rel["package_frozen"] is True
    assert rel["released_by_name"] == "Adv. Priya Sharma" and rel["released_at"]
    assert rel["junior_name"] == "Adv. Rahul Verma" and rel["acknowledged_by"] is None

    # only the junior it was handed to may acknowledge
    wrong = await _post(ctx, f"/api/handovers/{h['id']}/acknowledge", user="sharma")
    assert wrong.status_code == 403
    ack = (await _post(ctx, f"/api/handovers/{h['id']}/acknowledge", user="verma")).json()
    assert ack["status"] == "acknowledged" and ack["acknowledged_by_name"] == "Adv. Rahul Verma" and ack["acknowledged_at"]
    assert ack["released_by_name"] == "Adv. Priya Sharma"

    # nothing changes after acknowledgement
    r = await _patch(ctx, f"/api/handovers/{h['id']}", json={"senior_instructions": "x"})
    assert r.status_code == 409
    actions = [v[1] for v in await _versions("handover", h["id"])]
    assert actions[0] == "created" and "released" in actions and actions[-1] == "acknowledged"


# ───────────────────────────── small additive fields ─────────────────────────────


async def test_health_says_whether_demo_accounts_can_be_used(ctx):
    for path in ("/api/health", "/api/status"):
        body = (await ctx.client.get(path)).json()
        assert isinstance(body["demo_login"], bool) and body["status"] == "ok"


async def test_case_list_has_the_team_for_the_avatars(ctx):
    rows = (await _get(ctx, "/api/cases")).json()
    assert rows
    for c in rows:
        assert c["participants"], c["title"]
        for p in c["participants"]:
            assert set(p) == {"user_id", "full_name", "role"} and p["full_name"]
    detail = (await _get(ctx, f"/api/cases/{ctx.case_ids['patil']}")).json()
    assert all(p["added_at"] for p in detail["participants"])


async def test_voice_fill_accepts_text_and_returns_flat_values(ctx):
    body = {"form": "case", "text": "New case for Ramesh Patil, case number RCS/2026/777 in Pune Civil Court", "fields": [{"key": "court", "label": "Court", "type": "text"}]}
    r = await _post(ctx, "/api/voice/fill", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["values"]["case_number"] == "RCS/2026/777"
    assert out["fields"]["case_number"]["value"] == "RCS/2026/777" and out["fields"]["case_number"]["evidence"]
    assert (await _post(ctx, "/api/voice/fill", json={"form": "case"})).status_code == 400
    assert (await _post(ctx, "/api/voice/fill", json={"form": "nonsense", "text": "x"})).status_code == 400
