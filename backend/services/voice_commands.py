"""
The global voice command bar: one spoken (or typed) sentence in any Indian language -> an action.

    result = await run_voice_command(session, user, "Remind me to collect the 7/12 extract for the Patil case by Friday")

What it decides, and who decides
  * intent (create_task, set_reminder, schedule_hearing, open_case, ask_question, create_case, translate,
    unknown): proposed by Gemini in live mode, by keyword rules in Demo Mode (English, Hindi, Marathi, Telugu).
  * which case: ALWAYS decided by code. Names, topic words and case numbers in the command are scored against
    each of the user's own cases; a case is chosen only when it clearly beats every other. When the command
    could mean several cases the answer is `candidates` and no case is chosen, so a task is never filed under
    the wrong client. Indian-script names ("पाटील", "రెడ్డి") are matched to Latin names by sound.
  * dates: ALWAYS resolved by the IST calendar code (services.dates) from the words spoken.
  * the case form for "new case ...": filled by services.voice_intake (evidence-checked).

The response keeps every field of the old endpoint and adds the extended ones (see docs/revamp/06-features-contract.md).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Optional

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import Brief, Case, CaseParticipant, CaseStatus, User
from services import dates as D
from services import languages as L
from services import translation as T
from services import voice_intake as V
from services.ai_gateway import ai_live, generate_json, report_fail_open
from services.categorizer import AI_ASSISTED_LABEL
from services.entity_translation import ENTITY_TYPES

INTENTS = ("create_task", "set_reminder", "schedule_hearing", "open_case", "ask_question", "create_case", "translate", "unknown")
UNKNOWN_MESSAGE = "I couldn't tell what to do. Try “Remind me to … by Friday”, “Open the Patil case” or “New case for …”."
AMBIGUOUS_MESSAGE = "More than one case could match. Pick the right one."
NO_CASE_MESSAGE = "Which case is this for? Pick one."


# ─────────────────────────────────────────────────────────────────────────────
# Case matching (code decides)
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class CaseRef:
    id: str
    case_number: str
    title: str
    client_name: str = ""
    aliases: list[str] = field(default_factory=list)  # other names on the case (parties)

    def public(self) -> dict:
        return {"id": self.id, "case_number": self.case_number, "title": self.title, "client_name": self.client_name}


_STOP = {
    "vs", "v", "the", "and", "of", "in", "for", "case", "matter", "dispute", "civil", "criminal", "suit", "mr", "mrs", "ms", "shri", "smt",
    "to", "on", "at", "a", "an", "re", "with", "against", "about", "file", "court", "plaintiff", "defendant", "petitioner", "respondent",
    "client", "senior", "junior", "advocate", "owner", "registered", "alleged", "party", "pune", "mumbai",
}
# Python's \w leaves out Indic vowel signs (matras), which would cut "पाटिल" into single letters; the Indic blocks
# are added back (the danda U+0964/0965 is punctuation and still separates words).
_WORD_RE = re.compile(r"(?:[^\W_]|[\u0900-\u0963\u0966-\u0DFF\u200c\u200d])+", re.UNICODE)

# vowels and glides disappear from the sound skeleton; the aspirate h is folded into the consonant before it
_LATIN_DIGRAPHS = (("chh", "c"), ("ch", "c"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"), ("ph", "p"), ("bh", "b"), ("jh", "j"), ("ck", "k"), ("q", "k"))
_BRAHMIC_FOLD = {
    "kh": "k", "gh": "g", "ngh": "n", "ng": "n", "chh": "c", "ch": "c", "c": "c", "jh": "j", "ny": "n", "tth": "t", "tt": "t", "ddh": "d", "dd": "d",
    "nn": "n", "th": "t", "dh": "d", "ph": "p", "bh": "b", "sh": "s", "ss": "s", "ll": "l", "lll": "l", "rr": "r", "h": "", "y": "", "w": "", "v": "v",
}
_BRAHMIC_VOWEL_TOKENS = {"A", "AA", "I", "II", "U", "UU", "E", "EE", "AI", "O", "OO", "AU", "VOCALIC", "AE", "AO"}


def _latin_skeleton(word: str) -> str:
    w = unicodedata.normalize("NFKD", word.lower())
    w = "".join(c for c in w if c.isascii() and c.isalpha())
    for src, dst in _LATIN_DIGRAPHS:
        w = w.replace(src, dst)
    w = re.sub(r"[aeiouyhw]", "", w)
    return re.sub(r"(.)\1+", r"\1", w)


def _brahmic_skeleton(word: str) -> str:
    cons: list[str] = []
    for ch in unicodedata.normalize("NFC", word):
        name = unicodedata.name(ch, "")
        parts = name.split()
        if not parts:
            continue
        last = parts[-1]
        if "LETTER" in parts and last.endswith("A") and last not in _BRAHMIC_VOWEL_TOKENS and len(last) > 1:
            base = last[:-1].lower()
            cons.append(_BRAHMIC_FOLD.get(base, base))
        elif last in ("ANUSVARA", "CANDRABINDU"):
            continue
    return re.sub(r"(.)\1+", r"\1", "".join(cons))


def _skeleton(word: str) -> str:
    return _latin_skeleton(word) if word.isascii() else _brahmic_skeleton(word)


def _tokens(text: str) -> list[str]:
    return [t.lower() if t.isascii() else t for t in _WORD_RE.findall(unicodedata.normalize("NFC", text or ""))]


def _alias_table(cases: list[CaseRef]) -> dict[str, dict[str, float]]:
    """token -> {case_id: weight}. Names weigh 3, topic words 1, a case number's distinct parts are handled separately."""
    table: dict[str, dict[str, float]] = {}

    def add(case_id: str, token: str, weight: float) -> None:
        if len(token) < 3 or token in _STOP or token.isdigit():
            return
        cur = table.setdefault(token, {})
        cur[case_id] = max(cur.get(case_id, 0.0), weight)

    for c in cases:
        title = c.title or ""
        parts = re.split(r"\s+[—–]\s+|\s+-\s+|:\s+", title, maxsplit=1)
        head, tail = parts[0], parts[1] if len(parts) > 1 else ""
        for t in _tokens(head):
            add(c.id, t, 3.0)
        for t in _tokens(tail):
            add(c.id, t, 1.0)
        for t in _tokens(c.client_name):
            add(c.id, t, 3.0)
        for alias in c.aliases:
            for t in _tokens(alias):
                add(c.id, t, 3.0)
    return table


def _token_matches(spoken: str, alias: str) -> bool:
    if spoken == alias:
        return True
    if spoken.isascii() and alias.isascii():
        return len(alias) >= 5 and len(spoken) >= 5 and SequenceMatcher(None, spoken, alias).ratio() >= 0.88
    if not spoken.isascii():
        sk = _skeleton(spoken)
        return len(sk) >= 2 and len(alias) >= 4 and sk == _latin_skeleton(alias)
    return False


_CASE_NO_RE = re.compile(r"\b[A-Za-z]{1,8}(?:[.\-/][A-Za-z]{1,8}){0,3}\.?[/\-]\d{1,7}[/\-]\d{1,7}\b")


def _norm_case_no(s: str) -> str:
    return re.sub(r"[\s.\-]+", "", s.upper()).replace("\\", "/")


@dataclass
class MatchResult:
    matched: Optional[CaseRef] = None
    candidates: list[tuple[CaseRef, str]] = field(default_factory=list)  # (case, plain-language reason)


def match_case(text: str, cases: list[CaseRef], hint: Optional[str] = None) -> MatchResult:
    """Pick the case a command is about, or list the candidates. Never guesses between close cases."""
    if not cases:
        return MatchResult()
    text_all = T.ascii_digits(f"{text} {hint or ''}")
    spoken = [t for t in dict.fromkeys(_tokens(text_all)) if t not in _STOP and not t.isdigit()]
    table = _alias_table(cases)
    scores: dict[str, float] = {c.id: 0.0 for c in cases}
    why: dict[str, list[str]] = {c.id: [] for c in cases}

    # case numbers: exact (or digits-only after "case number / no.")
    wanted = {_norm_case_no(m.group(0)) for m in _CASE_NO_RE.finditer(text_all)}
    for c in cases:
        if c.case_number and _norm_case_no(c.case_number) in wanted:
            scores[c.id] += 6.0
            why[c.id].append(f"Case number {c.case_number}")

    for sp in spoken:
        hits: dict[str, tuple[float, str]] = {}
        for alias, per_case in table.items():
            if _token_matches(sp, alias):
                for cid, w in per_case.items():
                    if cid not in hits or w > hits[cid][0]:
                        hits[cid] = (w, alias)
        if not hits:
            continue
        for cid, (w, alias) in hits.items():
            scores[cid] += w / len(hits)  # a word that fits several cases is weak evidence for each
            why[cid].append(alias.title())

    ranked = sorted(cases, key=lambda c: -scores[c.id])
    top = scores[ranked[0].id]
    second = scores[ranked[1].id] if len(ranked) > 1 else 0.0
    if top >= 1.0 and top - second >= max(0.75, 0.34 * top):
        return MatchResult(matched=ranked[0])
    if top > 0:
        cands = [(c, "Matches " + ", ".join(list(dict.fromkeys(why[c.id]))[:3])) for c in ranked if scores[c.id] >= 0.5 * top][:4]
        if len(cands) == 1 and top >= 1.0:
            return MatchResult(matched=cands[0][0])
        return MatchResult(candidates=cands)
    if len(cases) == 1:
        return MatchResult(matched=cases[0])
    return MatchResult()


# ─────────────────────────────────────────────────────────────────────────────
# Intent (live: Gemini proposes; Demo Mode: keyword rules)
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Parsed:
    intent: str = "unknown"
    case_query: Optional[str] = None
    task_title: Optional[str] = None
    due_phrase: Optional[str] = None
    priority: Optional[str] = None
    hearing_purpose: Optional[str] = None
    question: Optional[str] = None
    target_language: Optional[str] = None
    entity_type: Optional[str] = None
    provider: str = "mock"


_WH = (
    r"(?:what|when|who|whom|where|which|why|how|is|are|was|were|does|do|did|can|could|has|have|tell me|find|search|explain|summari[sz]e|"
    r"क्या|कब|कौन|कहाँ|कहां|कितना|कितने|कैसे|क्यों|काय|कधी|कोण|कुठे|किती|कसे|का|ఏమి|ఏంటి|ఎప్పుడు|ఎవరు|ఎక్కడ|ఎంత|ఎలా|என்ன|எப்போது|யார்|எங்கே)"
)
_RX = {
    "create_case": re.compile(
        r"\b(?:new|create|add|start|open\s+a\s+new)\s+(?:a\s+|an\s+)?(?:case|matter|file)\b|नया\s+केस|नवीन\s+केस|नया\s+मामला|కొత్త\s+కేసు|புதிய\s+வழக்கு", re.IGNORECASE
    ),
    "translate": re.compile(r"\btranslate\b|\bread\s+(?:this|it|the\s+\w+)\s+in\b|अनुवाद|भाषांतर|అనువదించ|மொழிபெயர்", re.IGNORECASE),
    "open_case": re.compile(
        r"^\s*(?:please\s+)?(?:open|go\s+to|take\s+me\s+to|switch\s+to|खोलो|खोलें|उघडा|ఓపెన్|తెరవండి|திற)\b|^\s*show(?:\s+me)?(?:\s+the)?\s+[\w\s']+?\s+(?:case|matter|file)\s*$",
        re.IGNORECASE,
    ),
    "remind": re.compile(r"\bremind(?:er)?\b|\balert\s+me\b|याद\s+दिला|आठवण|గుర్తు\s*చేయ|நினைவூட்ட|yaad\s+dila", re.IGNORECASE),
    "hearing": re.compile(r"\bhearing\b|सुनवाई|सुनावणी|విచారణ|விசாரணை|\bsunwai\b|\bsunavani\b", re.IGNORECASE),
    "task": re.compile(r"\b(?:task|todo|to-do|to\s+do)\b|कार्य|काम\b|పని\b|பணி", re.IGNORECASE),
    "question": re.compile(rf"^\s*(?:please\s+)?{_WH}\b|\?\s*$", re.IGNORECASE),
    "verb": re.compile(
        r"^\s*(?:please\s+)?(?:collect|file|draft|call|obtain|send|prepare|submit|check|get|book|arrange|follow\s+up|review|update|email|schedule|meet|visit|pay|serve)\b",
        re.IGNORECASE,
    ),
}
_ENTITY_WORDS = (
    ("handover", ("handover", "hand over", "हैंडओवर", "हस्तांतरण")),
    ("consultation_summary", ("summary", "सारांश", "सारांश")),
    ("snapshot", ("snapshot", "overview")),
    ("transcript", ("transcript", "conversation", "बातचीत", "संभाषण")),
    ("client_update", ("client update", "update to the client", "message to the client")),
    ("legal_doc", ("draft", "document", "affidavit", "notice", "petition", "plaint")),
    ("timeline", ("timeline", "chronology")),
    ("hearing", ("hearing",)),
    ("fact", ("fact", "facts")),
)


def _detect_entity(text: str) -> Optional[str]:
    low = text.lower()
    for entity, words in _ENTITY_WORDS:
        if any(w in low for w in words):
            return entity
    return None


def _language_in(text: str) -> Optional[str]:
    for m in re.finditer(r"\b(?:in|into|to)\s+([A-Za-z]+)\b|([ऀ-෿]+)\s*(?:में|मध्ये|లో|இல்)", text):
        code = L.normalize_language(m.group(1) or m.group(2))
        if code:
            return code
    for m in re.finditer(r"\b(Hindi|Marathi|Telugu|Tamil|Kannada|Malayalam|Gujarati|Bengali|Punjabi|Odia|English|Urdu)\b", text, re.IGNORECASE):
        code = L.normalize_language(m.group(1))
        if code:
            return code
    for native in ("हिंदी", "मराठी", "తెలుగు", "தமிழ்", "ಕನ್ನಡ", "മലയാളം", "ગુજરાતી", "বাংলা", "ਪੰਜਾਬੀ"):
        if native in text:
            return L.normalize_language(native)
    return None


def _rules_parse(text: str) -> Parsed:
    p = Parsed(provider="mock")
    low = text.strip()
    if _RX["create_case"].search(low):
        p.intent = "create_case"
    elif _RX["translate"].search(low):
        p.intent = "translate"
        p.target_language = _language_in(low)
        p.entity_type = _detect_entity(low) or "consultation_summary"
    elif _RX["question"].search(low) and not _RX["remind"].search(low):
        p.intent = "ask_question"
        p.question = low
    elif _RX["open_case"].search(low):
        p.intent = "open_case"
    elif _RX["remind"].search(low):
        p.intent = "set_reminder"
    elif _RX["hearing"].search(low) and not _RX["task"].search(low):
        p.intent = "schedule_hearing"
    elif _RX["task"].search(low) or _RX["verb"].search(low):
        p.intent = "create_task"
    else:
        p.intent = "create_task" if len(low.split()) >= 3 else "unknown"
    if p.intent in ("create_task", "set_reminder"):
        p.task_title = V.clean_task_title(low)
    if p.intent == "schedule_hearing":
        m = re.search(r"(?:purpose|for|to)\s+(?:is\s+|be\s+)?([A-Za-z][A-Za-z ]{2,40})$", low)
        if m and not re.search(r"\b(case|matter)\b", m.group(1), re.IGNORECASE):
            p.hearing_purpose = m.group(1).strip().capitalize()
    pr = V._demo_priority(low)
    p.priority = pr[0] if pr else None
    p.due_phrase = low
    return p


class _CommandOut(BaseModel):
    intent: str
    case_query: Optional[str] = None
    task_title: Optional[str] = None
    due_phrase: Optional[str] = None
    priority: Optional[str] = None
    hearing_purpose: Optional[str] = None
    question: Optional[str] = None
    target_language: Optional[str] = None
    entity_type: Optional[str] = None


_SYSTEM = (
    "You read one sentence an Indian advocate said to a case-management assistant (English, Hindi, Marathi, Telugu, Tamil or mixed) "
    "and decide what they want.\n"
    "intent is one of: create_task, set_reminder, schedule_hearing, open_case, ask_question, create_case, translate, unknown.\n"
    "- create_task / set_reminder: task_title is the thing to do, short, in the language spoken, WITHOUT the date and WITHOUT the case name.\n"
    "- due_phrase: the exact words that give the date (for example \"by next Friday\"), copied from the sentence; empty if none.\n"
    "- schedule_hearing: hearing_purpose is the purpose if stated.\n"
    "- ask_question: question is the question, in the language spoken.\n"
    "- translate: target_language (a language name) and entity_type (one of consultation_summary, snapshot, transcript, handover, client_update, "
    "legal_doc, timeline, hearing, fact).\n"
    "- case_query: the words that name the case or client (person names, a place, a case number), written in Latin letters when you can; empty if none.\n"
    "- priority: low, medium or high only if the speaker said so.\n"
    "Never invent. If the sentence is not a request for one of these, intent is unknown."
)


async def _live_parse(text: str) -> Optional[Parsed]:
    res = await generate_json(
        "command", prompt=f"TODAY (IST): {D.today_ist().isoformat()}\nSENTENCE: {text}", schema=_CommandOut, system=_SYSTEM, max_output_tokens=512
    )
    if not res.ok or res.data is None:
        report_fail_open("voice_command", "gemini_failed", "QUALITY", res.error)
        return None
    d = res.data
    intent = d.intent if d.intent in INTENTS else "unknown"
    return Parsed(
        intent=intent,
        case_query=(d.case_query or "").strip() or None,
        task_title=(d.task_title or "").strip() or None,
        due_phrase=(d.due_phrase or "").strip() or None,
        priority=(d.priority or "").strip().lower() or None,
        hearing_purpose=(d.hearing_purpose or "").strip() or None,
        question=(d.question or "").strip() or None,
        target_language=(d.target_language or "").strip() or None,
        entity_type=(d.entity_type or "").strip() or None,
        provider="gemini",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────


async def _load_case_refs(session: AsyncSession, user: User) -> list[CaseRef]:
    res = await session.execute(
        select(Case)
        .join(CaseParticipant, CaseParticipant.case_id == Case.id)
        .options(selectinload(Case.client))
        .where(CaseParticipant.user_id == user.id, Case.deleted_at.is_(None), Case.status == CaseStatus.ACTIVE)
    )
    cases = list(res.scalars().unique().all())
    refs = {
        str(c.id): CaseRef(str(c.id), c.case_number, c.title, c.client.name if c.client else "") for c in cases
    }
    if cases:
        brief_rows = await session.execute(select(Brief.case_id, Brief.parties).where(Brief.case_id.in_([c.id for c in cases])))
        for case_id, parties in brief_rows.all():
            for party in parties or []:
                if isinstance(party, str):
                    name = re.split(r"\s*[\(—–-]\s*", party, maxsplit=1)[0].strip()
                    if name:
                        refs[str(case_id)].aliases.append(name)
    return list(refs.values())


async def interpret_command(text: str, cases: list[CaseRef]) -> dict[str, Any]:
    """The full response for one command (without the fields the router adds)."""
    today = D.today_ist()
    original = (text or "").strip()
    lang = (await T.detect_language(original, allow_remote=False)).code if original else "en"
    out: dict[str, Any] = {
        "intent": "unknown", "case_query": None, "matched_case_id": None, "matched_case_title": None, "matched_case_number": None,
        "task_title": None, "due_date": None, "ist_reference_date": today.isoformat(), "candidates": [], "priority": None,
        "hearing_date": None, "hearing_purpose": None, "question": None, "target_language": None, "entity_type": None,
        "case_fields": None, "message": None, "original_text": original, "language": lang,
    }
    if not original:
        out["message"] = UNKNOWN_MESSAGE
        return out

    parsed: Optional[Parsed] = None
    if ai_live():
        parsed = await _live_parse(original)
    if parsed is None:
        parsed = _rules_parse(original)
        # a rules parse inside live mode is still the user's own words, parsed deterministically
    intent = parsed.intent if parsed.intent in INTENTS else "unknown"
    out["intent"] = intent
    out["provider"] = parsed.provider

    # dates: code, never the model
    due_source = parsed.due_phrase or original
    due = D.parse_date_phrase(due_source, base=today, lang=lang) or (D.parse_date_phrase(original, base=today, lang=lang) if due_source != original else None)
    if intent in ("create_task", "set_reminder"):
        out["task_title"] = parsed.task_title or V.clean_task_title(original)
        out["due_date"] = due.iso if due else None
        out["priority"] = V.norm_enum("priority", V.PRIORITIES, parsed.priority or "") or (V._demo_priority(original) or (None,))[0]
    elif intent == "schedule_hearing":
        hd = D.resolve_date_near(original, base_date=today, lang=lang)
        out["hearing_date"] = hd
        out["due_date"] = hd
        out["hearing_purpose"] = parsed.hearing_purpose
    elif intent == "ask_question":
        out["question"] = parsed.question or original
    elif intent == "translate":
        code = L.normalize_language(parsed.target_language) if parsed.target_language else None
        out["target_language"] = code
        ent = parsed.entity_type if parsed.entity_type in ENTITY_TYPES else _detect_entity(original)
        out["entity_type"] = ent or "consultation_summary"
        if not code:
            out["message"] = "Which language should I translate it to?"
    elif intent == "create_case":
        try:
            filled = await V.fill_form("case", original, lang)
            out["case_fields"] = filled.to_dict()["fields"]
            out["missing_required"] = filled.missing_required
            if filled.follow_up_question:
                out["follow_up_question"] = filled.follow_up_question
        except V.VoiceFillError as exc:
            out["message"] = exc.message

    # which case: code decides
    out["case_query"] = parsed.case_query or _rules_case_query(original, cases)
    if intent != "create_case":
        if intent == "unknown":
            out["message"] = UNKNOWN_MESSAGE
        match = match_case(original, cases, parsed.case_query)
        if match.matched:
            out["matched_case_id"] = match.matched.id
            out["matched_case_title"] = match.matched.title
            out["matched_case_number"] = match.matched.case_number
        elif match.candidates:
            out["candidates"] = [{**c.public(), "reason": reason} for c, reason in match.candidates]
            out["message"] = AMBIGUOUS_MESSAGE
        elif intent in ("create_task", "set_reminder", "schedule_hearing", "open_case") and not out["message"]:
            out["message"] = NO_CASE_MESSAGE
    return out


def _rules_case_query(text: str, cases: list[CaseRef]) -> Optional[str]:
    """The words in the command that name a case (for the old `case_query` field)."""
    table = _alias_table(cases)
    for sp in _tokens(text):
        if any(_token_matches(sp, alias) for alias in table):
            return sp
    m = _CASE_NO_RE.search(text)
    return m.group(0) if m else None


async def run_voice_command(session: AsyncSession, user: User, command_text: str) -> dict[str, Any]:
    refs = await _load_case_refs(session, user)
    result = await interpret_command(command_text, refs)
    result["ai_label"] = AI_ASSISTED_LABEL
    result.setdefault("provider", "mock")
    result["available_cases"] = [r.public() for r in refs]
    return result
