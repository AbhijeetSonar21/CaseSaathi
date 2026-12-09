"""
Script detection and font choice for Indian-language text.

A glyph outside a font's coverage is silently dropped by a PDF renderer, so the renderer
never relies on a Latin font for Indic text: every run is scanned and given the Noto family
for its script as the complex-script (cs) font. The container image installs
fonts-noto-core (Noto Sans + Noto Serif for the scripts below) and fonts-liberation
(metric-compatible with Times New Roman).
"""

from __future__ import annotations

from typing import Optional

# script code (ISO 15924) -> (unicode ranges, serif family, sans family)
_SCRIPTS: dict[str, tuple[list[tuple[int, int]], str, str]] = {
    "Deva": ([(0x0900, 0x097F), (0xA8E0, 0xA8FF)], "Noto Serif Devanagari", "Noto Sans Devanagari"),
    "Beng": ([(0x0980, 0x09FF)], "Noto Serif Bengali", "Noto Sans Bengali"),
    "Guru": ([(0x0A00, 0x0A7F)], "Noto Serif Gurmukhi", "Noto Sans Gurmukhi"),
    "Gujr": ([(0x0A80, 0x0AFF)], "Noto Serif Gujarati", "Noto Sans Gujarati"),
    "Orya": ([(0x0B00, 0x0B7F)], "Noto Sans Oriya", "Noto Sans Oriya"),  # no Noto Serif Oriya exists
    "Taml": ([(0x0B80, 0x0BFF)], "Noto Serif Tamil", "Noto Sans Tamil"),
    "Telu": ([(0x0C00, 0x0C7F)], "Noto Serif Telugu", "Noto Sans Telugu"),
    "Knda": ([(0x0C80, 0x0CFF)], "Noto Serif Kannada", "Noto Sans Kannada"),
    "Mlym": ([(0x0D00, 0x0D7F)], "Noto Serif Malayalam", "Noto Sans Malayalam"),
    "Arab": ([(0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)], "Noto Naskh Arabic", "Noto Sans Arabic"),
    # Manipuri (Meitei) and Santali: only a sans design exists, so it serves both.
    "Mtei": ([(0xABC0, 0xABFF), (0xAAE0, 0xAAFF)], "Noto Sans Meetei Mayek", "Noto Sans Meetei Mayek"),
    "Olck": ([(0x1C50, 0x1C7F)], "Noto Sans Ol Chiki", "Noto Sans Ol Chiki"),
}

SCRIPT_NAMES = {
    "Deva": "Devanagari", "Beng": "Bengali", "Guru": "Gurmukhi", "Gujr": "Gujarati", "Orya": "Odia",
    "Taml": "Tamil", "Telu": "Telugu", "Knda": "Kannada", "Mlym": "Malayalam", "Arab": "Arabic",
    "Mtei": "Meitei Mayek", "Olck": "Ol Chiki",
}

RTL_SCRIPTS = {"Arab"}

LATIN_SERIF = "Times New Roman"  # rendered with Liberation Serif where Times is absent
LATIN_FALLBACK = "Liberation Serif"


def script_of_char(ch: str) -> Optional[str]:
    cp = ord(ch)
    if cp < 0x0600:
        return None  # Latin and the scripts before Arabic; every script handled here starts at or after it
    for code, (ranges, _serif, _sans) in _SCRIPTS.items():
        for lo, hi in ranges:
            if lo <= cp <= hi:
                return code
    return None


def scripts_in(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text or "":
        s = script_of_char(ch)
        if s:
            counts[s] = counts.get(s, 0) + 1
    return counts


def dominant_script(text: str) -> Optional[str]:
    counts = scripts_in(text)
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


def cs_font_for(script: str, serif: bool = True) -> str:
    entry = _SCRIPTS.get(script)
    if not entry:
        return "Noto Sans"
    return entry[1] if serif else entry[2]


def font_for_text(text: str, serif: bool = True) -> Optional[str]:
    """The complex-script font a run of `text` needs, or None for pure Latin text."""
    s = dominant_script(text)
    return cs_font_for(s, serif) if s else None


def required_fonts(text: str) -> list[str]:
    return sorted({cs_font_for(s) for s in scripts_in(text)})


def is_rtl(text: str) -> bool:
    counts = scripts_in(text)
    return bool(counts) and max(counts, key=counts.get) in RTL_SCRIPTS


# Languages -> script (for pages that need to know before any text exists)
LANG_SCRIPT = {
    "hi": "Deva", "mr": "Deva", "ne": "Deva", "kok": "Deva", "mai": "Deva", "doi": "Deva", "brx": "Deva", "sa": "Deva",
    "te": "Telu", "ta": "Taml", "kn": "Knda", "ml": "Mlym", "gu": "Gujr", "bn": "Beng", "as": "Beng",
    "pa": "Guru", "od": "Orya", "ur": "Arab", "sd": "Arab", "ks": "Arab", "mni": "Mtei", "sat": "Olck",
}
