"""
Wording that must be right by construction in anything a client (or a junior advocate) reads:

  * dates are written the way the reader writes them, in the reader's language ("22 December 2026",
    "22 दिसंबर 2026", "22 డిసెంబర్ 2026"), never as 2026-12-22. Western digits are used in every language, so a
    number reads the same in the message, in the court record and on WhatsApp;
  * the message is signed by the advocate who wrote or approved it ("— Adv. Priya Sharma"), in the client's script
    where a native form of the name is known, not by "CaseSaathi Advocate Office".

Everything here is deterministic (no model), so Demo Mode and live mode behave the same.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

from services import languages as L

MONTHS: dict[str, tuple[str, ...]] = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
    "hi": ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"),
    "mr": ("जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून", "जुलै", "ऑगस्ट", "सप्टेंबर", "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर"),
    "te": ("జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జూలై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్", "నవంబర్", "డిసెంబర్"),
    "ta": ("ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"),
    "kn": ("ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್", "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"),
    "ml": ("ജനുവരി", "ഫെബ്രുവരി", "മാർച്ച്", "ഏപ്രിൽ", "മേയ്", "ജൂൺ", "ജൂലൈ", "ഓഗസ്റ്റ്", "സെപ്റ്റംബർ", "ഒക്ടോബർ", "നവംബർ", "ഡിസംബർ"),
    "gu": ("જાન્યુઆરી", "ફેબ્રુઆરી", "માર્ચ", "એપ્રિલ", "મે", "જૂન", "જુલાઈ", "ઑગસ્ટ", "સપ્ટેમ્બર", "ઑક્ટોબર", "નવેમ્બર", "ડિસેમ્બર"),
    "bn": ("জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"),
    "pa": ("ਜਨਵਰੀ", "ਫ਼ਰਵਰੀ", "ਮਾਰਚ", "ਅਪ੍ਰੈਲ", "ਮਈ", "ਜੂਨ", "ਜੁਲਾਈ", "ਅਗਸਤ", "ਸਤੰਬਰ", "ਅਕਤੂਬਰ", "ਨਵੰਬਰ", "ਦਸੰਬਰ"),
    "od": ("ଜାନୁଆରୀ", "ଫେବୃଆରୀ", "ମାର୍ଚ୍ଚ", "ଅପ୍ରେଲ", "ମେ", "ଜୁନ", "ଜୁଲାଇ", "ଅଗଷ୍ଟ", "ସେପ୍ଟେମ୍ବର", "ଅକ୍ଟୋବର", "ନଭେମ୍ବର", "ଡିସେମ୍ବର"),
    "ur": ("جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"),
    "as": ("জানুৱাৰী", "ফেব্ৰুৱাৰী", "মাৰ্চ", "এপ্ৰিল", "মে'", "জুন", "জুলাই", "আগষ্ট", "ছেপ্টেম্বৰ", "অক্টোবৰ", "নৱেম্বৰ", "ডিচেম্বৰ"),
    "ne": ("जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"),
    "kok": ("जानेवारी", "फेब्रुवारी", "मार्च", "एप्रील", "मे", "जून", "जुलय", "ऑगस्ट", "सप्टेंबर", "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर"),
    "mai": ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितम्बर", "अक्टूबर", "नवम्बर", "दिसम्बर"),
    "doi": ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मेई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्तूबर", "नवंबर", "दिसंबर"),
    "brx": ("जानुवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जुन", "जुलाइ", "आगस्ट", "सेप्टेम्बर", "अक्टोबर", "नभेम्बर", "डिसेम्बर"),
    "sa": ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितम्बर", "अक्टूबर", "नवम्बर", "दिसम्बर"),
    "sd": ("جنوري", "فيبروري", "مارچ", "اپريل", "مئي", "جون", "جولاءِ", "آگسٽ", "سيپٽمبر", "آڪٽوبر", "نومبر", "ڊسمبر"),
    "ks": ("جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"),
}
# Manipuri (Meitei Mayek) and Santali (Ol Chiki) fall back to English month names: still never ISO.


def _month_names(lang: Optional[str]) -> tuple[str, ...]:
    code = L.normalize_language(lang) or "en"
    return MONTHS.get(code) or MONTHS["en"]


def format_date(d: date, lang: Optional[str] = "en") -> str:
    """22 December 2026, in the reader's language."""
    return f"{d.day} {_month_names(lang)[d.month - 1]} {d.year}"


_ISO_DATE = re.compile(r"(?<![\w/.\-])(\d{4})-(\d{2})-(\d{2})(?![\d\-/])")


def humanize_iso_dates(text: str, lang: Optional[str] = "en") -> str:
    """Replace every 2026-12-22 in `text` with a written date. Invalid dates are left alone."""
    if not text:
        return text

    def repl(m: re.Match) -> str:
        try:
            return format_date(date(int(m.group(1)), int(m.group(2)), int(m.group(3))), lang)
        except ValueError:
            return m.group(0)

    return _ISO_DATE.sub(repl, text)


def humanize_structure(value: Any, lang: Optional[str] = "en") -> Any:
    """humanize_iso_dates over every string inside lists and dicts (values only, never keys)."""
    if isinstance(value, str):
        return humanize_iso_dates(value, lang)
    if isinstance(value, list):
        return [humanize_structure(v, lang) for v in value]
    if isinstance(value, dict):
        return {k: humanize_structure(v, lang) for k, v in value.items()}
    return value


# ─────────────────────────────────────────────────────────────────────────────
# Sign-off
# ─────────────────────────────────────────────────────────────────────────────

# "Advocate" as it is written before a name, per language.
TITLES: dict[str, str] = {
    "en": "Adv.", "hi": "अधिवक्ता", "mr": "अ‍ॅड.", "te": "న్యాయవాది", "ta": "வழக்கறிஞர்", "kn": "ವಕೀಲ", "ml": "അഡ്വ.",
    "gu": "એડવોકેટ", "bn": "অ্যাডভোকেট", "pa": "ਵਕੀਲ", "od": "ଓକିଲ",
    "ur": "ایڈووکیٹ", "as": "অধিবক্তা", "ne": "अधिवक्ता", "kok": "वकील", "mai": "अधिवक्ता", "doi": "वकील",
    "brx": "अधिवक्ता", "sa": "अधिवक्ता", "sd": "وڪيل", "ks": "وکیل",
}

# Native-script forms of the names of the demo advocates (live mode derives other names through the translation service).
NAME_FORMS: dict[tuple[str, str], str] = {
    ("priya sharma", "hi"): "प्रिया शर्मा", ("priya sharma", "mr"): "प्रिया शर्मा", ("priya sharma", "te"): "ప్రియ శర్మ", ("priya sharma", "ta"): "பிரியா சர்மா",
    ("rahul verma", "hi"): "राहुल वर्मा", ("rahul verma", "mr"): "राहुल वर्मा", ("rahul verma", "te"): "రాహుల్ వర్మ", ("rahul verma", "ta"): "ராகுல் வர்மா",
}

_TITLE_PREFIX = re.compile(r"^\s*(?:adv(?:ocate)?\.?|advocate\s+)\s+", re.IGNORECASE)


def bare_name(full_name: str) -> str:
    """'Adv. Priya Sharma' -> 'Priya Sharma'."""
    return _TITLE_PREFIX.sub("", (full_name or "").strip()).strip()


def known_native_name(full_name: str, lang: Optional[str]) -> Optional[str]:
    code = L.normalize_language(lang) or "en"
    return NAME_FORMS.get((bare_name(full_name).lower(), code))


def signature_line(full_name: str, lang: Optional[str] = "en", native_name: Optional[str] = None) -> str:
    """'— Adv. Priya Sharma'. In another language: '— अधिवक्ता प्रिया शर्मा' when a native form of the name is known,
    else the Latin form with the usual 'Adv.' (a name is never half-translated)."""
    code = L.normalize_language(lang) or "en"
    name = bare_name(full_name)
    if not name:
        return ""
    native = native_name or known_native_name(full_name, code)
    if code != "en" and native:
        return f"— {TITLES.get(code, 'Adv.')} {native}"
    return f"— Adv. {name}"


_DASH_LINE = re.compile(r"^\s*[—–―]\s*\S.{0,90}$")  # a plain "- item" is a list bullet, not a sign-off
_CLOSING_WORD = re.compile(r"^\s*(?:with\s+)?(?:warm(?:est)?\s+|kind\s+|best\s+)?(?:regards|sincerely|thanks|thank you|yours sincerely|yours faithfully)[,.!]?\s*$", re.IGNORECASE)


def strip_signoff(text: str) -> tuple[str, bool]:
    """Remove a trailing sign-off ('— CaseSaathi Advocate Office', 'Regards, ...') and return (body, had_one)."""
    lines = (text or "").rstrip().split("\n")
    removed = False
    while lines and not lines[-1].strip():
        lines.pop()
    # the sign-off is at most a closing word plus a name/office line, or just a dash line
    if lines and _DASH_LINE.match(lines[-1]):
        lines.pop()
        removed = True
    elif len(lines) >= 2 and len(lines[-1].strip()) <= 90 and _CLOSING_WORD.match(lines[-2]):
        lines = lines[:-2]
        removed = True
    elif lines and _CLOSING_WORD.match(lines[-1]):
        lines.pop()
        removed = True
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines), removed


def apply_signature(text: str, signature: str) -> str:
    """The message body followed by one blank line and the signature. An existing sign-off is replaced."""
    body, _ = strip_signoff(text)
    if not signature:
        return body
    return f"{body}\n\n{signature}" if body else signature
