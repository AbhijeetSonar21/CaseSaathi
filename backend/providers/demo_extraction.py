"""
Deterministic, record-derived extraction.

Used in two places:
  * Demo Mode (no API key): the whole product keeps working offline.
  * Live mode when the model is unavailable: the advocate still gets a basic draft (flagged `degraded`).

Everything here is built ONLY from the text it is given (a consultation transcript, a dictation, a case package) and
the case header. There is no keyword-triggered canned content: a sentence about a bakery produces output about a
bakery. Rules look at the shape of a sentence (a question, a figure, a document, a plan), never at a case or a name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from schemas.ai_schemas import (
    CaseBriefExtraction,
    CaseSnapshotExtraction,
    ClientUpdateGeneration,
    CoherentCaseSummary,
    ExtractedDate,
    ExtractedFact,
    HandoverCompilation,
    HearingUpdateExtraction,
    SnapshotItem,
    VoiceCommandExtraction,
)
from services import dates as D
from services import languages as langs
from services.query_lexicon import split_sentences

NOT_STATED = "Not stated in this consultation."

# ─────────────────────────────────────────────────────────────────────────────
# Reading a transcript
# ─────────────────────────────────────────────────────────────────────────────


def seg_text(seg: dict[str, Any]) -> str:
    return (seg.get("edited_text") or seg.get("translated_text") or seg.get("original_text") or "").strip()


def usable_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Segments that carry speech: not off the record, not a silence placeholder, not empty."""
    out = []
    for s in segments or []:
        text = seg_text(s)
        if not text or "(no speech detected)" in text.lower():
            continue
        if "[OFF THE RECORD" in (s.get("original_text") or "").upper() or "[OFF THE RECORD" in text.upper():
            continue
        out.append(s)
    return out


def _role(seg: dict[str, Any]) -> str:
    sp = (seg.get("speaker") or "").lower()
    if any(w in sp for w in ("advocate", "lawyer", "counsel", "adv.", "attorney")):
        return "advocate"
    return "client"


@dataclass
class Unit:
    """One sentence of the consultation and the transcript line it came from."""

    text: str
    seg: dict[str, Any]
    role: str

    @property
    def seg_id(self) -> Optional[str]:
        return self.seg.get("source_segment_id")


_TERMINAL = re.compile(r"[.!?।॥]['\"”’)]*\s*$")
_LEAD_CHATTER = re.compile(
    r"^(?:(?:okay|ok|yes|haan|no|nahi|well|so|good|right|sure|alright|understood|i see|got it|thank you|thanks|hello|hi|namaste|namaskaram)\b[\s,.!-]*)+",
    re.I,
)
_LEAD_ADDRESS = re.compile(r"^(?:(?:sir|madam|ma'am|saar)\b[\s,.!-]*)+", re.I)
_RECORDING_TALK = re.compile(r"\b(?:record(?:ing)? (?:this|our|the|a|my)|let'?s (?:start|begin)|let us (?:start|begin)|i want to record|please record)\b", re.I)


def _units(segments: list[dict[str, Any]]) -> list[Unit]:
    """Sentences in order. A sentence cut by a 5-second chunk boundary is joined to its continuation."""
    out: list[Unit] = []
    for seg in usable_segments(segments):
        role = _role(seg)
        for sent in split_sentences(seg_text(seg)):
            sent = sent.strip()
            if not sent:
                continue
            prev = out[-1] if out else None
            if prev is not None and prev.role == role and not _TERMINAL.search(prev.text) and prev.seg is not seg:
                prev.text = f"{prev.text} {sent}"
                continue
            out.append(Unit(sent, seg, role))
    return out


def _clean(sentence: str) -> str:
    s = _LEAD_CHATTER.sub("", sentence.strip())
    s = _LEAD_ADDRESS.sub("", s)
    s = _LEAD_CHATTER.sub("", s)
    return s.strip(" ,;-")


def _is_question(text: str) -> bool:
    return text.strip().strip("\"'”’)] ").endswith(("?", "？", "؟"))


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text, flags=re.UNICODE)


def _norm_key(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


# ─────────────────────────────────────────────────────────────────────────────
# needs_verification: by rule, never by a list of names
# ─────────────────────────────────────────────────────────────────────────────

_CAPS_OK = {
    "i", "sir", "madam", "yes", "no", "okay", "ok", "mr", "mrs", "ms", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "the", "he", "she", "we", "they", "it", "this", "that", "there", "then", "what", "when", "where", "who", "how", "why", "but", "and", "also",
    "please", "our", "my", "his", "her", "their", "his", "if", "so", "now", "after", "before", "since", "until", "with", "without", "for", "from",
}
_TITLED = re.compile(r"\b(?:Mr|Mrs|Ms|Smt|Shri|Dr|Adv|Advocate|Judge|Inspector|Officer|Commissioner|Hon'ble)\.?\s+[A-Z]")
_AMOUNT = re.compile(r"₹|\brs\.?\b|\binr\b|rupee|rupaye|\blakhs?\b|\bcrores?\b", re.I)
_LAW_REF = re.compile(r"\b(?:section|sec\.|article|order\s+[ivxlc\d]+|rule\s+\d+|bns|bnss|crpc|ipc|cpc|fir)\b|\b[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*\s+Act\b", re.I)


def needs_verification(statement: str) -> bool:
    """True when the statement carries a figure, a date, an amount, a statutory reference or a person or place name."""
    s = statement or ""
    if re.search(r"\d", s) or _AMOUNT.search(s) or _TITLED.search(s):
        return True
    if re.search(r"\b(?:section|sec\.|article|bns|bnss|crpc|ipc|cpc|fir)\b", s, re.I) or re.search(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+Act\b", s):
        return True
    words = re.findall(r"[A-Za-z][A-Za-z'’.-]*", s)
    for i, w in enumerate(words):
        if i == 0 or not w[0].isupper() or w.isupper() and len(w) <= 2:
            continue
        if w.lower().strip(".") in _CAPS_OK:
            continue
        return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Restating in the third person ("I have the deed" -> "The client has the deed")
# ─────────────────────────────────────────────────────────────────────────────

_THIRD = {
    "have": "has", "am": "is", "want": "wants", "need": "needs", "get": "gets", "receive": "receives", "know": "knows", "think": "thinks",
    "believe": "believes", "live": "lives", "work": "works", "own": "owns", "pay": "pays", "earn": "earns", "stay": "stays", "feel": "feels",
    "run": "runs", "hold": "holds", "keep": "keeps", "see": "sees", "do": "does",
}
_APOS = "['’]"


def third_person(sentence: str) -> str:
    t = sentence.strip()
    # "we" from a client means the client and family: written about "the client" as well
    t = re.sub(rf"\bWe{_APOS}re\b|\bwe{_APOS}re\b", "the client is", t)
    t = re.sub(r"\b[Ww]e (are|were|have|do not|did not|don't|didn't)\b", lambda m: "the client " + {"are": "is", "were": "was", "have": "has", "do not": "does not", "did not": "did not", "don't": "does not", "didn't": "did not"}[m.group(1)], t)
    t = re.sub(r"\b[Ww]e (" + "|".join(k for k in _THIRD if k not in ("am",)) + r")\b", lambda m: f"the client {_THIRD[m.group(1)]}", t)
    t = re.sub(r"\b[Ww]e\b", "the client", t)
    t = re.sub(r"\b[Oo]ur\b", "the client's", t)
    t = re.sub(r"\b[Uu]s\b", "the client", t)
    t = re.sub(rf"\bI{_APOS}m\b", "the client is", t)
    t = re.sub(rf"\bI{_APOS}ve\b", "the client has", t)
    t = re.sub(rf"\bI (?:don{_APOS}t|do not)\b", "the client does not", t)
    t = re.sub(rf"\bI (?:didn{_APOS}t|did not)\b", "the client did not", t)
    t = re.sub(rf"\bI (?:haven{_APOS}t|have not)\b", "the client has not", t)
    t = re.sub(rf"\bI{_APOS}ll\b", "the client will", t)
    t = re.sub(rf"\bI{_APOS}d\b", "the client would", t)
    t = re.sub(r"\bI (" + "|".join(_THIRD) + r")\b", lambda m: f"the client {_THIRD[m.group(1)]}", t)
    t = re.sub(r"\bI\b", "the client", t)
    t = re.sub(r"\b[Mm]y\b", "the client's", t)
    t = re.sub(r"\b[Mm]ine\b", "the client's", t)
    t = re.sub(r"\b[Mm]e\b", "the client", t)
    t = t.strip()
    if t.lower().startswith("the client"):
        t = "T" + t[1:]
    return t


def _statement(unit: Unit, limit: int = 240) -> str:
    text = _clean(unit.text)
    if unit.role == "client":
        text = third_person(text)
    else:
        text = advocate_plan(text)
    text = re.sub(r"\s+", " ", text).strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def advocate_plan(text: str) -> str:
    """'We will file for divorce' -> 'The advocate will file for divorce'."""
    t = _clean(text)
    t = re.sub(rf"^(?:we|i){_APOS}ll(?:\s+also)?\s+", "The advocate will ", t, flags=re.I)
    t = re.sub(r"^(?:we|i)\s+(will|shall|should|can|must)(?:\s+also)?\s+", lambda m: f"The advocate {m.group(1).lower()} ", t, flags=re.I)
    t = re.sub(r"^(?:we|i)\s+(?:need|have)\s+to\s+", "The advocate needs to ", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


# ─────────────────────────────────────────────────────────────────────────────
# What each sentence is
# ─────────────────────────────────────────────────────────────────────────────

_PLAN_CUE = re.compile(rf"\b(?:we|i)(?:{_APOS}ll| will| shall| should| need to| must| have to)\b", re.I)
_RELIEF = re.compile(r"\b(?:file|filing|apply|application|seek|petition|claim|injunction|stay|divorce|maintenance|custody|eviction|damages|compensation|relief|suit|appeal|writ|prosecut)\w*", re.I)
_WANT = re.compile(r"\b(?:i|we) (?:want|wish|would like|demand|seek|am seeking|are seeking|need)\b|\bdemand(?:s|ed)?\b|\bchahiye\b", re.I)
_OPPOSING = re.compile(r"\b(?:denied|denies|refus\w+|did not respond|has not responded|not responded|no reply|replied|reply (?:said|states|stated)|claims? that|alleg\w+|threat\w*|stopped paying|has not paid|not paid|disput\w+|objected|counter)\b", re.I)
_EVIDENCE = re.compile(r"\b(?:deed|extract|document\w*|agreement|receipt\w*|certificate|copy|copies|notice|fir|panchnama|statement\w*|ledger|photo\w*|bank|report|letter|affidavit|records?|invoice|passport|will|order|registered|registration|lease|contract|cheque|bill)\b", re.I)
_PARTY = re.compile(r"\b(?:my name|resident of|registered owner|plaintiff|defendant|petitioner|respondent|landlord|tenant|husband|wife|married|marriage|daughter|son|father|mother|brother|sister|owner|employer|accused|complainant)\b", re.I)
_SHORT_OK = re.compile(r"\d|[A-Z][a-z]{2,}")


def _classify(unit: Unit) -> Optional[str]:
    """fact | party | claim | opposing_claim | evidence, or None when the sentence is not a statement of the matter."""
    text = _clean(unit.text)
    if not text or _is_question(text) or _RECORDING_TALK.search(text):
        return None
    n = len(_words(text))
    if n < 4 and not re.search(r"\d", text):
        return None
    if unit.role == "advocate":
        if _PLAN_CUE.search(text):
            return "claim" if _RELIEF.search(text) else None
        if re.search(r"\d", text) or re.search(r"\b(?:court|hearing|notice|order|mediation|filed|issued)\b", text, re.I):
            return "evidence" if re.search(r"\b(?:deed|extract|receipt|certificate|document)\b", text, re.I) else "fact"
        return None
    if _WANT.search(text) and _RELIEF.search(text):
        return "claim"
    if _OPPOSING.search(text):
        return "opposing_claim"
    if _EVIDENCE.search(text):
        return "evidence"
    if _PARTY.search(text):
        return "party"
    return "fact"


# ─────────────────────────────────────────────────────────────────────────────
# Dates, documents, tasks
# ─────────────────────────────────────────────────────────────────────────────

_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
_DATE_PATTERNS = [
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?(?:,?\s+(?:19|20)\d{{2}})?\b", re.I),
    re.compile(rf"\b{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:19|20)\d{{2}}\b", re.I),
    re.compile(rf"\b{_MONTH}\.?\s+(?:19|20)\d{{2}}\b", re.I),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-](?:19|20)?\d{2}\b"),
    re.compile(r"\b(?:last|this|next)\s+(?:week|month|year)\b|\b\d+\s+(?:days?|weeks?|months?|years?)\s+ago\b|\b(?:yesterday|today|tomorrow)\b", re.I),
    re.compile(r"\b(?:19|20)\d{2}\b"),
]


def _dates_in(sentence: str) -> list[str]:
    found: list[tuple[int, int, str]] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(sentence):
            if any(m.start() < e and m.end() > s for s, e, _ in found):
                continue
            found.append((m.start(), m.end(), m.group(0).strip()))
    return [t for _, _, t in sorted(found)]


_DOC_SPLIT = re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+(?=(?:the|a|an|your|my|all)\s|\w)", re.I)
_DOC_TAIL = re.compile(r"\s+(?:to|at|for|before|by|on|in)\s+(?:the\s+|our\s+|your\s+)?(?:next|coming|upcoming|following)\b.*$|\s+(?:next time|tomorrow|asap|soon)\b.*$", re.I)
_HAVE_NOT = re.compile(
    rf"\b(?:i|we)\s+(?:do not|don{_APOS}t|dont|did not|didn{_APOS}t|have not|haven{_APOS}t)\s+(?:currently\s+)?have\s+(?:the\s+|a\s+|an\s+|any\s+|my\s+|our\s+)?"
    r"(?P<doc>[^.;,!?]+?)(?:\s+(?:right now|with me|yet|at present|at the moment|now))?(?=[,.;!?]|\s+but\b|$)",
    re.I,
)
_BRING = re.compile(r"\b(?:bring|obtain|collect|arrange|produce|provide|submit|share|send|get)\s+(?:me\s+)?(?:the\s+|a\s+|an\s+|your\s+|all\s+)?(?P<doc>[^.;!?]+)", re.I)
_NEED_GET = re.compile(r"\b(?:we|i)\s+(?:need|must|have)\s+to\s+(?:get|obtain|collect|procure|arrange)\s+(?:the\s+|a\s+|an\s+)?(?P<doc>[^.;!?]+)", re.I)
_NOT_WITH_ME = re.compile(r"\b(?:the\s+)?(?P<doc>[A-Za-z0-9/][A-Za-z0-9/ '’-]{2,50}?)\s+(?:is|are)\s+not\s+(?:with me|available|ready|ready yet)\b", re.I)


def _doc_items(raw: str) -> list[str]:
    raw = _DOC_TAIL.sub("", raw.strip(" .,;"))
    items = []
    for part in _DOC_SPLIT.split(raw):
        part = re.sub(r"^(?:the|a|an|your|my|our|all|any)\s+", "", part.strip(" .,;"), flags=re.I)
        if 3 <= len(part) <= 80 and len(_words(part)) <= 10:
            items.append(part[0].upper() + part[1:])
    return items


def _missing_documents(units: list[Unit]) -> list[str]:
    out: list[str] = []
    for u in units:
        t = _clean(u.text)
        if not t or _RECORDING_TALK.search(t):
            continue
        raw: list[str] = []
        m = _HAVE_NOT.search(t)
        if m:
            raw += _doc_items(m.group("doc"))
        if u.role == "advocate":
            m = _NEED_GET.search(t)
            if m:
                raw += _doc_items(m.group("doc"))
            elif re.search(r"\b(?:please|kindly)\b", t, re.I) or re.match(r"(?:bring|obtain|collect|arrange|produce|provide|submit|share|send)\b", t, re.I):
                m = _BRING.search(t)
                if m:
                    raw += _doc_items(m.group("doc"))
        else:
            m = _NOT_WITH_ME.search(t)
            if m:
                raw += _doc_items(m.group("doc"))
        for item in raw:
            if _norm_key(item) not in {_norm_key(x) for x in out}:
                out.append(item)
    keys = [_norm_key(x) for x in out]
    out = [x for i, x in enumerate(out) if not any(j != i and keys[j].startswith(keys[i]) and len(keys[j]) > len(keys[i]) for j in range(len(out)))]
    return out[:8]


_ACT_CUT = re.compile(r"\s*,\s*and\s+.*$|\s+and\s+then\s+.*$")


def _plans(units: list[Unit]) -> list[str]:
    """What the advocate said will be done, as short imperative tasks."""
    out: list[str] = []
    for u in units:
        if u.role != "advocate":
            continue
        t = _clean(u.text)
        if _is_question(t) or _RECORDING_TALK.search(t):
            continue
        m = re.search(rf"\b(?:we|i)(?:{_APOS}ll| will| shall| should| need to| must| have to)(?:\s+also)?\s+(?P<act>[^.!?]+)", t, re.I)
        if m:
            act = m.group("act").strip(" ,;")
            act = re.sub(r"^(?:to\s+)?", "", act)
            if len(_words(act)) >= 3:
                task = act[0].upper() + act[1:]
                if _norm_key(task) not in {_norm_key(x) for x in out}:
                    out.append(task if len(task) <= 160 else task[:157].rstrip() + "...")
    return out[:6]


_UNSURE = re.compile(r"\b(?:not sure|do not remember|don'?t remember|do not know|don'?t know|not certain|unclear|approximately|roughly|around \d|about \d|lagbhag|i think|maybe|probably)\b", re.I)


def _uncertain(units: list[Unit]) -> list[str]:
    out = []
    for u in units:
        t = _clean(u.text)
        if u.role == "client" and _UNSURE.search(t) and not _is_question(t):
            out.append(f"Confirm: {_statement(u, 150)}")
    return out[:3]


# ─────────────────────────────────────────────────────────────────────────────
# Parties
# ─────────────────────────────────────────────────────────────────────────────

_VS = re.compile(r"\s+(?:vs\.?|v\.?|versus)\s+", re.I)
_ROLE_NAME = re.compile(
    r"\b(?P<role>defendant|respondent|opposite party|accused|tenant|landlord|husband|wife|builder|neighbou?r|employer|buyer|seller|accused)\s+(?:is\s+|was\s+|named\s+)?"
    r"(?:(?:Mr|Mrs|Ms|Smt|Shri|Dr)\.?\s+)?(?P<name>[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)"
)
_TITLE_SIDE = re.compile(r"\s*[—–-]\s+.*$")


def _parties(units: list[Unit], ctx: dict[str, Any]) -> list[str]:
    parties: list[str] = []
    client = (ctx.get("client_name") or "").strip()
    if client:
        parties.append(f"{client} (Client)")
    title = _TITLE_SIDE.sub("", (ctx.get("title") or "").strip())
    sides = [x.strip(" .") for x in _VS.split(title) if x.strip(" .")]
    if len(sides) == 2:
        client_tokens = {w.lower() for w in _words(client)}
        for side in sides:
            if client_tokens & {w.lower() for w in _words(side)}:
                continue
            if side and not any(side.lower() in p.lower() for p in parties):
                parties.append(f"{side} (Opposing party)")
    for u in units:
        for m in _ROLE_NAME.finditer(u.text):
            name, role = m.group("name"), m.group("role").capitalize()
            if not any(name.lower() in p.lower() for p in parties):
                parties.append(f"{name} ({role})")
    return parties[:8]


# ─────────────────────────────────────────────────────────────────────────────
# Case brief
# ─────────────────────────────────────────────────────────────────────────────


def _conf_label(seg: dict[str, Any]) -> str:
    try:
        c = float(seg.get("confidence", 0.92))
    except (TypeError, ValueError):
        c = 0.92
    return "high" if c >= 0.88 else ("medium" if c >= 0.72 else "low")


def case_brief(segments: list[dict[str, Any]], ctx: Optional[dict[str, Any]] = None) -> CaseBriefExtraction:
    ctx = ctx or {}
    units = _units(segments)
    facts: list[ExtractedFact] = []
    dates: list[ExtractedDate] = []
    seen: set[str] = set()
    for u in units:
        cat = _classify(u)
        if cat is None:
            continue
        stmt = _statement(u)
        key = _norm_key(stmt)
        if not key or key in seen:
            continue
        seen.add(key)
        conf = _conf_label(u.seg)
        facts.append(ExtractedFact(
            category=cat,  # type: ignore[arg-type]
            statement=stmt,
            source_segment_id=u.seg_id or "",
            start_time=float(u.seg.get("start_time") or 0.0),
            end_time=float(u.seg.get("end_time") or 0.0),
            confidence=conf,  # type: ignore[arg-type]
            needs_verification=needs_verification(stmt) or conf != "high",
        ))
        for d in _dates_in(_clean(u.text)):
            if d.lower() not in {x.date_text.lower() for x in dates}:
                dates.append(ExtractedDate(
                    date_text=d, description=stmt[:140],
                    is_approximate=bool(re.fullmatch(r"(?:19|20)\d{2}", d) or re.search(r"\b(?:last|this|next|ago)\b", d, re.I)),
                    source_segment_id=u.seg_id,
                ))
        if len(facts) >= 12:
            break

    missing_docs = _missing_documents(units)
    plans = _plans(units)
    unsure = _uncertain(units)
    tasks = [p for p in plans] + [f"Collect from the client: {d}" for d in missing_docs]
    missing_info = unsure or ([] if not facts else ["Confirm names, dates and amounts against the documents."])
    follow_ups = [f"Ask the client for: {d}" for d in missing_docs[:3]] + [m.replace("Confirm: ", "Clarify with the client: ") for m in unsure]
    return CaseBriefExtraction(
        summary=_overview(ctx, facts, plans),
        parties=_parties(units, ctx),
        facts=facts,
        important_dates=dates,
        missing_documents=missing_docs,
        missing_information=missing_info,
        follow_up_questions=follow_ups[:5],
        suggested_tasks=tasks[:8],
    )


def _overview(ctx: dict[str, Any], facts: list[ExtractedFact], plans: list[str]) -> str:
    title = (ctx.get("title") or "").strip()
    client = (ctx.get("client_name") or "").strip()
    head = f"{client} consulted the advocate" if client else "The client consulted the advocate"
    head += f" about {title}." if title else "."
    body = [f.statement.rstrip(".") + "." for f in facts if f.category in ("fact", "party", "claim")][:2]
    plan = f"The advocate plans to {plans[0][0].lower() + plans[0][1:]}." if plans else ""
    return " ".join(x for x in [head, *body, plan] if x).strip()


# ─────────────────────────────────────────────────────────────────────────────
# Coherent summary
# ─────────────────────────────────────────────────────────────────────────────


def _fmt_date(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d %B %Y").lstrip("0")
    except (TypeError, ValueError):
        return iso


def _sentence(text: str) -> str:
    t = text.strip()
    return t if t.endswith((".", "!", "?", "।")) else t + "."


def case_summary(segments: list[dict[str, Any]], ctx: Optional[dict[str, Any]] = None, guidance_notes: Optional[str] = None) -> CoherentCaseSummary:
    ctx = ctx or {}
    brief = case_brief(segments, ctx)
    units = _units(segments)
    title = (ctx.get("title") or "").strip()
    case_type = (ctx.get("case_type") or "").strip()
    court = (ctx.get("court") or "").strip()
    client = (ctx.get("client_name") or "").strip() or "The client"

    by_cat: dict[str, list[str]] = {}
    for f in brief.facts:
        by_cat.setdefault(f.category, []).append(f.statement)
    background = by_cat.get("party", []) + by_cat.get("fact", [])
    claims = by_cat.get("claim", [])
    opposing = by_cat.get("opposing_claim", [])
    evidence = by_cat.get("evidence", [])
    plans = [p for p in _plans(units)]
    claim_keys = {_norm_key(c) for c in claims}
    plan_text = [t for t in (f"The advocate will {p[0].lower() + p[1:]}" for p in plans) if _norm_key(t) not in claim_keys]

    paragraphs: list[str] = []
    if title or case_type or court:
        line = f"Matter: {title}" if title else "Matter:"
        if case_type:
            line += f" ({case_type})" if title else f" {case_type}"
        if court:
            line += f", {court}"
        paragraphs.append(line.rstrip(".") + ".")
    if background:
        paragraphs.append("Background: " + " ".join(_sentence(s) for s in background[:5]))
    elif facts_present(brief):
        paragraphs.append(f"Background: {client} consulted the advocate" + (f" about {title}." if title else "."))
    if claims or plan_text:
        paragraphs.append("Claims and position: " + " ".join(_sentence(s) for s in [*claims[:3], *plan_text[:3]]))
    if opposing:
        paragraphs.append("Opposing position: " + " ".join(_sentence(s) for s in opposing[:3]))
    if evidence or brief.missing_documents:
        bits = []
        if evidence:
            bits.append("Documents and records discussed: " + " ".join(_sentence(s) for s in evidence[:4]))
        if brief.missing_documents:
            bits.append("Still needed from the client: " + "; ".join(brief.missing_documents[:5]) + ".")
        paragraphs.append(" ".join(bits))
    if not paragraphs:
        paragraphs.append("Nothing substantive was captured in this consultation yet.")
    if guidance_notes and guidance_notes.strip():
        paragraphs.append(f"Advocate's note applied: {guidance_notes.strip()}")
    narrative = "\n\n".join(paragraphs)

    next_hearing = _fmt_date((ctx.get("next_hearing_date") or "").strip())
    stage_bits = []
    if plans:
        stage_bits.append(f"The advocate's stated next step: {plans[0][0].lower() + plans[0][1:]}")
    if next_hearing:
        stage_bits.append(f"Next hearing: {next_hearing}")
    return CoherentCaseSummary(
        narrative_summary=narrative,
        background=brief.summary or (f"Consultation about {title}." if title else NOT_STATED),
        parties_overview=brief.parties,
        nature_of_dispute=case_type or NOT_STATED,
        sequence_of_events=(background or [f.statement for f in brief.facts])[:6],
        key_allegations_and_claims=(claims + plan_text)[:5],
        arguments_and_defenses=opposing[:4],
        evidence_mentioned=(evidence + [f"Needed: {d}" for d in brief.missing_documents])[:6],
        current_stage="; ".join(stage_bits) if stage_bits else NOT_STATED,
    )


def facts_present(brief: CaseBriefExtraction) -> bool:
    return bool(brief.facts)


# ─────────────────────────────────────────────────────────────────────────────
# 12-part snapshot
# ─────────────────────────────────────────────────────────────────────────────


_RELIEF_NOUN = re.compile(r"\b(injunction|stay order|divorce|maintenance|custody|eviction|damages|compensation|partition|possession|restitution of conjugal rights|declaration|specific performance|recovery|arrears)\b", re.I)
_STATUTE = re.compile(r"\b(?:Section|Sec\.|Article)\s+\d+[A-Za-z]?(?:\(\w+\))*(?:\s+of\s+the\s+[A-Z][A-Za-z ,&]+?(?:Act|Code|Sanhita)(?:,\s*\d{4})?)?")


def _legal_issues(claims: list[SnapshotItem], ctx: dict[str, Any]) -> list[SnapshotItem]:
    """Issues the stated relief and statutory references raise. Inferred, so marked as such."""
    out: list[SnapshotItem] = []
    seen: set[str] = set()
    for c in claims:
        for m in _RELIEF_NOUN.finditer(c.statement):
            noun = m.group(1).lower()
            if noun not in seen:
                seen.add(noun)
                out.append(SnapshotItem(statement=f"Whether the client is entitled to {noun}, on the facts stated.", source_basis="ai_inferred",
                                        source_segment_id=c.source_segment_id, start_time=c.start_time, end_time=c.end_time))
        for m in _STATUTE.finditer(c.statement):
            ref = m.group(0).strip()
            if ref.lower() not in seen:
                seen.add(ref.lower())
                out.append(SnapshotItem(statement=f"Whether {ref} applies to the facts stated.", source_basis="ai_inferred",
                                        source_segment_id=c.source_segment_id, start_time=c.start_time, end_time=c.end_time))
    return out[:6]


def case_snapshot(approved_summary: str, segments: list[dict[str, Any]], ctx: Optional[dict[str, Any]] = None) -> CaseSnapshotExtraction:
    ctx = ctx or {}
    # The transcript is the evidence. The approved summary is the advocate's wording of it, so its sentences count too,
    # but as text without a transcript line (provenance stays empty rather than guessed).
    brief = case_brief(segments, ctx)

    def item(f: ExtractedFact) -> SnapshotItem:
        return SnapshotItem(
            statement=f.statement, source_basis="explicitly_mentioned", source_segment_id=f.source_segment_id or None,
            start_time=f.start_time, end_time=f.end_time,
        )

    key_facts = [item(f) for f in brief.facts if f.category in ("fact", "party")]
    claims = [item(f) for f in brief.facts if f.category in ("claim", "opposing_claim")]
    evidence = [item(f) for f in brief.facts if f.category == "evidence"]
    evidence += [SnapshotItem(statement=f"Needed: {d}", source_basis="missing_needs_confirmation") for d in brief.missing_documents[:5]]
    if not key_facts and not claims:
        known = {_norm_key(s) for s in []}
        for s in [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", approved_summary or "") if len(_words(x)) >= 5][:5]:
            if _norm_key(s) not in known:
                key_facts.append(SnapshotItem(statement=s, source_basis="explicitly_mentioned"))

    issues = _legal_issues(claims, ctx)
    title = (ctx.get("title") or "").strip()
    case_type = (ctx.get("case_type") or "").strip()
    next_hearing = _fmt_date((ctx.get("next_hearing_date") or "").strip())
    highlights = []
    if next_hearing:
        highlights.append(f"Next hearing: {next_hearing}")
    if brief.facts:
        flagged = sum(1 for f in brief.facts if f.needs_verification)
        highlights.append(f"{len(brief.facts)} points recorded from the consultation; {flagged} need to be checked against documents.")
    highlights += [f"Needed from the client: {d}" for d in brief.missing_documents[:2]]
    people = list(brief.parties)
    return CaseSnapshotExtraction(
        case_title=title or NOT_STATED,
        case_type=case_type or NOT_STATED,
        parties_involved=brief.parties,
        important_people_and_roles=people,
        important_dates_and_timeline=brief.important_dates,
        key_facts=key_facts,
        main_allegations_and_claims=claims,
        important_evidence_and_documents=evidence,
        key_legal_issues=issues,
        important_highlights=highlights,
        current_case_status="Summary confirmed; the snapshot is ready for the advocate's review.",
        missing_information=brief.missing_information or brief.missing_documents,
        follow_up_questions=brief.follow_up_questions,
        suggested_tasks=brief.suggested_tasks,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Hearing dictation
# ─────────────────────────────────────────────────────────────────────────────

_ORDER = re.compile(r"\b(?:order(?:ed)?|status quo|stay(?:ed)?|injunction|interim|adjourn\w*|granted|dismissed|allowed|reserved|disposed|rejected|issued notice|notice issued)\b", re.I)
_DIRECTION = re.compile(r"\b(?:direct\w*|asked|told|required|time (?:granted|given)|file within|submit|produce|to file|to appear|to submit)\b", re.I)
_ARGUMENT = re.compile(r"\b(?:argu\w*|submitted|contended|pleaded|opposed|objected|pressed|counsel|oral)\b", re.I)
_TASKISH = re.compile(r"\b(?:need to|must|should|have to|collect|obtain|prepare|serve|draft|send|call|inform|remind|follow up|to do)\b", re.I)


def hearing_update(dictation: str, ctx: Optional[dict[str, Any]] = None, base_date: Optional[date] = None) -> HearingUpdateExtraction:
    text = (dictation or "").strip()
    base = base_date or D.today_ist()
    low = text.lower()
    next_date: Optional[str] = None
    if any(a in low for a in D._HEARING_ANCHORS):
        next_date = D.resolve_date_near(text, base_date=base)
    directions: list[str] = []
    arguments: list[str] = []
    tasks: list[str] = []
    orders: list[str] = []
    for sent in split_sentences(text):
        s = sent.strip()
        if len(_words(s)) < 3:
            continue
        if _ARGUMENT.search(s) and not _ORDER.search(s):
            arguments.append(s)
        elif _ORDER.search(s) and not _TASKISH.search(s):
            (orders if len(orders) < 2 else directions).append(s)
        elif _DIRECTION.search(s):
            directions.append(s)
        elif _TASKISH.search(s):
            tasks.append(s)
    return HearingUpdateExtraction(
        court_directions=directions[:6],
        next_hearing_date=next_date,
        orders_passed=" ".join(orders) if orders else None,
        arguments_made=arguments[:6],
        pending_tasks=tasks[:6],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Voice command (kept for the provider interface)
# ─────────────────────────────────────────────────────────────────────────────


def voice_command(command_text: str, user_cases: list[dict[str, Any]], today: Optional[str] = None) -> VoiceCommandExtraction:
    base = date.fromisoformat(today) if today else D.today_ist()
    text = command_text.strip()
    low = text.lower()
    if any(k in low for k in ("remind", "reminder", "alert")):
        intent = "set_reminder"
    elif len(text.split()) >= 3:
        intent = "create_task"
    else:
        intent = "unknown"
    matched: Optional[str] = None
    for c in user_cases:
        num = (c.get("case_number") or "").lower()
        if num and num in low:
            matched = c.get("case_number")
            break
        words = [w.lower() for w in re.findall(r"[A-Za-z0-9/]+", c.get("title", "")) if len(w) > 3] + (c.get("client_name") or "").lower().split()
        hit = next((w for w in words if len(w) > 3 and w in low), None)
        if hit:
            matched = hit
            break
    due = D.resolve_relative_ist_date(text, base)
    title = re.sub(
        r"^(please\s+)?(remind\s+me\s+(?:to|about|of|for)|create\s+(?:a\s+)?task\s+(?:to|for)|add\s+(?:a\s+)?task\s+(?:to|for)|set\s+(?:a\s+)?reminder\s+(?:to|about|for))\s+",
        "", text, flags=re.I).strip() or text
    return VoiceCommandExtraction(intent=intent, case_query=matched, task_title=title[:1].upper() + title[1:], due_date=due)  # type: ignore[arg-type]


# ─────────────────────────────────────────────────────────────────────────────
# Handover brief
# ─────────────────────────────────────────────────────────────────────────────


def handover(case_data: dict[str, Any], senior_instructions: Optional[str] = None) -> HandoverCompilation:
    title = case_data.get("title") or "this matter"
    number = case_data.get("case_number") or ""
    court = case_data.get("court") or ""
    facts = case_data.get("verified_facts") or []
    unverified = int(case_data.get("unverified_count") or 0)
    timeline = case_data.get("timeline_events") or []
    missing = case_data.get("missing_documents") or []
    tasks = case_data.get("pending_tasks") or []
    hearings = case_data.get("hearings") or []
    next_hearing = _fmt_date(case_data.get("next_hearing_date") or "") if case_data.get("next_hearing_date") else None
    parties = case_data.get("parties") or [f"{case_data.get('client_name') or 'Client'} (Client)"]

    where = f" before {court}" if court else ""
    background = f"{title}{f' ({number})' if number else ''} is pending{where}."
    if next_hearing:
        background += f" The next hearing is on {next_hearing}."
    background += f" {len(facts)} verified fact{'s' if len(facts) != 1 else ''} on file"
    background += f"; {unverified} more await verification." if unverified else "."
    last = next((h for h in hearings if h.get("orders_passed") or h.get("court_directions")), None)
    if last:
        order = last.get("orders_passed") or "; ".join(last.get("court_directions") or [])
        background += f" At the hearing on {last.get('hearing_date')}: {order}"
        background = background.rstrip(".") + "."

    facts_summary = " ".join(_sentence(f["statement"]) for f in facts[:8]) if facts else "No facts have been verified yet. Review the consultation transcripts."
    timeline_summary = (
        " | ".join(f"{t.get('date_text')}: {str(t.get('description') or '')[:100]}" for t in timeline[:8])
        if timeline else "No dated events are recorded yet."
    )
    pending = [f"Missing document: {d}" for d in missing] + [
        f"Task: {t.get('title')}" + (f" (due {t['due_date']})" if t.get("due_date") else "") for t in tasks
    ]
    notes: list[str] = []
    if senior_instructions:
        notes.append(f"Senior advocate's instructions: {senior_instructions.strip()}")
    if unverified:
        notes.append(f"{unverified} extracted fact{'s' if unverified != 1 else ''} not yet verified; check against the transcript before relying on {'them' if unverified != 1 else 'it'} in court.")
    if missing:
        notes.append(f"Documents still missing ({len(missing)}): {', '.join(missing[:3])}.")
    if next_hearing:
        notes.append(f"Confirm hearing readiness before {next_hearing}.")
    return HandoverCompilation(
        case_background=background,
        key_parties=list(parties),
        verified_facts_summary=facts_summary,
        timeline_summary=timeline_summary,
        pending_items=pending or ["No open items are recorded."],
        critical_notes=notes or ["No critical notes recorded."],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Client update (plain language, five languages)
# ─────────────────────────────────────────────────────────────────────────────

_UPDATE_TEMPLATES = {
    "hi": (
        "नमस्ते {name} जी,\n\nआपके मामले ({number}, {court}) की सत्यापित स्थिति की जानकारी नीचे दी जा रही है:\n\nमुख्य सत्यापित बिंदु:\n{facts}\n\n"
        "अगली सुनवाई की संभावित तारीख: {hearing}।\nकृपया किसी भी प्रश्न या दस्तावेज़ के लिए हमारे कार्यालय से संपर्क करें।\n\n— केससाथी (Advocate Office)"
    ),
    "te": (
        "నమస్కారం {name} గారు,\n\nమీ కేసు ({number}, {court}) యొక్క ధృవీకరించబడిన వివరాల సమాచారం:\n\nముఖ్యమైన ధృవీకరించబడిన అంశాలు:\n{facts}\n\n"
        "తదుపరి విచారణ తేదీ: {hearing}.\nఏవైనా సందేహాలు లేదా పత్రాల కోసం దయచేసి మా కార్యాలయాన్ని సంప్రదించండి.\n\n— కేస్‌సాథీ (Advocate Office)"
    ),
    "mr": (
        "नमस्कार {name} जी,\n\nतुमच्या प्रकरणाची ({number}, {court}) वकील-सत्यापित सद्यस्थिती खालीलप्रमाणे आहे:\n\nमहत्त्वाचे सत्यापित मुद्दे:\n{facts}\n\n"
        "पुढील सुनावणीची तारीख: {hearing}.\nकाही प्रश्न किंवा कागदपत्रे असल्यास कृपया आमच्या कार्यालयाशी संपर्क साधा.\n\n— केससाथी (Advocate Office)"
    ),
    "ta": (
        "வணக்கம் {name} அவர்களே,\n\nஉங்கள் வழக்கு ({number}, {court}) தொடர்பான வழக்கறிஞரால் சரிபார்க்கப்பட்ட தகவல்:\n\nமுக்கிய சரிபார்க்கப்பட்ட விவரங்கள்:\n{facts}\n\n"
        "அடுத்த விசாரணை தேதி: {hearing}.\nஏதேனும் கேள்விகள் அல்லது ஆவணங்கள் இருந்தால் எங்கள் அலுவலகத்தைத் தொடர்பு கொள்ளவும்.\n\n— கேஸ்சாதி (Advocate Office)"
    ),
    "en": (
        "Dear {name},\n\nHere is an advocate-verified status update on your matter ({number} at {court}):\n\nVerified case points:\n{facts}\n\n"
        "Next hearing date: {hearing}.\nPlease contact our office if you have any questions or documents to share.\n\n— CaseSaathi Advocate Office"
    ),
}


def client_update(verified_facts: list[dict[str, Any]], case_info: dict[str, Any], target_language: str) -> ClientUpdateGeneration:
    lang = langs.normalize_language(target_language, "en") or "en"
    if lang not in _UPDATE_TEMPLATES:
        lang = "en"
    facts = "\n".join(f"• {f['statement']}" for f in verified_facts[:5]) or "• (No facts have been verified yet.)"
    text = _UPDATE_TEMPLATES[lang].format(
        name=case_info.get("client_name") or "Client", number=case_info.get("case_number") or "", court=case_info.get("court") or "",
        facts=facts, hearing=case_info.get("next_hearing_date") or "to be scheduled",
    )
    return ClientUpdateGeneration(update_text=text, language=lang, facts_used=[str(f["id"]) for f in verified_facts if "id" in f])
