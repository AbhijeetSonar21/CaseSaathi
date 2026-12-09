"""
Proper nouns in a non-English court document.

A Marathi affidavit should show the court, the parties and the address in Devanagari, not a Latin-script
court name next to Marathi text. Code cannot translate those, and an invented rendering would be worse than
none, so this asks the translation service once per document for the handful of strings (court, place,
names, address) and keeps the answers in a map  {english string -> native string}  stored with the draft.
Later re-composition (editing a field, translating) reuses the same map, so the document stays consistent.

Demo Mode, a failed call, or an answer without the target script all leave the English string alone.
"""

from __future__ import annotations

import dataclasses
import re
import unicodedata
from typing import Optional

from services import languages as langs

from . import fonts
from .record import CaseRecord, PartyInfo
from .translate import translate_texts

_LATIN = re.compile(r"[A-Za-z]")
_DIGIT_RUN = re.compile(r"[^\W_]+", re.UNICODE)


def unify_digits(text: str) -> str:
    """A PIN code like "४११0३८" (native digits with one stray ASCII digit) becomes consistently native."""

    def fix(m: "re.Match[str]") -> str:
        tok = m.group(0)
        if not any(c.isdigit() for c in tok):
            return tok
        native = [c for c in tok if c.isdigit() and not ("0" <= c <= "9")]
        ascii_d = [c for c in tok if "0" <= c <= "9"]
        if not native or not ascii_d:
            return tok
        try:
            base = ord(native[0]) - unicodedata.digit(native[0])
        except (ValueError, TypeError):
            return tok
        return "".join(chr(base + int(c)) if "0" <= c <= "9" and not c.isalpha() else c for c in tok)

    return _DIGIT_RUN.sub(fix, text)


def _script_share(text: str, script: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if fonts.script_of_char(c) == script) / len(letters)


def target_script(lang: str) -> Optional[str]:
    lg = langs.get_language(lang)
    return lg.script_code if lg and lg.script_code and lg.script_code != "Latn" else None


def strings_to_localise(record: CaseRecord) -> list[str]:
    cands = [record.court, record.place or "", record.client_name, record.client_address or "", record.advocate_name]
    cands += [p.name for p in record.parties]
    out: list[str] = []
    for c in cands:
        c = (c or "").strip()
        if c and _LATIN.search(c) and c not in out:
            out.append(c)
    return out


async def build_locale_map(record: CaseRecord, lang: str) -> dict[str, str]:
    script = target_script(lang)
    if not script:
        return {}
    texts = strings_to_localise(record)
    if not texts:
        return {}
    out, ok, _err = await translate_texts(
        texts, lang, "en",
        context="proper nouns of an Indian court document: transliterate names of people into the target script and translate "
                "generic words (Court, Civil Judge, Road, Nagar); keep numbers, case numbers and PIN codes as digits",
        allow_preview=False,
    )
    if not ok or len(out) != len(texts):
        return {}
    mapping: dict[str, str] = {}
    for en, loc in zip(texts, out):
        loc = unify_digits((loc or "").strip())
        if loc and loc != en and _script_share(loc, script) >= 0.4:
            mapping[en] = loc
    return mapping


def apply_locale(record: CaseRecord, mapping: Optional[dict[str, str]]) -> CaseRecord:
    """A copy of the record with its proper nouns in the target script (used to COMPOSE blocks only)."""
    if not mapping:
        return record

    def m(s: Optional[str]) -> Optional[str]:
        return mapping.get((s or "").strip(), s) if s else s

    parties = [dataclasses.replace(p, name=m(p.name) or p.name) for p in record.parties]
    return dataclasses.replace(
        record,
        court=m(record.court) or record.court,
        place=m(record.place),
        client_name=m(record.client_name) or record.client_name,
        client_address=m(record.client_address),
        advocate_name=m(record.advocate_name) or record.advocate_name,
        parties=parties,
    )
