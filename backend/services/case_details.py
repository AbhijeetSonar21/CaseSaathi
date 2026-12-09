"""
Case details as an always-available, citable source.

Every case has one "Case details" passage (case number, title, parties, court, judge, case type, client, client language,
status, next hearing date and purpose). Questions such as "who is the judge", "which court", "case number", "next date",
"who is the opposing party" are answered from it. This module only reads the question: it names the fields being asked,
and the retrieval layer then puts the Case details passage into the evidence directly, without relying on embeddings or
on word overlap (a question about "the judge" shares no word with "Judge: Hon'ble ..." once variants are involved).

No model is called here; the same code runs in Demo Mode and live.
"""

from __future__ import annotations

import re
from typing import Iterable

from services import query_lexicon as lex

# field -> labels of the lines of the Case details passage that answer it
FIELD_LINES: dict[str, tuple[str, ...]] = {
    "judge": ("Judge",),
    "court": ("Court",),
    "case_number": ("Case number",),
    "case_type": ("Case type",),
    "status": ("Case status",),
    "next_hearing": ("Next hearing date",),
    "hearing_purpose": ("Next hearing purpose", "Next hearing date"),
    "client": ("Client",),
    "client_language": ("Client language",),
    "parties": ("Parties", "Case title"),
}

# how strongly the Case details passage is pushed into the evidence for each field (0..1); parties stay below an explicit
# fact ("Deshmukh is the defendant") so the fact is still read first
FIELD_SCORE = {"parties": 0.66}
DEFAULT_SCORE = 0.93

_W = r"(?:\s+(?:is|was|are|the|this|that|our|my|of|in|for|a|an))*"
_PATTERNS: dict[str, list[re.Pattern]] = {
    "judge": [
        re.compile(r"\b(?:who|which|name)\b" + _W + r"\s+(?:presiding\s+)?(?:judge|justice|magistrate)\b"),
        re.compile(r"\b(?:judge|justice)(?:'s|s)?\s+name\b"),
        re.compile(r"\bpresiding (?:judge|officer)\b|\bbefore (?:which|whom|what) (?:judge|bench)\b|\bwho is hearing\b"),
        re.compile(r"\b(?:judge|justice)\s+(?:who|name)\b"),  # keywords from other languages: "judge who"
    ],
    "court": [
        re.compile(r"\b(?:which|what|who)" + _W + r"\s+court\b(?=\s*(?:\?|$|,|\b(?:is|was|are|has|have|will|did|does|hears?|heard|hearing|this|that|the|case|matter|suit|in|at|of|for|and|where)\b))"),
        re.compile(r"\bname of (?:the )?court\b|\bcourt(?:'s)? name\b|\bin which court\b|\bwhich court\b(?!\s+(?:fee|order|direction|commissioner))"),
        re.compile(r"\bwhere is (?:the |this )?(?:case|matter|suit)\b"),
        re.compile(r"^\s*(?:who\s+|which\s+)?court(?:\s+case)?\s*$"),  # keywords of a question in another language
    ],
    "case_number": [
        re.compile(r"\b(?:case|suit|matter|petition|cnr)\s*(?:number|no\b|num\b|id\b)"),
        re.compile(r"\b(?:number|no)\s+of\s+(?:the |this )?(?:case|suit|matter)\b"),
    ],
    "case_type": [
        re.compile(r"\b(?:type|kind|nature|category)\s+of\s+(?:the |this )?(?:case|matter|suit|dispute|litigation)\b"),
        re.compile(r"\bcase type\b|\bwhat (?:type|kind) of (?:case|matter)\b"),
    ],
    "status": [
        re.compile(r"\b(?:case|matter)\s+status\b|\bstatus\s+of\s+(?:the |this )?(?:case|matter)\b"),
        re.compile(r"\bis\s+(?:the |this )?(?:case|matter)\s+(?:active|closed|disposed|pending|open)\b"),
    ],
    "next_hearing": [
        re.compile(r"\bwhen\b.{0,30}\bnext\b"),
        re.compile(r"\b(?:what|which)\b(?:\s+(?:is|was|are|the|our|my|this|that))*\s+next\s+(?:hearing\s+|court\s+)?(?:date|listing|hearing)\b"),
        re.compile(r"(?<!for )(?<!for the )(?<!on )(?<!on the )(?<!by )(?<!at )\bnext\s+(?:hearing\s+|court\s+)?date\b\s*(?:\?|$)"),
        re.compile(r"\bnext\s+(?:hearing|date)\b.{0,12}\bwhen\b"),                      # keywords of a question in another language
        re.compile(r"\b(?:when|what)\b.{0,20}\b(?:upcoming|coming)\s+(?:hearing|date)\b"),
    ],
    "hearing_purpose": [
        re.compile(r"\bpurpose\b.{0,40}\b(?:next|upcoming|coming)\b|\b(?:next|upcoming|coming)\b.{0,40}\b(?:purpose|agenda)\b"),
        re.compile(r"\bnext\s+(?:hearing|date)\b.{0,30}\b(?:for|about)\s*\??$"),
        re.compile(r"\bwhat\b.{0,20}\b(?:next|upcoming)\s+(?:hearing|date)\s+(?:is\s+)?(?:for|about)\b"),
    ],
    "client": [
        re.compile(r"\bclient(?:'s|s)?\s+name\b|\bname\s+of\s+(?:the |our |my )?client\b|\bwho\s+is\s+(?:the |our |my )?client\b"),
        re.compile(r"^\s*(?:our |my |the )?client\s+who\s*$"),
        re.compile(r"\bwho\b.{0,12}\bclient\b(?!.{0,25}\b(?:said|say|says|told|tell|stated|state|mentioned|mention|claims?|believes?|wants?|asked|ask)\b)"),
    ],
    "client_language": [
        re.compile(r"\bclient(?:'s|s)?\s+(?:preferred\s+)?language\b|\blanguage\b.{0,25}\bclient\b|\bclient\b.{0,25}\b(?:speak|speaks|language)\b"),
    ],
    "parties": [
        re.compile(r"\b(?:opposing|opposite|other|adverse|rival)\s+(?:party|parties|side|litigant)\b"),
        re.compile(r"\bwho\b" + _W + r"\s+(?:the\s+)?(?:defendant|respondent|plaintiff|petitioner|accused|complainant|opponent)\b(?!['\u2019]s\b)(?!\s+(?:advocate|lawyer|counsel|witness|address|phone|age|father|mother))"),
        re.compile(r"\b(?:defendant|respondent|plaintiff|petitioner|accused|opponent)\b(?:\s+(?:defendant|respondent|plaintiff|petitioner))*\s+who\s*$"),
        re.compile(r"\bagainst whom\b|\b(?:parties|party names?)\b|\b(?:title|name)\s+of\s+(?:the |this )?(?:case|suit|matter)\b|\bcase title\b"),
        re.compile(r"\bwho\b.{0,15}\b(?:vs|versus|against)\b"),
        re.compile(r"\b(?:opposing|opposite)\b.{0,15}\b(?:party|defendant|respondent)\b"),
    ],
}

_QUANTITY = re.compile(r"\b(?:how much|how many|how long|amount|pay|pays|paid|payable|owe|owes|owed|salary|rent|fees?|cost|price|deposit|compensation|damages|maintenance|alimony|loan|interest)\b")

# a field is asked about the case itself, not about what somebody said or did
_ABOUT_SAYING = re.compile(r"\b(?:said|say|says|told|tell|stated|states?|mentioned|mentions?|asked|argued|argues|claimed?|alleged?)\b")


def _asked_in(text: str) -> set[str]:
    norm = lex.normalise_text(text or "").strip()
    if not norm:
        return set()
    out: set[str] = set()
    for fld, pats in _PATTERNS.items():
        if any(p.search(norm) for p in pats):
            out.add(fld)
    if "hearing_purpose" in out:
        out.discard("next_hearing")
    if "client_language" in out:
        out.discard("client")
    if "parties" in out and _QUANTITY.search(norm) and not re.search(r"\bwho\b|\bname\b|\bwhich\b|\bparties\b", norm):
        out.discard("parties")  # "How much must the opposite party pay?" asks an amount; the party is only its subject
    if "case_number" in out and "parties" in out and not re.search(r"\b(?:opposing|defendant|respondent|party|parties|versus|vs)\b", norm):
        out.discard("parties")
    if _ABOUT_SAYING.search(norm) and out <= {"judge", "court"} and not re.search(r"\bwho\s+is\b|\bwhich\b|\bname\b", norm):
        return set()
    return out


def asked_fields(*texts: str) -> set[str]:
    """Which case-detail fields a (sub-)question asks for, read from each text given (the English rendering and the original).
    Empty when it asks about something else."""
    out: set[str] = set()
    for t in texts:
        out |= _asked_in(t)
    return out


_FIRST_PRESENT_ONLY = {"parties"}  # "Parties" when the record has it, else the case title


def field_lines(text: str, fields: Iterable[str]) -> list[str]:
    """The lines of a Case details passage that answer the asked fields, in the order of the passage."""
    lines = {ln.split(":", 1)[0].strip(): ln.strip() for ln in (text or "").split("\n") if ":" in ln}
    wanted: list[str] = []
    for f in fields:
        labels = FIELD_LINES.get(f, ())
        if f in _FIRST_PRESENT_ONLY:
            first = next((lb for lb in labels if lb in lines), None)
            labels = (first,) if first else ()
        wanted += [lb for lb in labels if lb not in wanted]
    return [ln for label, ln in lines.items() if label in wanted]


def score_for(fields: Iterable[str]) -> float:
    return max((FIELD_SCORE.get(f, DEFAULT_SCORE) for f in fields), default=0.0)
