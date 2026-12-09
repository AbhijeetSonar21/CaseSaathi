"""
Language registry: the single source of truth for every language CaseSaathi can speak,
write, read or translate.

Everything that touches a language code (users, cases, clients, handovers, client updates,
speech, translation, rewrite) goes through `normalize_language()` so "HI", "hi-IN", "hi_IN",
"Hindi", "हिन्दी" and the transcript label "HI-EN" all mean the same thing: "hi".

Canonical codes are the short ISO-639 codes Sarvam uses ("od" for Odia, not "or"; "or" is
accepted as an alias). Sarvam BCP-47 codes are "<code>-IN".

Tiers:
  core      the 11 languages (10 Indian + English) supported end to end: speech, translation
            (both Sarvam models) and the full UI. Benchmarked and fixture-covered for Demo Mode.
  extended  the other languages of the Eighth Schedule (all 22 scheduled languages are listed). Translation runs on Sarvam's sarvam-translate model
            (or Gemini); speech is accepted by Sarvam's speech endpoint per its documentation.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict
from typing import Optional

DEFAULT_LANGUAGE = "en"


@dataclass(frozen=True)
class Language:
    code: str  # canonical short code, e.g. "mr"
    sarvam_code: str  # BCP-47 as Sarvam expects, e.g. "mr-IN"
    name: str  # English name
    native_name: str  # name in its own script
    script: str  # primary script name
    script_code: str  # ISO 15924 (Deva, Telu...)
    tier: str  # "core" | "extended"
    supports_speech: bool
    supports_translation: bool
    # Which Sarvam translate models handle it ("mayura:v1" covers only the core 11)
    mayura: bool = False
    rtl: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["core"] = self.tier == "core"
        d["bcp47"] = self.sarvam_code if self.code != "en" else "en-IN"
        d["native"] = self.native_name
        return d

    def public(self) -> dict:
        """The shape served by GET /api/languages."""
        return {
            "code": self.code,
            "bcp47": "en-IN" if self.code == "en" else self.sarvam_code,
            "name": self.name,
            "native": self.native_name,
            "script": self.script,
            "supports_speech": self.supports_speech,
            "supports_translation": self.supports_translation,
            "core": self.tier == "core",
            "rtl": self.rtl,
        }


def _L(code, name, native, script, script_code, tier="core", *, mayura=None, speech=True, translate=True, rtl=False) -> Language:
    return Language(
        code=code,
        sarvam_code=f"{code}-IN",
        name=name,
        native_name=native,
        script=script,
        script_code=script_code,
        tier=tier,
        supports_speech=speech,
        supports_translation=translate,
        mayura=(tier == "core") if mayura is None else mayura,
        rtl=rtl,
    )


# Order = display order in pickers: English, then the languages advocates use most, then the rest.
_LANGUAGES: list[Language] = [
    _L("en", "English", "English", "Latin", "Latn"),
    _L("hi", "Hindi", "हिन्दी", "Devanagari", "Deva"),
    _L("mr", "Marathi", "मराठी", "Devanagari", "Deva"),
    _L("te", "Telugu", "తెలుగు", "Telugu", "Telu"),
    _L("ta", "Tamil", "தமிழ்", "Tamil", "Taml"),
    _L("kn", "Kannada", "ಕನ್ನಡ", "Kannada", "Knda"),
    _L("ml", "Malayalam", "മലയാളം", "Malayalam", "Mlym"),
    _L("gu", "Gujarati", "ગુજરાતી", "Gujarati", "Gujr"),
    _L("bn", "Bengali", "বাংলা", "Bengali", "Beng"),
    _L("pa", "Punjabi", "ਪੰਜਾਬੀ", "Gurmukhi", "Guru"),
    _L("od", "Odia", "ଓଡ଼ିଆ", "Odia", "Orya"),
    # ── extended: other scheduled languages (translation on sarvam-translate:v1 / Gemini) ──
    _L("ur", "Urdu", "اردو", "Perso-Arabic", "Arab", "extended", rtl=True),
    _L("as", "Assamese", "অসমীয়া", "Bengali-Assamese", "Beng", "extended"),
    _L("ne", "Nepali", "नेपाली", "Devanagari", "Deva", "extended"),
    _L("kok", "Konkani", "कोंकणी", "Devanagari", "Deva", "extended"),
    _L("mai", "Maithili", "मैथिली", "Devanagari", "Deva", "extended"),
    _L("doi", "Dogri", "डोगरी", "Devanagari", "Deva", "extended"),
    _L("brx", "Bodo", "बड़ो", "Devanagari", "Deva", "extended"),
    _L("sa", "Sanskrit", "संस्कृतम्", "Devanagari", "Deva", "extended"),
    _L("sd", "Sindhi", "سنڌي", "Perso-Arabic", "Arab", "extended", rtl=True),
    _L("ks", "Kashmiri", "کٲشُر", "Perso-Arabic", "Arab", "extended", rtl=True),
    _L("mni", "Manipuri (Meitei)", "ꯃꯅꯤꯄꯨꯔꯤ", "Meitei Mayek", "Mtei", "extended"),
    _L("sat", "Santali", "ᱥᱟᱱᱛᱟᱲᱤ", "Ol Chiki", "Olck", "extended"),
]

LANGUAGES: dict[str, Language] = {l.code: l for l in _LANGUAGES}
CORE_CODES: tuple[str, ...] = tuple(l.code for l in _LANGUAGES if l.tier == "core")
ALL_CODES: tuple[str, ...] = tuple(LANGUAGES)
SPEECH_CODES: tuple[str, ...] = tuple(l.code for l in _LANGUAGES if l.supports_speech)
TRANSLATION_CODES: tuple[str, ...] = tuple(l.code for l in _LANGUAGES if l.supports_translation)

_ALIASES: dict[str, str] = {
    "or": "od",
    "ori": "od",
    "oriya": "od",
    "odia": "od",
    "eng": "en",
    "hin": "hi",
    "mar": "mr",
    "tel": "te",
    "tam": "ta",
    "kan": "kn",
    "mal": "ml",
    "guj": "gu",
    "ben": "bn",
    "pan": "pa",
    "punjabi": "pa",
    "panjabi": "pa",
    "urd": "ur",
    "nep": "ne",
    "san": "sa",
    "hinglish": "hi",
    "manipuri": "mni",
    "meitei": "mni",
    "meiteilon": "mni",
    "konkani": "kok",
    "bodo": "brx",
    "dogri": "doi",
    "kashmiri": "ks",
    "sindhi": "sd",
    "santali": "sat",
    "santhali": "sat",
    "santal": "sat",
    "ol chiki": "sat",
    "meetei": "mni",
    "meitei mayek": "mni",
    "boro": "brx",
    "asamiya": "as",
    "maithili": "mai",
    "nepali": "ne",
    "sanskrit": "sa",
    "assamese": "as",
    "urdu": "ur",
    "bangla": "bn",
}


def _fold(value: str) -> str:
    return unicodedata.normalize("NFC", value or "").strip().lower()


_BY_NAME: dict[str, str] = {}
for _l in _LANGUAGES:
    _BY_NAME[_fold(_l.name)] = _l.code
    _BY_NAME[_fold(_l.name.split(" (")[0])] = _l.code
    _BY_NAME[_fold(_l.native_name)] = _l.code
_BY_NAME.update(_ALIASES)

# The speech layer labels code-mixed audio "HI-EN", "TE-EN"...; the base language is the first part.
_CODE_MIX_RE = re.compile(r"^([a-z]{2,3})[-_ ]en$", re.IGNORECASE)


def normalize_language(value: Optional[str], default: Optional[str] = None) -> Optional[str]:
    """Map any spelling of a language to its canonical code, or `default` if unknown.

    Accepts: "hi", "HI", "hi-IN", "hi_IN", "Hindi", "हिन्दी", "HI-EN" (code-mixed), "or", "Oriya",
    "unknown"/"auto"/"" (-> default).
    """
    if value is None:
        return default
    raw = _fold(str(value))
    if not raw or raw in {"unknown", "auto", "none", "null", "mixed", "und"}:
        return default
    if raw in LANGUAGES:
        return raw
    if raw in _BY_NAME:
        return _BY_NAME[raw]
    m = _CODE_MIX_RE.match(raw)
    if m:
        base = _BY_NAME.get(m.group(1)) or (m.group(1) if m.group(1) in LANGUAGES else None)
        if base:
            return base
    # "hi-IN", "hi_in", "hi-Deva-IN", "en-US", "te-in"
    head = re.split(r"[-_\s]", raw, maxsplit=1)[0]
    if head in LANGUAGES:
        return head
    if head in _BY_NAME:
        return _BY_NAME[head]
    return default


def is_code_mixed(value: Optional[str]) -> bool:
    """True for transcript-style labels like "HI-EN" / "TE-EN" (an Indian language mixed with English)."""
    return bool(value and _CODE_MIX_RE.match(_fold(str(value))))


def get_language(code: Optional[str]) -> Optional[Language]:
    norm = normalize_language(code)
    return LANGUAGES.get(norm) if norm else None


def require_language(code: Optional[str], *, field: str = "language") -> str:
    norm = normalize_language(code)
    if not norm:
        raise ValueError(f"Unsupported {field}: {code!r}")
    return norm


def sarvam_code(code: Optional[str]) -> Optional[str]:
    lang = get_language(code)
    return lang.sarvam_code if lang else None


def native_name(code: Optional[str]) -> str:
    lang = get_language(code)
    return lang.native_name if lang else (code or "")


def english_name(code: Optional[str]) -> str:
    lang = get_language(code)
    return lang.name if lang else (code or "")


def display_label(code: Optional[str]) -> str:
    """'मराठी (Marathi)' style label for pickers and notices."""
    lang = get_language(code)
    if not lang:
        return code or ""
    if lang.code == "en":
        return "English"
    return f"{lang.native_name} ({lang.name})"


def list_languages(*, speech: Optional[bool] = None, translation: Optional[bool] = None, core_only: bool = False) -> list[dict]:
    out = []
    for l in _LANGUAGES:
        if core_only and l.tier != "core":
            continue
        if speech is not None and l.supports_speech != speech:
            continue
        if translation is not None and l.supports_translation != translation:
            continue
        out.append(l.to_dict())
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Script detection (used to pick a source language when none is given)
# ─────────────────────────────────────────────────────────────────────────────

# (first, last, script label). Ranges are the Unicode blocks of the scripts above.
_SCRIPT_RANGES: list[tuple[int, int, str]] = [
    (0x0900, 0x097F, "Deva"),
    (0x0980, 0x09FF, "Beng"),
    (0x0A00, 0x0A7F, "Guru"),
    (0x0A80, 0x0AFF, "Gujr"),
    (0x0B00, 0x0B7F, "Orya"),
    (0x0B80, 0x0BFF, "Taml"),
    (0x0C00, 0x0C7F, "Telu"),
    (0x0C80, 0x0CFF, "Knda"),
    (0x0D00, 0x0D7F, "Mlym"),
    (0x0600, 0x06FF, "Arab"),
    (0x0750, 0x077F, "Arab"),
    (0xABC0, 0xABFF, "Mtei"),
    (0x1C50, 0x1C7F, "Olck"),
]

# A script with one dominant language. Devanagari and Arabic are shared and need further resolution.
_SCRIPT_TO_LANG = {
    "Beng": "bn",
    "Guru": "pa",
    "Gujr": "gu",
    "Orya": "od",
    "Taml": "ta",
    "Telu": "te",
    "Knda": "kn",
    "Mlym": "ml",
    "Mtei": "mni",
    "Olck": "sat",
}

# Frequent function words that separate Marathi from Hindi (both Devanagari). Not exhaustive:
# only used when the text is Devanagari and no better signal (Sarvam language id) is available.
_MARATHI_MARKERS = {
    "आहे", "आहेत", "आणि", "नाही", "होते", "होता", "होती", "त्यांनी", "त्यांच्या", "तुम्ही", "माझ्या", "आम्ही",
    "करण्यात", "यांनी", "येथे", "कृपया", "झाले", "झाली", "केले", "केली", "आहोत", "म्हणून", "पुढील", "वकील",
    "सुनावणी", "प्रकरण", "न्यायालय", "दाखल", "तारीख", "रुपये", "पाहिजे", "असे", "यांच्या", "तसेच", "मात्र",
}
_HINDI_MARKERS = {
    "है", "हैं", "और", "नहीं", "था", "थी", "थे", "किया", "की", "का", "के", "में", "को", "से", "पर", "कृपया", "लिए",
    "गया", "गई", "गए", "होगा", "होगी", "अगली", "सुनवाई", "मामला", "अदालत", "तारीख", "रुपये", "चाहिए", "तथा",
}


# Letters only one language of a shared script uses.
_ASSAMESE_LETTERS = re.compile("[\u09f0\u09f1]")  # ৰ ৱ
_SINDHI_LETTERS = re.compile("[\u0683\u0684\u0687\u068a\u068c\u068d\u068f\u067a\u067b\u067d\u067f\u0680\u0699\u06aa\u06b1\u06b3]")
_KASHMIRI_LETTERS = re.compile("[\u0620\u0672\u0673\u06c4]")  # ؠ ٲ ٳ ۄ


def script_of(ch: str) -> Optional[str]:
    cp = ord(ch)
    for lo, hi, name in _SCRIPT_RANGES:
        if lo <= cp <= hi:
            return name
    return None


def dominant_script(text: str) -> tuple[str, dict[str, int]]:
    """Return (script code, counts). "Latn" when Latin letters dominate or nothing else is present."""
    counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        s = script_of(ch) or ("Latn" if ch.isascii() or "LATIN" in unicodedata.name(ch, "") else None)
        if s:
            counts[s] = counts.get(s, 0) + 1
    if not counts:
        return "Latn", counts
    return max(counts.items(), key=lambda kv: kv[1])[0], counts


def guess_language_by_script(text: str) -> Optional[str]:
    """Heuristic language guess from the script. None when it can't be decided without a model
    (e.g. Latin script, which may be English or romanised Hindi, or shared scripts like Arabic)."""
    script, counts = dominant_script(text)
    total_indic = sum(v for k, v in counts.items() if k != "Latn")
    if total_indic == 0:
        return None  # Latin only: caller decides between English and romanised text
    if script == "Beng" and _ASSAMESE_LETTERS.search(text):
        return "as"  # ৰ and ৱ are written only in Assamese
    if script in _SCRIPT_TO_LANG:
        # Bengali script also writes Assamese and Manipuri; without Assamese-only letters, Bengali.
        return _SCRIPT_TO_LANG[script]
    if script == "Deva":
        words = set(re.findall(r"[ऀ-ॿ]+", text))
        mr = len(words & _MARATHI_MARKERS)
        hi = len(words & _HINDI_MARKERS)
        return "mr" if mr > hi else "hi"
    if script == "Arab":
        if _KASHMIRI_LETTERS.search(text):
            return "ks"
        if _SINDHI_LETTERS.search(text):
            return "sd"
        return "ur"
    return None


def latin_text_is_probably_english(text: str) -> bool:
    """Cheap check: does Latin-script text look like English rather than romanised Hindi/Marathi?"""
    words = re.findall(r"[a-zA-Z']+", text.lower())
    if not words:
        return True
    english_hits = sum(1 for w in words if w in _EN_COMMON)
    roman_hits = sum(1 for w in words if w in _ROMAN_INDIC)
    return english_hits >= roman_hits


_EN_COMMON = set(
    "the a an and or of to in on at for by with from is are was were be been this that these those it its as not no "
    "will shall may can has have had case court hearing client order next date please remind file filed section "
    "advocate judge petition notice reply affidavit property rent amount lakh rupees".split()
)
_ROMAN_INDIC = set(
    "hai hain ho tha thi the ka ki ke ko se me mein par aur nahi nahin kal aaj parso agle agli agla sunwai "
    "sunvai mamla adalat vakil kripya karna karo kiya hua huya tarikh tareekh rupaye lakh hona chahiye "
    "aahe ahe nahi ani kay kasa kuthe pudhil sunavani tumhi amhi mala tula ahet zale kele "
    "undi ledu kavali chesi cheyandi mariyu ledhu emiti eppudu vachindi".split()
)
