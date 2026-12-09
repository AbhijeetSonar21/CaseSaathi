"""
Voice-first form filling: turn what an advocate said into the fields of a form.

    result = await fill_form("case", transcript, language="mr")
    result.to_dict()  ->  {"fields": {"client_name": {"value": ..., "evidence": ..., "confidence": "clear"|"check"}, ...},
                           "missing_required": [...], "follow_up_question": "..."}

The model proposes; code decides. In live mode Gemini reads the transcript and proposes values together
with the exact words it took them from (`evidence`). Every proposal is then checked in code:

  * a value is kept only if its evidence really occurs in the transcript (nothing is invented);
  * dates are resolved by the IST calendar code (services.dates), never trusted from the model;
  * phone numbers, e-mails, case numbers, enum choices and languages are validated and normalised;
  * "clear" means the value is written in the transcript as is; "check" means the advocate should look
    (a name written in another script, a relative date, a derived title).

Demo Mode uses deterministic rules over English, Hindi, Marathi and Telugu phrasing, so every form works
with no keys. Missing required fields come back in `missing_required` with one follow-up question.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional

from pydantic import BaseModel, Field

from services import dates as D
from services import languages as L
from services import translation as T
from services.ai_gateway import ai_live, generate_json, report_fail_open
from services.documents import doctypes

TEXT, DATE, PHONE, EMAIL, ENUM, LANG, LIST, CASENO = "text", "date", "phone", "email", "enum", "language", "list", "case_number"


@dataclass(frozen=True)
class FormField:
    name: str
    label: str
    kind: str = TEXT
    required: bool = False
    choices: tuple[str, ...] = ()
    question: str = ""
    hint: str = ""


CASE_TYPES = ("Civil", "Criminal", "Family", "Property", "Commercial", "Consumer", "Labour", "Writ", "Other")
ROLES = ("senior_advocate", "junior_advocate", "paralegal")
PRIORITIES = ("low", "medium", "high")
DOC_TYPES = tuple(doctypes.all_keys())

FORMS: dict[str, tuple[FormField, ...]] = {
    "case": (
        FormField("client_name", "Client name", required=True, question="What is the client's name?"),
        FormField("case_number", "Case number", CASENO, required=True, question="What is the case number?", hint="like RCS/2026/412"),
        FormField("title", "Case title", required=True, question="What should the case be called?", hint="Party vs. Party - subject"),
        FormField("court", "Court", required=True, question="Which court is it in?"),
        FormField("judge", "Judge"),
        FormField("case_type", "Case type", ENUM, choices=CASE_TYPES),
        FormField("language", "Case language", LANG, hint="language of the proceedings"),
        FormField("next_hearing_date", "Next hearing date", DATE),
        FormField("client_phone", "Client mobile", PHONE),
        FormField("client_email", "Client e-mail", EMAIL),
        FormField("client_language", "Client's language", LANG),
    ),
    "task": (
        FormField("title", "Task", required=True, question="What is the task?"),
        FormField("due_date", "Due date", DATE),
        FormField("priority", "Priority", ENUM, choices=PRIORITIES),
        FormField("description", "Details"),
        FormField("assignee", "Assign to", hint="a person's name"),
    ),
    "hearing": (
        FormField("hearing_date", "Hearing date", DATE, required=True, question="On which date was the hearing?"),
        FormField("purpose", "Purpose"),
        FormField("next_hearing_date", "Next hearing date", DATE),
        FormField("court_directions", "Court directions", LIST),
        FormField("orders_passed", "Orders passed"),
        FormField("notes", "Notes"),
    ),
    "team_member": (
        FormField("full_name", "Full name", required=True, question="What is the team member's full name?"),
        FormField("email", "E-mail", EMAIL, required=True, question="What is their e-mail address?"),
        FormField("phone", "Mobile", PHONE, required=True, question="What is their mobile number?"),
        FormField("role", "Role", ENUM, required=True, choices=ROLES, question="Is this person a senior advocate, junior advocate or paralegal?"),
        FormField("preferred_language", "Language", LANG),
    ),
    "client": (
        FormField("name", "Client name", required=True, question="What is the client's name?"),
        FormField("phone", "Mobile", PHONE),
        FormField("email", "E-mail", EMAIL),
        FormField("language", "Language", LANG),
    ),
    "draft_request": (
        FormField("doc_type", "Kind of document", ENUM, required=True, choices=DOC_TYPES, question="Which document should I prepare?"),
        FormField("language", "Language of the document", LANG),
        FormField("deponent_name", "Deponent"),
        FormField("custom_instructions", "Instructions"),
    ),
    "handover": (
        FormField("senior_instructions", "Instructions", required=True, question="What are your instructions for the junior advocate?"),
        FormField("junior_name", "Hand over to", hint="a person's name"),
    ),
}

FORM_NAMES = tuple(FORMS)


@dataclass
class FilledField:
    value: Any
    evidence: str
    confidence: str  # "clear" | "check"


@dataclass
class FillResult:
    form: str
    fields: dict[str, FilledField] = field(default_factory=dict)
    missing_required: list[str] = field(default_factory=list)
    follow_up_question: Optional[str] = None
    language: str = "en"

    def to_dict(self) -> dict:
        d: dict = {
            "form": self.form,
            "language": self.language,
            "fields": {k: {"value": v.value, "evidence": v.evidence, "confidence": v.confidence} for k, v in self.fields.items()},
            "missing_required": self.missing_required,
        }
        if self.follow_up_question:
            d["follow_up_question"] = self.follow_up_question
        return d


# ─────────────────────────────────────────────────────────────────────────────
# Normalisers and validators (shared by live and demo)
# ─────────────────────────────────────────────────────────────────────────────


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _fold(text: str) -> str:
    return _squash(T.ascii_digits(text)).lower()


def in_transcript(snippet: str, transcript: str) -> bool:
    s = _fold(snippet).strip(" .,;:!?\"'“”")
    return bool(s) and s in _fold(transcript)


_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CASENO_RE = re.compile(r"\b[A-Za-z]{1,8}(?:[.\-/][A-Za-z]{1,8}){0,3}\.?[/\-]\d{1,7}[/\-]\d{1,7}\b")


_SPOKEN_EMAIL = re.compile(
    r"((?:[a-z0-9_+\-]+(?:\s+(?:dot|point)\s+|\.))*[a-z0-9_+\-]+)\s+(?:at the rate(?: of)?|at)\s+"
    r"((?:[a-z0-9\-]+(?:\s+(?:dot|point)\s+|\.))+[a-z]{2,})"
)


def _spoken_email(text: str) -> Optional[str]:
    m = _SPOKEN_EMAIL.search(_squash(text.lower()))
    if not m:
        return None
    return re.sub(r"\s+(?:dot|point)\s+", ".", f"{m.group(1)}@{m.group(2)}")


_SPOKEN_EMAIL_SPAN = re.compile(
    r"[\w.+\-]+(?:\s+(?:dot|point)\s+[\w\-]+)*\s+(?:at the rate(?: of)?|at)\s+[\w\-]+(?:\s+(?:dot|point)\s+[\w\-]+)+", re.IGNORECASE
)


def email_evidence(text: str, email: str) -> str:
    """The words in the transcript an e-mail address came from (written or spoken)."""
    if email and email in text.lower():
        m = _EMAIL_RE.search(text)
        return m.group(0) if m else email
    m = _SPOKEN_EMAIL_SPAN.search(text)
    return m.group(0) if m else email


def norm_phone(text: str) -> Optional[str]:
    digits = re.sub(r"\D", "", T.ascii_digits(text))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    return None


def norm_email(text: str) -> Optional[str]:
    m = _EMAIL_RE.search(text or "")
    if m:
        return m.group(0).lower()
    return _spoken_email(text or "")


_ENUM_SYNONYMS = {
    "priority": {
        "high": ("high", "urgent", "important", "asap", "immediately", "top priority", "तुरंत", "ज़रूरी", "जरूरी", "अर्जंट", "तातडीचे", "అత్యవసరం", "அவசரம்"),
        "low": ("low", "not urgent", "whenever", "no hurry", "कम", "कमी", "తక్కువ"),
        "medium": ("medium", "normal", "regular", "सामान्य"),
    },
    "role": {
        "senior_advocate": ("senior advocate", "senior", "partner", "सीनियर", "वरिष्ठ"),
        "junior_advocate": ("junior advocate", "junior", "associate", "जूनियर", "कनिष्ठ"),
        "paralegal": ("paralegal", "clerk", "assistant", "पैरालीगल", "क्लर्क", "लिपिक"),
    },
    "case_type": {
        "Criminal": ("criminal", "bail", "fir", "bns", "ipc", "crpc", "फौजदारी", "आपराधिक", "క్రిమినల్"),
        "Family": ("family", "divorce", "custody", "maintenance", "matrimonial", "तलाक", "घटस्फोट", "కుటుంబ", "విడాకులు"),
        "Property": ("property", "land", "encroachment", "plot", "boundary", "7/12", "सातबारा", "जमीन", "भूमि", "జమీను", "ఆస్తి"),
        "Commercial": ("commercial", "lease", "rent", "contract", "company", "business", "व्यावसायिक", "వాణిజ్య"),
        "Consumer": ("consumer", "ग्राहक"),
        "Labour": ("labour", "labor", "employment", "wages", "श्रम"),
        "Writ": ("writ", "high court petition", "जनहित", "रिट"),
        "Civil": ("civil", "suit", "injunction", "दीवानी", "दिवाणी", "సివిల్"),
    },
    "doc_type": {
        "affidavit": ("affidavit", "शपथपत्र", "प्रतिज्ञापत्र", "అఫిడవిట్"),
        "plaint": ("plaint", "वादपत्र", "दावा", "అర్జీ"),
        "written_statement": ("written statement", "लिखित कथन", "लेखी निवेदन", "లిఖిత"),
        "legal_notice": ("legal notice", "notice", "नोटिस", "सूचना", "నోటీసు"),
        "vakalatnama": ("vakalatnama", "vakalat", "वकालतनामा", "వకాలత్"),
        "bail_application": ("bail", "जमानत", "जामीन", "బెయిల్"),
        "petition_draft": ("petition", "याचिका", "పిటిషన్"),
        "case_brief": ("case brief", "brief", "संक्षेप"),
        "case_summary": ("case summary", "summary", "सारांश"),
        "consultation_notes": ("consultation notes", "meeting notes", "notes"),
        "preparation_notes": ("preparation notes", "hearing preparation", "prep notes"),
        "chronology": ("chronology", "timeline", "list of dates", "तिथिक्रम"),
    },
}


def norm_enum(field_name: str, choices: tuple[str, ...], *texts: str) -> Optional[str]:
    table = _ENUM_SYNONYMS.get(field_name, {})
    for text in texts:
        low = _fold(text)
        if not low:
            continue
        for choice in choices:
            if low == choice.lower() or low == choice.lower().replace("_", " "):
                return choice
    for text in texts:
        low = _fold(text)
        if not low:
            continue
        # longest synonym first so "legal notice" beats "notice"
        pairs = sorted(((s, c) for c, syns in table.items() if c in choices for s in syns), key=lambda p: -len(p[0]))
        for syn, choice in pairs:
            if re.search(rf"(?<![\w]){re.escape(syn.lower())}(?![\w])", low):
                return choice
    return None


def _valid_iso(value: str) -> Optional[str]:
    try:
        d = date.fromisoformat(str(value).strip()[:10])
    except Exception:
        return None
    today = D.today_ist()
    if today - timedelta(days=366) <= d <= today + timedelta(days=366 * 5):
        return d.isoformat()
    return None


def resolve_date(text: str, *, lang: Optional[str] = None, near_hearing: bool = False) -> Optional[tuple[str, bool]]:
    """(ISO date, was_relative) for a date written or spoken in `text`; None when there is none."""
    if not text:
        return None
    hit = D.parse_date_phrase(text, base=D.today_ist(), lang=lang)
    if hit is None:
        return None
    return hit.iso, bool(hit.relative)


# ─────────────────────────────────────────────────────────────────────────────
# Live: Gemini proposes, code checks
# ─────────────────────────────────────────────────────────────────────────────


class _Proposed(BaseModel):
    name: str
    value: str
    evidence: str = ""


class _ProposedFields(BaseModel):
    fields: list[_Proposed] = Field(default_factory=list)


_SYSTEM = (
    "You fill in a form for an Indian advocate from what they just said (a voice transcript, possibly in Hindi, "
    "Marathi, Telugu, Tamil or other Indian languages, or mixed with English).\n"
    "Rules:\n"
    "1. Fill ONLY fields the speaker actually stated. Never guess or invent; leave a field out if it was not said.\n"
    "2. For every field give `evidence`: the exact words from the transcript you took it from (copy them, same script).\n"
    "3. Dates: copy the spoken date phrase as the value (for example \"next Friday\" or \"14 February 2027\"); do not convert it.\n"
    "4. Names and places: write them as in the transcript; if the transcript uses a non-Latin script keep that script.\n"
    "5. Phone numbers as digits. E-mail as written. For choice fields use exactly one of the listed choices.\n"
    "6. List fields: one item per line in `value`.\n"
    "7. Do not add commentary."
)


def _prompt(form: str, transcript: str, language: Optional[str]) -> str:
    lines = [f"FORM: {form}", f"TODAY (IST): {D.today_ist().isoformat()}", "FIELDS:"]
    for f in FORMS[form]:
        extra = f" choices: {', '.join(f.choices)}" if f.choices else ""
        hint = f" ({f.hint})" if f.hint else ""
        lines.append(f"- {f.name}: {f.label}{hint}; type {f.kind}{extra}{'; required' if f.required else ''}")
    if language:
        lines.append(f"TRANSCRIPT LANGUAGE: {T.language_instruction(language)}")
    lines.append("\nTRANSCRIPT:\n" + transcript)
    return "\n".join(lines)


def _validate(form: str, proposed: list[_Proposed], transcript: str, lang: Optional[str]) -> dict[str, FilledField]:
    spec = {f.name: f for f in FORMS[form]}
    out: dict[str, FilledField] = {}
    for p in proposed:
        f = spec.get(p.name)
        if f is None or p.name in out:
            continue
        value, evidence = _squash(p.value), _squash(p.evidence)
        if not value and not evidence:
            continue
        if f.kind != LIST and evidence and not in_transcript(evidence, transcript):
            # the evidence must be real; fall back to the value when that is verbatim
            if value and in_transcript(value, transcript):
                evidence = value
            else:
                continue
        if not evidence:
            if value and in_transcript(value, transcript):
                evidence = value
            elif p.name != "title":
                continue
        filled = _coerce(f, value, evidence, transcript, lang)
        if filled is not None:
            out[p.name] = filled
    return out


def _coerce(f: FormField, value: str, evidence: str, transcript: str, lang: Optional[str]) -> Optional[FilledField]:
    src = evidence or value
    if f.kind == DATE:
        for probe in (evidence, value, transcript if f.name.endswith("hearing_date") else ""):
            res = resolve_date(probe, lang=lang) if probe else None
            if res:
                return FilledField(res[0], evidence or value, "check" if res[1] else "clear")
        iso = _valid_iso(value)
        return FilledField(iso, evidence or value, "check") if iso and evidence else None
    if f.kind == PHONE:
        p = norm_phone(evidence) or norm_phone(value)
        return FilledField(p, evidence or value, "clear") if p else None
    if f.kind == EMAIL:
        e = norm_email(evidence) or norm_email(value)
        return FilledField(e, evidence or value, "clear" if e and e in _fold(transcript) else "check") if e else None
    if f.kind == CASENO:
        m = _CASENO_RE.search(T.ascii_digits(evidence or value))
        return FilledField(m.group(0).upper(), evidence or value, "clear") if m else None
    if f.kind == ENUM:
        c = norm_enum(f.name, f.choices, value, evidence)
        return FilledField(c, evidence or value, "clear" if c and _fold(c.replace("_", " ")) in _fold(src) else "check") if c else None
    if f.kind == LANG:
        code = L.normalize_language(value) or L.normalize_language(evidence)
        if not code:
            for tok in re.findall(r"[^\W\d_]+", f"{value} {evidence}"):
                code = L.normalize_language(tok)
                if code:
                    break
        return FilledField(code, evidence or value, "clear") if code else None
    if f.kind == LIST:
        items = [i.strip(" -•*\t") for i in re.split(r"[\n;]+", value) if i.strip(" -•*\t")]
        return FilledField(items, evidence or value, "clear") if items else None
    # free text
    confidence = "clear" if in_transcript(value, transcript) else "check"
    return FilledField(value, evidence or value, confidence)


# ─────────────────────────────────────────────────────────────────────────────
# Demo Mode: deterministic extraction
# ─────────────────────────────────────────────────────────────────────────────

_CAP_WORD = r"[A-Z][a-zA-Z'’]+"
_NAME_WORDS = rf"{_CAP_WORD}(?:\s+{_CAP_WORD}){{0,2}}"
_HONORIFIC = r"(?:Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.?|Shree|Sri|Dr\.?)?\s*"
_NOT_NAMES = {
    "Pune", "Mumbai", "Delhi", "Nashik", "Hyderabad", "Court", "Civil", "High", "District", "Session", "Sessions", "Family", "Supreme",
    "The", "New", "Case", "Please", "Remind", "Create", "Add", "Task", "Next", "Hearing", "Friday", "Monday", "Tuesday", "Wednesday",
    "Thursday", "Saturday", "Sunday", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
    "November", "December", "Today", "Tomorrow", "Client", "Against", "Versus", "For", "In", "At", "Before", "On", "Draft", "Prepare",
}
_INDIC_NAME = r"[ऀ-ॿఀ-౿஀-௿]+(?:\s+[ऀ-ॿఀ-౿஀-௿]+){0,2}"
_CLIENT_WORDS = r"(?:client|customer|for|named|called|name\s+is|name's|नया\s+केस|नवीन\s+केस|नया\s+मुवक्किल|मुवक्किल|अशील|अशिलाचे नाव|ग्राहक|క్లయింట్|கட்சிக்காரர்|நாம்)"
_AGAINST_WORDS = r"(?:against|versus|vs\.?|v/s|विरुद्ध|विरोधात|खिलाफ|ప్రతివాది|ఎదుట|எதிராக)"
_STOP_INDIC = {"के", "की", "का", "ने", "को", "से", "में", "है", "हैं", "आहे", "आणि", "और", "व", "चे", "ची", "चा", "विरुद्ध", "खिलाफ", "साठी", "लिए"}


def _clean_name(raw: str) -> str:
    words = [w for w in re.split(r"\s+", raw.strip()) if w not in _NOT_NAMES and w not in _STOP_INDIC]
    return " ".join(words).strip(" .,'’")


def _first(rx: re.Pattern, text: str, group: int = 1) -> Optional[tuple[str, str]]:
    m = rx.search(text)
    return (m.group(group), m.group(0)) if m else None


def _demo_person_after(text: str, trigger: str, *, indic_ok: bool = True) -> Optional[tuple[str, str]]:
    """A capitalised (or Indic-script) name right after a trigger word."""
    for rx in (
        re.compile(rf"(?i:{trigger})(?:\s+(?i:is|are))?\s+{_HONORIFIC}({_NAME_WORDS})"),
        re.compile(rf"(?i:{trigger})(?:\s+(?i:is|are))?\s+({_INDIC_NAME})") if indic_ok else None,
    ):
        if rx is None:
            continue
        m = rx.search(text)
        if m:
            name = _clean_name(m.group(1))
            if name:
                return name, m.group(0)
    return None


def _demo_courts(text: str) -> Optional[tuple[str, str]]:
    m = re.search(
        r"\b(?:in|at|before|का|के|पुणे|court is)?\s*((?:[A-Z][a-z]+\s+){0,3}(?:High Court|District Court|Civil Court|Sessions Court|Family Court|"
        r"Consumer (?:Forum|Commission)|Magistrate(?:'s)? Court|Tribunal|Supreme Court|Court))\b",
        text,
    )
    if m:
        court = re.sub(r"^(?:In|At|Before|The)\s+", "", m.group(1).strip())
        return court, m.group(1)
    m = re.search(r"([ऀ-ॿఀ-౿]+\s+(?:दीवानी|दिवाणी|जिल्हा|सत्र|उच्च)?\s*(?:न्यायालय|कोर्ट|కోర్టు|న్యాయస్థానం))", text)
    return (m.group(1).strip(), m.group(1)) if m else None


def _demo_title(client: Optional[str], opposite: Optional[str], case_type: Optional[str], text: str) -> Optional[tuple[str, str]]:
    m = re.search(rf"({_CAP_WORD})\s+(?i:vs\.?|versus|v/s|v\.|against)\s+({_CAP_WORD})", text)
    if m:
        left, right = m.group(1), m.group(2)
        topic = f" — {case_type}" if case_type else ""
        return f"{left} vs. {right}{topic}", m.group(0)
    if client and opposite:
        c = client.split()[-1]
        o = opposite.split()[-1]
        topic = f" — {case_type}" if case_type else ""
        return f"{c} vs. {o}{topic}", f"{client} … {opposite}"
    return None


def _demo_hearing_dates(text: str, lang: Optional[str]) -> tuple[Optional[tuple[str, bool, str]], Optional[tuple[str, bool, str]]]:
    """(hearing_date, next_hearing_date) as (iso, relative, evidence)."""
    anchor = re.search(
        r"(next hearing|next date|adjourned to|listed (?:on|for)|अगली सुनवाई|अगली तारीख|पुढील सुनावणी|पुढची तारीख|తదుపరి విచారణ|அடுத்த விசாரணை)", text, re.IGNORECASE
    )
    nxt = None
    if anchor:
        tail = text[anchor.start(): anchor.end() + 90]
        hit = D.parse_date_phrase(tail[len(anchor.group(0)):], base=D.today_ist(), lang=lang)
        if hit:
            # the evidence is the words as spoken, from the trigger through the date ("next date is 14 December 2026")
            at = tail.find(hit.text, len(anchor.group(0)))
            spoken = tail[: at + len(hit.text)] if at >= 0 else f"{anchor.group(0)} {hit.text}"
            nxt = (hit.iso, bool(hit.relative), spoken.strip())
    head = text[: anchor.start()] if anchor else text
    head = re.sub(r"\b(?:within|in|after|for)\s+\d+\s+(?:days?|weeks?|months?)\b", " ", head, flags=re.IGNORECASE)
    cur = None
    hit = D.parse_date_phrase(head, base=D.today_ist(), lang=lang)
    if hit:
        cur = (hit.iso, bool(hit.relative), hit.text)
    return cur, nxt


def _demo_priority(text: str) -> Optional[tuple[str, str]]:
    low = text.lower()
    for choice, syns in _ENUM_SYNONYMS["priority"].items():
        for syn in sorted(syns, key=len, reverse=True):
            if re.search(rf"(?<![\w]){re.escape(syn.lower())}(?![\w])", low) and choice != "medium":
                return choice, syn
    return None


_TASK_LEAD = re.compile(
    r"^\s*(?:please\s+)?(?:remind\s+me\s+(?:to|about|of|for)|create\s+(?:a\s+)?task\s+(?:to|for|called)?|add\s+(?:a\s+)?task\s+(?:to|for|called)?|"
    r"set\s+(?:a\s+)?reminder\s+(?:to|about|for)|new\s+task[:,]?|task[:,]?|mujhe\s+yaad\s+dilana|मुझे\s+याद\s+दिलाओ|मला\s+आठवण\s+करून\s+द्या|"
    r"नया\s+कार्य|नवीन\s+काम)\s*",
    re.IGNORECASE,
)
_TASK_TRAIL = re.compile(
    r"\s*(?:[,.]?\s*)?(?:(?:for|in)\s+the\s+[\w\s]{2,40}?\s+(?:case|matter)\b)?\s*"
    r"(?:(?:by|before|on|due|till|until)\s+(?:this\s+|next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|\d{1,2}(?:st|nd|rd|th)?\s+\w+(?:\s+\d{4})?|\w+\s+\d{1,2}(?:st|nd|rd|th)?)"
    r"|tomorrow|today|next\s+(?:week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|this\s+(?:week|friday|monday))\s*[.!]?\s*$",
    re.IGNORECASE,
)


_PRIORITY_TAIL = re.compile(
    r"[,;.]?\s*(?:(?:it\s+is|this\s+is|its|it's|और\s+यह|हे)\s+)?(?:very\s+)?(?:urgent(?:ly)?|asap|high\s+priority|top\s+priority|important)\s*[.!]?\s*$",
    re.IGNORECASE,
)


def clean_task_title(text: str) -> str:
    t = _PRIORITY_TAIL.sub("", text.strip())
    t = _TASK_LEAD.sub("", t.strip())
    t = _TASK_TRAIL.sub("", t).strip(" ,.-")
    t = re.sub(r"\s+(?:for|in)\s+the\s+[\w\s]{2,30}?\s+(?:case|matter)\s*$", "", t, flags=re.IGNORECASE).strip(" ,.-")
    t = t or text.strip()
    return t[:1].upper() + t[1:]


def _lang_mention(text: str) -> Optional[tuple[str, str]]:
    for m in re.finditer(r"(?:speaks?|language|in|भाषा|మాట్లాడతారు)\s+([A-Za-zऀ-෿]+)", text, re.IGNORECASE):
        code = L.normalize_language(m.group(1))
        if code and code != "en":
            return code, m.group(0)
    for m in re.finditer(r"\b(Hindi|Marathi|Telugu|Tamil|Kannada|Malayalam|Gujarati|Bengali|Punjabi|Odia|English|हिंदी|मराठी|తెలుగు|தமிழ்)\b", text):
        code = L.normalize_language(m.group(1))
        if code:
            return code, m.group(0)
    return None


def _demo_fill(form: str, transcript: str, lang: Optional[str]) -> dict[str, FilledField]:
    text = _squash(transcript)
    out: dict[str, FilledField] = {}
    spec = {f.name: f for f in FORMS[form]}

    def put(name: str, value: Any, evidence: str, confidence: str = "clear") -> None:
        if name in spec and value not in (None, "", []) and name not in out:
            out[name] = FilledField(value, evidence, confidence)

    phone = re.search(r"(?<!\d)(?:\+?91[\s-]?)?[6-9](?:[\s-]?\d){9}(?!\d)", T.ascii_digits(text))
    email = norm_email(text)
    case_no = _CASENO_RE.search(T.ascii_digits(text))
    language = _lang_mention(text)
    priority = _demo_priority(text)

    if form == "case":
        client = _demo_person_after(text, _CLIENT_WORDS)
        opposite = _demo_person_after(text, _AGAINST_WORDS)
        if client:
            put("client_name", client[0], client[0], "clear" if in_transcript(client[0], text) else "check")
        court = _demo_courts(text)
        if court:
            put("court", court[0], court[1])
        if case_no:
            put("case_number", case_no.group(0).upper(), case_no.group(0))
        ctype = norm_enum("case_type", CASE_TYPES, text)
        if ctype:
            put("case_type", ctype, ctype, "check")
        title = _demo_title(client[0] if client else None, opposite[0] if opposite else None, None, text)
        if title:
            put("title", title[0], title[1], "check")
        if phone:
            put("client_phone", norm_phone(phone.group(0)), phone.group(0))
        if email:
            put("client_email", email, email_evidence(text, email))
        if language:
            put("client_language", language[0], language[1])
        _, nxt = _demo_hearing_dates(text, lang)
        if nxt:
            put("next_hearing_date", nxt[0], nxt[2], "check" if nxt[1] else "clear")
        else:
            hit = D.parse_date_phrase(text, base=D.today_ist(), lang=lang)
            if hit:
                put("next_hearing_date", hit.iso, hit.text, "check" if hit.relative else "clear")
        judge = _demo_person_after(text, r"(?:judge|justice|before\s+hon'?ble|न्यायाधीश|న్యాయమూర్తి)")
        if judge:
            put("judge", judge[0], judge[1])
    elif form == "task":
        put("title", clean_task_title(text), text, "clear" if clean_task_title(text).lower() in text.lower() else "check")
        hit = D.parse_date_phrase(text, base=D.today_ist(), lang=lang)
        if hit:
            put("due_date", hit.iso, hit.text, "check" if hit.relative else "clear")
        if priority:
            put("priority", priority[0], priority[1])
        who = _demo_person_after(text, r"(?:assign(?:ed)?\s+to|give\s+to|for)", indic_ok=False)
        if who and who[0] not in ("Friday", "Monday"):
            put("assignee", who[0], who[1], "check")
    elif form == "hearing":
        cur, nxt = _demo_hearing_dates(text, lang)
        if cur:
            put("hearing_date", cur[0], cur[2], "check" if cur[1] else "clear")
        elif re.search(r"\b(today|आज|ఈరోజు|ఇవాళ|இன்று)\b", text, re.IGNORECASE):
            put("hearing_date", D.today_ist().isoformat(), "today", "check")
        if nxt:
            put("next_hearing_date", nxt[0], nxt[2], "check" if nxt[1] else "clear")
        sentences = [s.strip() for s in re.split(r"(?<=[.।!?])\s+", text) if s.strip()]
        directions = [s for s in sentences if re.search(r"\b(directed|ordered|direction|submit|file|produce|adjourn)\w*|निर्देश|आदेश|ఆదేశ", s, re.IGNORECASE)]
        if directions:
            put("court_directions", directions, directions[0])
        put("notes", text, text[:80], "clear")
    elif form == "team_member":
        who = _demo_person_after(text, r"(?:add|new|named|called|name\s+is|member|नाम|नाव|పేరు)", indic_ok=True)
        if who:
            put("full_name", who[0], who[1], "clear" if in_transcript(who[0], text) else "check")
        if email:
            put("email", email, email_evidence(text, email))
        if phone:
            put("phone", norm_phone(phone.group(0)), phone.group(0))
        role = norm_enum("role", ROLES, text)
        if role:
            put("role", role, role.replace("_", " "), "check")
        if language:
            put("preferred_language", language[0], language[1])
    elif form == "client":
        who = _demo_person_after(text, r"(?:client|named|called|name\s+is|for|add|new|मुवक्किल|अशील|क్లయింట్)")
        if who:
            put("name", who[0], who[1], "clear" if in_transcript(who[0], text) else "check")
        if phone:
            put("phone", norm_phone(phone.group(0)), phone.group(0))
        if email:
            put("email", email, email_evidence(text, email))
        if language:
            put("language", language[0], language[1])
    elif form == "draft_request":
        dt = norm_enum("doc_type", DOC_TYPES, text)
        if dt:
            put("doc_type", dt, dt.replace("_", " "), "check")
        if language:
            put("language", language[0], language[1])
        dep = _demo_person_after(text, r"(?:deponent|affiant|on behalf of|for)")
        if dep:
            put("deponent_name", dep[0], dep[1], "check")
        put("custom_instructions", text, text[:80])
    elif form == "handover":
        put("senior_instructions", text, text[:80])
        who = _demo_person_after(text, r"(?:hand\s*over\s+to|assign(?:ed)?\s+to|to\s+junior|for\s+junior)", indic_ok=False)
        if who:
            put("junior_name", who[0], who[1], "check")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────


class VoiceFillError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


async def fill_form(form: str, transcript: str, language: Optional[str] = None) -> FillResult:
    if form not in FORMS:
        raise VoiceFillError("That form can't be filled by voice.")
    text = _squash(transcript)
    if not text:
        raise VoiceFillError("I didn't catch anything. Please say it again.")
    if len(text) > 8000:
        raise VoiceFillError("That was too long to read in one go. Please say it in parts.", 413)
    lang = L.normalize_language(language) if language else None
    if lang is None:
        lang = (await T.detect_language(text, allow_remote=False)).code

    if ai_live():
        res = await generate_json("intake", prompt=_prompt(form, text, lang), schema=_ProposedFields, system=_SYSTEM, max_output_tokens=2048)
        if res.ok and res.data is not None:
            fields = _validate(form, res.data.fields, text, lang)
        else:
            report_fail_open("voice_fill", "gemini_failed", "QUALITY", res.error)
            raise VoiceFillError("Couldn't read that right now. Try again, or type it in.", 503)
    else:
        fields = _demo_fill(form, text, lang)

    spec = FORMS[form]
    missing = [f.name for f in spec if f.required and f.name not in fields]
    question = next((f.question for f in spec if f.name in missing and f.question), None)
    return FillResult(form=form, fields=fields, missing_required=missing, follow_up_question=question, language=lang or "en")
