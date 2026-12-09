"""
Insights for one matter: what stands out in the records, next steps tied to dates, and what the advocate's other
matters can teach.

Grounding rules
- Everything is built from ONE case's records (`retrieval.build_passages` reads the source tables for that case only).
  Records meant for the senior advocate alone (draft handovers) never enter the ledger, so one cached analysis is safe
  to show to every role; what each role may SEE is decided in `present()`.
- A citation is a real record of this case plus a quote that really appears in it (`grounding.verify_quote`).
  Anything the checks cannot back with a record is dropped, never shown.
- The rule-based checks run in every mode (Demo included). In Demo Mode the writer step returns nothing; with the
  cloud or this computer's engine one extra call adds observations, each validated like the rules' own.
- Never a prediction of the outcome and never legal advice: points are phrased as things to prepare for or confirm.

Related matters are scored deterministically (case type, sections cited, court, judge, opposing party, issue words) over
the matters the user is a participant on, so they work in every mode.
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import (
    Brief, Case, CaseFact, CaseInsight, CaseParticipant, Consultation, Hearing, HearingStatus, Task, TaskStatus, TimelineEvent,
    TranscriptSegment, VerificationStatus,
)
from services import ai_gateway as gateway
from services import grounding, retrieval
from services.permissions import role_value, roles_with

logger = logging.getLogger("casesaathi.insights")

AI_LABEL = "AI-assisted · Advocate to verify"
SEVERITY_ORDER = {"important": 0, "attention": 1, "info": 2}
_AGREES = re.compile(r"\b(consisten|no (real )?(discrepan|conflict|contradict)|matches|agree[sd]?|good)\b", re.I)
_PREDICTION = re.compile(r"\b(will (win|lose|succeed|fail)|likely to (win|lose|succeed|fail)|you should (settle|accept|reject)|guarantee[sd]?|I (advise|recommend))\b", re.I)
_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
STEP_KINDS_FOR_PARALEGAL = {"document", "task", "filing", "client"}


def short_date(d: Optional[date]) -> str:
    return f"{d.day} {_MONTH_ABBR[d.month - 1]}" + (f" {d.year}" if d.year != date.today().year else "") if d else ""


def mode_name() -> str:
    if not gateway.ai_live():
        return "demo"
    return "local" if settings.local_only else "cloud"


def permissions_for(role: str) -> dict[str, bool]:
    adv = role in ("senior_advocate", "junior_advocate")
    return {"analysis": adv, "steps": True, "related": adv, "research": role in roles_with("research_web")}


# ═══════════════════════════════════════════════════════════════════
#  1. The ledger: this case's records, each citable
# ═══════════════════════════════════════════════════════════════════

@dataclass
class Rec:
    type: str  # transcript | document | fact | hearing | task | timeline | summary | case
    id: str
    label: str
    location: str
    text: str
    page: Optional[int] = None
    speaker: Optional[str] = None
    record_date: Optional[str] = None
    segment_id: Optional[str] = None
    ref: str = ""


_ID_FIELD = {"transcript": "consultation_id", "document": "document_id", "fact": "fact_id", "hearing": "hearing_id", "task": "task_id"}


async def build_ledger(session: AsyncSession, case_id: uuid.UUID) -> list[Rec]:
    specs = await retrieval.build_passages(session, case_id)
    rows = (await session.execute(
        select(TranscriptSegment.id, TranscriptSegment.source_segment_id)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id).where(Consultation.case_id == case_id)
    )).all()
    seg_ids = {str(i): s for i, s in rows}
    out: list[Rec] = []
    for sp in specs:
        if sp.audience != "all":
            continue  # senior-only records never enter an analysis that other roles can read
        seg = seg_ids.get(sp.source_key.split(":", 1)[1]) if sp.source_type == "transcript" and sp.source_key.startswith("seg:") else None
        out.append(Rec(sp.source_type, str(sp.source_id), sp.source_label, sp.location, sp.text, sp.page, sp.speaker,
                       sp.record_date.isoformat() if sp.record_date else None, seg, ref=f"R{len(out) + 1}"))
    return out


def quote_for(rec: Rec, pattern: str, max_len: int = 280) -> Optional[str]:
    """The sentence or line of the record that matches `pattern`, verbatim."""
    rx = re.compile(pattern, re.I)
    for line in re.split(r"(?<=[.!?।])\s+|\n", rec.text):
        if rx.search(line) and len(line.strip()) >= 3:
            return line.strip()[:max_len]
    return None


def find(ledger: list[Rec], pattern: str, types: Optional[set[str]] = None, speaker: Optional[str] = None) -> list[tuple[Rec, str]]:
    hits = []
    for r in ledger:
        if types and r.type not in types:
            continue
        if speaker and (r.speaker or "").lower() != speaker.lower():
            continue
        q = quote_for(r, pattern)
        if q:
            hits.append((r, q))
    return hits


def cite(rec: Rec, quote: str, marker: int = 1) -> Optional[dict[str, Any]]:
    """A citation for `quote` in `rec`; None unless the quote really appears in that record."""
    if rec.type in grounding.SYNTHETIC_LABEL_TYPES:
        quote = grounding.strip_labels(quote)  # "Court direction: ..." is a field label added when the record was indexed
    if not quote or not grounding.verify_quote(quote, rec.text):
        return None
    c: dict[str, Any] = {
        "marker": marker, "source_type": rec.type, "source_label": rec.label, "location": rec.location or rec.label, "quote": quote,
        "source_id": rec.id, "page": rec.page, "speaker": rec.speaker, "record_date": rec.record_date,
    }
    if rec.type in _ID_FIELD:
        c[_ID_FIELD[rec.type]] = rec.id
    if rec.segment_id:
        c["segment_id"] = rec.segment_id
    return c


def cites(pairs: list[tuple[Rec, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for rec, quote in pairs:
        if (rec.id, quote) in seen:
            continue
        c = cite(rec, quote, len(out) + 1)
        if c:
            seen.add((rec.id, quote))
            out.append(c)
    return out


def _sid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:10]


def obs(kind: str, title: str, detail: str, severity: str, pairs: list[tuple[Rec, str]], origin: str = "rules") -> dict[str, Any]:
    return {"id": _sid(kind, title), "kind": kind, "title": title, "detail": detail, "severity": severity, "citations": cites(pairs), "origin": origin}


def rec_item(title: str, reason: str, kind: str, priority: str, pairs: list[tuple[Rec, str]], due: Optional[date] = None,
             due_label: Optional[str] = None, task_id: Optional[str] = None) -> dict[str, Any]:
    return {"id": _sid("rec", title), "title": title, "reason": reason, "due_date": due.isoformat() if due else None, "due_label": due_label,
            "priority": priority, "kind": kind, "task_id": task_id, "sources": cites(pairs)}


# ═══════════════════════════════════════════════════════════════════
#  2. Rule-based checks (every mode)
# ═══════════════════════════════════════════════════════════════════

_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "fifteen": 15, "thirty": 30}
_WITHIN = re.compile(r"within\s+(\d+|%s)\s+(day|week|month)s?" % "|".join(_NUM_WORDS), re.I)
_STOP = {"the", "and", "for", "with", "from", "that", "this", "have", "will", "their", "client", "case", "file", "copy", "certified", "government", "approved", "pay", "collect", "obtain", "arrange", "prepare", "submit", "produce", "issue", "party", "parties", "both", "plaintiff", "defendant", "notice", "court"}


def stems(text: str) -> set[str]:
    out = set(re.findall(r"\d+/\d+", text.lower()))
    for w in re.findall(r"[a-z]{4,}", text.lower()):
        if w not in _STOP:
            out.add(w[:6])
    return out


def _delta(n: str, unit: str) -> timedelta:
    k = int(n) if n.isdigit() else _NUM_WORDS[n.lower()]
    return timedelta(days=k * {"day": 1, "week": 7, "month": 30}[unit.lower()])


@dataclass
class CaseData:
    case: Case
    ledger: list[Rec]
    hearings: list[Hearing]
    tasks: list[Task]
    events: list[TimelineEvent]
    brief: Optional[Brief]
    facts: list[CaseFact]
    docs: list[Rec]
    today: date

    def of(self, type_: str, id_: Any) -> Optional[Rec]:
        return next((r for r in self.ledger if r.type == type_ and r.id == str(id_)), None)

    @property
    def next_date(self) -> Optional[date]:
        c = self.case.next_hearing_date
        if c and c >= self.today:
            return c
        up = sorted(h.hearing_date for h in self.hearings if h.hearing_date >= self.today and h.status == HearingStatus.SCHEDULED)
        return up[0] if up else None

    @property
    def done_tasks(self) -> list[Task]:
        return [t for t in self.tasks if t.status == TaskStatus.COMPLETED]


async def load(session: AsyncSession, case_id: uuid.UUID, today: Optional[date] = None) -> CaseData:
    case = (await session.execute(select(Case).where(Case.id == case_id))).scalar_one()
    ledger = await build_ledger(session, case_id)
    hearings = list((await session.execute(select(Hearing).where(Hearing.case_id == case_id).order_by(Hearing.hearing_date))).scalars())
    tasks = list((await session.execute(select(Task).where(Task.case_id == case_id))).scalars())
    events = list((await session.execute(select(TimelineEvent).where(TimelineEvent.case_id == case_id, TimelineEvent.source_type != "candidate")
                                         .order_by(TimelineEvent.event_date.asc().nullslast()))).scalars())
    brief = (await session.execute(select(Brief).where(Brief.case_id == case_id, Brief.summary_status == "confirmed").order_by(Brief.created_at.desc()))).scalars().first()
    facts = list((await session.execute(select(CaseFact).where(CaseFact.case_id == case_id, CaseFact.verification_status != VerificationStatus.REJECTED))).scalars())
    docs = [r for r in ledger if r.type == "document"]
    return CaseData(case, ledger, hearings, tasks, events, brief, facts, docs, today or date.today())


def fingerprint(d: CaseData) -> str:
    h = hashlib.sha256()
    for r in sorted(d.ledger, key=lambda r: (r.type, r.id, r.text)):
        h.update(f"{r.type}|{r.id}|{r.text}\n".encode())
    for t in sorted(d.tasks, key=lambda t: str(t.id)):
        h.update(f"task|{t.id}|{t.status}|{t.due_date}|{t.title}\n".encode())
    for f in sorted(d.facts, key=lambda f: str(f.id)):
        h.update(f"fact|{f.id}|{f.verification_status}\n".encode())
    h.update(f"{d.case.next_hearing_date}|{d.case.status}".encode())
    return h.hexdigest()


def _hearing_rec(d: CaseData, h: Hearing) -> Optional[Rec]:
    return d.of("hearing", h.id)


def check_court_directions(d: CaseData, observations: list, recs: list) -> None:
    """Directions with a deadline that passed or that no task tracks; dates in tasks that fall outside the court's window."""
    for h in d.hearings:
        hr = _hearing_rec(d, h)
        if hr is None or h.hearing_date > d.today:
            continue
        for text in h.court_directions or []:
            line = f"Court direction: {text}"
            pair = (hr, line)
            m = _WITHIN.search(text)
            due = h.hearing_date + _delta(m.group(1), m.group(2)) if m else None
            mine = stems(text)
            match = next((t for t in d.tasks if len(stems(t.title) & mine) >= 1), None)
            done = match is not None and match.status == TaskStatus.COMPLETED
            if done:
                continue
            when = short_date(h.hearing_date)
            if due and due < d.today and match is None:
                observations.append(obs("gap", "A court direction has no task and its time has passed",
                    f"On {when} the court directed: \"{text}\". That window closed around {short_date(due)}, and no task in this case tracks it. "
                    "Check whether it was done outside the app or still needs doing, and whether an extension is needed.", "important", [pair]))
                recs.append(rec_item(f"Confirm the status of: {text[:90]}", f"The court's window ended around {short_date(due)} and no task tracks it.",
                                     "filing", "high", [pair], due=d.today, due_label="Now"))
            elif due and match is not None and match.due_date and match.due_date > due:
                tr = d.of("task", match.id)
                observations.append(obs("inconsistency", "A task is dated after the court's deadline",
                    f"The order of {when} gave until about {short_date(due)} (\"{text}\"), but the task \"{match.title}\" is due on {short_date(match.due_date)}. "
                    "Check which date holds.", "important" if due < d.today else "attention",
                    [pair] + ([(tr, f"Task: {match.title}")] if tr else [])))
            elif due is None and match is None and d.next_date:
                recs.append(rec_item(f"Before the hearing on {short_date(d.next_date)}: {text[:100]}", f"The court directed this on {when}; no task tracks it yet.",
                                     "preparation", "medium", [pair], due=d.next_date - timedelta(days=1), due_label=f"Before the hearing on {short_date(d.next_date)}"))


def check_missing_documents(d: CaseData, observations: list, recs: list) -> None:
    if not d.brief or not d.brief.missing_documents:
        return
    collected = {str(c.get("item", "")).casefold() for c in ((d.brief.structured_snapshot or {}).get("documents_collected") or []) if isinstance(c, dict)}
    all_hearing = [r for r in d.ledger if r.type == "hearing"]
    names: list[str] = []
    all_pairs: list[tuple[Rec, str]] = []
    asked_names: list[str] = []
    for doc in d.brief.missing_documents:
        name = str(doc).strip()
        if not name or name.casefold() in collected or any(len(stems(name) & stems(r.label)) >= 2 for r in d.docs):
            continue
        names.append(name)
        open_item = next((r for r in d.ledger if r.type == "summary" and r.label == "Open items" and name[:30].casefold() in r.text.casefold()), None)
        pairs: list[tuple[Rec, str]] = [(open_item, quote_for(open_item, re.escape(name[:20])) or "")] if open_item else []
        asked = None
        mine = stems(name)
        for r in all_hearing:
            for line in re.split(r"\n", r.text):
                common = mine & stems(line)
                if len(common) >= 2 or any("/" in x for x in common):
                    asked = (r, line.strip()[:280])
                    break
            if asked:
                break
        if asked:
            pairs.append(asked)
            asked_names.append(name)
        all_pairs += pairs
        due_hearing = bool(asked and d.next_date)
        recs.append(rec_item(f"Collect: {name[:100]}", "Still missing from the file" + (", and the court has asked for it" if asked else "") + ".",
                             "document", "high" if due_hearing else "medium", pairs,
                             due=(d.next_date - timedelta(days=1)) if due_hearing else None,
                             due_label=f"Before the hearing on {short_date(d.next_date)}" if due_hearing else None))
    if not names:
        return
    listing = "; ".join(n[:70] for n in names[:4])
    detail = f"Raised in the consultation as still to be collected: {listing}."
    if asked_names:
        detail += f" The court's papers point to {len(asked_names)} of them" + (f", and the next hearing is on {short_date(d.next_date)}." if d.next_date else ".")
    observations.append(obs("gap", f"{len(names)} {'paper is' if len(names) == 1 else 'papers are'} still missing from the file", detail,
                            "important" if asked_names and d.next_date else "attention", all_pairs[:4]))


_DOC_WORDS = [("7/12", r"7/12"), ("sale deed", r"sale deed"), ("FIR", r"\bFIR\b"), ("panchnama", r"panchnama"), ("legal notice", r"legal notice"),
              ("lease agreement", r"lease (deed|agreement)|agreement"), ("salary slips", r"salary slips?"), ("bank statements", r"bank statements?"),
              ("marriage certificate", r"marriage certificate")]
_HAVE = r"(?:I have|we have|have a copy|a copy of|we received|I received|received|we got|I got)"


def check_documents_mentioned(d: CaseData, observations: list, recs: list) -> None:
    """The client says a paper exists or was received, but no such file has been uploaded."""
    heads = [(r.label + " " + r.text[:160]).lower() for r in d.docs]
    for word, rx in _DOC_WORDS:
        pairs = find(d.ledger, rf"{_HAVE}\b[^.]{{0,70}}({rx})", {"transcript"}, speaker="Client")
        if not pairs or any(re.search(rx, h, re.I) for h in heads):
            continue
        # a missing-document check above already covers papers the case file lists as still to collect
        if d.brief and any(word.lower() in str(m).lower() for m in (d.brief.missing_documents or [])):
            continue
        rec, quote = pairs[0]
        observations.append(obs("gap", f"The client has the {word}, but it is not in the file",
            f"In the consultation the client says they have or received the {word}. No uploaded document is named or headed as one. "
            "Ask for a copy so it can be uploaded and cited.", "attention", [(rec, quote)]))
        recs.append(rec_item(f"Get a copy of the {word} from the client and upload it", "The client mentioned it in the consultation; it is not in the Documents yet.",
                             "document", "medium", [(rec, quote)]))


def check_unverified(d: CaseData, observations: list) -> None:
    pending = [f for f in d.facts if f.verification_status == VerificationStatus.UNVERIFIED and f.category.value in ("fact", "claim", "evidence", "opposing_claim")]
    if not pending:
        return
    pairs: list[tuple[Rec, str]] = []
    unsourced: list[CaseFact] = []
    for f in pending:
        seg = next((r for r in d.ledger if r.type == "transcript" and r.segment_id == f.source_segment_id and r.id == str(f.consultation_id)), None) if f.source_segment_id else None
        if seg:
            pairs.append((seg, seg.text[:260]))
        else:
            unsourced.append(f)
    sample = "; ".join(f.statement[:70] for f in pending[:3])
    observations.append(obs("gap", f"{len(pending)} {'point rests' if len(pending) == 1 else 'points rest'} on statements not yet verified",
        f"These are still only the client's account until an advocate verifies them: {sample}. Anything drafted or argued from them should wait for verification.",
        "attention", pairs[:3]))
    for f in unsourced[:2]:
        observations.append(obs("question", "A point has no source in any consultation",
            f"\"{f.statement[:160]}\" is in the facts but was not found in what the client said. Confirm it with the client before relying on it.", "attention", []))


def check_timeline_gaps(d: CaseData, observations: list) -> None:
    if re.search(r"matrimon|divorce|custody|maintenance", d.case.case_type or "", re.I):
        return
    dated = [e for e in d.events if e.event_date]
    for prev, nxt in zip(dated[1:], dated[2:]):  # the first step is the starting point (title, lease, marriage): not a delay
        months = (nxt.event_date.year - prev.event_date.year) * 12 + nxt.event_date.month - prev.event_date.month
        if months < 24:
            continue
        a, b = d.of("timeline", prev.id), d.of("timeline", nxt.id)
        pairs = [(r, quote_for(r, r"Event:") or "") for r in (a, b) if r]
        observations.append(obs("gap", f"No recorded step for about {months // 12} years {months % 12} months",
            f"Between \"{prev.description[:80]}\" ({prev.date_text}) and \"{nxt.description[:80]}\" ({nxt.date_text}) nothing is recorded. "
            "The other side may ask why action was not taken sooner. Be ready to explain the interval, or record what happened in it.",
            "attention", pairs))
        break


def check_rent_arrears(d: CaseData, observations: list) -> None:
    """A rent claim whose stated start year, number of months and total do not agree."""
    since = find(d.ledger, r"(?:since|from)\s+(20\d\d)[^.]*(?:rent|pa(?:y|id))|(?:rent|pa(?:y|id))[^.]*(?:since|from)\s+(20\d\d)", {"transcript", "document", "summary"}, speaker=None)
    months = find(d.ledger, r"(?:last|past)\s+(\d{1,3})\s+months", {"transcript", "document", "summary"})
    if not since or not months:
        return
    sr, sq = since[0]
    mr, mq = months[0]
    start_year = int(re.search(r"20\d\d", sq).group(0))
    n = int(re.search(r"(\d{1,3})\s+months", mq).group(1))
    ref = d.today
    if mr.record_date:
        ref = date.fromisoformat(mr.record_date)
    implied = date(ref.year, ref.month, 1) - timedelta(days=30 * n)
    if implied.year > start_year:
        observations.append(obs("inconsistency", "The rent start date and the number of months do not agree",
            f"The client says rent has been unpaid since {start_year}, and also for \"the last {n} months\". Counting back {n} months from {short_date(ref)} gives about "
            f"{_MONTH_ABBR[implied.month - 1]} {implied.year}. Confirm which is right before the arrears figure is put in a notice or plaint.", "important", [(sr, sq), (mr, mq)]))


_PLAYBOOKS: list[tuple[str, list[tuple[str, str, str]]]] = [
    (r"encroach|injunction|boundary|plot", [
        ("The exact boundary and area", "The other side may dispute the boundary, the survey number or the area said to be occupied. The figure so far rests on the client's account and the panchnama; a government-approved surveyor's or Court Commissioner's measurement would settle it.", r"sq\.? ?ft|square feet|survey no|7/12"),
        ("How long, and why not earlier", "Expect questions on how long the other side has been in occupation and when the client first objected. Keep the dates of the first complaint, the FIR and the panchnama together.", r"encroach|broke|demolish|shed|boundary wall"),
        ("Title papers", "Be ready with the registered sale deed and the current revenue extract (7/12). A gap between the two is something the other side may raise.", r"sale deed|7/12"),
    ]),
    (r"lease|tenan|rent|evict", [
        ("Validity and service of the notice", "The other side may challenge whether the notice under Section 106 of the Transfer of Property Act was valid and properly served. Keep proof of dispatch and delivery.", r"section 106|legal notice|notice"),
        ("The arrears figure", "Expect the arrears to be questioned line by line. Keep the rent ledger and bank statements together.", r"rent|lakh|outstanding"),
        ("Proof of the sub-letting", "An allegation of unauthorised sub-letting will need photographs, a witness and the sub-tenant's details.", r"sublease|sublet|subleased"),
    ]),
    (r"matrimon|divorce|custody|maintenance", [
        ("Income and maintenance", "The husband has stated his own income and offered an amount; the claim will be compared with that. Keep proof of the client's expenses and of his actual means.", r"salary|maintenance|per month"),
        ("Specifics of the cruelty allegation", "The allegations are denied in the reply. Expect questions about dates, incidents and witnesses.", r"cruelty|dowry|abuse"),
        ("Why the client left the home", "The reply says the client left voluntarily. Be ready to explain the circumstances and the date.", r"left|moved"),
    ]),
]


def playbook_points(d: CaseData, observations: list) -> None:
    text = f"{d.case.case_type} {d.case.title}"
    for trigger, points in _PLAYBOOKS:
        if not re.search(trigger, text, re.I):
            continue
        for title, detail, anchor in points[:2]:
            hits = find(d.ledger, anchor, {"transcript", "document", "hearing", "summary", "fact", "timeline"})
            if hits:
                observations.append(obs("prepare", f"Be ready for: {title.lower()}" if not title.lower().startswith(("how", "why")) else f"Be ready for: {title.lower()}", detail, "attention", hits[:2]))
        break


def check_overdue_and_upcoming_tasks(d: CaseData, observations: list, recs: list) -> None:
    open_tasks = [t for t in d.tasks if t.status != TaskStatus.COMPLETED]
    for t in sorted(open_tasks, key=lambda t: t.due_date or date.max):
        tr = d.of("task", t.id)
        pairs = [(tr, quote_for(tr, r"^Task:") or "")] if tr else []
        if t.due_date and t.due_date < d.today:
            days = (d.today - t.due_date).days
            observations.append(obs("gap", f"Overdue: {t.title[:90]}",
                f"This was due on {short_date(t.due_date)} ({days} day{'s' if days != 1 else ''} ago) and is still {t.status.value.replace('_', ' ')}." +
                (f" The next hearing is on {short_date(d.next_date)}." if d.next_date else ""), "important" if (t.priority.value == "high") else "attention", pairs))
            recs.append(rec_item(f"Finish: {t.title[:100]}", f"Due {short_date(t.due_date)}; already overdue.", "task", "high", pairs, due=d.today, due_label="Now", task_id=str(t.id)))
        elif t.due_date and (not d.next_date or t.due_date <= d.next_date):
            recs.append(rec_item(f"By {short_date(t.due_date)}: {t.title[:100]}", "Falls before the next hearing." if d.next_date else "A task on this matter.", "task",
                                 "high" if t.priority.value == "high" else "medium", pairs, due=t.due_date, due_label=f"By {short_date(t.due_date)}", task_id=str(t.id)))


def hearing_prep(d: CaseData, recs: list) -> None:
    if not d.next_date:
        return
    h = next((h for h in d.hearings if h.hearing_date == d.next_date and h.notes), None)
    hr = _hearing_rec(d, h) if h else None
    if h and hr and (d.next_date - d.today).days <= 45:
        pair = (hr, f"Notes: {h.notes}")
        recs.append(rec_item(f"Get ready for the hearing on {short_date(d.next_date)}", h.notes.strip(), "preparation", "high", [pair],
                             due=d.next_date, due_label=f"On {short_date(d.next_date)}"))


def client_questions(d: CaseData, observations: list) -> None:
    for q in (d.brief.follow_up_questions or [])[:2] if d.brief else []:
        observations.append(obs("question", str(q).strip()[:160], "Raised when the consultation was summarised and not answered in the records yet.", "info", []))


def merge_recs(recs: list[dict]) -> list[dict]:
    """One next step per subject: steps that share two key words (or a document number) are merged, keeping every source."""
    out: list[dict] = []
    for r in recs:
        s = stems(r["title"])
        same = next((o for o in out if len(s & stems(o["title"])) >= 2 or (s & stems(o["title"])) & {x for x in s if "/" in x}), None)
        if same:
            have = {(c["source_id"], c["quote"]) for c in same["sources"]}
            same["sources"] += [dict(c, marker=len(same["sources"]) + i + 1) for i, c in enumerate(r["sources"]) if (c["source_id"], c["quote"]) not in have]
            if r["due_date"] and (not same["due_date"] or r["due_date"] < same["due_date"]):
                same["due_date"], same["due_label"] = r["due_date"], r["due_label"]
            if r["priority"] == "high":
                same["priority"] = "high"
            same["task_id"] = same["task_id"] or r["task_id"]
            continue
        out.append(r)
    prio = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda r: (r["due_date"] or "9999", prio[r["priority"]]))


# ═══════════════════════════════════════════════════════════════════
#  3. The writer step (cloud or this computer; nothing in Demo Mode)
# ═══════════════════════════════════════════════════════════════════

class _Ev(BaseModel):
    ref: str = Field(description="The record id exactly as shown, e.g. R7")
    quote: str = Field(description="Words copied exactly from that record")


class _Obs(BaseModel):
    kind: Literal["contradiction", "gap", "inconsistency", "prepare", "question"]
    title: str = Field(description="One line, plain words")
    detail: str = Field(description="Two sentences: what stands out and why it matters")
    severity: Literal["info", "attention", "important"]
    evidence: list[_Ev] = Field(default_factory=list)


class _Out(BaseModel):
    observations: list[_Obs] = Field(default_factory=list)


_SYSTEM = (
    "You assist an Indian advocate who is reading the records of ONE matter. Point out what an experienced advocate would notice between the lines: "
    "where the client's account does not match a document, missing papers, unexplained delays, dates or amounts that do not agree across records, "
    "points the other side is likely to raise (as 'points to prepare for') and questions to ask the client next. "
    "Use ONLY the numbered records. Every observation must cite at least one record with words copied exactly. Never predict the outcome and never give legal advice. "
    "Report a contradiction only when two records really disagree; if they agree, say nothing. Do not repeat the points already found. At most 3 observations, each short, in plain words, without record ids in the text."
)


async def writer_observations(d: CaseData, found: list[dict]) -> list[dict]:
    if not gateway.ai_live():
        return []
    by_ref = {r.ref: r for r in d.ledger}
    lines, size = [], 0
    for r in d.ledger:
        if r.type in ("task", "case"):
            continue
        row = f"[{r.ref}] ({r.type}: {r.label}{' · ' + r.location if r.location else ''}) {r.text[:420]}"
        if size + len(row) > 7500:
            break
        lines.append(row)
        size += len(row)
    prompt = (f"Matter: {d.case.title} · {d.case.case_type}\nToday: {d.today.isoformat()}\n\nAlready found (do not repeat):\n- "
              + "\n- ".join(o["title"] for o in found[:10]) + "\n\nRecords:\n" + "\n".join(lines))
    res = await gateway.generate_json("summary", prompt=prompt, schema=_Out, system=_SYSTEM, timeout_s=60, mock=lambda: _Out())
    if not res.ok or res.data is None:
        logger.info("insights writer step skipped: %s", res.error)
        return []
    out: list[dict] = []
    for o in res.data.observations[:6]:
        text = f"{o.title} {o.detail}"
        if _PREDICTION.search(text) or grounding.find_banned_wording(text):
            continue
        pairs = []
        for ev in o.evidence:
            rec = by_ref.get(ev.ref.strip().strip("[]"))
            if rec and grounding.verify_quote(ev.quote, rec.text):
                pairs.append((rec, ev.quote.strip()))
        scrub = lambda t: re.sub(r"\s*\(?\b[Rr]\d{1,3}\b\)?", "", t).replace("  ", " ").strip()
        title, detail = scrub(o.title)[:140], scrub(o.detail)[:600]
        if _AGREES.search(detail) or not title or not detail:
            continue  # "the two records are consistent" is not something that stands out
        item = obs(o.kind, title, detail, "attention" if o.severity == "important" else o.severity, pairs, origin="writer")
        distinct = {(c["source_type"], c["source_id"]) for c in item["citations"]}
        if not item["citations"] or (o.kind in ("contradiction", "inconsistency") and len(distinct) < 2):
            continue  # nothing the records cannot back; a mismatch needs two records
        if o.kind in ("contradiction", "inconsistency"):
            figures = [frozenset(re.findall(r"\d[\d,./]*", c["quote"])) for c in item["citations"]]
            if len(set(figures)) < 2:
                continue  # the records show the same figures: nothing disagrees
        mine = stems(f"{title} {detail}")
        if any((mine & stems(f"{x['title']} {x['detail']}")) & {t for t in mine if "/" in t} or len(mine & stems(f"{x['title']} {x['detail']}")) >= 5 for x in found):
            continue  # already covered by a check above
        out.append(item)
        if len(out) >= 3:
            break
    return out


# ═══════════════════════════════════════════════════════════════════
#  4. Analysis: build, cache, present
# ═══════════════════════════════════════════════════════════════════

def _summary_line(observations: list, recs: list) -> str:
    imp = sum(1 for o in observations if o["severity"] == "important")
    if not observations and not recs:
        return "Nothing stands out in the records right now."
    return (f"{len(observations)} point{'s' if len(observations) != 1 else ''} stand out" + (f", {imp} of them important" if imp else "") +
            f"; {len(recs)} next step{'s' if len(recs) != 1 else ''} suggested.")


async def build_analysis(session: AsyncSession, case_id: uuid.UUID, today: Optional[date] = None) -> tuple[dict[str, Any], str]:
    d = await load(session, case_id, today)
    observations: list[dict] = []
    recs: list[dict] = []
    check_court_directions(d, observations, recs)
    check_missing_documents(d, observations, recs)
    check_documents_mentioned(d, observations, recs)
    check_rent_arrears(d, observations)
    check_timeline_gaps(d, observations)
    check_unverified(d, observations)
    check_overdue_and_upcoming_tasks(d, observations, recs)
    playbook_points(d, observations)
    client_questions(d, observations)
    hearing_prep(d, recs)
    observations += await writer_observations(d, observations)
    # one item per subject, most important first
    seen: set[str] = set()
    unique = []
    for o in observations:
        if o["id"] in seen:
            continue
        seen.add(o["id"])
        unique.append(o)
    unique.sort(key=lambda o: SEVERITY_ORDER[o["severity"]])
    recs = merge_recs(recs)
    payload = {"summary": _summary_line(unique, recs), "observations": unique, "recommendations": recs, "sample": mode_name() == "demo"}
    return payload, fingerprint(d)


async def _row(session: AsyncSession, case_id: uuid.UUID, kind: str, key: str) -> Optional[CaseInsight]:
    return (await session.execute(select(CaseInsight).where(CaseInsight.case_id == case_id, CaseInsight.kind == kind, CaseInsight.key == key))).scalar_one_or_none()


async def save(session: AsyncSession, case_id: uuid.UUID, kind: str, key: str, payload: dict, fp: Optional[str], user_id: Optional[uuid.UUID]) -> CaseInsight:
    row = await _row(session, case_id, kind, key)
    now = datetime.now(timezone.utc)
    if row is None:
        row = CaseInsight(case_id=case_id, kind=kind, key=key, payload=payload, fingerprint=fp, mode=mode_name(), created_by=user_id, created_at=now, updated_at=now)
        session.add(row)
    else:
        row.payload, row.fingerprint, row.mode, row.created_by, row.updated_at = payload, fp, mode_name(), user_id, now
    await session.flush()
    return row


def present(payload: Optional[dict], role: str, case_id: uuid.UUID, generated_at: Optional[datetime], stale: bool) -> dict[str, Any]:
    """What `role` may see. A paralegal sees practical next steps only; advocates see everything."""
    perms = permissions_for(role)
    payload = payload or {}
    recs = payload.get("recommendations", [])
    if not perms["analysis"]:
        recs = [r for r in recs if r["kind"] in STEP_KINDS_FOR_PARALEGAL]
    out_recs = [{k: v for k, v in r.items()} for r in recs]
    observations = [{k: v for k, v in o.items() if k != "origin"} for o in payload.get("observations", [])] if perms["analysis"] else []
    return {
        "case_id": str(case_id), "generated_at": generated_at.isoformat() if generated_at else None, "stale": stale and generated_at is not None,
        "sample": bool(payload.get("sample")), "summary": payload.get("summary", "") if perms["analysis"] else "",
        "observations": observations, "recommendations": out_recs, "permissions": perms, "ai_label": AI_LABEL, "mode": mode_name(),
    }


async def cached_analysis(session: AsyncSession, case_id: uuid.UUID, role: str) -> dict[str, Any]:
    row = await _row(session, case_id, "analysis", "default")
    if row is None:
        return present(None, role, case_id, None, False)
    d = await load(session, case_id)
    return present(row.payload, role, case_id, row.updated_at or row.created_at, row.fingerprint != fingerprint(d))


async def prepare_analysis(session: AsyncSession, case_id: uuid.UUID, user: Any) -> dict[str, Any]:
    payload, fp = await build_analysis(session, case_id)
    row = await save(session, case_id, "analysis", "default", payload, fp, user.id)
    return present(payload, role_value(user), case_id, row.updated_at, False)


# ═══════════════════════════════════════════════════════════════════
#  5. Related matters (deterministic, every mode)
# ═══════════════════════════════════════════════════════════════════

_TYPE_STOP = {"and", "the", "of", "civil", "criminal", "case", "matter", "vs", "&"}
_ISSUES = ["encroach", "injunction", "eviction", "sublease", "sublet", "maintenance", "custody", "divorce", "panchnama", "fir", "7/12", "survey", "stay", "status quo",
           "written statement", "mediation", "commissioner", "rent", "damages", "sale deed", "lease", "boundary", "legal notice", "tehsildar"]
_SECTION = re.compile(r"\b(?:section|sec\.?)\s*(\d+[A-Za-z]?)\b[^.\n]{0,45}?\b(TPA|Transfer of Property Act|BNSS|BNS|CrPC|IPC|CPC|Hindu Marriage Act|HMA)", re.I)
_ACT_NORM = {"transfer of property act": "TPA", "hindu marriage act": "HMA"}


def _type_tokens(case_type: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (case_type or "").lower()) if w not in _TYPE_STOP}


def _family(case_type: str) -> str:
    return re.split(r"\s+[—–-]\s+", case_type or "")[0].strip().lower()


def _opposing(title: str) -> str:
    m = re.search(r"\bvs?\.?\s+([^—–\-,]+)", title or "", re.I)
    return re.sub(r"[^a-z ]", "", m.group(1).lower()).strip() if m else ""


def _corpus(case: Case, ledger: list[Rec]) -> str:
    return " ".join([case.title or "", case.case_type or ""] + [r.text for r in ledger]).lower()


def _statutes(text: str) -> set[str]:
    out = set()
    for m in _SECTION.finditer(text):
        act = m.group(2).strip().lower()
        out.add(f"{m.group(1)} {_ACT_NORM.get(act, act.upper())}")
    return out


def _city(court: str) -> str:
    return re.sub(r"[^a-z]", "", (court or "").split(",")[0].split()[0].lower()) if court else ""


def score_pair(a: Case, a_text: str, b: Case, b_text: str) -> tuple[int, list[str], dict[str, Any]]:
    score, reasons, shared = 0, [], {}
    ta, tb = _type_tokens(a.case_type), _type_tokens(b.case_type)
    common = ta & tb
    if _family(a.case_type) == _family(b.case_type) and common:
        score += 2
    if common:
        score += 2 * min(len(common), 3)
        reasons.append("Same kind of matter" if len(common) >= 2 else "Related kind of matter")
        shared["case_type"] = sorted(common)
    sa, sb = _statutes(a_text), _statutes(b_text)
    if sa & sb:
        score += 3 * len(sa & sb)
        reasons.append("Both cite " + ", ".join(f"Section {s}" for s in sorted(sa & sb)))
    if _city(a.court) and _city(a.court) == _city(b.court):
        score += 2
        reasons.append("Same court station")
    if a.court and a.court == b.court:
        score += 1
    if a.judge and a.judge == b.judge:
        score += 3
        reasons.append(f"Same judge ({a.judge})")
    oa, ob = _opposing(a.title), _opposing(b.title)
    if oa and ob and (set(oa.split()) & set(ob.split())):
        score += 4
        reasons.append("Same opposing party")
    issues = [w for w in _ISSUES if w in a_text and w in b_text]
    if issues:
        score += min(len(issues), 5)
        reasons.append("Common issues: " + ", ".join(issues[:4]))
        shared["issues"] = issues
    return score, reasons, shared


_STEP_WORDS = re.compile(r"commissioner|survey|status quo|stay|injunction|mediation|written statement|affidavit|summons|notice|ledger|lease deed", re.I)


def _carry_over(other: Case, shared: dict, mine: CaseData) -> list[str]:
    out: list[str] = []
    for h in sorted(other.hearings, key=lambda h: h.hearing_date):
        if h.status != HearingStatus.COMPLETED:
            continue
        for line in [h.orders_passed or ""] + list(h.court_directions or []):
            if line and _STEP_WORDS.search(line) and len(out) < 3:
                out.append(f"On {short_date(h.hearing_date)} in that matter: {line.strip().rstrip('.')}. Consider whether the same step suits this matter.")
    mine_missing = " ".join(mine.brief.missing_documents or []).lower() if mine.brief else ""
    for dct in other.documents:
        key = next((w for w in ("panchnama", "sale deed", "lease", "7/12", "survey", "notice", "marriage", "affidavit") if w in dct.filename.lower()), None)
        if key and key in mine_missing and len(out) < 4:
            out.append(f"{dct.filename} was part of the file there; this matter is still collecting a similar paper.")
    if other.judge and mine.case.judge and other.judge == mine.case.judge:
        out.append(f"Same judge ({other.judge}): how that matter has been handled is useful background.")
    if not out and shared.get("issues"):
        out.append("Similar issues came up there (" + ", ".join(shared["issues"][:3]) + "); its papers and orders may be a useful reference.")
    return out[:4]


async def related_matters(session: AsyncSession, case_id: uuid.UUID, user: Any) -> dict[str, Any]:
    role = role_value(user)
    if not permissions_for(role)["related"]:
        return {"case_id": str(case_id), "matters": [], "allowed": False, "note": "Other matters are shown to advocates."}
    mine = await load(session, case_id)
    my_text = _corpus(mine.case, mine.ledger)
    others = (await session.execute(
        select(Case).join(CaseParticipant, CaseParticipant.case_id == Case.id)
        .where(CaseParticipant.user_id == user.id, Case.id != case_id, Case.deleted_at.is_(None))
    )).scalars().unique().all()
    scored = []
    for o in others:
        theirs = await build_ledger(session, o.id)
        s, reasons, shared = score_pair(mine.case, my_text, o, _corpus(o, theirs))
        if s >= 4 and reasons:
            scored.append((s, o, reasons, shared))
    scored.sort(key=lambda x: -x[0])
    matters = []
    for s, o, reasons, shared in scored[:5]:
        hearings = sorted(o.hearings, key=lambda h: h.hearing_date)
        done = [h for h in hearings if h.status != HearingStatus.SCHEDULED]
        filed = [dct.filename for dct in o.documents][:4] + [f"{g.title.split(' — ')[0]} ({g.status})" for g in o.generated_documents][:3]
        nxt = o.next_hearing_date
        matters.append({
            "case_id": str(o.id), "case_number": o.case_number, "title": o.title, "court": o.court, "case_type": o.case_type, "status": o.status.value,
            "client_name": o.client.name if o.client else "", "relevance": "high" if s >= 9 else "medium",
            "reasons": reasons,
            "what_happened": {
                "status_line": f"{o.status.value.capitalize()}; {len(done)} hearing{'s' if len(done) != 1 else ''} held" + (f", next on {short_date(nxt)}" if nxt else ""),
                "hearings": [{"date": h.hearing_date.isoformat(), "status": h.status.value, "outcome": (h.orders_passed or (h.court_directions or [""])[0] or h.notes or "")[:240]} for h in done[-3:]],
                "filed": filed, "next_hearing": nxt.isoformat() if nxt else None,
            },
            "may_carry_over": _carry_over(o, shared, mine),
        })
    return {"case_id": str(case_id), "matters": matters, "allowed": True, "note": None if matters else "No other matter of yours looks closely related to this one."}
