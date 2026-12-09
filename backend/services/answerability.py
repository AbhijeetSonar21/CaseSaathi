"""
Deterministic answerability checks. No model is called here; the same code runs in Demo Mode and live.

A question can name something the records never mention ("passport number" in a land dispute) and still share
many words with the records (the client's name, "number", "court"). Word overlap alone then looks like an answer.
Two checks catch it:

  missing terms    a content word of the question, together with all its synonyms, appears nowhere in the case
  answer type      "how much" needs a figure, "when" needs a date, "who" needs a person's name; at least one
                   sentence of the evidence must have that shape AND talk about what was asked
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from services import grounding
from services import case_details
from services import query_lexicon as lex
from services import retrieval

_MEASURE_Q = re.compile(r"\b(square (feet|foot|meters?|metres?)|sq\.? ?(ft|feet|m)|dimensions?|how (big|large|wide|tall)|length|width|area|size|acres?)\b")
_MEASURE = re.compile(r"\d[\d.,]*\s*(?:x|by|×)?\s*(?:\d[\d.,]*)?\s*(?:ft|feet|foot|sq|square|acres?|meters?|metres?|sqm|sqft|cm|inch(?:es)?|guntha|gunthas|m)\b")
_NUMBER_Q = re.compile(r"\b(how (many|much|old|long)|earn(s|ing|ings)?|salary|income|per month|amount|total|sum|price|fees?|rent|salary|cost|consideration|deposit|area|age|size|dimensions?|length|width|number of|damages claimed)\b")
_ID_Q = re.compile(r"\b(number|no\.?|id|registration)\b")
_DATE_Q = re.compile(r"\b(when|what('s| is| was| were) (the |their |his |her )?([a-z]+ ){0,3}dates?\b|which dates?|dates? of|deadline|what day|which day|on what date|which year|what year|since (when|which)|how long ago)")
_NAME_Q = re.compile(r"\b(who|whom|whose|name of|which (judge|advocate|officer|commissioner|lawyer|school|college|hospital|bank|company|employer|firm))\b")

_NUMBER_WORDS = re.compile(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|thousand|lakh|lakhs|crore|dozen|half|single|double)\b")
_MONTHS = re.compile(r"\b(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|jun(e)?|jul(y)?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|nov(ember)?|dec(ember)?)\b", re.I)
# Words that start a sentence in the records without being a person's name.
_NAME_STOP = {
    "The", "This", "That", "These", "Those", "There", "Client", "Advocate", "Sir", "Madam", "Hello", "Yes", "No", "Thank", "Please", "Case", "Court",
    "Hon", "Section", "Hearing", "Task", "Judge", "Defendant", "Plaintiff", "Petitioner", "Respondent", "Notice", "Order", "Panchnama", "Verified",
    "Event", "Missing", "Suggested", "Document", "Documents", "Senior", "Junior", "Handover", "Instructions", "Background", "Note", "Notes", "Next",
    "Previous", "Interim", "Status", "Both", "Parties", "Argument", "Arguments", "Total", "Registered", "Sale", "Deed", "Land", "Survey", "Police",
    "Station", "Registration", "Executed", "Consideration", "Peaceful", "Complainant", "Accused", "Incident", "Spot", "First", "Information", "Report",
    "Marriage", "Husband", "Wife", "Certificate", "Reply", "Legal", "Allegations", "Flat", "Rs", "Inr", "Act", "Hindu", "Transfer", "Property", "Lease",
    "Tenant", "Landlord", "Rent", "Clause", "Plot", "Shed", "Family", "Civil", "Division", "Joint", "Mediation", "Matrimonial", "Divorce",
    "Maintenance", "Custody", "Gist", "Understood", "Namaste", "Haan", "Aap", "Main", "Mujhe", "Hamari", "Hearing", "Date", "Details", "Status",
    "Whether", "Draft", "Prepare", "Collect", "Obtain", "File", "Arrange", "Visit", "Required", "Priority", "Commissioner", "Fee", "Order",
    "Revenue", "Department", "Tehsil", "Tehsildar", "Office", "Municipal", "Corporation", "Bank", "Registrar", "Sub", "Circle", "Observation",
    "Place", "Photographs", "Witnesses", "Annexure", "Measurement", "Encroachment", "Boundary", "Wall", "Construction", "Pending", "Hon",
    "Pune", "Mumbai", "Nashik", "Thane", "Hyderabad", "Delhi", "Nagpur", "Chennai", "Bangalore", "Bengaluru", "Kolkata", "Andheri", "Bandra",
    "Kothrud", "Gangapur", "Haveli", "Banjara", "Hills", "Maharashtra", "Telangana", "India", "Road", "Survey", "Sai", "Heights",
    "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov", "Dec",
}
_NAME_STOP_LOW = {w.lower() for w in _NAME_STOP}


def expected_types(english: str, original: str = "") -> set[str]:
    q = lex.normalise_text(f"{english} {original}")
    types: set[str] = set()
    if _DATE_Q.search(q):
        types.add("date")
    if _NAME_Q.search(q):
        types.add("name")
    if _MEASURE_Q.search(q) and "date" not in types:
        types.add("measure")
    elif _NUMBER_Q.search(q) and "date" not in types:
        types.add("number")
    if _ID_Q.search(q) and re.search(r"\b(fir|registration|case|certificate|survey|order|pan|passport|aadhaar|stay|file|id)\b", q):
        types.add("id")
    return types


def has_measure(text: str) -> bool:
    return bool(_MEASURE.search(lex.normalise_text(text)))


def has_number(text: str) -> bool:
    t = lex.normalise_text(text)
    return bool(re.search(r"\d", t) or _NUMBER_WORDS.search(t))


def has_id(text: str) -> bool:
    """An identifier such as 234/2021, HVL4/2015/8842 or 'No. 5512' (not a plain date or amount)."""
    t = lex.normalise_text(text)
    _, rest = grounding._dates_in(t)
    rest = re.sub(r"(rs\.?|inr)\s*[\d.]+(\s*(lakh|lakhs|crore|crores|thousand))?", " ", rest)
    return bool(re.search(r"\b[a-z]{0,6}\d+(?:/[a-z0-9]+)+\b|\bno\.?\s*\d+\b|\b[a-z]{2,6}[- ]?\d{3,}\b|\b\d{5,}\b", rest))


def has_date(text: str) -> bool:
    t = lex.normalise_text(text)
    return bool(re.search(r"\b(19|20)\d\d\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{1,2}(st|nd|rd|th)\b", t) or _MONTHS.search(t)
                or re.search(r"\b(today|tomorrow|yesterday|last week|next week|next month|last month|every (calendar )?month)\b", t))


def has_name(text: str, exclude: set[str]) -> Optional[bool]:
    """True when the text names a person or place not already in the question. None when it cannot be told (not Latin script)."""
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    letters = sum(1 for ch in text if ch.isalpha())
    if letters and latin / letters < 0.6:
        return None
    for w in re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", text):
        low = w.lower()
        if low in _NAME_STOP_LOW or low in exclude or low in lex.STOPWORDS:
            continue
        return True
    return False


def name_near(text: str, role_groups: list[retrieval.Group], exclude: set[str]) -> Optional[bool]:
    """A person's name within three words of the role asked about ('Adv. Vikram Rane', 'Judge: Hon'ble Judge A.P. Gokhale')."""
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    letters = sum(1 for ch in text if ch.isalpha())
    if letters and latin / letters < 0.6:
        return None
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’.]*", text) if not re.fullmatch(r"(?:[A-Za-z]\.)+[A-Za-z]?\.?|[A-Za-z]", w)]
    clean = [re.sub(r"['’]s$", "", w).strip(".'’") for w in words]
    low = [c.lower() for c in clean]
    stems = [lex.stem(x) for x in low]
    role_idx = [i for i in range(len(low)) if any(low[i] in g.tokens or stems[i] in g.tokens for g in role_groups)]
    name_idx = [i for i, c in enumerate(clean) if re.fullmatch(r"[A-Z][a-zA-Z]{2,}", c) and low[i] not in _NAME_STOP_LOW and low[i] not in exclude and not lex.is_legal_word(c)]
    return any(abs(i - j) <= 3 and i != j for i in role_idx for j in name_idx)


_TITLED = re.compile(r"\b(?:Adv|Advocate|Mr|Mrs|Ms|Smt|Shri|Dr|Hon'ble|Officer|Inspector|Judge|Commissioner|Sub-Inspector|PSI|Tehsildar)\.?\s+(?:[A-Z]\.?\s*)*(?:[A-Z]\.){0,3}\s*[A-Z][a-z]{2,}")


def titled_person(text: str) -> bool:
    """'Adv. Vikram Rane', 'Circle Officer R. Pawar', 'Hon'ble Judge A.P. Gokhale': a person named with a title."""
    return bool(_TITLED.search(text))


def has_type(text: str, typ: str, exclude: set[str]) -> Optional[bool]:
    if typ == "number":
        return has_number(text)
    if typ == "measure":
        return has_measure(text)
    if typ == "id":
        return has_id(text)
    if typ == "date":
        return has_date(text)
    if typ == "name":
        return has_name(text, exclude)
    return True


@dataclass
class Verdict:
    answerable: bool = True
    reason: str = ""
    missing: list[str] = field(default_factory=list)
    needs_model_check: bool = False      # live mode: the deterministic check is not sure; ask the grader
    supported: list[tuple[str, str]] = field(default_factory=list)   # (passage id, unit) that have the expected shape and the topic


def focus_groups(groups: Iterable[retrieval.Group]) -> list[retrieval.Group]:
    return [g for g in groups if g.kind == "word" and not g.soft and not g.variant and g.weight >= 1.0]


def hard_missing(groups: Iterable[retrieval.Group]) -> list[str]:
    """Question words the case never mentions (synonyms included). Verbs and discourse words do not count. Strict on purpose:
    for a legal record a wrong answer is worse than "not found", so an unknown content word ("minimum", "school") makes the
    question unanswerable in Demo Mode; the lexicon is where paraphrases get mapped. Live mode asks the grader instead."""
    return [g.key for g in focus_groups(groups) if not g.verbal and not g.variant and not lex.is_gate_exempt(g.key) and g.df == 0]


def _unit_matches(unit_norm: str, unit_tokens: set[str], g: retrieval.Group) -> bool:
    if any(t in unit_tokens for t in g.tokens):
        return True
    if g.kind == "number":
        return any(t in unit_norm for t in g.tokens)
    if any(ph in unit_norm for ph in g.phrases):
        return True
    return any(len(t) >= 5 and not t.isascii() and any(u.startswith(t[:5]) for u in unit_tokens if not u.isascii()) for t in g.tokens)


def unit_topic_ok(unit: str, groups: list[retrieval.Group], anchor: Optional[retrieval.Group] = None) -> bool:
    """The unit talks about what was asked: it has the most specific word of the question (or a synonym) and at least
    half of the question's content words."""
    focus = focus_groups(groups)
    if not focus:
        return True
    toks = {lex.stem(t) if t.isascii() else t for t in lex.tokenize(unit)}
    norm = lex.normalise_text(unit)
    if anchor is not None and _unit_matches(norm, toks, anchor):
        return True
    hit = sum(1 for g in focus if _unit_matches(norm, toks, g))
    return hit >= max(1, (len(focus) + 1) // 2)


_POSS = re.compile(r"\b([A-Za-z]+)['’]s\s+([A-Za-z]+)")


_WHICH_NOUN = re.compile(r"\bwhich (school|college|hospital|bank|company|employer|firm|clinic|university)\b")


def possessive_groups(question: str, groups: list[retrieval.Group]) -> list[retrieval.Group]:
    """'Kulkarni's advocate': the sentence must mention the role (advocate) and, when the owner is a named person, the owner."""
    by_key = {g.key: g for g in groups}
    out: list[retrieval.Group] = []
    m = _WHICH_NOUN.search((question or "").lower())
    if m:
        ng = by_key.get(lex.stem(m.group(1)))
        if ng and not ng.soft:
            out.append(ng)
    for owner, role in _POSS.findall(question or ""):
        rg = by_key.get(lex.stem(role.lower()))
        if rg and not rg.soft:
            out.append(rg)
        og = by_key.get("@" + owner.lower())
        if og:
            out.append(og)
    return out


def supported_units(cands: list[retrieval.Candidate], groups: list[retrieval.Group], types: set[str], question_terms: set[str], *, check_names: bool,
                    required: Optional[list[retrieval.Group]] = None, skip_handover_names: bool = False) -> list[tuple[str, str]]:
    """Units of the evidence that have the expected shape (figure / date / name) and talk about the topic."""
    out: list[tuple[str, str]] = []
    required = required or []
    anchor = anchor_group(groups)
    role_groups = required or [g for g in groups if g.kind == "word" and not g.variant and not g.soft and not g.verbal] \
        or [g for g in groups if g.kind == "word" and not g.variant and not g.soft]
    name_groups = [g for g in groups if g.kind == "name"]
    use = [t for t in types if t != "name" or check_names]
    for c in cands:
        use_c = [t for t in use if not (t == "name" and skip_handover_names and c.source_type == "handover")]
        if not use_c:
            continue
        passage_text = f"{c.text} {c.text_en or ''}"
        passage_norm = lex.normalise_text(passage_text)
        if name_groups and not all(any(ph in passage_norm for ph in g.phrases) or any(t in passage_norm for t in g.tokens) for g in name_groups):
            continue
        for text in [t for t in (c.text_en, c.text) if t]:
            for unit in grounding._units(text):
                if len(unit) < 4:
                    continue
                if name_groups and not focus_groups(groups):
                    # "Who is Deshmukh?": nothing but a name was asked, so the sentence must be about that name
                    u_norm0 = lex.normalise_text(unit)
                    if not all(any(ph in u_norm0 for ph in g.phrases) or any(t in u_norm0 for t in g.tokens) for g in name_groups):
                        continue
                titled_ok = "name" in use_c and titled_person(unit) and all(
                    _unit_matches(passage_norm, {lex.stem(w) if w.isascii() else w for w in lex.tokenize(passage_norm)}, g) for g in focus_groups(groups))
                # a task is one small record (its due date answers a question about its title); a document page belongs to its file name (Sale_Deed_2015.pdf)
                topic_text = passage_text if c.source_type in ("task", "timeline") else (f"{c.source_label} {unit}" if c.source_type == "document" else unit)
                if not titled_ok and not unit_topic_ok(topic_text, groups, anchor):
                    continue
                if required:
                    u_norm = lex.normalise_text(unit)
                    u_tok = {lex.stem(t) if t.isascii() else t for t in lex.tokenize(unit)}
                    if not all(_unit_matches(u_norm, u_tok, g) for g in required):
                        continue
                ok = False
                if titled_ok:
                    ok = True
                elif name_groups and not focus_groups(groups) and use_c == ["name"]:
                    ok = True  # "Who is Deshmukh?": a sentence that names him is the answer
                for t in ([] if ok else use_c):
                    r = name_near(unit, role_groups, question_terms) if t == "name" else has_type(unit, t, question_terms)
                    if r is not False:
                        ok = True
                        break
                if ok:
                    out.append((str(c.id), unit))
    return out


_ANCHOR_STOP = {"court", "case", "matter", "client", "advocate", "hear", "hearing", "document", "record", "order", "lawyer", "counsel"}


def anchor_group(groups: Iterable[retrieval.Group]) -> Optional[retrieval.Group]:
    """The most specific word of the question that the case mentions at all (the thing being asked about)."""
    cands = [g for g in groups if g.kind == "word" and not g.variant and not g.verbal and not g.soft and g.df > 0 and g.key not in _ANCHOR_STOP]
    return max(cands, key=lambda g: g.weight * g.idf, default=None)


def assess(plan, res: retrieval.SearchResult, relevant: list[retrieval.Candidate], *, live: bool, subs: int = 1, scope: str = "case") -> Verdict:
    """Is the question answerable from the retrieved evidence? Deterministic.
    `relevant` is every candidate worth looking at (above the candidate floor), best first."""
    if plan.intent == "summary":
        return Verdict()
    groups = res.group_objs
    plain_en = plan.language == "en" and not plan.romanised
    v = Verdict()
    asked = set().union(*res.meta_fields) if res.meta_fields else set()
    if asked and subs <= 1:
        # a question about the case itself is answered from its Case details record
        details = next((c for c in relevant if c.source_type == "case"), None)
        lines = case_details.field_lines(details.text, asked) if details is not None else []
        if lines:
            v.supported = [(str(details.id), ln) for ln in lines]
            return v
    if plain_en and subs <= 1:
        miss = hard_missing(groups)
        if miss:
            v.missing = miss
            if live:
                v.needs_model_check = True
                v.reason = "missing_terms_live"
            else:
                v.answerable, v.reason = False, "missing_terms"
                return v
    types = expected_types(plan.english, plan.original) if subs <= 1 else set()
    if not types or not relevant:
        return v
    exclude = {t.lower() for t in lex.tokenize(plan.original)} | {t.lower() for t in lex.tokenize(plan.english)}
    sup = supported_units(relevant[:12], groups, types, exclude, check_names=not live, required=possessive_groups(plan.original + " " + plan.english, groups),
                          skip_handover_names=(scope != "handover" and not re.search(r"\b(handover|senior|junior|instruct)", exclude_text(plan))))
    v.supported = sup
    if not sup:
        if live:
            v.needs_model_check = True
            v.reason = v.reason or "no_typed_unit_live"
        else:
            v.answerable, v.reason = False, "no_typed_unit"
    return v


def exclude_text(plan) -> str:
    return lex.normalise_text(f"{plan.english} {plan.original}")
