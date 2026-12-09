"""
The case record: the ONLY source a draft is written from.

`load_case_record(session, case, user, brief_id)` reads everything for ONE case id (case
metadata, client, parties, verified facts, hearings, timeline, the confirmed summary,
uploaded document names) and nothing else. It also builds the "known values" index the
lint checks dates, amounts, statutory sections and names against.

Source ids (stored on Run.source_ids) are plain UUID strings for facts, and prefixed for
the rest: `h:<uuid>` hearing, `d:<uuid>` uploaded document, `s:<uuid>` confirmed summary,
`t:<uuid>` timeline event, `case:<uuid>` case metadata.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    Brief,
    Case,
    CaseFact,
    Document,
    Hearing,
    TimelineEvent,
    VerificationStatus,
)

from . import extract

_A_SIDE = ("plaintiff", "petitioner", "applicant", "appellant", "complainant", "claimant", "decree-holder", "decree holder", "revisionist", "informant")
_B_SIDE = ("defendant", "respondent", "opposite party", "non-applicant", "accused", "judgment-debtor", "judgment debtor", "non applicant")

KNOWN_CITIES = [
    "Mumbai", "Pune", "Nashik", "Nagpur", "Thane", "Aurangabad", "Kolhapur", "Solapur", "Hyderabad", "Secunderabad",
    "Warangal", "Visakhapatnam", "Vijayawada", "Chennai", "Madurai", "Coimbatore", "Bengaluru", "Bangalore", "Mysuru",
    "Delhi", "New Delhi", "Kolkata", "Ahmedabad", "Surat", "Vadodara", "Jaipur", "Lucknow", "Kanpur", "Patna",
    "Bhopal", "Indore", "Chandigarh", "Ludhiana", "Amritsar", "Kochi", "Thiruvananthapuram", "Bhubaneswar", "Cuttack",
    "Guwahati", "Ranchi", "Raipur", "Dehradun", "Panaji", "Goa",
]


@dataclass
class Source:
    id: str
    short: str  # F1, H2, D1, S1 ... (what the model sees)
    kind: str  # fact | hearing | document | summary | timeline | case
    label: str
    text: str
    verified: bool = True
    category: Optional[str] = None
    extra: dict = field(default_factory=dict)


@dataclass
class PartyInfo:
    name: str
    role: str  # "Plaintiff", "Defendant", ... (English)
    side: str  # "A" | "B"
    is_client: bool = False
    descriptor: str = ""  # "Land Owner" etc. (from the record, informational)


@dataclass
class CaseRecord:
    case_id: str
    case_number: str
    title: str
    court: str
    judge: Optional[str]
    case_type: str
    language: str
    next_hearing: Optional[date]
    client_name: str
    client_address: Optional[str]
    client_language: str
    advocate_name: str  # the lead advocate (or the drafting user)
    drafted_by: str
    place: Optional[str]
    year: int
    parties: list[PartyInfo]
    sources: dict[str, Source]  # keyed by source id
    summary: Optional[str]
    summary_id: Optional[str]
    snapshot_text: str
    brief_id: Optional[str]
    document_names: list[tuple[str, str]]  # (document_id, filename)
    timeline: list[dict]
    extra_text: str = ""  # advocate instructions: values in them are "from the advocate"
    suggested_tasks: list[str] = field(default_factory=list)
    missing_documents: list[str] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    follow_up_questions: list[str] = field(default_factory=list)

    # ── derived views ──
    @property
    def facts(self) -> list[Source]:
        return [s for s in self.sources.values() if s.kind == "fact"]

    @property
    def hearings(self) -> list[Source]:
        return [s for s in self.sources.values() if s.kind == "hearing"]

    def by_short(self, short: str) -> Optional[Source]:
        short = (short or "").strip().upper()
        for s in self.sources.values():
            if s.short.upper() == short:
                return s
        return None

    def client_party(self) -> Optional[PartyInfo]:
        for p in self.parties:
            if p.is_client:
                return p
        return None

    def opposite_parties(self) -> list[PartyInfo]:
        cp = self.client_party()
        if cp is None:
            return [p for p in self.parties if p.side == "B"]
        return [p for p in self.parties if p.side != cp.side]

    def same_side_parties(self) -> list[PartyInfo]:
        cp = self.client_party()
        if cp is None:
            return [p for p in self.parties if p.side == "A"]
        return [p for p in self.parties if p.side == cp.side]

    def known_text(self) -> str:
        parts = [
            self.case_number, self.title, self.court, self.judge or "", self.case_type,
            self.client_name, self.client_address or "", self.advocate_name, self.summary or "",
            self.snapshot_text, self.extra_text, " ".join(p.name for p in self.parties),
            " ".join(f for _id, f in self.document_names),
        ]
        for s in self.sources.values():
            parts.append(s.text)
        for t in self.timeline:
            parts.append(f"{t.get('date_text','')} {t.get('description','')}")
        return "\n".join(p for p in parts if p)

    def prompt_block(self, max_chars: int = 9000) -> str:
        """Compact, ID-tagged rendering of the record for a prompt. Verified facts only."""
        lines: list[str] = [
            f"CASE: {self.case_number} | {self.title}",
            f"COURT: {self.court}" + (f" | JUDGE: {self.judge}" if self.judge else ""),
            f"CASE TYPE: {self.case_type}",
            f"CLIENT (our side): {self.client_name}" + (f", address: {self.client_address}" if self.client_address else ""),
        ]
        if self.parties:
            lines.append("PARTIES: " + "; ".join(f"{p.name} ({p.role}{', our client' if p.is_client else ''})" for p in self.parties))
        if self.next_hearing:
            lines.append(f"NEXT HEARING: {self.next_hearing.isoformat()}")
        lines.append("")
        lines.append("VERIFIED FACTS (cite by id):")
        for s in self.facts:
            lines.append(f"[{s.short}] ({s.category}) {s.text}")
        if self.hearings:
            lines.append("")
            lines.append("HEARINGS (cite by id):")
            for s in self.hearings:
                lines.append(f"[{s.short}] {s.text}")
        docs = [s for s in self.sources.values() if s.kind == "document"]
        if docs:
            lines.append("")
            lines.append("DOCUMENTS ON FILE:")
            for s in docs:
                lines.append(f"[{s.short}] {s.label}")
        if self.summary:
            lines.append("")
            lines.append(f"CONFIRMED CASE SUMMARY [{self.by_kind('summary')[0].short if self.by_kind('summary') else 'S1'}]:")
            lines.append(self.summary)
        text = "\n".join(lines)
        return text[:max_chars]

    def by_kind(self, kind: str) -> list[Source]:
        return [s for s in self.sources.values() if s.kind == kind]


@dataclass
class KnownValues:
    dates: extract.KnownDates
    amounts: set[int]
    sections: set[str]
    words: set[str]

    @staticmethod
    def build(record: CaseRecord, extra_sections: Optional[set[str]] = None) -> "KnownValues":
        text = record.known_text()
        kd = extract.KnownDates()
        kd.add_text(text)
        kd.add_date(date.today())
        kd.add_date(record.next_hearing)
        kd.years.add(record.year)
        for s in record.hearings:
            kd.add_text(s.text)
        amounts = {a.value for a in extract.extract_amounts(text, min_value=1)}
        sections = extract.section_tokens(text) | set(extra_sections or ())
        words = extract.word_set(text)
        return KnownValues(kd, amounts, sections, words)


# ─────────────────────────────── parsing helpers ───────────────────────────────


def _role_side(role_text: str) -> tuple[Optional[str], Optional[str]]:
    r = (role_text or "").lower()
    for w in _A_SIDE:
        if w in r:
            return w.title().replace("-", "-"), "A"
    for w in _B_SIDE:
        if w in r:
            return w.title(), "B"
    return None, None


def _name_tokens(name: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]{3,}", (name or "").lower())}


def _same_person(a: str, b: str) -> bool:
    """Same person when every word of the shorter name appears in the longer one ('Srinivas Reddy' ~ 'Reddy',
    but 'Pooja Mehta' is not 'Rohan Mehta': sharing a surname is not enough)."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return False
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return short <= long_


def parse_party_string(s: str) -> Optional[tuple[str, str, str, str]]:
    """'Ramesh Patil (Plaintiff / Land Owner)' -> (name, role, side, descriptor)."""
    m = re.match(r"^\s*(.+?)\s*\((.+)\)\s*$", s or "")
    if not m:
        return None
    name, inner = m.group(1).strip(), m.group(2)
    role, side = _role_side(inner)
    if not role or not side:
        return None
    desc = " / ".join(p.strip() for p in inner.split("/")[1:]).strip()
    return name, role, side, desc


def _parties_from_facts(facts: list[Source]) -> list[tuple[str, str, str, str]]:
    out = []
    for f in facts:
        if (f.category or "") != "party":
            continue
        m = re.match(r"^\s*(?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?)?\s*([A-Z][\w.' -]{1,60}?)\s+(?:is|are|was)\s+the\s+([^.,;]+)", f.text)
        if not m:
            continue
        role, side = _role_side(m.group(2))
        if role and side:
            out.append((m.group(1).strip(), role, side, ""))
    return out


def _split_title(title: str) -> list[tuple[str, str]]:
    head = re.split(r"\s+[—–-]\s+", title or "", maxsplit=1)[0]
    parts = re.split(r"\s+(?:vs\.?|v\.?|versus)\s+", head, maxsplit=1, flags=re.I)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return [(parts[0].strip(), "A"), (parts[1].strip(), "B")]
    return []


def default_roles(case_type: str) -> tuple[str, str]:
    ct = (case_type or "").lower()
    if "matrimon" in ct or "divorce" in ct or "family" in ct or "custody" in ct:
        return "Petitioner", "Respondent"
    if "criminal" in ct or "bail" in ct:
        return "Complainant", "Accused"
    if "writ" in ct or "constitution" in ct:
        return "Petitioner", "Respondent"
    return "Plaintiff", "Defendant"


def derive_place(court: str, client_address: Optional[str] = None) -> Optional[str]:
    hay = f"{court or ''}"
    for city in KNOWN_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", hay, re.I):
            return city
    return None


def _snapshot_text(snapshot: Any, limit: int = 8000) -> str:
    out: list[str] = []

    def walk(o: Any) -> None:
        if isinstance(o, str):
            out.append(o)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(snapshot)
    return "\n".join(out)[:limit]


# ─────────────────────────────── loader ───────────────────────────────


async def load_case_record(
    session: AsyncSession,
    case: Case,
    *,
    user: Any,
    brief_id: Optional[uuid.UUID] = None,
    custom_instructions: Optional[str] = None,
    require_confirmed_summary: bool = True,
) -> CaseRecord:
    """Everything below is filtered by case.id. Raises LookupError for a foreign brief_id."""
    cid = case.id

    # Brief: the requested one (must belong to this case), else newest confirmed.
    briefs = list(
        (
            await session.execute(
                select(Brief)
                .where(Brief.case_id == cid)
                .order_by(Brief.confirmed_at.desc().nullslast(), Brief.created_at.desc())
            )
        ).scalars().all()
    )
    brief: Optional[Brief] = None
    if brief_id is not None:
        brief = next((b for b in briefs if b.id == brief_id), None)
        if brief is None:
            raise LookupError("brief not in this case")
    else:
        brief = next((b for b in briefs if b.summary_status == "confirmed"), None)

    summary_text: Optional[str] = None
    summary_id: Optional[str] = None
    if brief is not None and (brief.summary_status == "confirmed" or not require_confirmed_summary):
        summary_text = brief.summary
        summary_id = f"s:{brief.id}"

    fact_rows = list(
        (
            await session.execute(
                select(CaseFact)
                .where(CaseFact.case_id == cid, CaseFact.verification_status == VerificationStatus.VERIFIED)
                .order_by(CaseFact.created_at.asc(), CaseFact.id.asc())
            )
        ).scalars().all()
    )
    hearing_rows = list(
        (
            await session.execute(
                select(Hearing).where(Hearing.case_id == cid).order_by(Hearing.hearing_date.asc())
            )
        ).scalars().all()
    )
    timeline_rows = list(
        (
            await session.execute(
                select(TimelineEvent)
                .where(TimelineEvent.case_id == cid)
                .order_by(TimelineEvent.event_date.asc().nullslast(), TimelineEvent.created_at.asc())
            )
        ).scalars().all()
    )
    # Column query: never load the embedding chunks.
    doc_rows = (
        await session.execute(
            select(Document.id, Document.filename, Document.extracted_text)
            .where(Document.case_id == cid)
            .order_by(Document.created_at.asc())
        )
    ).all()

    sources: dict[str, Source] = {}
    # The case's own details (court, case number, title, type): what composed tables and headers cite.
    case_sid = f"case:{cid}"
    sources[case_sid] = Source(
        id=case_sid, short="C1", kind="case", label=f"Case details ({case.case_number})",
        text=f"{case.case_number} | {case.title} | {case.court} | {case.case_type}",
    )
    for i, f in enumerate(fact_rows, start=1):
        sid = str(f.id)
        sources[sid] = Source(
            id=sid, short=f"F{i}", kind="fact", label=f.statement[:90], text=f.statement,
            verified=True, category=f.category.value if f.category else None,
            extra={"source_segment_id": f.source_segment_id},
        )
    for i, h in enumerate(hearing_rows, start=1):
        sid = f"h:{h.id}"
        bits = [f"Hearing on {h.hearing_date.isoformat()} ({h.status.value if h.status else ''})"]
        if h.orders_passed:
            bits.append(f"orders: {h.orders_passed}")
        if h.court_directions:
            bits.append("directions: " + "; ".join(str(x) for x in h.court_directions))
        if h.next_hearing_date:
            bits.append(f"next date: {h.next_hearing_date.isoformat()}")
        sources[sid] = Source(id=sid, short=f"H{i}", kind="hearing", label=bits[0], text=" | ".join(bits))
    doc_pairs: list[tuple[str, str]] = []
    for i, (d_id, d_name, d_text) in enumerate(doc_rows, start=1):
        sid = f"d:{d_id}"
        doc_pairs.append((str(d_id), d_name))
        txt = d_text or ""
        if txt.startswith("[OCR Extracted Scan") or txt.startswith("Uploaded PDF document"):
            txt = ""  # placeholder text synthesised by the uploader is not content
        sources[sid] = Source(id=sid, short=f"D{i}", kind="document", label=d_name, text=f"{d_name}\n{txt[:6000]}")
    if summary_id:
        sources[summary_id] = Source(id=summary_id, short="S1", kind="summary", label="Confirmed case summary", text=summary_text or "")
    for i, t in enumerate(timeline_rows, start=1):
        sid = f"t:{t.id}"
        sources[sid] = Source(id=sid, short=f"T{i}", kind="timeline", label=t.date_text, text=f"{t.date_text}: {t.description}")

    # Parties: the confirmed record first, then party facts, then the case title.
    parties: list[PartyInfo] = []
    seen: set[str] = set()
    raw: list[tuple[str, str, str, str]] = []
    for b in ([brief] if brief is not None else briefs[:1]):
        for s in (b.parties or []):
            p = parse_party_string(str(s))
            if p:
                raw.append(p)
    raw += _parties_from_facts([s for s in sources.values() if s.kind == "fact"])
    if not raw:
        a_role, b_role = default_roles(case.case_type)
        for nm, side in _split_title(case.title):
            raw.append((nm, a_role if side == "A" else b_role, side, ""))
    client_name = case.client.name if case.client else "Client"
    for name, role, side, desc in raw:
        key = re.sub(r"\W+", "", name.lower())
        if key in seen:
            continue
        seen.add(key)
        parties.append(PartyInfo(name=name, role=role, side=side, is_client=_same_person(name, client_name), descriptor=desc))
    if parties and not any(p.is_client for p in parties):
        # Fall back to the side-A party when the client's name does not appear in the record.
        for p in parties:
            if p.side == "A":
                p.is_client = True
                break

    lead = next((pp for pp in case.participants if pp.role == "lead_advocate" and pp.user), None)
    advocate_name = lead.user.full_name if lead else getattr(user, "full_name", "Advocate")

    snapshot = (brief.structured_snapshot or {}).get("snapshot") if brief is not None and brief.structured_snapshot else None
    nh = case.next_hearing_date
    return CaseRecord(
        case_id=str(cid),
        case_number=case.case_number,
        title=case.title,
        court=case.court,
        judge=case.judge,
        case_type=case.case_type,
        language=case.language or "en",
        next_hearing=nh,
        client_name=client_name,
        client_address=case.client.address if case.client else None,
        client_language=(case.client.language if case.client else None) or "en",
        advocate_name=advocate_name,
        drafted_by=getattr(user, "full_name", advocate_name),
        place=derive_place(case.court),
        year=datetime.now(timezone.utc).year,
        parties=parties,
        sources=sources,
        summary=summary_text,
        summary_id=summary_id,
        snapshot_text=_snapshot_text(snapshot) if snapshot else "",
        brief_id=str(brief.id) if brief is not None else None,
        document_names=doc_pairs,
        timeline=[{"date_text": t.date_text, "event_date": t.event_date.isoformat() if t.event_date else None, "description": t.description, "id": f"t:{t.id}"} for t in timeline_rows],
        extra_text=custom_instructions or "",
        suggested_tasks=[str(x) for x in (brief.suggested_tasks or [])] if brief is not None else [],
        missing_documents=[str(x) for x in (brief.missing_documents or [])] if brief is not None else [],
        missing_information=[str(x) for x in (brief.missing_information or [])] if brief is not None else [],
        follow_up_questions=[str(x) for x in (brief.follow_up_questions or [])] if brief is not None else [],
    )


def source_map_for(record: CaseRecord, ids: set[str]) -> dict[str, dict]:
    """The {id: {kind,label,text,verified}} map the editor shows in citation popovers."""
    out: dict[str, dict] = {}
    for sid in ids:
        s = record.sources.get(sid)
        if s is None:
            continue
        out[sid] = {
            "kind": s.kind,
            "label": s.label,
            "text": s.text if s.kind != "document" else s.label,
            "verified": s.verified,
            "short": s.short,
        }
    return out
