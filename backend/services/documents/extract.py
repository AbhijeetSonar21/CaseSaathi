"""
Deterministic extractors for the things a court draft must not invent: dates, money
amounts, statutory references and person names. Pure functions over text; offsets always
refer to the ORIGINAL string (digit normalisation is length-preserving).

Used by the lint (does this value exist in the case record?) and by revise (did the
proposal introduce a value the original passage and the record do not contain?).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


def ascii_digits(text: str) -> str:
    """Map Devanagari / Telugu / Tamil / ... digits to ASCII 0-9, one char for one char."""
    out = []
    for ch in text:
        if ch.isdigit() and not ch.isascii():
            try:
                out.append(str(unicodedata.digit(ch)))
                continue
            except ValueError:
                pass
        out.append(ch)
    return "".join(out)


# ─────────────────────────────── dates ───────────────────────────────


@dataclass(frozen=True)
class DateMention:
    start: int
    end: int
    text: str
    year: Optional[int]
    month: Optional[int]
    day: Optional[int]

    @property
    def kind(self) -> str:
        if self.day and self.month and self.year:
            return "full"
        if self.month and self.year:
            return "month"
        return "year"

    def key(self) -> tuple:
        return (self.year, self.month, self.day)


_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"\b{_DAY}\s+(?:day\s+of\s+)?({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I), "dmy"),
    (re.compile(rf"\b({_MONTH_RE})\.?\s+{_DAY},?\s+(\d{{4}})\b", re.I), "mdy"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "iso"),
    (re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})\b"), "num"),
    (re.compile(rf"\b({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I), "my"),
    (re.compile(r"(?<![\d/\-.])\b(19[5-9]\d|20[0-4]\d)\b(?![\d/\-]|\.\d)"), "y"),
]


def extract_dates(text: str) -> list[DateMention]:
    src = ascii_digits(text or "")
    taken: list[tuple[int, int]] = []
    out: list[DateMention] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in taken)

    for pat, kind in _PATTERNS:
        for m in pat.finditer(src):
            s, e = m.span()
            if not free(s, e):
                continue
            try:
                if kind == "dmy":
                    d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
                elif kind == "mdy":
                    mo, d, y = MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
                elif kind == "iso":
                    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                elif kind == "num":
                    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    if y < 100:
                        y += 2000
                    if not (1 <= mo <= 12 and 1 <= d <= 31):
                        continue
                elif kind == "my":
                    mo, y, d = MONTHS[m.group(1).lower()], int(m.group(2)), None
                else:
                    y, mo, d = int(m.group(1)), None, None
            except (KeyError, ValueError):
                continue
            if d is not None and not 1 <= d <= 31:
                continue
            taken.append((s, e))
            out.append(DateMention(s, e, text[s:e], y, mo, d))
    out.sort(key=lambda x: x.start)
    return out


class KnownDates:
    """Index of every date the record mentions, at three precisions."""

    def __init__(self) -> None:
        self.full: set[tuple[int, int, int]] = set()
        self.month: set[tuple[int, int]] = set()
        self.years: set[int] = set()

    def add_text(self, text: str) -> None:
        for m in extract_dates(text):
            self.add(m)

    def add(self, m: DateMention) -> None:
        if m.year:
            self.years.add(m.year)
        if m.year and m.month:
            self.month.add((m.year, m.month))
        if m.year and m.month and m.day:
            self.full.add((m.year, m.month, m.day))

    def add_date(self, d) -> None:
        if d:
            self.full.add((d.year, d.month, d.day))
            self.month.add((d.year, d.month))
            self.years.add(d.year)

    def contains(self, m: DateMention) -> bool:
        if m.kind == "full":
            return (m.year, m.month, m.day) in self.full
        if m.kind == "month":
            return (m.year, m.month) in self.month
        return m.year in self.years


# ─────────────────────────────── amounts ───────────────────────────────

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_UNIT = r"(crores?|cr|lakhs?|lacs?|lakh|thousand|k)"
_AMOUNT_PATTERNS = [
    re.compile(rf"(?:₹|\bRs\.?|\bINR\b|\bRupees?\b)\s*{_NUM}\s*(?:/-)?(?:\s*{_UNIT}\b)?", re.I),
    re.compile(rf"\b{_NUM}\s*{_UNIT}\b(?:\s*(?:rupees?|rs\.?))?", re.I),
    re.compile(rf"\b{_NUM}\s*(?:rupees|rupaye|rs\b\.?)", re.I),
]
_MULT = {"crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000, "lakh": 100_000, "lakhs": 100_000,
         "lac": 100_000, "lacs": 100_000, "thousand": 1000, "k": 1000}


@dataclass(frozen=True)
class AmountMention:
    start: int
    end: int
    text: str
    value: int


def extract_amounts(text: str, min_value: int = 100) -> list[AmountMention]:
    src = ascii_digits(text or "")
    out: list[AmountMention] = []
    taken: list[tuple[int, int]] = []
    for pat in _AMOUNT_PATTERNS:
        for m in pat.finditer(src):
            s, e = m.span()
            if any(not (e <= a or s >= b) for a, b in taken):
                continue
            raw = m.group(1).replace(",", "")
            try:
                val = float(raw)
            except ValueError:
                continue
            unit = m.group(2).lower() if m.lastindex and m.lastindex >= 2 and m.group(2) else None
            if unit:
                val *= _MULT.get(unit, 1)
            v = int(round(val))
            if v < min_value:
                continue
            taken.append((s, e))
            out.append(AmountMention(s, e, text[s:e], v))
    out.sort(key=lambda x: x.start)
    return out


# ─────────────────────────────── statutory references ───────────────────────────────

_SECTION_RE = re.compile(
    r"\b(?:sections?|secs?\.?|s\.|u/s|ss\.)\s*(\d+[A-Za-z]?(?:\(\w+\))*(?:\s*(?:,|and|&|to|/)\s*\d+[A-Za-z]?(?:\(\w+\))*)*)",
    re.I,
)
_ARTICLE_RE = re.compile(r"\barticles?\s+(\d+[A-Za-z]?(?:\s*(?:,|and|&)\s*\d+[A-Za-z]?)*)", re.I)
_ORDER_RE = re.compile(r"\border\s+([IVXLC]+|\d+)(?:\s*,?\s*rules?\s+(\d+[A-Za-z]?))?", re.I)
_RULE_RE = re.compile(r"\brules?\s+(\d+[A-Za-z]?)\b", re.I)


@dataclass(frozen=True)
class SectionMention:
    start: int
    end: int
    text: str
    tokens: tuple[str, ...]  # normalised: "s:106", "art:226", "order:VII", "order:VII/rule:1"


def extract_sections(text: str) -> list[SectionMention]:
    src = ascii_digits(text or "")
    out: list[SectionMention] = []
    for m in _SECTION_RE.finditer(src):
        nums = re.findall(r"\d+[A-Za-z]?", m.group(1))
        # a bare "Section 2" in prose is still a reference, keep all
        toks = tuple(f"s:{n.upper()}" for n in nums)
        out.append(SectionMention(m.start(), m.end(), text[m.start():m.end()], toks))
    for m in _ARTICLE_RE.finditer(src):
        nums = re.findall(r"\d+[A-Za-z]?", m.group(1))
        out.append(SectionMention(m.start(), m.end(), text[m.start():m.end()], tuple(f"art:{n.upper()}" for n in nums)))
    for m in _ORDER_RE.finditer(src):
        o = m.group(1).upper()
        toks = [f"order:{o}"]
        if m.group(2):
            toks.append(f"order:{o}/rule:{m.group(2).upper()}")
        out.append(SectionMention(m.start(), m.end(), text[m.start():m.end()], tuple(toks)))
    out.sort(key=lambda x: x.start)
    return out


def section_tokens(text: str) -> set[str]:
    toks: set[str] = set()
    for m in extract_sections(text):
        toks.update(m.tokens)
    return toks


# ─────────────────────────────── names ───────────────────────────────

_HONORIFIC_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Shri|Shree|Sri|Smt|Shrimati|Kumari|Dr|Adv|M/s|Messrs)\.?\s+"
    r"([A-Z][A-Za-z'’\-]+(?:\s+(?:[A-Z]\.?|[A-Z][A-Za-z'’\-]+)){0,3})"
)


@dataclass(frozen=True)
class NameMention:
    start: int
    end: int
    text: str
    tokens: tuple[str, ...]


def extract_names(text: str) -> list[NameMention]:
    """Honorific-introduced person names only (high precision): 'Mr. Deshmukh', 'Shri Ramesh Patil'."""
    out: list[NameMention] = []
    for m in _HONORIFIC_RE.finditer(text or ""):
        name = m.group(1)
        toks = tuple(t.strip(".").lower() for t in re.split(r"\s+", name) if len(t.strip(".")) > 1)
        if toks:
            out.append(NameMention(m.start(1), m.end(1), name, toks))
    return out


def word_set(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’\-]+", text or "") if len(w) > 1}


def significant_words(texts: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for t in texts:
        out |= word_set(t)
    return out
