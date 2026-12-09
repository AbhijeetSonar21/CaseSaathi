"""
Deterministic clean-up of paragraph openers.

Two small, recurring defects in machine-written or machine-translated pleadings:

1. The English opener "That ..." comes out of translation as "द कि" (or "दैट कि", or stays "That") in
   Hindi and Marathi drafts. The conventional openers are:
       Hindi    "यह कि ..."
       Marathi  "की, ..."
2. A paragraph begins with its own number ("1. That ...") although the page adds the number itself.

`fix_opener` and `strip_enumeration` repair these; `find_bad_opener` is what the lint uses to point at a
remaining problem. Nothing here calls a model, so the result is the same every time.
"""

from __future__ import annotations

import re
from typing import Optional

OPENER = {"hi": "यह कि", "mr": "की,"}

# Devanagari letters in the rest of the paragraph: a Latin "That" followed by native text is a leftover.
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

# "द कि", "दैट कि", "दट कि", "देट कि" ... (a transliteration / mistranslation of "That"), then the real text.
_BAD_NATIVE = re.compile(r"^(?P<lead>\s*)(?:द|दैट|दैट्|देट|दट|दॅट)\s*[,]?\s+कि(?=[\s,.:;]|$)\s*[,]?\s*")
# Marathi paragraphs written with the Hindi opener.
_HINDI_IN_MARATHI = re.compile(r"^(?P<lead>\s*)यह\s+कि(?=[\s,.:;]|$)\s*[,]?\s*")
# Latin "That" opener left in front of Hindi / Marathi text.
_LATIN_THAT = re.compile(r"^(?P<lead>\s*)That(?:\s*,)?\s+(?=\S)")

# "द कि" anywhere in running text (for the lint): a standalone word pair, not part of a longer word.
BAD_PAIR = re.compile(r"(?<![ऀ-ॿ\w])(?:द|दैट|दैट्|देट|दट|दॅट)\s+कि(?![ऀ-ॿ\w])")


def _apply(lead: str, lang: str, rest: str) -> str:
    rest = rest.lstrip()
    op = OPENER[lang]
    return f"{lead}{op} {rest}" if rest else f"{lead}{op}"


def fix_opener(text: str, lang: str) -> str:
    """Return `text` with a wrong paragraph opener replaced by the conventional one (hi/mr only)."""
    if lang not in OPENER or not text:
        return text
    m = _BAD_NATIVE.match(text)
    if m:
        return _apply(m.group("lead"), lang, text[m.end():])
    if lang == "mr":
        m = _HINDI_IN_MARATHI.match(text)
        if m:
            return _apply(m.group("lead"), lang, text[m.end():])
    m = _LATIN_THAT.match(text)
    if m and _DEVANAGARI.search(text[m.end():]):
        return _apply(m.group("lead"), lang, text[m.end():])
    return text


def find_bad_opener(text: str, lang: str) -> Optional[tuple[int, int, str, str]]:
    """(start, end, found, expected) for a wrong opener or a stray "द कि" in hi/mr text, else None."""
    if lang not in OPENER or not text:
        return None
    expected = OPENER[lang]
    m = _BAD_NATIVE.match(text)
    if m:
        s = len(m.group("lead"))
        return s, m.end(), text[s:m.end()].strip(), expected
    if lang == "mr":
        m = _HINDI_IN_MARATHI.match(text)
        if m:
            s = len(m.group("lead"))
            return s, m.end(), text[s:m.end()].strip(), expected
    m = _LATIN_THAT.match(text)
    if m and _DEVANAGARI.search(text[m.end():]):
        s = len(m.group("lead"))
        return s, m.end(), text[s:m.end()].strip(), expected
    m = BAD_PAIR.search(text)
    if m:
        return m.start(), m.end(), m.group(0), expected
    return None


# ─────────────────────────────── leading enumeration ───────────────────────────────

# "1.", "1)", "(1)", "[1]", "१.", "1 -", "(a)", "(iv)" at the very start of a paragraph.
_ENUM = re.compile(
    r"^\s*(?:"
    r"[\(\[]?\d{1,3}\s*[\.\)\]:]"          # 1.  1)  (1)  [1]  1:
    r"|\d{1,3}\s+[-–—]"                      # 1 - text
    r"|\(\s*(?:[ivxlcdm]{1,6}|[A-Za-z])\s*\)"  # (a)  (iv)
    r")\s+",
    re.IGNORECASE,
)


def strip_enumeration(proposed: str, original: str = "") -> str:
    """Remove a leading paragraph number / list marker the page would add again.

    Only when the passage being replaced did not itself start with one (then it is the author's
    own text and stays). Never empties the text."""
    if not proposed:
        return proposed
    if _ENUM.match(original or ""):
        return proposed
    m = _ENUM.match(proposed)
    if not m:
        return proposed
    rest = proposed[m.end():]
    if not rest.strip():
        return proposed
    # "2.5 acres" / "1.5 lakh" start with a number that is part of the sentence: the regex needs
    # whitespace after the dot, so those never match. A bare "1) " style marker does.
    return rest
