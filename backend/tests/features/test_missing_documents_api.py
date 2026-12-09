"""
"Still to collect" documents (in-process, throwaway database, Demo Mode):

  * any member of the case team (a paralegal included) can tick a document off as received, linked to the
    uploaded file, or as not needed
  * the item leaves the case's missing list everywhere (case detail, counts, handover package) but stays in the
    snapshot with who/when/which file, and the change is versioned and in the activity log
  * wrong item, a file from another case, or a file on a "not needed" item are refused
  * editing the snapshot later, or restoring, keeps the tick-offs; preparing the snapshot again carries them over
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from services.missing_documents import COLLECTED_KEY, EVIDENCE_KEY, MISSING, carry_over, find_open_item, normalise, still_missing

pytestmark = [pytest.mark.demo_only]

CASE = "joshi"


async def _latest_brief(case_id):
    from database import async_session_factory
    from models import Brief

    async with async_session_factory() as s:
        return (
            await s.execute(select(Brief).where(Brief.case_id == case_id).order_by(Brief.created_at.desc()).limit(1))
        ).scalar_one()


@pytest_asyncio.fixture(loop_scope="session")
async def restore_brief(ctx):
    """Put the seeded snapshot, missing list, files and history back after each test; other tests read them as seeded."""
    from sqlalchemy import delete

    from database import async_session_factory
    from models import Brief, Document, RecordVersion

    case_id = ctx.case_ids[CASE]
    before = await _latest_brief(case_id)
    saved = (before.id, before.structured_snapshot, before.missing_documents)
    async with async_session_factory() as s:
        docs_before = set((await s.execute(select(Document.id))).scalars().all())
        versions_before = set((await s.execute(select(RecordVersion.id))).scalars().all())
    yield
    async with async_session_factory() as s:
        brief = await s.get(Brief, saved[0])
        brief.structured_snapshot = saved[1]
        brief.missing_documents = saved[2]
        new_docs = set((await s.execute(select(Document.id))).scalars().all()) - docs_before
        if new_docs:
            await s.execute(delete(Document).where(Document.id.in_(new_docs)))
        new_versions = set((await s.execute(select(RecordVersion.id))).scalars().all()) - versions_before
        if new_versions:
            await s.execute(delete(RecordVersion).where(RecordVersion.id.in_(new_versions)))
        await s.commit()
    try:
        from services import retrieval

        async with async_session_factory() as s:
            await retrieval.sync_case(s, case_id)
    except ImportError:
        pass


async def _case(ctx, user="sharma"):
    r = await ctx.client.get(f"/api/cases/{ctx.case_ids[CASE]}", headers=ctx.headers(user), timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


async def _resolve(ctx, body, user="sharma", case_key=CASE):
    return await ctx.client.post(
        f"/api/cases/{ctx.case_ids[case_key]}/missing-documents/resolve", json=body, headers=ctx.headers(user), timeout=60
    )


async def _upload(ctx, case_key, name, user="nair"):
    r = await ctx.client.post(
        f"/api/cases/{ctx.case_ids[case_key]}/documents",
        files={"file": (name, b"Surveyor report: the encroached strip measures 2.4 metres along the east boundary.", "text/plain")},
        headers=ctx.headers(user),
        timeout=120,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.usefixtures("restore_brief")
async def test_paralegal_marks_received_with_the_uploaded_file(ctx):
    case = await _case(ctx)
    missing = case["missing_documents"]
    assert len(missing) >= 2, "seed should list at least two documents to collect"
    item = missing[0]
    doc_id = await _upload(ctx, CASE, "surveyor-report.txt")

    # Spacing and case differences in the item text are tolerated.
    r = await _resolve(ctx, {"item": "  " + item.upper() + " ", "resolution": "received", "document_id": doc_id}, user="nair")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["item"] == item
    assert body["resolution"]["status"] == "received"
    assert body["resolution"]["document_name"] == "surveyor-report.txt"
    assert body["resolution"]["by_name"]
    assert item not in body["missing_documents"]

    after = await _case(ctx)
    assert item not in after["missing_documents"]
    assert after["stats"]["missing_documents_count"] == len(missing) - 1

    # The snapshot keeps a record of who ticked it off and which file it is; the case shows it as collected.
    brief = await _latest_brief(ctx.case_ids[CASE])
    collected = brief.structured_snapshot["snapshot"]["documents_collected"]
    assert collected[-1]["item"] == item and collected[-1]["document_id"] == doc_id and collected[-1]["status"] == "received"
    assert any(c["item"] == item and c["document_name"] == "surveyor-report.txt" for c in after["documents_collected"])
    # The matching evidence item ("... (Needed / Missing)") is marked too, so the brief shows it as received.
    evidence = brief.structured_snapshot["snapshot"]["important_evidence_and_documents"]
    marked = [i for i in evidence if normalise(i.get("statement")) == normalise(item)]
    assert all(i.get("resolution", {}).get("document_id") == doc_id for i in marked)

    # Versioned on the snapshot, with a readable note.
    from database import async_session_factory
    from models import AuditLog, RecordVersion

    async with async_session_factory() as s:
        v = (
            await s.execute(
                select(RecordVersion)
                .where(RecordVersion.entity_type == "snapshot", RecordVersion.entity_id == brief.id)
                .order_by(RecordVersion.version.desc())
                .limit(1)
            )
        ).scalar_one()
        assert v.note and v.note.startswith("Marked received: ") and "surveyor-report.txt" in v.note
        log = (
            await s.execute(
                select(AuditLog)
                .where(AuditLog.case_id == ctx.case_ids[CASE], AuditLog.action == "missing_document_received")
                .order_by(AuditLog.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        assert log.details["item"] == item

    # The activity feed says it in plain words: who, and the note naming the document and the file.
    r = await ctx.client.get(f"/api/cases/{ctx.case_ids[CASE]}/activity", headers=ctx.headers(), timeout=60)
    assert r.status_code == 200, r.text
    top = r.json()["items"][0]
    assert top["entity_type"] == "snapshot" and top["note"].startswith("Marked received: ")
    assert "documents collected" in top["changed_labels"]
    assert top["actor_name"]

    # The handover package no longer lists it.
    r = await ctx.client.get(f"/api/cases/{ctx.case_ids[CASE]}/handovers", headers=ctx.headers(), timeout=60)
    assert r.status_code == 200
    for h in r.json():
        pkg = h.get("package") or {}
        assert item not in (pkg.get("missing_documents") or [])

    # Ticking it off twice is refused: it is no longer on the list.
    r = await _resolve(ctx, {"item": item, "resolution": "received"})
    assert r.status_code == 404

    # Undo: back on the list, the collected entry and the item's mark are gone, and it is versioned.
    r = await ctx.client.post(
        f"/api/cases/{ctx.case_ids[CASE]}/missing-documents/reopen", json={"item": item}, headers=ctx.headers("nair"), timeout=60
    )
    assert r.status_code == 200, r.text
    assert item in r.json()["missing_documents"]
    again = await _case(ctx)
    assert item in again["missing_documents"] and not any(c["item"] == item for c in again["documents_collected"])
    brief = await _latest_brief(ctx.case_ids[CASE])
    assert not any(i.get("resolution") for i in brief.structured_snapshot["snapshot"]["important_evidence_and_documents"])
    r = await ctx.client.post(
        f"/api/cases/{ctx.case_ids[CASE]}/missing-documents/reopen", json={"item": item}, headers=ctx.headers(), timeout=60
    )
    assert r.status_code == 404


@pytest.mark.usefixtures("restore_brief")
async def test_not_needed_and_refusals(ctx):
    case = await _case(ctx)
    item = case["missing_documents"][0]

    r = await _resolve(ctx, {"item": "A document nobody asked for", "resolution": "received"})
    assert r.status_code == 404

    other_doc = await _upload(ctx, "patil", "unrelated.txt", user="sharma")
    r = await _resolve(ctx, {"item": item, "resolution": "received", "document_id": other_doc})
    assert r.status_code == 404, "a file from another case must not be linked"

    mine = await _upload(ctx, CASE, "letter.txt", user="sharma")
    r = await _resolve(ctx, {"item": item, "resolution": "not_needed", "document_id": mine})
    assert r.status_code == 400

    r = await _resolve(ctx, {"item": item, "resolution": "not_needed"}, user="verma")
    assert r.status_code == 200, r.text
    assert r.json()["resolution"]["status"] == "not_needed"
    assert item not in (await _case(ctx))["missing_documents"]


@pytest.mark.usefixtures("restore_brief")
async def test_snapshot_edit_keeps_tick_offs(ctx):
    case = await _case(ctx)
    before = list(case["missing_documents"])
    if not before:
        pytest.skip("nothing left to collect")
    item = before[0]
    r = await _resolve(ctx, {"item": item, "resolution": "received"})
    assert r.status_code == 200, r.text

    brief = await _latest_brief(ctx.case_ids[CASE])
    evidence = brief.structured_snapshot["snapshot"]["important_evidence_and_documents"]
    # An advocate reworded an unrelated item; the ticked-off one comes back as it was (with its resolution).
    edited = [dict(i) for i in evidence]
    for i in edited:
        if i.get("statement") != item:
            i["statement"] = i["statement"] + " (checked)"
            break
    r = await ctx.client.patch(
        f"/api/briefs/{brief.id}/snapshot",
        json={"snapshot": {"important_evidence_and_documents": edited}},
        headers=ctx.headers(),
        timeout=60,
    )
    assert r.status_code == 200, r.text
    assert item not in (await _case(ctx))["missing_documents"]


def test_carry_over_and_still_missing_unit():
    old = {
        EVIDENCE_KEY: [{"statement": "Sale deed copy (Needed / Missing)", "source_basis": MISSING}],
        COLLECTED_KEY: [{"item": "Sale deed copy", "status": "received", "document_id": "d1"}],
    }
    new = {
        EVIDENCE_KEY: [
            {"statement": "sale  deed COPY", "source_basis": MISSING},
            {"statement": "Tax receipts", "source_basis": MISSING},
            {"statement": "Notice to tenant", "source_basis": "explicitly_mentioned"},
        ]
    }
    merged = carry_over(new, old)
    assert merged[EVIDENCE_KEY][0]["resolution"]["document_id"] == "d1"
    assert "resolution" not in merged[EVIDENCE_KEY][1]
    assert merged[COLLECTED_KEY] == old[COLLECTED_KEY]
    assert still_missing(merged[EVIDENCE_KEY], merged[COLLECTED_KEY]) == ["Tax receipts"]
    # A collected entry alone (no resolution on the item) is enough to keep it off the list.
    assert still_missing(new[EVIDENCE_KEY], old[COLLECTED_KEY]) == ["Tax receipts"]
    assert still_missing(None) == []
    assert still_missing([{"statement": " ", "source_basis": MISSING}, "junk"]) == []
    assert carry_over(new, None) is new
    assert find_open_item(old[EVIDENCE_KEY], "sale deed copy") == 0
    assert normalise("Certified 7/12 extract (Available)") == "certified 7/12 extract"
    assert normalise("7/12 Utara (land extract) from office") == "7/12 utara (land extract) from office"
