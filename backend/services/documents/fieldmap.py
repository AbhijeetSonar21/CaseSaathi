"""
Placeholder detection and field mapping shared by template parsing and template fill.

A court format marks the blanks an advocate fills with {{field}}, <<field>>, [field],
rows of underscores (Name: ________) or dotted leaders (.........). This module finds them
and maps their labels to the document fields built from the case record (court_name,
case_number, plaintiff, defendant, deponent_name, ...).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Field keys the document engine can fill from the case record (see compose.build_fields).
KNOWN_FIELDS: dict[str, str] = {
    "court_name": "Court",
    "court_line": "Court heading line",
    "case_number": "Case number",
    "case_line": "Case type and number",
    "case_title": "Case title",
    "judge": "Judge",
    "place": "Place",
    "date": "Date",
    "year": "Year",
    "plaintiff": "Plaintiff / petitioner names",
    "defendant": "Defendant / respondent names",
    "plaintiff_role": "Plaintiff role (Plaintiff, Petitioner ...)",
    "defendant_role": "Defendant role (Defendant, Respondent ...)",
    "deponent_name": "Deponent / client name",
    "deponent_role": "Deponent role",
    "deponent_age": "Deponent age",
    "deponent_occupation": "Deponent occupation",
    "deponent_address": "Deponent address",
    "client_name": "Client name",
    "client_address": "Client address",
    "advocate_name": "Advocate name",
    "next_hearing_date": "Next hearing date",
    "doc_title": "Document title",
    "subject": "Subject line (legal notice)",
}

# normalised label -> field
_ALIASES: dict[str, str] = {}


def _alias(field: str, *names: str) -> None:
    for n in names:
        _ALIASES[_norm(n)] = field


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


_alias("court_name", "court", "court name", "name of court", "name of the court", "court of", "in the court of", "forum", "tribunal", "high court", "district court")
_alias("court_line", "court heading", "court line", "court title")
_alias("case_number", "case no", "case number", "suit no", "suit number", "petition no", "petition number", "appeal no", "application no", "cnr", "case no.", "number")
_alias("case_line", "case type and number", "case reference")
_alias("case_title", "case title", "title of case", "matter", "in the matter of", "title")
_alias("judge", "judge", "hon ble judge", "presiding officer", "before")
_alias("place", "place", "at", "city", "station", "verified at", "sworn at")
_alias("date", "date", "dated", "today", "date of affidavit", "date of notice", "date of signing")
_alias("year", "year", "of year")
_alias("plaintiff", "plaintiff", "plaintiffs", "petitioner", "petitioners", "applicant", "applicants", "appellant", "appellants", "complainant", "claimant", "party a", "first party", "name of plaintiff", "name of petitioner", "name of applicant")
_alias("defendant", "defendant", "defendants", "respondent", "respondents", "opposite party", "non applicant", "accused", "party b", "second party", "name of defendant", "name of respondent")
_alias("plaintiff_role", "plaintiff role", "role of plaintiff")
_alias("defendant_role", "defendant role", "role of defendant")
_alias("deponent_name", "deponent", "deponent name", "name of deponent", "name", "i", "full name", "executant", "name of executant", "name of the deponent", "client", "client name", "name of client", "name of party", "party name", "affiant")
_alias("deponent_role", "deponent role", "capacity", "role", "in the capacity of", "status of deponent")
_alias("deponent_age", "age", "aged", "aged about", "age of deponent", "years")
_alias("deponent_occupation", "occupation", "profession", "occupation of deponent", "business", "service")
_alias("deponent_address", "address", "resident of", "r o", "residing at", "residence", "address of deponent", "permanent address", "postal address", "addr")
_alias("client_name", "client name")
_alias("client_address", "client address")
_alias("advocate_name", "advocate", "advocate name", "name of advocate", "counsel", "lawyer", "advocate for plaintiff", "advocate for petitioner", "advocate for the petitioner", "attorney")
_alias("next_hearing_date", "next hearing", "next date", "next date of hearing", "next hearing date", "date of next hearing")
_alias("doc_title", "document title", "heading")
_alias("subject", "subject", "subject of notice", "re", "sub")

# the paragraph that marks where the generated numbered paragraphs go
BODY_MARKERS = {"body", "content", "paragraphs", "numbered paragraphs", "main body", "text", "contents", "numbered paras", "facts", "statement"}

_TOKEN_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("braces", re.compile(r"\{\{\s*([^{}]{1,60}?)\s*\}\}")),
    ("angles", re.compile(r"<<\s*([^<>]{1,60}?)\s*>>")),
    ("brackets", re.compile(r"\[\s*([A-Za-z][^\[\]]{1,50}?)\s*\]")),
    ("percent", re.compile(r"%\s*([A-Za-z_][A-Za-z0-9_ ]{1,40}?)\s*%")),
]
_BLANK_RE = re.compile(r"(?:_{4,}|\.{5,}|…{2,})")


@dataclass
class Token:
    token: str  # exact text in the document
    label: str  # normalised label inside the delimiters (or context for blanks)
    kind: str  # braces | angles | brackets | percent | blank
    field: Optional[str]
    start: int
    end: int


def map_label(label: str, strict: bool = False) -> Optional[str]:
    """Field for a placeholder label. `strict` (used for underscore blanks, whose label is just the
    words before them) only accepts an exact alias, never a word-contains match."""
    n = _norm(label)
    if n in _ALIASES:
        return _ALIASES[n]
    n2 = n.replace(" ", "_")
    if n2 in KNOWN_FIELDS:
        return n2
    if strict:
        return None
    # "plaintiff name", "deponent s name" -> contains a known head word
    for head, field in (("plaintiff", "plaintiff"), ("petitioner", "plaintiff"), ("applicant", "plaintiff"), ("appellant", "plaintiff"),
                        ("defendant", "defendant"), ("respondent", "defendant"), ("deponent", "deponent_name"),
                        ("advocate", "advocate_name"), ("court", "court_name"), ("age", "deponent_age"),
                        ("occupation", "deponent_occupation"), ("address", "deponent_address"), ("date", "date"),
                        ("place", "place")):
        if head in n:
            return field
    return None


def is_body_marker(label: str) -> bool:
    return _norm(label) in BODY_MARKERS


def find_tokens(text: str) -> list[Token]:
    """All {{x}} / <<x>> / [x] / %x% placeholders and underscore or dot blanks in `text`."""
    out: list[Token] = []
    taken: list[tuple[int, int]] = []
    for kind, pat in _TOKEN_PATTERNS:
        for m in pat.finditer(text):
            if any(not (m.end() <= a or m.start() >= b) for a, b in taken):
                continue
            label = m.group(1).strip()
            if kind == "brackets" and (len(label) < 2 or label.isdigit()):
                continue
            taken.append((m.start(), m.end()))
            out.append(Token(m.group(0), label, kind, map_label(label) if not is_body_marker(label) else None, m.start(), m.end()))
    for m in _BLANK_RE.finditer(text):
        if any(not (m.end() <= a or m.start() >= b) for a, b in taken):
            continue
        ctx = text[max(0, m.start() - 40): m.start()]
        label = _context_label(ctx)
        taken.append((m.start(), m.end()))
        out.append(Token(m.group(0), label, "blank", map_label(label, strict=True) if label else None, m.start(), m.end()))
    out.sort(key=lambda t: t.start)
    return out


def _context_label(ctx: str) -> str:
    """Words just before a blank: 'aged about ' -> 'aged about'; 'Name: ' -> 'Name'."""
    ctx = re.sub(r"\{\{.*?\}\}|<<.*?>>|\[[^\]]*\]", " ", ctx)  # other placeholders are not label words
    ctx = re.sub(r"[:\-–—(]+\s*$", "", ctx.rstrip())
    words = re.findall(r"[A-Za-z][A-Za-z.']*", ctx)
    if not words:
        return ""
    tail = " ".join(words[-3:])
    for n in (3, 2, 1):
        cand = " ".join(words[-n:])
        if map_label(cand, strict=True):
            return cand
    return tail


def body_marker_in(text: str) -> Optional[str]:
    """The marker token when the whole paragraph is a body marker like {{BODY}}."""
    t = text.strip()
    for t_ in find_tokens(t):
        if t_.kind != "blank" and t.strip() == t_.token and is_body_marker(t_.label):
            return t_.token
    return None
