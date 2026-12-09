"""Case map (GET /api/cases/{id}/map, POST /api/cases/{id}/map/enrich).

The map is built from the database alone, so it must be the same in every processing mode. These tests check that
  * the structure is valid (unique ids, both ends of every edge exist, known kinds, cluster counts add up, size cap),
  * every node's record belongs to the case it was asked for (read back from the raw tables),
  * no other case's names, places or numbers leak into a case's map (all four seeded cases, plus a planted record),
  * roles: a draft handover is for its author, a draft client update is for advocates, same as the endpoints,
  * access: a non-participant is refused, an unknown case is not found,
  * the derived links (document evidences fact, event same day as hearing, task due at hearing, gaps, disputes) exist,
  * "Organise issues" is deterministic in Demo Mode, cached, refreshed when the facts change, advocates only,
  * one on-device run of it (CS_AI_MODE=local).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, text

from services import case_map as CM
from tests import helpers
from tests.gold import DISTINCT_TOKENS

CASES = ["patil", "reddy", "joshi", "mehta"]
NODE_KEYS = {"id", "type", "cluster", "label", "sublabel", "status", "date", "source", "record", "link", "detail"}
SOURCE_KEYS = {"type", "id", "label", "location"}
MAX_NODES = 90


async def _map(ctx, case: str, user: str = "sharma") -> dict:
    cid = ctx.case_ids.get(case, case)
    r = await ctx.client.get(f"/api/cases/{cid}/map", headers=ctx.headers(user), timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def _by_type(m: dict, type_: str) -> list[dict]:
    return [n for n in m["nodes"] if n["type"] == type_]


def _has_edge(m: dict, a_pred, b_pred, kind: str | None = None) -> bool:
    nodes = {n["id"]: n for n in m["nodes"]}
    for e in m["edges"]:
        if kind and e["kind"] != kind:
            continue
        s, t = nodes[e["source"]], nodes[e["target"]]
        if (a_pred(s) and b_pred(t)) or (a_pred(t) and b_pred(s)):
            return True
    return False


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in _strings(v)]
    return []


# ───────────────────────────── structure ─────────────────────────────

@pytest.mark.parametrize("case", CASES)
async def test_structure_is_valid(ctx, case):
    m = await _map(ctx, case)
    assert {"nodes", "edges", "clusters", "generated_at"} <= set(m)
    ids = [n["id"] for n in m["nodes"]]
    assert len(ids) == len(set(ids)), "node ids must be unique"
    assert 8 <= len(ids) <= MAX_NODES, f"{case}: {len(ids)} nodes"
    centre = [n for n in m["nodes"] if n["cluster"] == "case"]
    assert len(centre) == 1 and centre[0]["type"] == "case"
    valid_clusters = set(CM.CLUSTER_IDS) | {"case"}
    for n in m["nodes"]:
        assert NODE_KEYS <= set(n), f"{n['id']} lacks {NODE_KEYS - set(n)}"
        assert n["cluster"] in valid_clusters
        assert n["label"].strip() and n["detail"].strip()
        assert len(n["label"]) <= 70, "labels are short; the full text is in detail"
        assert SOURCE_KEYS <= set(n["source"])
        if n["link"]:
            assert n["link"]["section"] and isinstance(n["link"]["params"], dict)
    edge_ids = [e["id"] for e in m["edges"]]
    assert len(edge_ids) == len(set(edge_ids))
    idset = set(ids)
    seen = set()
    for e in m["edges"]:
        assert e["source"] in idset and e["target"] in idset, f"dangling edge {e}"
        assert e["source"] != e["target"]
        assert e["kind"] in CM.KIND_LABELS, e["kind"]
        assert e["label"].strip()
        key = (e["source"], e["target"], e["kind"])
        assert key not in seen, f"duplicate edge {key}"
        seen.add(key)
    # clusters: counts add up to the nodes in them (a "+N more" node counts for the N it stands for)
    per: dict[str, int] = {}
    for n in m["nodes"]:
        if n["cluster"] != "case":
            per[n["cluster"]] = per.get(n["cluster"], 0) + (n.get("count", 1) if n["type"] == "more" else 1)
    assert {c["id"]: c["count"] for c in m["clusters"]} == per
    assert all(c["label"] for c in m["clusters"])
    # the centre is connected to the rest, and no node is cut off from every cluster-mate and the centre
    degree = {i: 0 for i in ids}
    for e in m["edges"]:
        degree[e["source"]] += 1
        degree[e["target"]] += 1
    assert degree["case"] >= 4
    iso = [i for i, d in degree.items() if d == 0 and not i.startswith("more:")]
    assert len(iso) <= max(3, len(ids) // 6), f"too many unconnected nodes: {iso}"


async def test_json_is_stable_between_reads(ctx):
    a, b = await _map(ctx, "patil"), await _map(ctx, "patil")
    assert [n["id"] for n in a["nodes"]] == [n["id"] for n in b["nodes"]]
    assert [(e["source"], e["target"], e["kind"]) for e in a["edges"]] == [(e["source"], e["target"], e["kind"]) for e in b["edges"]]


# ───────────────────────────── records belong to the case ─────────────────────────────

_TABLES = {
    "fact": "case_facts", "document": "documents", "hearing": "hearings", "task": "tasks", "timeline": "timeline_events",
    "consultation": "consultations", "transcript": "consultations", "handover": "handovers", "client_update": "client_updates",
    "brief": "briefs",
}


@pytest.mark.parametrize("case", CASES)
async def test_every_record_belongs_to_the_case(ctx, case):
    from database import async_session_factory

    cid = ctx.case_ids[case]
    m = await _map(ctx, case)
    checked = 0
    async with async_session_factory() as s:
        team = {r[0] for r in (await s.execute(text("select user_id from case_participants where case_id = :c"), {"c": cid})).all()}
        for n in m["nodes"]:
            for ref in (n["record"], n["source"]):
                if not ref or not ref.get("id"):
                    continue
                t = ref["type"]
                if t in ("derived",):
                    continue
                if t == "case":
                    assert ref["id"] == str(cid), f"{n['id']}: case record {ref}"
                elif t == "team":
                    assert uuid.UUID(ref["id"]) in team, f"{n['id']}: user not on the team"
                else:
                    table = _TABLES[t]
                    row = (await s.execute(text(f"select case_id from {table} where id = :i"), {"i": uuid.UUID(ref["id"])})).first()
                    assert row is not None, f"{n['id']}: {t} {ref['id']} does not exist"
                    assert row[0] == cid, f"{n['id']}: {t} {ref['id']} belongs to another case"
                checked += 1
            params = (n["link"] or {}).get("params", {})
            for key, table in (("fact", "case_facts"), ("doc", "documents"), ("hearing", "hearings"), ("task", "tasks"), ("session", "consultations"),
                               ("handover", "handovers"), ("update", "client_updates")):
                if key in params:
                    row = (await s.execute(text(f"select case_id from {table} where id = :i"), {"i": uuid.UUID(params[key])})).first()
                    assert row and row[0] == cid, f"{n['id']}: link {key} points outside the case"
    assert checked >= 15


# ───────────────────────────── isolation ─────────────────────────────

@pytest.mark.parametrize("case", CASES)
async def test_no_other_case_leaks_into_the_map(ctx, case):
    for user in ("sharma", "verma", "nair"):
        m = await _map(ctx, case, user)
        blob = " \n ".join(_strings({"nodes": m["nodes"], "edges": m["edges"], "clusters": m["clusters"]}))
        leaks = helpers.leaked_tokens(case, blob, DISTINCT_TOKENS)
        assert not leaks, f"{case} as {user}: {leaks[:6]}"
        # and it does carry its own content
        own = [t for t in DISTINCT_TOKENS[case] if t in helpers.norm(blob)]
        assert len(own) >= 3, f"{case}: only {own}"


async def test_a_planted_record_stays_in_its_case(ctx):
    """A task planted in one case never shows on another case's map, and shows on its own."""
    marker = "Zebrawood-Marker-Q9"
    r = await ctx.client.post(f"/api/cases/{ctx.case_ids['mehta']}/tasks", json={"title": f"Collect {marker} papers", "priority": "low"}, headers=ctx.headers("sharma"))
    assert r.status_code == 201, r.text
    task_id = r.json()["id"]
    try:
        own = await _map(ctx, "mehta")
        assert any(marker in n["label"] + n["detail"] for n in own["nodes"])
        for other in ("patil", "reddy", "joshi"):
            m = await _map(ctx, other)
            assert not any(marker in s for s in _strings(m)), f"planted task surfaced on {other}"
    finally:
        await ctx.client.delete(f"/api/tasks/{task_id}", headers=ctx.headers("sharma"))


# ───────────────────────────── content ─────────────────────────────

async def test_patil_map_tells_the_matter(ctx):
    m = await _map(ctx, "patil")
    labels = " | ".join(n["label"] + " " + n["detail"] for n in m["nodes"])
    for needle in ("Ramesh Patil", "Deshmukh", "Pune Civil Court", "Kulkarni", "Sale_Deed_2015.pdf", "FIR"):
        assert needle in labels, needle
    types = {n["type"] for n in m["nodes"]}
    assert {"case", "client", "opposite_party", "court", "judge", "advocate", "fact", "document", "hearing", "event", "task", "gap", "risk", "issue"} <= types
    # people: the client and the other side are linked to the case
    assert _has_edge(m, lambda n: n["type"] == "client", lambda n: n["id"] == "case", "part_of")
    assert _has_edge(m, lambda n: n["type"] == "opposite_party", lambda n: n["id"] == "case", "part_of")
    assert _has_edge(m, lambda n: n["id"] == "case", lambda n: n["type"] == "court", "filed_at")
    # the sale deed file evidences the fact that cites it; the FIR file evidences the FIR fact
    assert _has_edge(m, lambda n: n["type"] == "document" and "Sale_Deed" in n["label"], lambda n: n["type"] in ("fact", "evidence"), "evidences")
    assert _has_edge(m, lambda n: n["type"] == "document" and "FIR" in n["label"], lambda n: n["type"] in ("fact", "evidence"), "evidences")
    # facts point at the consultation they were recorded in
    assert _has_edge(m, lambda n: n["type"] in ("fact", "evidence", "claim"), lambda n: n["type"] == "consultation", "evidences")
    # next hearing is scheduled from the case; the three missing papers and the unverified/overdue flags are there
    assert _has_edge(m, lambda n: n["id"] == "case", lambda n: n["type"] == "hearing" and n["status"] == "scheduled", "scheduled")
    detail = (await ctx.client.get(f"/api/cases/{ctx.case_ids['patil']}", headers=ctx.headers("sharma"))).json()
    assert len([n for n in m["nodes"] if n["type"] == "gap" and n["status"] == "missing"]) == len(detail["missing_documents"]) == 3
    facts = (await ctx.client.get(f"/api/cases/{ctx.case_ids['patil']}/facts", headers=ctx.headers("sharma"))).json()
    n_unverified = sum(1 for f in facts if f["verification_status"] == "unverified")
    unverified = [n for n in m["nodes"] if n["id"] == "risk:unverified"]
    assert unverified and f"{n_unverified} point" in unverified[0]["label"]
    assert any(n["id"] == "risk:overdue" for n in m["nodes"]) == bool(detail["overdue_tasks"])
    # a rejected fact is not part of the matter
    assert "2,00,000" not in labels
    # tasks are assigned to people on the team
    assert _has_edge(m, lambda n: n["type"] == "task", lambda n: n["type"] == "advocate", "assigned_to")
    # reliefs and claims
    assert any(n["type"] == "relief" for n in m["nodes"])
    assert _has_edge(m, lambda n: n["type"] == "client", lambda n: n["type"] == "claim", "alleges")


async def test_mehta_map_shows_the_dispute(ctx):
    m = await _map(ctx, "mehta")
    assert any(n["type"] == "opposing_claim" for n in m["nodes"])
    assert any(n["type"] == "contradiction" for n in m["nodes"])
    assert _has_edge(m, lambda n: n["type"] == "contradiction", lambda n: n["type"] == "opposing_claim", "contradicts")
    reliefs = {n["label"] for n in _by_type(m, "relief")}
    assert {"Divorce", "Interim maintenance", "Child custody"} <= reliefs, reliefs
    # two people share the surname Mehta: names are matched on first names, so a fact about Pooja is not tied to Rohan
    pooja = next(n for n in m["nodes"] if n["type"] == "client")
    rohan = next(n for n in m["nodes"] if n["type"] == "opposite_party")
    nodes = {n["id"]: n for n in m["nodes"]}
    for e in m["edges"]:
        if e["kind"] == "mentions" and e["source"] == rohan["id"]:
            assert "pooja" not in nodes[e["target"]]["detail"].lower().replace("pooja mehta is the petitioner wife", "") or "rohan" in nodes[e["target"]]["detail"].lower()
    assert "Pooja" in pooja["label"] and "Rohan" in rohan["label"]


async def test_clusters_cover_the_matter(ctx):
    for case in CASES:
        m = await _map(ctx, case)
        ids = {c["id"] for c in m["clusters"]}
        assert {"people", "issues", "facts", "events", "tasks", "risks"} <= ids, (case, ids)
        assert "evidence" in ids or case == "reddy", (case, ids)


# ───────────────────────────── caps ─────────────────────────────

async def test_large_case_is_capped_with_a_more_node(ctx):
    from database import async_session_factory
    from models import Case, CaseFact, CaseParticipant, Client, FactCategory, Task, User, VerificationStatus

    async with async_session_factory() as s:
        sharma = (await s.execute(select(User).where(User.email == "adv.sharma@casesaathi.in"))).scalar_one()
        client = Client(name="Capsule Client", language="en")
        s.add(client)
        await s.flush()
        case = Case(case_number=f"CAP/{uuid.uuid4().hex[:6]}", title="Capsule v. Overflow — Test matter", court="Test Court", case_type="Civil", client_id=client.id)
        s.add(case)
        await s.flush()
        s.add(CaseParticipant(case_id=case.id, user_id=sharma.id, role="lead_advocate"))
        for i in range(40):
            s.add(CaseFact(case_id=case.id, category=FactCategory.FACT, statement=f"Overflow fact number {i} about Capsule", verification_status=VerificationStatus.VERIFIED if i % 2 else VerificationStatus.UNVERIFIED))
        for i in range(30):
            s.add(Task(case_id=case.id, title=f"Overflow task {i}", due_date=date.today() + timedelta(days=i)))
        await s.commit()
        case_id = case.id
        client_id = client.id
    try:
        m = await _map(ctx, str(case_id))
        assert len(m["nodes"]) <= MAX_NODES
        more = {n["cluster"]: n for n in m["nodes"] if n["type"] == "more"}
        assert {"facts", "tasks"} <= set(more)
        assert more["facts"]["count"] == 40 - (CM.CAPS["facts"] - 1)
        assert more["tasks"]["count"] == 30 - (CM.CAPS["tasks"] - 1)
        assert more["facts"]["label"].startswith("+") and "Overflow fact" in more["facts"]["detail"]
        counts = {c["id"]: c["count"] for c in m["clusters"]}
        assert counts["facts"] == 40 and counts["tasks"] == 30
        assert m["hidden_count"] >= 40 - 13 + 30 - 8
        assert {e["source"] for e in m["edges"]} | {e["target"] for e in m["edges"]} <= {n["id"] for n in m["nodes"]}
    finally:
        async with async_session_factory() as s:
            await s.execute(text("delete from cases where id = :i"), {"i": case_id})
            await s.execute(text("delete from clients where id = :i"), {"i": client_id})
            await s.commit()


# ───────────────────────────── derived links ─────────────────────────────

async def test_derived_links_on_a_built_case(ctx):
    """Reference numbers tie a document to a fact; same-day events, tasks due at a hearing, gaps and disputes are linked."""
    from database import async_session_factory
    from models import (
        Brief, Case, CaseFact, CaseParticipant, Client, Consultation, Document, FactCategory, Hearing, HearingStatus, Task, TimelineEvent, User,
        VerificationStatus,
    )

    today = date.today()
    hearing_day = today + timedelta(days=9)
    async with async_session_factory() as s:
        sharma = (await s.execute(select(User).where(User.email == "adv.sharma@casesaathi.in"))).scalar_one()
        client = Client(name="Anita Sawant", language="mr")
        s.add(client)
        await s.flush()
        case = Case(case_number=f"LNK/{uuid.uuid4().hex[:6]}", title="Sawant v. Bhosale — Lease dispute", court="Satara Court", judge="Hon'ble Judge R. Phadnis",
                    case_type="Civil", client_id=client.id, next_hearing_date=hearing_day)
        s.add(case)
        await s.flush()
        s.add(CaseParticipant(case_id=case.id, user_id=sharma.id, role="lead_advocate"))
        consult = Consultation(case_id=case.id, advocate_id=sharma.id, status="completed")
        s.add(consult)
        await s.flush()
        s.add(Brief(
            case_id=case.id, consultation_id=consult.id, summary="Lease dispute.", summary_status="confirmed",
            parties=["Anita Sawant (Petitioner / Landlady)", "Bhosale (Respondent / Tenant)"],
            missing_documents=["Rent receipts for 2025"], missing_information=["Rent receipts for 2025", "Whether Bhosale paid the deposit"],
            structured_snapshot={"snapshot": {
                "important_people_and_roles": ["Suresh Gaikar — Neighbour and witness", "Wai Police Station Officer — Recorded the complaint"],
                "key_legal_issues": [{"statement": "Whether the lease was lawfully terminated by notice dated 5 March 2026"}],
                "main_allegations_and_claims": [{"statement": "Eviction of the tenant and recovery of arrears of rent"}],
            }},
        ))
        s.add(Document(case_id=case.id, filename="Lease_Deed_LD_88_2019.pdf", file_path="x", file_type="application/pdf", file_size=1, uploaded_by=sharma.id,
                       extracted_text="Registered lease deed number 88/2019 between Anita Sawant and Bhosale."))
        s.add(CaseFact(case_id=case.id, category=FactCategory.FACT, statement="The lease deed 88/2019 was registered for five years",
                       verification_status=VerificationStatus.VERIFIED))
        s.add(CaseFact(case_id=case.id, category=FactCategory.FACT, statement="Suresh Gaikar saw the tenant sublet the shop", verification_status=VerificationStatus.UNVERIFIED))
        s.add(CaseFact(case_id=case.id, category=FactCategory.CLAIM, statement="Eviction of the tenant and arrears of rent for 18 months",
                       verification_status=VerificationStatus.UNVERIFIED))
        s.add(CaseFact(case_id=case.id, category=FactCategory.OPPOSING_CLAIM, statement="Bhosale says the rent was paid every month and the lease was not terminated",
                       verification_status=VerificationStatus.UNVERIFIED))
        s.add(Hearing(case_id=case.id, hearing_date=hearing_day, status=HearingStatus.SCHEDULED, notes="Arguments"))
        s.add(Hearing(case_id=case.id, hearing_date=today - timedelta(days=20), status=HearingStatus.COMPLETED, orders_passed="Notice issued"))
        s.add(TimelineEvent(case_id=case.id, date_text=hearing_day.isoformat(), event_date=hearing_day, description="Arguments listed before the court", source_type="manual"))
        s.add(Task(case_id=case.id, title="Collect the rent receipts for 2025", due_date=hearing_day, assigned_to=sharma.id))
        s.add(Task(case_id=case.id, title="Send reminder to witness", due_date=today - timedelta(days=2), assigned_to=sharma.id))
        await s.commit()
        case_id, client_id = case.id, client.id
    try:
        m = await _map(ctx, str(case_id))
        by_label = lambda frag: next(n for n in m["nodes"] if frag.lower() in n["label"].lower())
        assert _has_edge(m, lambda n: n["type"] == "document", lambda n: n["type"] == "fact" and "88/2019" in n["detail"], "evidences")
        assert _has_edge(m, lambda n: n["type"] == "event", lambda n: n["type"] == "hearing", "scheduled")
        assert _has_edge(m, lambda n: n["type"] == "task" and "receipts" in n["label"], lambda n: n["type"] == "hearing", "scheduled")
        assert _has_edge(m, lambda n: n["type"] == "task" and "receipts" in n["label"], lambda n: n["type"] == "gap", "supports")
        assert _has_edge(m, lambda n: n["type"] == "task", lambda n: n["type"] == "advocate", "assigned_to")
        assert _has_edge(m, lambda n: n["type"] == "gap", lambda n: n["type"] == "hearing", "flags")
        assert _has_edge(m, lambda n: n["type"] == "contradiction", lambda n: n["type"] == "opposing_claim", "contradicts")
        assert _has_edge(m, lambda n: n["type"] == "contradiction", lambda n: n["type"] in ("claim", "issue"), "contradicts")
        assert _has_edge(m, lambda n: n["type"] == "witness", lambda n: n["type"] == "fact", "mentions")
        assert _has_edge(m, lambda n: n["type"] == "opposite_party", lambda n: n["type"] == "opposing_claim", "alleges")
        assert _has_edge(m, lambda n: n["type"] == "claim", lambda n: n["type"] == "relief" and n["label"] == "Eviction", "alleges")
        assert any(n["type"] == "police_station" for n in m["nodes"])
        assert any(n["id"] == "risk:overdue" and "1 task" in n["label"] for n in m["nodes"])
        assert any(n["id"] == "risk:readiness" and "9 days" in n["label"] for n in m["nodes"])
        # the same thing listed as a missing paper and as information to confirm is shown once
        assert sum(1 for n in m["nodes"] if n["type"] == "gap" and "receipts" in n["label"].lower()) == 1
        assert by_label("Whether Bhosale paid").get("status") == "to_confirm"
        # two hearings: the past one chains to the next one
        assert _has_edge(m, lambda n: n["type"] == "hearing" and n["status"] == "held", lambda n: n["type"] == "hearing" and n["status"] == "scheduled", "scheduled")
        # the lease issue is linked to the claim it raises
        assert _has_edge(m, lambda n: n["type"] == "issue", lambda n: n["type"] in ("claim", "fact") or n["id"] == "case")
    finally:
        async with async_session_factory() as s:
            await s.execute(text("delete from cases where id = :i"), {"i": case_id})
            await s.execute(text("delete from clients where id = :i"), {"i": client_id})
            await s.commit()


# ───────────────────────────── roles and access ─────────────────────────────

async def _ids(ctx, case: str, user: str, prefix: str) -> set[str]:
    return {n["id"] for n in (await _map(ctx, case, user))["nodes"] if n["id"].startswith(prefix)}


async def test_draft_records_are_for_the_right_roles(ctx):
    from database import async_session_factory
    from models import ClientUpdate, Handover, HandoverStatus, UpdateStatus, User

    cid = ctx.case_ids["reddy"]
    async with async_session_factory() as s:
        users = {u.email: u for u in (await s.execute(select(User))).scalars().all()}
        sharma, verma = users["adv.sharma@casesaathi.in"], users["jr.verma@casesaathi.in"]
        draft = Handover(case_id=cid, senior_id=sharma.id, junior_id=verma.id, senior_instructions="DRAFT-ONLY instructions for the junior", status=HandoverStatus.DRAFT)
        update = ClientUpdate(case_id=cid, language="te", content="DRAFT-ONLY message for the client", status=UpdateStatus.DRAFT)
        s.add_all([draft, update])
        await s.commit()
        hid, uid = draft.id, update.id
    try:
        h_node, u_node = f"handover:{hid}", f"update:{uid}"
        senior = await _map(ctx, "reddy", "sharma")
        assert h_node in {n["id"] for n in senior["nodes"]} and u_node in {n["id"] for n in senior["nodes"]}
        for user in ("verma", "nair"):
            m = await _map(ctx, "reddy", user)
            blob = " ".join(_strings(m))
            assert h_node not in {n["id"] for n in m["nodes"]}, f"{user} sees a draft handover"
            assert "DRAFT-ONLY instructions" not in blob
            if user == "nair":
                assert u_node not in {n["id"] for n in m["nodes"]}, "a paralegal sees a draft client update"
                assert "DRAFT-ONLY message" not in blob
        # a junior advocate does see drafts of client updates (the endpoint lets advocates read them)
        assert u_node in {n["id"] for n in (await _map(ctx, "reddy", "verma"))["nodes"]}

        # release the handover to the junior: now the junior and the paralegal see it, the senior still does
        async with async_session_factory() as s:
            h = (await s.execute(select(Handover).where(Handover.id == hid))).scalar_one()
            h.status = HandoverStatus.RELEASED
            h.released_at = datetime.now(timezone.utc)
            u = (await s.execute(select(ClientUpdate).where(ClientUpdate.id == uid))).scalar_one()
            u.status = UpdateStatus.APPROVED
            await s.commit()
        for user in ("sharma", "verma", "nair"):
            ids = {n["id"] for n in (await _map(ctx, "reddy", user))["nodes"]}
            assert h_node in ids and u_node in ids, user
        assert _has_edge(await _map(ctx, "reddy", "sharma"), lambda n: n["id"] == h_node, lambda n: n["type"] == "advocate" and "Verma" in n["label"], "assigned_to")
    finally:
        async with async_session_factory() as s:
            await s.execute(delete(Handover).where(Handover.id == hid))
            await s.execute(delete(ClientUpdate).where(ClientUpdate.id == uid))
            await s.commit()


async def test_visibility_matches_the_endpoints(ctx):
    """For each role, the handovers and client updates on the map are exactly the ones the list endpoints return."""
    cid = ctx.case_ids["patil"]
    for user in ("sharma", "verma", "nair"):
        m = await _map(ctx, "patil", user)
        r = await ctx.client.get(f"/api/cases/{cid}/handovers", headers=ctx.headers(user))
        assert r.status_code == 200
        assert {f"handover:{h['id']}" for h in r.json()} == {n["id"] for n in m["nodes"] if n["type"] == "handover"}, user
        r = await ctx.client.get(f"/api/cases/{cid}/client-updates", headers=ctx.headers(user))
        assert {f"update:{u['id']}" for u in r.json()} == {n["id"] for n in m["nodes"] if n["type"] == "client_update"}, user


async def test_non_participant_and_unknown_case(ctx):
    from database import async_session_factory
    from models import Case, CaseParticipant, Client, User

    async with async_session_factory() as s:
        nair = (await s.execute(select(User).where(User.email == "clerk.nair@casesaathi.in"))).scalar_one()
        client = Client(name="Private Person", language="en")
        s.add(client)
        await s.flush()
        case = Case(case_number=f"PRV/{uuid.uuid4().hex[:6]}", title="Private v. Other — Closed room", court="Some Court", case_type="Civil", client_id=client.id)
        s.add(case)
        await s.flush()
        s.add(CaseParticipant(case_id=case.id, user_id=nair.id, role="paralegal"))
        await s.commit()
        case_id, client_id = case.id, client.id
    try:
        for user in ("sharma", "verma"):
            r = await ctx.client.get(f"/api/cases/{case_id}/map", headers=ctx.headers(user))
            assert r.status_code in (403, 404), (user, r.status_code)
            assert "Private" not in r.text
            r = await ctx.client.post(f"/api/cases/{case_id}/map/enrich", headers=ctx.headers(user))
            assert r.status_code in (403, 404)
        assert (await ctx.client.get(f"/api/cases/{case_id}/map", headers=ctx.headers("nair"))).status_code == 200
    finally:
        async with async_session_factory() as s:
            await s.execute(text("delete from cases where id = :i"), {"i": case_id})
            await s.execute(text("delete from clients where id = :i"), {"i": client_id})
            await s.commit()
    assert (await ctx.client.get(f"/api/cases/{uuid.uuid4()}/map", headers=ctx.headers("sharma"))).status_code == 404
    assert (await ctx.client.get(f"/api/cases/{ctx.case_ids['patil']}/map")).status_code in (401, 403)


# ───────────────────────────── organise issues ─────────────────────────────

def _issue_titles(m: dict) -> list[str]:
    return [n["label"] for n in m["nodes"] if n["type"] == "issue"]


@pytest.mark.demo_only
async def test_enrich_is_deterministic_in_demo_mode(ctx):
    cid = ctx.case_ids["patil"]
    CM.clear_enrichment()
    before = await _map(ctx, "patil")
    assert before["organised"]["done"] is False
    r1 = await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("sharma"), timeout=60)
    assert r1.status_code == 200, r1.text
    m1 = r1.json()
    assert m1["organised"]["done"] is True and m1["organised"]["ai_assisted"] is False and m1["organised"]["ai_label"] is None
    assert 1 <= len(_issue_titles(m1)) <= 6
    CM.clear_enrichment()
    m2 = (await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("verma"), timeout=60)).json()
    assert _issue_titles(m1) == _issue_titles(m2)
    assert [(e["source"], e["target"], e["kind"]) for e in m1["edges"]] == [(e["source"], e["target"], e["kind"]) for e in m2["edges"]]
    # the result is remembered: a read returns the same issues, for every role, and other cases are unaffected
    for user in ("sharma", "verma", "nair"):
        assert _issue_titles(await _map(ctx, "patil", user)) == _issue_titles(m1)
    assert (await _map(ctx, "mehta"))["organised"]["done"] is False
    # facts tied to the issues exist and belong to the case
    nodes = {n["id"]: n for n in m1["nodes"]}
    assert any(nodes[e["target"]]["type"] == "issue" and e["kind"] == "supports" and nodes[e["source"]]["record"]["type"] == "fact" for e in m1["edges"] if e["kind"] == "supports")
    # a paralegal cannot start it
    assert (await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("nair"))).status_code == 403
    CM.clear_enrichment()


@pytest.mark.demo_only
async def test_enrich_goes_stale_when_the_facts_change(ctx):
    from database import async_session_factory
    from models import CaseFact, FactCategory, VerificationStatus

    cid = ctx.case_ids["reddy"]
    CM.clear_enrichment()
    r = await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("sharma"), timeout=60)
    assert r.json()["organised"]["done"] is True
    async with async_session_factory() as s:
        fact = CaseFact(case_id=cid, category=FactCategory.FACT, statement="A new statement about the Banjara Hills shop", verification_status=VerificationStatus.UNVERIFIED)
        s.add(fact)
        await s.commit()
        fid = fact.id
    try:
        m = await _map(ctx, "reddy")
        assert m["organised"]["done"] is False and m["organised"]["stale"] is True
        again = (await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("sharma"), timeout=60)).json()
        assert again["organised"]["done"] is True and again["organised"]["stale"] is False
    finally:
        async with async_session_factory() as s:
            await s.execute(delete(CaseFact).where(CaseFact.id == fid))
            await s.commit()
        CM.clear_enrichment()


@pytest.mark.live
@pytest.mark.local_only
async def test_enrich_on_this_computer(ctx):
    """One real run with the on-device writer: key issues named, tied to this case's own facts only."""
    cid = ctx.case_ids["mehta"]
    CM.clear_enrichment()
    r = await ctx.client.post(f"/api/cases/{cid}/map/enrich", headers=ctx.headers("sharma"), timeout=240)
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["organised"]["done"] is True
    titles = _issue_titles(m)
    assert 1 <= len(titles) <= 6, titles
    assert all(3 <= len(t) <= 90 for t in titles)
    nodes = {n["id"]: n for n in m["nodes"]}
    ties = [e for e in m["edges"] if e["kind"] == "supports" and nodes[e["target"]]["type"] == "issue"]
    for e in ties:
        assert nodes[e["source"]]["record"]["type"] == "fact"
    blob = " ".join(_strings(m))
    assert not helpers.leaked_tokens("mehta", blob, DISTINCT_TOKENS)
    print(f"\n[on-device] assisted={m['organised']['ai_assisted']} issues={titles} ties={len(ties)}")
    assert m["organised"]["ai_assisted"] is True, "the on-device writer did not produce usable issues (rules were used instead)"
    CM.clear_enrichment()
