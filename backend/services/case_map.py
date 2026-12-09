"""
The case map: the whole matter as a constellation of people, issues, facts, papers, dates, tasks and gaps.

`build_case_map` reads ONE case's records and turns them into nodes and meaningful links. It is deterministic
(no writer is called), fast, and identical in every processing mode. An optional step, `enrich`, asks the writer
once to name the key issues of the matter and tie facts to them; the result is cached per case and added to the
next map. In Demo Mode the same step uses plain rules over the case brief, so it always works.

Rules the code enforces
  * Everything is read through the case's own relationships and filtered by that case id, so another case's
    content can never appear. Nothing here searches across cases.
  * Roles: a draft handover is visible to the senior advocate who wrote it only; a released one to the junior it
    was handed to; a paralegal sees approved and sent client updates, never drafts. These are the same rules as
    the handover and client-update endpoints. Facts, tasks, hearings, documents and consultations are visible to
    every participant, as in their own endpoints.
  * The map stays readable: each cluster is capped and the overflow is grouped into one "+N more" node.
  * Rejected facts are not part of the matter and are left out.

Response
  {nodes:[{id,type,cluster,label,sublabel,status,status_label,date,source,record,link,detail}],
   edges:[{id,source,target,kind,label}], clusters:[{id,label,count}], generated_at, ...}
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel

from models import (
    Brief,
    Case,
    CaseFact,
    ConsultationStatus,
    FactCategory,
    HandoverStatus,
    HearingStatus,
    TaskStatus,
    UpdateStatus,
    User,
    VerificationStatus,
)
from providers.llm import current_ist_date
from services import ai_gateway
from services import languages as L
from services.categorizer import AI_ASSISTED_LABEL
from services.permissions import ADVOCATE_ROLES, role_value

# ───────────────────────── vocabulary ─────────────────────────

CLUSTERS: list[tuple[str, str]] = [
    ("people", "People"),
    ("issues", "Issues & reliefs"),
    ("facts", "Facts"),
    ("evidence", "Evidence & records"),
    ("events", "Events & hearings"),
    ("tasks", "Tasks & deadlines"),
    ("risks", "Risks & gaps"),
]
CLUSTER_IDS = [c for c, _ in CLUSTERS]

# At most ~80 nodes on the canvas; the overflow of a cluster is grouped into one "+N more" node.
CAPS = {"people": 12, "issues": 10, "facts": 14, "evidence": 12, "events": 14, "tasks": 9, "risks": 10}
MAX_EDGES = 170

KIND_LABELS = {
    "part_of": "On this case",
    "alleges": "Alleges or asks for",
    "supports": "Supports",
    "contradicts": "Contradicts",
    "evidences": "Evidenced by",
    "filed_at": "Filed or heard at",
    "scheduled": "Scheduled",
    "assigned_to": "Assigned to",
    "mentions": "Mentioned in",
    "flags": "Flags",
}

STATUS_LABELS = {
    "verified": "Verified",
    "unverified": "Not yet verified",
    "confirmed": "Confirmed",
    "draft": "Draft",
    "pending": "To do",
    "in_progress": "In progress",
    "completed": "Done",
    "overdue": "Overdue",
    "scheduled": "Upcoming",
    "held": "Held",
    "adjourned": "Adjourned",
    "on_file": "On file",
    "missing": "Still to collect",
    "to_confirm": "To confirm",
    "approved": "Approved",
    "sent": "Sent",
    "released": "Released",
    "acknowledged": "Acknowledged",
    "attention": "Needs attention",
}

ROLE_LABELS = {"senior_advocate": "Senior advocate", "junior_advocate": "Junior advocate", "paralegal": "Paralegal"}

_HONORIFICS = {"mr", "mrs", "ms", "miss", "shri", "smt", "sri", "adv", "advocate", "dr", "hon", "ble", "honble", "judge", "justice", "sir", "madam"}
_STOP = set(
    "the a an and or of to in on at for by with from is are was were be been this that these those it its as into over under about after before "
    "has have had not no yes will shall may can could would should than then there their they them he she his her him we you your our us who "
    "whom which what when where why how also any all each per via vs case court client sir mr mrs ms adv whether regarding against between "
    "being made make per such other more most some only".split()
)

_RELIEFS: list[tuple[str, str]] = [
    ("Permanent injunction", r"permanent (prohibitory |mandatory )?injunction|perpetual injunction"),
    ("Interim stay or status quo", r"interim (stay|injunction|order)|stay order|status quo"),
    ("Removal of the structure", r"removal of (the )?(shed|structure|construction|encroachment)|demolition of|mandatory injunction"),
    ("Damages", r"\bdamages\b|compensation"),
    ("Eviction", r"evict|vacant possession"),
    ("Recovery of arrears", r"arrears|recovery of (rent|dues|money)|mesne profits"),
    ("Divorce", r"\bdivorce\b|dissolution of (the )?marriage"),
    ("Interim maintenance", r"maintenance|alimony"),
    ("Child custody", r"\bcustody\b"),
    ("Declaration of title", r"declaration of (title|ownership)"),
    ("Bail", r"\bbail\b"),
]

_MISSING_BASIS = "missing_needs_confirmation"


# ───────────────────────── small text helpers ─────────────────────────

def _clean(text: Any) -> str:
    return " ".join(str(text or "").split())


def _short(text: Any, n: int = 58) -> str:
    t = _clean(text)
    if len(t) <= n:
        return t
    cut = t[: n - 1]
    if " " in cut[n // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:-–—") + "…"


def _fmt(d: Optional[date]) -> str:
    return f"{d.day} {d.strftime('%b')} {d.year}" if d else ""


def _iso(d: Optional[date | datetime]) -> Optional[str]:
    if d is None:
        return None
    return (d.date() if isinstance(d, datetime) else d).isoformat()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _clean(text).lower()).strip("-")[:48] or "x"


def _stem(w: str) -> str:
    if len(w) > 5:
        for suf in ("ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                return w[: -len(suf)]
    elif len(w) == 5 and w.endswith("s"):
        return w[:-1]
    return w


def _tokens(text: Any) -> set[str]:
    out = set()
    for w in re.findall(r"\w+", _clean(text).lower()):
        if len(w) >= 3 and w not in _STOP and w not in _HONORIFICS:
            out.add(_stem(w))
    return out


def _name_tokens(name: str) -> list[str]:
    return [w for w in re.findall(r"[^\W\d_]+", _clean(name).lower()) if w not in _HONORIFICS and len(w) >= 2]


def _same_person(a: str, b: str) -> bool:
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    if len(ta) >= 2 and len(tb) >= 2:
        return ta[0] == tb[0] and (ta[-1] == tb[-1] or len(ta) == 1 or len(tb) == 1)
    one, many = (ta, tb) if len(ta) == 1 else (tb, ta)
    return one[0] in (many[0], many[-1])


def _split_party(entry: str) -> tuple[str, str]:
    """'Ramesh Patil (Plaintiff / Owner)' -> ('Ramesh Patil', 'Plaintiff / Owner'); 'A — role' -> ('A', 'role')."""
    s = _clean(entry)
    m = re.match(r"^(.*?)\s*\((.*)\)\s*$", s)
    if m and m.group(1):
        return m.group(1).strip(), m.group(2).strip()
    parts = re.split(r"\s+[—–-]\s+", s, maxsplit=1)
    return (parts[0].strip(), parts[1].strip() if len(parts) > 1 else "")


def _timestamp(seconds: Optional[float]) -> str:
    if seconds is None:
        return ""
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


# ───────────────────────── the graph under construction ─────────────────────────

class _Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}

    def add(
        self, id: str, type: str, cluster: str, label: str, *, sublabel: str = "", status: Optional[str] = None,
        date_: Optional[date | datetime] = None, source: Optional[dict] = None, record: Optional[dict] = None,
        link: Optional[dict] = None, detail: str = "", rank: float = 5.0,
    ) -> str:
        if id in self.nodes:
            return id
        self.nodes[id] = {
            "id": id, "type": type, "cluster": cluster, "label": _short(label, 64) or "Untitled", "sublabel": _short(sublabel, 70),
            "status": status, "status_label": STATUS_LABELS.get(status or "", None), "date": _iso(date_),
            "source": source or {"type": "derived", "id": None, "label": "Worked out from the case records", "location": ""},
            "record": record, "link": link, "detail": detail.strip() or _clean(label), "_rank": rank,
        }
        return id

    def link(self, source: Optional[str], target: Optional[str], kind: str, label: str) -> None:
        if not source or not target or source == target:
            return
        self.edges.setdefault((source, target, kind), {"source": source, "target": target, "kind": kind, "label": label})


def _src(type_: str, id_: Any, label: str, location: str = "") -> dict:
    return {"type": type_, "id": str(id_) if id_ else None, "label": label, "location": location}


def _rec(type_: str, id_: Any) -> dict:
    return {"type": type_, "id": str(id_)}


def _go(section: str, **params: Any) -> dict:
    return {"section": section, "params": {k: str(v) for k, v in params.items() if v}}


# ───────────────────────── visibility (same rules as the endpoints) ─────────────────────────

def handover_visible(h: Any, user: User) -> bool:
    """routers/handover._can_see: a draft belongs to its author; a released handover goes to the junior it was handed to."""
    if h.status == HandoverStatus.DRAFT:
        return h.senior_id == user.id
    if role_value(user) == "junior_advocate":
        return h.junior_id is None or h.junior_id == user.id
    return True


def update_visible(u: Any, user: User) -> bool:
    """routers/client_updates: drafts are for the people the role settings let write, approve or send them."""
    from services import permissions

    return u.status != UpdateStatus.DRAFT or permissions.sees_client_update_drafts(user)


# ───────────────────────── enrichment cache ─────────────────────────

_ENRICH: dict[uuid.UUID, dict] = {}
_ENRICH_LOCKS: dict[uuid.UUID, asyncio.Lock] = {}
_ENRICH_MAX = 200


class _KeyIssue(BaseModel):
    title: str
    why: str = ""
    facts: list[str] = []


class _KeyIssues(BaseModel):
    issues: list[_KeyIssue]


def _signature(parts: list[str]) -> str:
    return hashlib.sha1("\n".join(sorted(parts)).encode()).hexdigest()[:16]


def clear_enrichment(case_id: Optional[uuid.UUID] = None) -> None:
    if case_id is None:
        _ENRICH.clear()
    else:
        _ENRICH.pop(case_id, None)


# ───────────────────────── the builder ─────────────────────────

def _latest_brief(case: Case) -> Optional[Brief]:
    briefs = sorted(case.briefs, key=lambda b: b.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return briefs[0] if briefs else None


def _snapshot(brief: Optional[Brief]) -> dict:
    snap = ((brief.structured_snapshot or {}).get("snapshot") if brief else None) or {}
    return snap if isinstance(snap, dict) else {}


def _statements(items: Any) -> list[str]:
    out = []
    for it in items or []:
        s = it.get("statement") if isinstance(it, dict) else it
        if _clean(s):
            out.append(_clean(s))
    return out


def _classify_person(role: str, name: str) -> str:
    low = f"{name} {role}".lower()
    if "witness" in low:
        return "witness"
    if re.search(r"\bpolice\b|\bps\b|investigating officer|station house", low):
        return "police_station"
    if re.search(r"\bcounsel\b|advocate for|lawyer", low):
        return "counsel"
    if re.search(r"tehsildar|registrar|commissioner|officer|authority|surveyor|clerk|official", low):
        return "official"
    return "person"


_PERSON_LABEL = {
    "client": "Client", "opposite_party": "Opposite party", "party": "Other party", "witness": "Witness",
    "police_station": "Police station", "counsel": "Counsel", "official": "Official", "person": "Involved",
}


def _context(case: Case, user: User, today: date) -> dict[str, Any]:
    """Everything the builder reads, already limited to this case and to what this user may see."""
    consultations = [
        c for c in case.consultations if c.status in (ConsultationStatus.COMPLETED, ConsultationStatus.PROCESSING)
    ]
    handovers = [h for h in case.handovers if handover_visible(h, user)]
    updates = [u for u in case.client_updates if update_visible(u, user)]
    return {
        "consultations": sorted(consultations, key=lambda c: c.started_at or datetime.min.replace(tzinfo=timezone.utc)),
        "handovers": sorted(handovers, key=lambda h: h.created_at or datetime.min.replace(tzinfo=timezone.utc)),
        "updates": sorted(updates, key=lambda u: u.created_at or datetime.min.replace(tzinfo=timezone.utc)),
        "facts": [f for f in case.facts if f.verification_status != VerificationStatus.REJECTED],
        "events": [e for e in case.timeline_events if e.source_type != "candidate"],
        "hearings": sorted(case.hearings, key=lambda h: h.hearing_date),
        "documents": sorted(case.documents, key=lambda d: d.created_at or datetime.min.replace(tzinfo=timezone.utc)),
        "tasks": list(case.tasks),
        "brief": _latest_brief(case),
        "today": today,
    }


async def build_case_map(session: Any, case: Case, user: User) -> dict:
    """The map of `case` as `user` may see it."""
    today = current_ist_date()
    ctx = _context(case, user, today)
    brief: Optional[Brief] = ctx["brief"]
    snap = _snapshot(brief)
    g = _Graph()

    client_name = case.client.name if case.client else ""
    title_main = re.split(r"\s+[—–-]\s+", case.title or "", maxsplit=1)[0]
    case_source = _src("case", case.id, case.case_number)
    g.add(
        "case", "case", "case", title_main or case.title, sublabel=case.case_number, source=case_source, record=_rec("case", case.id),
        link=_go("overview"), rank=-1,
        detail="\n".join(x for x in [
            case.title, f"Case number: {case.case_number}", f"Court: {case.court}", f"Type: {case.case_type}",
            f"Judge: {case.judge}" if case.judge else "", f"Status: {case.status.value}",
            f"Next hearing: {_fmt(case.next_hearing_date)}" if case.next_hearing_date else "",
        ] if x),
    )

    # ───────── people ─────────
    team: dict[uuid.UUID, str] = {}
    for p in case.participants:
        u = p.user
        if u is None:
            continue
        nid = f"user:{u.id}"
        team[u.id] = nid
        g.add(
            nid, "advocate", "people", u.full_name, sublabel=ROLE_LABELS.get(u.role.value, "Team"), source=_src("team", u.id, "Case team"),
            record=None, link=None, rank=4,
            detail=f"{u.full_name} is the {ROLE_LABELS.get(u.role.value, 'team member').lower()} on this case.",
        )
        g.link(nid, "case", "part_of", "on the team")

    brief_src = _src("brief", brief.id, "Case brief") if brief else None
    parties = [_clean(x) for x in (brief.parties if brief and brief.parties else snap.get("parties_involved") or []) if _clean(x)]
    client_role = ""
    people_nodes: list[tuple[str, str, str]] = []  # (node id, name, type) of named people (for name matching)

    if client_name:
        for entry in parties:
            n, r = _split_party(entry)
            if _same_person(n, client_name):
                client_role = r
                break
        g.add(
            "client", "client", "people", client_name, sublabel=f"Client · {client_role}" if client_role else "Client",
            source=case_source, record=None, link=_go("overview"), rank=0,
            detail=f"{client_name} is the client. Reads updates in {L.english_name(case.client.language or case.language)}."
            + (f"\nRole in the case: {client_role}." if client_role else ""),
        )
        g.link("client", "case", "part_of", "client")
        people_nodes.append(("client", client_name, "client"))

    opposite_found = False
    for entry in parties:
        n, r = _split_party(entry)
        if not n or (client_name and _same_person(n, client_name)):
            continue
        is_opp = bool(re.search(r"defendant|respondent|opposite|accused|opponent|non-applicant", r.lower()))
        nid = f"party:{_slug(n)}"
        g.add(
            nid, "opposite_party" if is_opp else "party", "people", n, sublabel=f"{'Opposite party' if is_opp else 'Other party'}" + (f" · {r}" if r else ""),
            source=brief_src, record=_rec("brief", brief.id) if brief else None, link=_go("brief"), rank=1 if is_opp else 5,
            detail=f"{n}" + (f" — {r}." if r else "."),
        )
        g.link(nid, "case", "part_of", "opposite party" if is_opp else "other party")
        people_nodes.append((nid, n, "opposite_party" if is_opp else "party"))
        opposite_found = opposite_found or is_opp
    if not opposite_found and client_name:  # fall back to the title: "Patil vs. Deshmukh"
        sides = re.split(r"\s+(?:vs\.?|v/s|versus|v\.)\s+", title_main, maxsplit=1, flags=re.I)
        if len(sides) == 2:
            other = sides[1] if _same_person(sides[0], client_name) or client_name.lower().split()[-1] in sides[0].lower() else sides[0]
            if other and not _same_person(other, client_name):
                nid = f"party:{_slug(other)}"
                g.add(nid, "opposite_party", "people", other, sublabel="Opposite party", source=case_source, record=None, link=_go("overview"),
                      rank=1, detail=f"{other} is the opposite party named in the case title.")
                g.link(nid, "case", "part_of", "opposite party")
                people_nodes.append((nid, other, "opposite_party"))

    if case.court:
        g.add("court", "court", "people", case.court, sublabel="Court", source=case_source, record=None, link=_go("overview"), rank=3,
              detail=f"{case.court}\nCase number {case.case_number}.")
        g.link("case", "court", "filed_at", "filed at")
    if case.judge:
        g.add("judge", "judge", "people", case.judge, sublabel="Judge", source=case_source, record=None, link=_go("overview"), rank=2,
              detail=f"{case.judge} presides over the matter at {case.court}.")
        g.link("judge", "court" if case.court else "case", "filed_at" if case.court else "part_of", "presides at")

    for entry in snap.get("important_people_and_roles") or []:
        n, r = _split_party(_clean(entry))
        if not n or any(_same_person(n, pn) for _, pn, _ in people_nodes):
            continue
        ptype = _classify_person(r, n)
        if ptype == "police_station":
            m = re.search(r"([A-Z][\w.]*(?:\s+[A-Z][\w.]*)?)\s+(?:PS|P\.S\.|Police Station)", n + " " + r)
            n = f"{m.group(1)} Police Station" if m else n
        nid = f"person:{_slug(n)}"
        g.add(
            nid, ptype, "people", n, sublabel=_PERSON_LABEL[ptype] + (f" · {_short(r, 40)}" if r and ptype != "police_station" else ""),
            source=brief_src, record=_rec("brief", brief.id) if brief else None, link=_go("brief"), rank=5,
            detail=f"{n}" + (f" — {r}." if r else "."),
        )
        g.link(nid, "case", "part_of", _PERSON_LABEL[ptype].lower())
        if ptype in ("witness", "counsel", "person"):
            people_nodes.append((nid, n, ptype))

    # ───────── facts, claims, evidence statements ─────────
    consult_by_id = {c.id: c for c in ctx["consultations"]}
    segments = {(s.consultation_id, s.source_segment_id): s for c in case.consultations for s in c.segments}
    brief_consult = {b.id: b.consultation_id for b in case.briefs}

    def fact_consult(f: CaseFact) -> Optional[uuid.UUID]:
        """The consultation a fact came from (its own, else its brief's), as the facts endpoint resolves it."""
        return f.consultation_id or (brief_consult.get(f.brief_id) if f.brief_id else None)

    def fact_source(f: CaseFact) -> dict:
        c = consult_by_id.get(fact_consult(f)) if fact_consult(f) else None
        if c is None:
            return _src("fact", f.id, "Added by hand" if not f.source_segment_id else "Consultation")
        seg = segments.get((c.id, f.source_segment_id)) if f.source_segment_id else None
        loc = _timestamp(seg.start_time if seg else f.start_time)
        return _src("transcript", c.id, f"Consultation · {_fmt(c.started_at.date() if c.started_at else None)}".strip(" ·"), loc)

    def fact_link(f: CaseFact) -> dict:
        return _go("facts", fact=f.id)

    fact_nodes: dict[uuid.UUID, str] = {}
    claim_ids: list[str] = []
    opposing_ids: list[str] = []
    claim_texts: list[str] = []
    for f in sorted(ctx["facts"], key=lambda x: (x.created_at or datetime.min.replace(tzinfo=timezone.utc), str(x.id))):
        status = "verified" if f.verification_status == VerificationStatus.VERIFIED else "unverified"
        src = fact_source(f)
        common = dict(status=status, source=src, record=_rec("fact", f.id), link=fact_link(f), date_=f.verified_at if status == "verified" else None)
        stmt = _clean(f.statement)
        cat = f.category
        base_rank = 0 if status == "unverified" else 1
        if cat == FactCategory.CLAIM:
            nid = f"fact:{f.id}"
            g.add(nid, "claim", "issues", stmt, sublabel="Claim of the client", rank=1 + base_rank / 10, detail=stmt, **common)
            claim_ids.append(nid)
            claim_texts.append(stmt)
        elif cat == FactCategory.OPPOSING_CLAIM:
            nid = f"fact:{f.id}"
            g.add(nid, "opposing_claim", "issues", stmt, sublabel="Opposite party's version", rank=2 + base_rank / 10, detail=stmt, **common)
            opposing_ids.append(nid)
        elif cat == FactCategory.EVIDENCE:
            nid = f"fact:{f.id}"
            g.add(nid, "evidence", "evidence", stmt, sublabel=src["label"] if src["type"] == "transcript" else "Evidence noted", rank=1 + base_rank / 10, detail=stmt, **common)
        else:
            nid = f"fact:{f.id}"
            g.add(nid, "fact", "facts", stmt, sublabel=src["label"] if src["type"] == "transcript" else "Added by hand", rank=base_rank, detail=stmt, **common)
        fact_nodes[f.id] = nid
        if fact_consult(f) in consult_by_id:
            g.link(nid, f"consult:{fact_consult(f)}", "evidences", f"recorded in consultation{(' at ' + src['location']) if src['location'] else ''}")

    # claims from the confirmed brief, when the record has no claim rows covering them
    for stmt in _statements(snap.get("main_allegations_and_claims")):
        toks = _tokens(stmt)
        if any(len(toks & _tokens(t)) >= max(3, int(0.5 * len(toks))) for t in claim_texts):
            continue
        nid = f"claim:{_slug(stmt)[:30]}"
        g.add(nid, "claim", "issues", stmt, sublabel="Claim in the brief", source=brief_src, record=_rec("brief", brief.id) if brief else None,
              link=_go("brief"), rank=1.5, detail=stmt)
        claim_ids.append(nid)
        claim_texts.append(stmt)

    # reliefs sought
    relief_hits: dict[str, list[str]] = {}
    for stmt_id, stmt in zip(claim_ids, claim_texts):
        for name, pat in _RELIEFS:
            if re.search(pat, stmt, re.I):
                relief_hits.setdefault(name, []).append(stmt_id)
    for name, claim_hits in relief_hits.items():
        rid = f"relief:{_slug(name)}"
        g.add(rid, "relief", "issues", name, sublabel="Relief sought", source=brief_src or case_source,
              record=_rec("brief", brief.id) if brief else None, link=_go("brief"), rank=3,
              detail=f"{name} is asked for in the claim.\n" + "\n".join(f"- {_short(t, 160)}" for t in claim_texts if any(re.search(p, t, re.I) for n2, p in _RELIEFS if n2 == name)))
        if client_name:
            g.link("client", rid, "alleges", "seeks")
        for cid in claim_hits:
            g.link(cid, rid, "alleges", "asks for")

    # who alleges what
    for cid in claim_ids:
        g.link("client", cid, "alleges", "alleges")
    opposite_ids = [nid for nid, _, t in people_nodes if t == "opposite_party"]
    for oid in opposing_ids:
        for pid in opposite_ids[:1]:
            g.link(pid, oid, "alleges", "says")

    # ───────── issues ─────────
    case_issue_texts = _statements(snap.get("key_legal_issues"))
    fact_pool = [(f.id, _clean(f.statement), f.verification_status) for f in ctx["facts"]
                 if f.category in (FactCategory.FACT, FactCategory.PARTY, FactCategory.EVIDENCE, FactCategory.CLAIM)]
    signature = _signature(
        [f"{fid}|{st}|{vs.value}" for fid, st, vs in fact_pool] + [f"issue|{t}" for t in case_issue_texts] + [f"claim|{t}" for t in claim_texts]
    )
    enrichment = _ENRICH.get(case.id)
    organised = bool(enrichment and enrichment["signature"] == signature)
    stale = bool(enrichment and enrichment["signature"] != signature)
    issue_ids: list[str] = []
    issue_tokens: dict[str, set[str]] = {}
    if organised:
        for i, it in enumerate(enrichment["issues"]):
            nid = f"issue:{i + 1}"
            fact_ids = [fid for fid in it["fact_ids"] if fid in {str(k) for k in fact_nodes}]
            g.add(nid, "issue", "issues", it["title"], sublabel="Key issue", source=_src("derived", None, "Organised from the verified record"),
                  record=None, link=_go("facts"), rank=0, detail=(it["why"] + "\n\n" if it["why"] else "") + "\n".join(
                      f"- {_short(st, 160)}" for fid, st, _ in fact_pool if str(fid) in fact_ids))
            issue_ids.append(nid)
            issue_tokens[nid] = _tokens(it["title"] + " " + it["why"])
            g.link(nid, "case", "part_of", "issue in this case")
            for fid in fact_ids:
                g.link(f"fact:{fid}", nid, "supports", "supports")
    else:
        for i, text in enumerate(case_issue_texts[:6]):
            nid = f"issue:{i + 1}"
            g.add(nid, "issue", "issues", text, sublabel="Legal issue", source=brief_src, record=_rec("brief", brief.id) if brief else None,
                  link=_go("brief"), rank=0, detail=text)
            issue_ids.append(nid)
            issue_tokens[nid] = _tokens(text)
            g.link(nid, "case", "part_of", "issue in this case")
        # deterministic fact -> issue links by shared words (the writer step replaces these with named links)
        for fid, st, _vs in fact_pool:
            fn = fact_nodes.get(fid)
            if not fn:
                continue
            scored = sorted(((len(_tokens(st) & issue_tokens[i]), i) for i in issue_ids), reverse=True)
            for score, iid in scored[:1]:
                if score >= 2:
                    g.link(fn, iid, "supports", "supports")
    # claims point at the issue they raise (best word overlap)
    for cid in claim_ids:
        node_text = g.nodes[cid]["detail"]
        best = max(((len(_tokens(node_text) & t), i) for i, t in issue_tokens.items()), default=(0, ""))
        if best[0] >= 2:
            g.link(cid, best[1], "supports", "raises")

    # ───────── documents and consultations ─────────
    doc_nodes: dict[uuid.UUID, str] = {}
    for d in ctx["documents"]:
        nid = f"doc:{d.id}"
        preview = _clean((d.extracted_text or "")[:700])
        g.add(
            nid, "document", "evidence", d.filename, sublabel=f"{d.file_type.split('/')[-1].upper()[:10]} · {_fmt(d.created_at.date() if d.created_at else None)}".strip(" ·"),
            status="on_file", source=_src("document", d.id, d.filename), record=_rec("document", d.id), link=_go("documents", doc=d.id),
            date_=d.created_at, rank=0, detail=(f"{d.filename}\n\n{preview}" if preview else f"{d.filename}\nNo readable text was found in this file."),
        )
        doc_nodes[d.id] = nid
    for c in ctx["consultations"]:
        b = next((x for x in case.briefs if x.consultation_id == c.id), None)
        when = c.started_at.date() if c.started_at else None
        confirmed = bool(b and b.summary_status == "confirmed")
        g.add(
            f"consult:{c.id}", "consultation", "evidence", f"Consultation · {_fmt(when)}", sublabel=("Summary confirmed" if confirmed else "Summary awaiting confirmation" if b else "Transcript only"),
            status="confirmed" if confirmed else ("draft" if b else None), source=_src("transcript", c.id, f"Consultation · {_fmt(when)}"),
            record=_rec("consultation", c.id), link=_go("consultations", session=c.id), date_=c.started_at, rank=2,
            detail=(_clean(b.summary)[:900] if b and b.summary else "The transcript is on file; no summary has been prepared."),
        )

    # document <-> fact by shared reference numbers or file-name words
    ref_re = re.compile(r"\b[A-Z0-9]{0,6}\d+/\d{4}(?:/\d+)?\b|\b\d{1,4}/\d{4}\b", re.I)
    for d in ctx["documents"]:
        name_tokens = _tokens(re.sub(r"\.\w{2,4}$", "", d.filename).replace("_", " "))
        name_refs = {m.group(0).lower() for m in ref_re.finditer(d.filename.replace("_", "/"))}
        text_refs = {m.group(0).lower() for m in ref_re.finditer(d.extracted_text or "")}
        for f in ctx["facts"]:
            if f.id not in fact_nodes:
                continue
            ftext = _clean(f.statement)
            frefs = {m.group(0).lower() for m in ref_re.finditer(ftext)}
            shared_ref = bool(frefs & (text_refs | name_refs))
            shared_words = len(_tokens(ftext) & {w for w in name_tokens if not w.isdigit()}) >= 2
            if shared_ref or shared_words:
                g.link(doc_nodes[d.id], fact_nodes[f.id], "evidences", "evidences")

    # ───────── events and hearings ─────────
    hearing_nodes: dict[uuid.UUID, str] = {}
    next_hearing_id: Optional[str] = None
    prev_hearing: Optional[str] = None
    hearing_by_date: dict[date, str] = {}
    today_ = ctx["today"]
    for h in ctx["hearings"]:
        nid = f"hearing:{h.id}"
        upcoming = h.status == HearingStatus.SCHEDULED and h.hearing_date >= today_
        status = "scheduled" if upcoming else ("adjourned" if h.status == HearingStatus.ADJOURNED else "held" if h.status == HearingStatus.COMPLETED else "scheduled")
        lines = [f"Hearing on {_fmt(h.hearing_date)}"]
        if h.orders_passed:
            lines.append(f"Order: {_clean(h.orders_passed)}")
        for key, title in (("court_directions", "Court directions"), ("arguments_made", "Arguments"), ("pending_tasks", "Pending after the hearing")):
            vals = getattr(h, key) or []
            if vals:
                lines.append(title + ":\n" + "\n".join(f"- {_clean(v)}" for v in vals))
        if h.notes:
            lines.append(f"Notes: {_clean(h.notes)}")
        g.add(nid, "hearing", "events", f"Hearing · {_fmt(h.hearing_date)}", sublabel="Next hearing" if upcoming else STATUS_LABELS.get(status, ""),
              status=status, source=_src("hearing", h.id, f"Hearing · {_fmt(h.hearing_date)}"), record=_rec("hearing", h.id), link=_go("hearings", hearing=h.id),
              date_=h.hearing_date, rank=-0.5 if upcoming else 0.2, detail="\n".join(lines))
        hearing_nodes[h.id] = nid
        hearing_by_date.setdefault(h.hearing_date, nid)
        if prev_hearing:
            g.link(prev_hearing, nid, "scheduled", "set the next date")
        prev_hearing = nid
        if upcoming and (next_hearing_id is None):
            next_hearing_id = nid
    if case.next_hearing_date and case.next_hearing_date not in hearing_by_date and case.next_hearing_date >= today_:
        next_hearing_id = "hearing:next"
        g.add(next_hearing_id, "hearing", "events", f"Hearing · {_fmt(case.next_hearing_date)}", sublabel="Next hearing", status="scheduled",
              source=_src("case", case.id, case.case_number), record=_rec("case", case.id), link=_go("hearings"), date_=case.next_hearing_date, rank=-0.5,
              detail=f"Next hearing on {_fmt(case.next_hearing_date)} at {case.court}.")
        hearing_by_date[case.next_hearing_date] = next_hearing_id
        if prev_hearing:
            g.link(prev_hearing, next_hearing_id, "scheduled", "set the next date")
    if next_hearing_id:
        g.link("case", next_hearing_id, "scheduled", "next hearing")

    event_nodes: dict[uuid.UUID, str] = {}
    for e in sorted(ctx["events"], key=lambda x: (x.event_date or date.max, x.created_at or datetime.min.replace(tzinfo=timezone.utc))):
        if e.source_type == "hearing" and e.event_date in hearing_by_date:
            continue  # the hearing node already says this
        nid = f"event:{e.id}"
        seg_src = _src("timeline", e.id, "Timeline", e.date_text)
        if e.consultation_id in consult_by_id:
            c = consult_by_id[e.consultation_id]
            seg_src = _src("transcript", c.id, f"Consultation · {_fmt(c.started_at.date() if c.started_at else None)}", "")
        g.add(nid, "event", "events", e.description, sublabel=e.date_text + (" (approx.)" if e.is_approximate else ""), source=seg_src, record=_rec("timeline", e.id),
              link=_go("timeline"), date_=e.event_date, rank=1 + (0 if e.event_date else 1), detail=f"{e.date_text}: {_clean(e.description)}")
        event_nodes[e.id] = nid
        if e.event_date in hearing_by_date:
            g.link(nid, hearing_by_date[e.event_date], "scheduled", "same day")
        if e.consultation_id in consult_by_id:
            g.link(nid, f"consult:{e.consultation_id}", "evidences", "recorded in consultation")
    # an event that restates a fact shows as one story
    for e in ctx["events"]:
        nid = event_nodes.get(e.id)
        if not nid:
            continue
        et = _tokens(e.description)
        best = max(((len(et & _tokens(f.statement)), f.id) for f in ctx["facts"] if f.id in fact_nodes), default=(0, None))
        if best[0] >= 4 and best[1] is not None:
            g.link(fact_nodes[best[1]], nid, "supports", "dates")

    for u in ctx["updates"]:
        nid = f"update:{u.id}"
        g.add(nid, "client_update", "events", f"Update for the client · {L.english_name(u.language)}", sublabel=_fmt(u.created_at.date() if u.created_at else None),
              status=u.status.value, source=_src("client_update", u.id, "Client update"), record=_rec("client_update", u.id), link=_go("client_updates", update=u.id),
              date_=u.created_at, rank=3, detail=_clean(u.content)[:900])
        if client_name:
            g.link(nid, "client", "assigned_to", "written for")

    # ───────── tasks and handovers ─────────
    open_tasks_after: list[tuple[str, date]] = []
    for t in sorted(ctx["tasks"], key=lambda x: (x.due_date or date.max, str(x.id))):
        done = t.status == TaskStatus.COMPLETED
        overdue = (not done) and t.due_date is not None and t.due_date < today_
        status = "overdue" if overdue else t.status.value
        assignee = next((p.user.full_name for p in case.participants if p.user and p.user_id == t.assigned_to), "")
        nid = f"task:{t.id}"
        g.add(nid, "task", "tasks", t.title, sublabel=" · ".join(x for x in [f"Due {_fmt(t.due_date)}" if t.due_date else "No due date", assignee] if x), status=status,
              source=_src("task", t.id, "Task"), record=_rec("task", t.id), link=_go("tasks", task=t.id), date_=t.due_date,
              rank=3 if done else (0 if overdue else 1), detail="\n".join(x for x in [t.title, _clean(t.description), f"Priority: {t.priority.value}", f"Due: {_fmt(t.due_date)}" if t.due_date else "", f"Assigned to: {assignee}" if assignee else ""] if x))
        if t.assigned_to in team:
            g.link(nid, team[t.assigned_to], "assigned_to", "assigned to")
        if not done and t.due_date:
            if t.due_date in hearing_by_date:
                g.link(nid, hearing_by_date[t.due_date], "scheduled", "due at the hearing")
            elif next_hearing_id and case.next_hearing_date and 0 <= (case.next_hearing_date - t.due_date).days <= 14:
                g.link(nid, next_hearing_id, "scheduled", "needed before the hearing")

    for h in ctx["handovers"]:
        nid = f"handover:{h.id}"
        junior = next((p.user.full_name for p in case.participants if p.user and p.user_id == h.junior_id), "")
        status = h.status.value
        g.add(nid, "handover", "tasks", f"Handover to {junior}" if junior else "Handover", sublabel=STATUS_LABELS.get(status, "") + (f" · {_fmt(h.released_at.date())}" if h.released_at else ""),
              status=status, source=_src("handover", h.id, "Handover"), record=_rec("handover", h.id), link=_go("handover", handover=h.id), date_=h.created_at, rank=2,
              detail="\n".join(x for x in [f"Instructions: {_clean(h.senior_instructions)}" if h.senior_instructions else "", f"Handed to: {junior}" if junior else ""] if x) or "Handover")
        if h.junior_id in team:
            g.link(nid, team[h.junior_id], "assigned_to", "handed to")

    # ───────── risks and gaps ─────────
    missing_docs = [_clean(x) for x in (brief.missing_documents or []) if _clean(x)] if brief else []
    gap_ids: list[str] = []
    for i, text in enumerate(missing_docs):
        nid = f"gap:doc:{i + 1}"
        g.add(nid, "gap", "risks", text, sublabel="Paper still to collect", status="missing", source=brief_src, record=_rec("brief", brief.id) if brief else None,
              link=_go("documents"), rank=1, detail=f"Not on file yet: {text}")
        gap_ids.append(nid)
        g.link(nid, "case", "flags", "missing paper")
        if next_hearing_id:
            g.link(nid, next_hearing_id, "flags", "needed for the hearing")
    miss_tokens = [_tokens(t) for t in missing_docs]
    for i, text in enumerate(_statements((brief.missing_information if brief else None) or snap.get("missing_information"))):
        if any(len(_tokens(text) & mt) >= max(2, int(0.6 * len(mt))) for mt in miss_tokens):
            continue  # same thing as a missing paper
        nid = f"gap:info:{i + 1}"
        g.add(nid, "gap", "risks", text, sublabel="Information to confirm", status="to_confirm", source=brief_src, record=_rec("brief", brief.id) if brief else None,
              link=_go("brief"), rank=2, detail=f"To confirm with the client: {text}")
        gap_ids.append(nid)
        g.link(nid, "case", "flags", "to confirm")
    # tasks that chase a missing paper
    for t in ctx["tasks"]:
        if t.status == TaskStatus.COMPLETED:
            continue
        tt = _tokens(t.title)
        for gid in [x for x in gap_ids if x.startswith("gap:doc:")]:
            if len(tt & _tokens(g.nodes[gid]["detail"])) >= 2:
                g.link(f"task:{t.id}", gid, "supports", "gets it")
    # gaps weigh on the issue they relate to
    for gid in gap_ids:
        gt = _tokens(g.nodes[gid]["detail"])
        best = max(((len(gt & t), i) for i, t in issue_tokens.items()), default=(0, ""))
        if best[0] >= 2:
            g.link(gid, best[1], "flags", "weighs on")

    unverified = [f for f in ctx["facts"] if f.verification_status == VerificationStatus.UNVERIFIED and f.id in fact_nodes]
    if unverified:
        g.add("risk:unverified", "risk", "risks", f"{len(unverified)} point{'s' if len(unverified) != 1 else ''} not yet verified",
              sublabel="Verify before relying on them", status="attention", source=_src("derived", None, "Worked out from the facts"), link=_go("facts"), rank=0,
              detail="These statements have not been checked by an advocate yet:\n" + "\n".join(f"- {_short(f.statement, 150)}" for f in unverified[:12]))
        g.link("risk:unverified", "case", "flags", "not yet verified")
        for f in unverified[:12]:
            g.link("risk:unverified", fact_nodes[f.id], "flags", "not yet verified")
    for i, oid in enumerate(opposing_ids):
        otext = g.nodes[oid]["detail"]
        pool = claim_ids + issue_ids
        best = max(((len(_tokens(otext) & _tokens(g.nodes[c]["detail"])), c) for c in pool), default=(0, None))
        nid = f"risk:dispute:{i + 1}"
        g.add(nid, "contradiction", "risks", f"Versions differ: {_short(otext, 40)}", sublabel="The other side says otherwise", status="attention",
              source=_src("derived", None, "Worked out from the facts"), link=_go("facts"), rank=0.5,
              detail=f"The opposite party's version:\n{otext}" + (f"\n\nCompare with:\n{g.nodes[best[1]]['detail']}" if best[1] and best[0] >= 1 else ""))
        g.link(nid, oid, "contradicts", "contradicts")
        if best[1] and best[0] >= 1:
            g.link(nid, best[1], "contradicts", "contradicts")
            g.link(oid, best[1], "contradicts", "contradicts")
    overdue = [t for t in ctx["tasks"] if t.status != TaskStatus.COMPLETED and t.due_date and t.due_date < today_]
    if overdue:
        g.add("risk:overdue", "risk", "risks", f"{len(overdue)} task{'s' if len(overdue) != 1 else ''} overdue", sublabel="Past the due date", status="overdue",
              source=_src("derived", None, "Worked out from the tasks"), link=_go("tasks"), rank=0.2,
              detail="Overdue:\n" + "\n".join(f"- {t.title} (due {_fmt(t.due_date)})" for t in overdue[:10]))
        for t in overdue[:10]:
            g.link("risk:overdue", f"task:{t.id}", "flags", "overdue")
    if case.next_hearing_date and next_hearing_id:
        days = (case.next_hearing_date - today_).days
        open_before = [t for t in ctx["tasks"] if t.status != TaskStatus.COMPLETED and (t.due_date is None or t.due_date <= case.next_hearing_date)]
        if 0 <= days <= 21 and (missing_docs or open_before):
            bits = []
            if missing_docs:
                bits.append(f"{len(missing_docs)} paper{'s' if len(missing_docs) != 1 else ''} still to collect")
            if open_before:
                bits.append(f"{len(open_before)} task{'s' if len(open_before) != 1 else ''} open")
            g.add("risk:readiness", "risk", "risks", f"Hearing in {days} day{'s' if days != 1 else ''}", sublabel=" · ".join(bits), status="attention",
                  source=_src("derived", None, "Worked out from the hearing date, tasks and papers"), link=_go("hearings"), rank=0.1,
                  detail=f"The next hearing is on {_fmt(case.next_hearing_date)}. Before then: " + "; ".join(bits) + ".")
            g.link("risk:readiness", next_hearing_id, "flags", "to prepare")
    for c in ctx["consultations"]:
        b = next((x for x in case.briefs if x.consultation_id == c.id), None)
        if b and b.summary_status != "confirmed":
            g.add(f"risk:summary:{c.id}", "risk", "risks", "Summary awaiting confirmation", sublabel=f"Consultation · {_fmt(c.started_at.date() if c.started_at else None)}", status="attention",
                  source=_src("transcript", c.id, "Consultation"), record=_rec("consultation", c.id), link=_go("consultations", session=c.id), rank=1.5,
                  detail="The summary of this consultation has not been confirmed by an advocate, so no case brief has been prepared from it.")
            g.link(f"risk:summary:{c.id}", f"consult:{c.id}", "flags", "not confirmed")

    # ───────── people mentioned in facts and events ─────────
    token_owners: dict[str, int] = {}
    for _, name, _t in people_nodes:
        for tk in set(_name_tokens(name)):
            token_owners[tk] = token_owners.get(tk, 0) + 1
    for pid, name, _ptype in people_nodes:
        toks = [t for t in _name_tokens(name) if token_owners.get(t, 0) == 1 and len(t) >= 3]
        if not toks:
            continue
        pat = re.compile(r"(?<!\w)(" + "|".join(re.escape(t) for t in toks) + r")(?!\w)", re.I)
        n = 0
        for f in sorted(ctx["facts"], key=lambda x: x.verification_status != VerificationStatus.VERIFIED):
            if f.id in fact_nodes and f.category in (FactCategory.FACT, FactCategory.PARTY, FactCategory.EVIDENCE) and pat.search(f.statement or ""):
                g.link(pid, fact_nodes[f.id], "mentions", "named in")
                n += 1
                if n >= 4:
                    break
        for e in ctx["events"]:
            nid = event_nodes.get(e.id)
            if nid and pat.search(e.description or "") and n < 6:
                g.link(pid, nid, "mentions", "named in")
                n += 1
    # a police station is where the FIR was lodged
    for nid, node in list(g.nodes.items()):
        if node["type"] != "police_station":
            continue
        place = _name_tokens(node["label"])[:1]
        if not place:
            continue
        for oid, o in g.nodes.items():
            if o["type"] in ("fact", "evidence", "event", "document") and re.search(r"\bFIR\b", o["detail"]) and re.search(rf"(?<!\w){re.escape(place[0])}(?!\w)", o["detail"], re.I):
                g.link(oid, nid, "filed_at", "lodged at")

    return _finish(g, case, user, organised=organised, stale=stale, enrichment=enrichment, signature=signature)


# ───────────────────────── caps, clean-up, output ─────────────────────────

def _finish(g: _Graph, case: Case, user: User, *, organised: bool, stale: bool, enrichment: Optional[dict], signature: str) -> dict:
    nodes = g.nodes
    hidden = 0
    for cid in CLUSTER_IDS:
        members = sorted((n for n in nodes.values() if n["cluster"] == cid), key=lambda n: (n["_rank"], n["date"] or "9999", n["label"]))
        cap = CAPS[cid]
        if len(members) <= cap:
            continue
        keep, drop = members[: cap - 1], members[cap - 1:]
        for n in drop:
            nodes.pop(n["id"], None)
        hidden += len(drop)
        link_section = {"people": "overview", "issues": "brief", "facts": "facts", "evidence": "documents", "events": "timeline", "tasks": "tasks", "risks": "overview"}[cid]
        nodes[f"more:{cid}"] = {
            "id": f"more:{cid}", "type": "more", "cluster": cid, "label": f"+{len(drop)} more", "sublabel": dict(CLUSTERS)[cid], "status": None, "status_label": None,
            "date": None, "source": {"type": "derived", "id": None, "label": "Grouped to keep the map readable", "location": ""}, "record": None,
            "link": _go(link_section), "detail": "Not shown on the map:\n" + "\n".join(f"- {_short(n['label'], 90)}" for n in drop[:30]) + ("\n…" if len(drop) > 30 else ""),
            "count": len(drop), "_rank": 99,
        }
        nodes[f"more:{cid}"]["_dropped"] = len(drop)
        _ = keep
    edges = [e for e in g.edges.values() if e["source"] in nodes and e["target"] in nodes]
    # an edge to a hidden "more" node is meaningless; unconnected nodes stay on the canvas inside their cluster
    edges = edges[:MAX_EDGES]
    out_edges = [{"id": f"e{i}", **e} for i, e in enumerate(edges)]
    counts: dict[str, int] = {c: 0 for c in CLUSTER_IDS}
    for n in nodes.values():
        if n["cluster"] in counts:
            counts[n["cluster"]] += n.get("count", 1) if n["type"] == "more" else 1
    out_nodes = []
    for n in sorted(nodes.values(), key=lambda n: (n["cluster"] != "case", CLUSTER_IDS.index(n["cluster"]) if n["cluster"] in CLUSTER_IDS else -1, n["_rank"], n["label"])):
        d = {k: v for k, v in n.items() if not k.startswith("_")}
        out_nodes.append(d)
    return {
        "case_id": str(case.id),
        "nodes": out_nodes,
        "edges": out_edges,
        "clusters": [{"id": cid, "label": label, "count": counts[cid]} for cid, label in CLUSTERS if counts[cid] > 0],
        "edge_kinds": [{"kind": k, "label": v} for k, v in KIND_LABELS.items() if any(e["kind"] == k for e in out_edges)],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "viewer_role": role_value(user),
        "hidden_count": hidden,
        "organised": {
            "done": organised,
            "stale": stale,
            "at": enrichment["generated_at"] if enrichment and (organised or stale) else None,
            "ai_assisted": bool(organised and enrichment["ai_assisted"]),
            "ai_label": AI_ASSISTED_LABEL if organised and enrichment["ai_assisted"] else None,
        },
        "signature": signature,
    }


# ───────────────────────── enrichment: name the key issues ─────────────────────────

_ISSUE_SYSTEM = (
    "You help an Indian advocate organise a matter. From the numbered statements of one case, name the 3 to 6 key issues the court "
    "will have to decide or the advocate must prepare for. Each issue has a short title (at most 9 words), one plain sentence on why it matters, "
    "and the references of the statements it rests on (for example F2, F5).\n"
    "Rules: use ONLY the statements given; never add a fact, name, date, amount or section number that is not in them; "
    "use only references that exist in the list; write in simple English; do not number the titles."
)


def _rule_issues(texts: list[str], facts: list[tuple[str, str]], claims: list[str]) -> list[dict]:
    """Rule-based key issues (Demo Mode and fallback): the brief's own legal issues, each tied to the facts that share its words."""
    base = texts[:6] or [f"Whether the claim is made out: {_short(c, 90)}" for c in claims[:3]]
    out = []
    for text in base:
        toks = _tokens(text)
        scored = sorted(((len(toks & _tokens(st)), fid) for fid, st in facts), reverse=True)
        out.append({"title": _short(re.sub(r"^Whether\s+", "", text, flags=re.I).rstrip(".?"), 80), "why": _clean(text), "fact_ids": [fid for s, fid in scored[:4] if s >= 2]})
    return out


async def enrich(session: Any, case: Case, user: User) -> dict:
    """Ask the writer once to name the key issues and tie facts to them, and remember the result for this case. Returns the new map."""
    today = current_ist_date()
    ctx = _context(case, user, today)
    snap = _snapshot(ctx["brief"])
    issue_texts = _statements(snap.get("key_legal_issues"))
    facts = [f for f in ctx["facts"]]
    claims = [_clean(f.statement) for f in facts if f.category == FactCategory.CLAIM] + _statements(snap.get("main_allegations_and_claims"))
    pool = [f for f in facts if f.category in (FactCategory.FACT, FactCategory.PARTY, FactCategory.EVIDENCE, FactCategory.CLAIM, FactCategory.OPPOSING_CLAIM)]
    pool.sort(key=lambda f: (f.verification_status != VerificationStatus.VERIFIED, str(f.id)))
    pool = pool[:26]
    refs = {f"F{i + 1}": f for i, f in enumerate(pool)}
    fact_pool_all = [(str(f.id), _clean(f.statement)) for f in facts]
    signature = _signature(
        [f"{f.id}|{_clean(f.statement)}|{f.verification_status.value}" for f in facts if f.category in (FactCategory.FACT, FactCategory.PARTY, FactCategory.EVIDENCE, FactCategory.CLAIM)]
        + [f"issue|{t}" for t in issue_texts] + [f"claim|{t}" for t in claims_for_signature(ctx, snap)]
    )

    lock = _ENRICH_LOCKS.setdefault(case.id, asyncio.Lock())
    async with lock:
        cached = _ENRICH.get(case.id)
        if cached and cached["signature"] == signature:
            return await build_case_map(session, case, user)

        def mock() -> _KeyIssues:
            return _KeyIssues(issues=[_KeyIssue(title=i["title"], why=i["why"], facts=[]) for i in _rule_issues(issue_texts, fact_pool_all, claims)])

        listing = "\n".join(f"{r} [{'verified' if f.verification_status == VerificationStatus.VERIFIED else 'not yet verified'}] {_short(f.statement, 260)}" for r, f in refs.items())
        hints = ("\nIssues noted in the case brief:\n" + "\n".join(f"- {_short(t, 200)}" for t in issue_texts)) if issue_texts else ""
        prompt = f"Case: {case.title} ({case.case_type}), {case.court}.\n\nStatements:\n{listing}{hints}\n\nName the key issues."
        res = await ai_gateway.generate_json("extract", prompt=prompt, schema=_KeyIssues, system=_ISSUE_SYSTEM, temperature=0.2, timeout_s=60, mock=mock, mock_on_failure=True,
                                             max_output_tokens=1200)
        assisted = bool(res.ok and res.data is not None and res.model != "mock" and not res.degraded)
        issues: list[dict] = []
        if res.ok and res.data is not None and assisted:
            seen: set[str] = set()
            for it in res.data.issues:
                title = _short(re.sub(r"^\s*\d+[.)]\s*", "", it.title), 80)
                if not title or title.lower() in seen:
                    continue
                seen.add(title.lower())
                fids = [str(refs[r.strip().upper()].id) for r in it.facts if r.strip().upper() in refs]
                issues.append({"title": title, "why": _clean(it.why)[:300], "fact_ids": list(dict.fromkeys(fids))[:8]})
                if len(issues) >= 6:
                    break
        if not issues:  # Demo Mode, or the writer failed or returned nothing usable: the rules still give a sensible set
            assisted = False
            issues = _rule_issues(issue_texts, fact_pool_all, claims)
        if len(_ENRICH) >= _ENRICH_MAX:
            _ENRICH.pop(next(iter(_ENRICH)))
        _ENRICH[case.id] = {"signature": signature, "issues": issues, "generated_at": datetime.now(timezone.utc).isoformat(), "ai_assisted": assisted}
    return await build_case_map(session, case, user)


def claims_for_signature(ctx: dict, snap: dict) -> list[str]:
    """The claim texts the map uses in its content signature (CaseFact claims first, then the brief's claims not covered by them)."""
    texts = [_clean(f.statement) for f in ctx["facts"] if f.category == FactCategory.CLAIM]
    for stmt in _statements(snap.get("main_allegations_and_claims")):
        toks = _tokens(stmt)
        if any(len(toks & _tokens(t)) >= max(3, int(0.5 * len(toks))) for t in texts):
            continue
        texts.append(stmt)
    return texts
