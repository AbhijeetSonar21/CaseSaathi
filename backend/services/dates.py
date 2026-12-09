"""
Date handling for Indian legal records. IST is the only calendar the product uses.

What this module does
  * today_ist() / now_ist() / ist_day_bounds_utc(): one definition of "today" (Asia/Kolkata).
  * extract_dates(text): absolute dates found in free text, parsed exactly as written
    (dd/mm/yyyy, "14 May 2015", "5th Jan 2023", "May 14, 2023", "March 2022", "in 2021",
    Devanagari / Telugu / Tamil digits and month names). Never invents a day or month:
    month-only and year-only mentions come back with precision "month" / "year".
  * parse_date_phrase(text, base) / resolve_relative_ist_date(text, base_date): relative IST phrases
    ("today", "tomorrow", "by Friday", "next Friday", "in 5 days", "next week", "kal", "parso",
    "agle hafte", "udya", "repu", "naalai", Hindi / Marathi / Telugu / Tamil in roman or native script).
  * resolve_date_near(text, anchors): the date written right after an anchor phrase such as
    "next hearing" (so "Today ... Next hearing next Friday" gives the Friday, not today).
  * parse_approximate_date(text): legacy helper kept for callers of the old categorizer function.

Matching is whole-word only, so "vakalatnama" or "Kalyan" never read as "kal".

Semantics (documented choices)
  * "kal" is tomorrow, unless the sentence is clearly past tense ("kal tha", "kal gaya") or the
    language is Marathi (where "kal" is yesterday). "udya" is always tomorrow.
  * A bare weekday ("Friday", "by Friday", "on Friday") is the next such day after today; if today
    is that weekday it means a week from today. "this Friday" may be today.
  * "next Friday" is the Friday of the following calendar week (Monday to Sunday weeks).
  * Priority when several relative phrases appear: explicit date > day+month > "next <weekday>" >
    weekday > "in N days/weeks/months" > next week/month > day after tomorrow / tomorrow /
    yesterday > today.
  * Two-digit years: 70-99 -> 19xx, 00-69 -> 20xx.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


# ═══════════════════════════════════════════════════════
#  IST clock
# ═══════════════════════════════════════════════════════

def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    """Today's date in India. Use this everywhere instead of date.today() (the server runs in UTC)."""
    return now_ist().date()


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def ist_day_bounds_utc(d: date) -> tuple[datetime, datetime]:
    """[start, end) of an IST calendar day as UTC datetimes (for filtering timestamptz columns)."""
    start = datetime.combine(d, time.min, tzinfo=IST)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def format_ist(dt: Optional[datetime], fmt: str = "%d %b %Y, %I:%M %p") -> str:
    if dt is None:
        return ""
    return to_ist(dt).strftime(fmt)


# ═══════════════════════════════════════════════════════
#  Normalisation
# ═══════════════════════════════════════════════════════

def normalize_digits(text: str) -> str:
    """Devanagari / Telugu / Tamil / Arabic-Indic digits -> ASCII digits."""
    out = []
    for ch in text:
        if ch.isdigit() and not ("0" <= ch <= "9"):
            d = unicodedata.digit(ch, None)
            out.append(str(d) if d is not None else ch)
        else:
            out.append(ch)
    return "".join(out)


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "")
    t = normalize_digits(t)
    # Nukta forms: normalise "फ़" etc. to the plain letter so month names match either way.
    t = t.replace("़", "")
    return t.lower()


# whole-word boundaries that also respect Indic combining marks
_SCRIPTS = "ऀ-෿"
_L = rf"(?<![A-Za-z0-9_{_SCRIPTS}])"
_R = rf"(?![A-Za-z0-9_{_SCRIPTS}])"


def _orig(original: str, normalised: str, s: int, e: int) -> str:
    """The matched text as the user wrote it (falls back to the normalised text if offsets shifted)."""
    return original[s:e] if len(original) == len(normalised) else normalised[s:e]


def _words(words: Iterable[str]) -> str:
    items = sorted({w.lower().replace("़", "") for w in words}, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in items) + ")"


# ═══════════════════════════════════════════════════════
#  Lexicons (roman transliteration + native script)
# ═══════════════════════════════════════════════════════

MONTHS: dict[str, int] = {}


def _add_months(num: int, *names: str) -> None:
    for n in names:
        MONTHS[n.lower().replace("़", "")] = num


_add_months(1, "january", "jan", "janwari", "janvari", "janevari", "janavari", "जनवरी", "जानेवारी", "జనవరి", "ஜனவரி")
_add_months(2, "february", "feb", "farwari", "farvari", "faravari", "februvari", "phebruvari", "pebravari",
            "फरवरी", "फेब्रुवारी", "ఫిబ్రవరి", "பிப்ரவரி", "pibravari")
_add_months(3, "march", "mar", "marchi", "मार्च", "మార్చి", "மார்ச்")
_add_months(4, "april", "apr", "epril", "epral", "अप्रैल", "एप्रिल", "ఏప్రిల్", "ஏப்ரல்")
_add_months(5, "may", "mai", "mei", "mey", "मई", "मे", "మే", "மே")
_add_months(6, "june", "jun", "joon", "जून", "జూన్", "ஜூன்")
_add_months(7, "july", "jul", "julai", "jooly", "joolai", "जुलाई", "जुलै", "జూలై", "ஜூலை")
_add_months(8, "august", "aug", "agast", "agastu", "aagast", "ogast", "अगस्त", "ऑगस्ट", "ఆగస్టు", "ஆகஸ்ட்")
_add_months(9, "september", "sept", "sep", "sitambar", "sitambr", "septembar", "septhambar",
            "सितंबर", "सितम्बर", "सप्टेंबर", "సెప్టెంబర్", "செப்டம்பர்")
_add_months(10, "october", "oct", "aktubar", "aktoobar", "aktobar", "octobar",
            "अक्टूबर", "अक्तूबर", "ऑक्टोबर", "అక్టోబర్", "அக்டோபர்")
_add_months(11, "november", "nov", "navambar", "navambr", "novhembar", "नवंबर", "नवम्बर", "नोव्हेंबर", "నవంబర్", "நவம்பர்")
_add_months(12, "december", "dec", "disambar", "disembar", "दिसंबर", "दिसम्बर", "डिसेंबर", "డిసెంబర్", "டிசம்பர்")

WEEKDAYS: dict[str, int] = {}


def _add_wd(idx: int, *names: str) -> None:
    for n in names:
        WEEKDAYS[n.lower()] = idx


_add_wd(0, "monday", "somvar", "sombar", "somwar", "somvaar", "somavaram", "thingal", "thinkal",
        "सोमवार", "సోమవారం", "సోమవార", "திங்கள்", "திங்கட்கிழமை")
_add_wd(1, "tuesday", "tues", "mangalvar", "mangalwar", "mangalvaar", "mangalavaram", "sevvai", "sevvaikizhamai",
        "मंगलवार", "మంగళవారం", "మంగళవార", "செவ்வாய்", "செவ்வாய்க்கிழமை")
_add_wd(2, "wednesday", "budhvar", "budhwar", "budhvaar", "budhavaram", "pudhan", "budhan",
        "बुधवार", "బుధవారం", "బుధవార", "புதன்", "புதன்கிழமை")
_add_wd(3, "thursday", "thurs", "guruvar", "guruwar", "guruvaar", "guruvaram", "brihaspativar", "brihaspatiwar",
        "veervar", "viyazhan", "viyalan", "गुरुवार", "गुरूवार", "बृहस्पतिवार", "గురువారం", "గురువార", "வியாழன்", "வியாழக்கிழமை")
_add_wd(4, "friday", "shukravar", "shukrawar", "shukravaar", "shukravaram", "velli", "vellikizhamai",
        "शुक्रवार", "శుక్రవారం", "శుక్రవార", "வெள்ளி", "வெள்ளிக்கிழமை")
_add_wd(5, "saturday", "shanivar", "shaniwar", "shanivaar", "sanivaram", "sani", "sanikizhamai",
        "शनिवार", "శనివారం", "శనివార", "சனி", "சனிக்கிழமை")
_add_wd(6, "sunday", "ravivar", "raviwar", "ravivaar", "itwar", "itvaar", "adivaram", "aadivaram", "gnayiru",
        "njayiru", "gnayirukizhamai", "रविवार", "इतवार", "ఆదివారం", "ఆదివార", "ஞாயிறு", "ஞாயிற்றுக்கிழமை")

_TODAY = ["today", "aaj", "aj", "आज", "ee roju", "eroju", "ivala", "ఈ రోజు", "ఇవాళ", "ఈరోజు", "indru", "inru", "இன்று"]
_TOMORROW = ["tomorrow", "tmrw", "udya", "उद्या", "repu", "రేపు", "naalai", "nalai", "நாளை",
             # inflected forms: "by tomorrow", "for tomorrow", "until tomorrow"
             "రేపటికల్లా", "రేపటికి", "రేపటిలోగా", "రేపటి", "उद्यापर्यंत", "उद्याला", "उद्यासाठी", "நாளைக்கு"]
_KAL = ["kal", "कल"]
_YESTERDAY = ["yesterday", "ninna", "నిన్న", "netru", "நேற்று"]
_DAY_AFTER = [
    "day after tomorrow", "parso", "parson", "parsoon", "परसों", "परसो", "परवा", "parva",
    "ellundi", "ఎల్లుండి", "naalai maruthaal", "naalai marunaal", "நாளை மறுநாள்",
]
_NEXT_MARK = [
    "next", "coming", "agle", "agla", "agli", "aane wale", "aane wala", "aane wali", "pudhchya", "pudhil",
    "pudhcha", "yetya", "vachche", "vachhe", "thadupari", "adutha", "aduttha", "अगले", "अगला", "अगली",
    "आने वाले", "आने वाला", "आने वाली", "पुढच्या", "पुढील", "येत्या", "వచ్చే", "తదుపరి", "அடுத்த",
]
_THIS_MARK = ["this", "is"]  # "is" = Hindi "this" (is somvar); only honoured directly before a weekday
_WEEK_WORDS = ["week", "weeks", "hafta", "hafte", "haftey", "saptah", "सप्ताह", "हफ्ते", "हफ्ता", "हफ़्ते", "आठवड्यात", "aathvadyat",
               "aathvada", "vaaram", "వారం", "வாரம்"]
_MONTH_WORDS = ["month", "months", "mahina", "mahine", "mahinyat", "महीना", "महीने", "महिन्यात", "नेला", "nela", "నెల", "maatham", "மாதம்"]
_DAY_WORDS = ["day", "days", "din", "दिन", "divas", "diwas", "दिवस", "दिवसांत", "roju", "రోజులు", "రోజుల్లో", "naal", "naatkal", "நாட்கள்", "நாட்களில்"]
_TARIKH = ["tarikh", "tareekh", "tarik", "तारीख", "तारिख", "तारखेला", "తేదీ", "தேதி"]

_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "panch": 5, "paanch": 5, "chhe": 6, "saat": 7, "aath": 8,
    "nau": 9, "das": 10,
}

_PAST_MARKERS = re.compile(
    rf"{_L}(tha|thi|the|gaya|gayi|hua|hui|ho\s+gaya|was|yesterday|peechle|pichhle|pichle|gele|zhale|"
    rf"था|थी|थे|गया|गयी|हुआ|हुई|झाले|होता)",
    re.IGNORECASE,
)

# "two weeks ago" / "teen din pehle": the phrase points backwards from the base day.
_AGO_TAIL = re.compile(
    rf"^\s*(?:ago|before|pehle|pahle|pehle\s+ki|purvi|poorv|पहले|पूर्व|पूर्वी|मागे|पूर्वी|ముందు|క్రితం|முன்|முன்பு)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_LAST_MARK = [
    "last", "previous", "pichhle", "pichle", "pichla", "pichli", "peechle", "peechla", "pichhla", "pichhli",
    "magchya", "magchi", "mage", "gata", "gatha", "ghata", "पिछले", "पिछला", "पिछली", "मागच्या", "मागचा", "मागील",
    "గత", "கடந்த",
]

_APPROX = re.compile(
    rf"{_L}(around|about|approx\.?|approximately|roughly|circa|lagbhag|lagbhag|saadhe|taqreeban|साधारण|लगभग|सुमारे|దాదాపు|சுமார்)",
    re.IGNORECASE,
)

_MONTH_RE = _words(MONTHS.keys())
_WD_RE = _words(WEEKDAYS.keys())
_NEXT_RE = _words(_NEXT_MARK)
_LAST_RE = _words(_LAST_MARK)
_TARIKH_RE = _words(_TARIKH)


# ═══════════════════════════════════════════════════════
#  Result type
# ═══════════════════════════════════════════════════════

@dataclass(frozen=True)
class ParsedDate:
    date: date
    precision: str  # "day" | "month" | "year"
    text: str  # matched text as written
    start: int
    end: int
    kind: str
    approximate: bool = False
    relative: bool = False
    priority: int = 0

    @property
    def iso(self) -> str:
        return self.date.isoformat()


def _expand_year(y: int) -> int:
    if y >= 100:
        return y
    return 1900 + y if y >= 70 else 2000 + y


def _safe_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def add_months(d: date, n: int) -> date:
    idx = d.month - 1 + n
    y = d.year + idx // 12
    m = idx % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ═══════════════════════════════════════════════════════
#  Absolute dates
# ═══════════════════════════════════════════════════════

_RE_ISO = re.compile(r"(?<![\d/\-.])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d])")
_RE_DMY = re.compile(r"(?<![\d/\-.])(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})(?![\d/])")
_RE_D_MON_Y = re.compile(
    rf"{_L}(\d{{1,2}})\s*(?:st|nd|rd|th|वीं|वा|वी)?\s*(?:of\s+)?({_MONTH_RE})\.?,?\s*(\d{{4}})?(?!\d){_R}",
    re.IGNORECASE,
)
_RE_MON_D_Y = re.compile(
    rf"{_L}({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_RE_MON_Y = re.compile(rf"{_L}({_MONTH_RE})\.?,?\s*(\d{{4}})(?!\d)", re.IGNORECASE)
_RE_YEAR = re.compile(r"(?<![\d/\-.,])(19\d{2}|20\d{2})(?![\d/\-])")

_YEAR_CONTEXT = re.compile(
    r"(?:\b(?:in|since|during|from|by|around|about|until|till|of|year|yr|sal|saal|varsh|sanvat|sanvatsar|sinc)\b|"
    r"साल|वर्ष|सन|सन्|में|सालात|సంవత్సరం|ఇన్|ஆண்டு|ஆண்டில்|\(|,)\s*$",
    re.IGNORECASE,
)
_ID_CONTEXT = re.compile(
    r"(?:\b(?:fir|no|case|section|sec|crl|ia|wp|cs|rcs|os|fc|suit|petition|cr|ref|survey|gat|plot|flat|ward)\b\.?\s*[:#\-]?\s*[A-Za-z0-9\-]*\s*)$",
    re.IGNORECASE,
)


def _year_has_context(text: str, start: int) -> bool:
    before = text[max(0, start - 14):start]
    if not before.strip():
        return False
    if _ID_CONTEXT.search(text[max(0, start - 18):start]):
        return False
    return bool(_YEAR_CONTEXT.search(before))


def _is_approx(text: str, start: int, end: int) -> bool:
    return bool(_APPROX.search(text[max(0, start - 18):start + 1]))


def extract_dates(text: str, *, years: bool = True, bare_year_ok: bool = False) -> list[ParsedDate]:
    """Absolute dates mentioned in `text`, in order of appearance, parsed exactly as written.

    - Full dates keep their day: "14 May 2015" -> 2015-05-14 (precision "day").
    - "March 2022" -> 2022-03-01 with precision "month" (the day is NOT known).
    - "in 2021" -> 2021-01-01 with precision "year". Year numbers inside identifiers ("FIR 234/2021",
      "RCS/2026/412") are ignored; a bare year needs context words ("in", "since", "year", ...).
    - `bare_year_ok=True` accepts "2021" when it is the only thing in `text` (date fields).
    """
    t = _norm(text)
    found: list[ParsedDate] = []
    taken: list[tuple[int, int]] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in taken)

    def add(pd: ParsedDate) -> None:
        if free(pd.start, pd.end):
            found.append(pd)
            taken.append((pd.start, pd.end))

    for m in _RE_ISO.finditer(t):
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            add(ParsedDate(d, "day", _orig(text, t, m.start(), m.end()), m.start(), m.end(), "iso",
                           approximate=_is_approx(t, m.start(), m.end()), priority=100))

    for m in _RE_DMY.finditer(t):
        d_, mo, y = int(m.group(1)), int(m.group(2)), _expand_year(int(m.group(3)))
        d = _safe_date(y, mo, d_)
        if d:
            add(ParsedDate(d, "day", _orig(text, t, m.start(), m.end()), m.start(), m.end(), "dmy",
                           approximate=_is_approx(t, m.start(), m.end()), priority=100))

    for m in _RE_D_MON_Y.finditer(t):
        year = m.group(3)
        if not year:
            continue  # day + month without a year is handled by the relative resolver
        mo = MONTHS.get(m.group(2).replace("़", ""))
        d = _safe_date(int(year), mo, int(m.group(1))) if mo else None
        if d:
            add(ParsedDate(d, "day", _orig(text, t, m.start(), m.end()).strip(), m.start(), m.end(), "d_mon_y",
                           approximate=_is_approx(t, m.start(), m.end()), priority=100))

    for m in _RE_MON_D_Y.finditer(t):
        mo = MONTHS.get(m.group(1).replace("़", ""))
        d = _safe_date(int(m.group(3)), mo, int(m.group(2))) if mo else None
        if d:
            add(ParsedDate(d, "day", _orig(text, t, m.start(), m.end()), m.start(), m.end(), "mon_d_y",
                           approximate=_is_approx(t, m.start(), m.end()), priority=100))

    for m in _RE_MON_Y.finditer(t):
        mo = MONTHS.get(m.group(1).replace("़", ""))
        d = _safe_date(int(m.group(2)), mo, 1) if mo else None
        if d:
            add(ParsedDate(d, "month", _orig(text, t, m.start(), m.end()), m.start(), m.end(), "mon_y", approximate=True, priority=60))

    if years:
        stripped = t.strip()
        if bare_year_ok and re.fullmatch(r"(?:19|20)\d{2}", stripped):
            y = int(stripped)
            s = t.index(stripped)
            add(ParsedDate(date(y, 1, 1), "year", stripped, s, s + 4, "year", approximate=True, priority=40))
        else:
            for m in _RE_YEAR.finditer(t):
                if not free(m.start(), m.end()):
                    continue
                if not _year_has_context(t, m.start()):
                    continue
                add(ParsedDate(date(int(m.group(1)), 1, 1), "year", m.group(1), m.start(), m.end(), "year",
                               approximate=True, priority=40))

    found.sort(key=lambda p: p.start)
    return found


def parse_date_text(text: str) -> Optional[ParsedDate]:
    """Parse a short date field ("2021", "March 2022", "14/05/2015", "5th Jan 2023")."""
    hits = extract_dates(text, bare_year_ok=True)
    if not hits:
        return None
    return max(hits, key=lambda p: (p.priority, -p.start))


def parse_approximate_date(text: str) -> Optional[date]:
    """Legacy helper: a sortable date for a date field. Exact dates stay exact; a month-only or
    year-only text maps to the first day of that month / year (check precision via parse_date_text)."""
    hit = parse_date_text(text)
    return hit.date if hit else None


# ═══════════════════════════════════════════════════════
#  Relative phrases
# ═══════════════════════════════════════════════════════

# priority (higher wins)
P_EXPLICIT = 100
P_DAY_MONTH = 90
P_NEXT_WEEKDAY = 80
P_WEEKDAY = 70
P_IN_N = 60
P_TARIKH = 55
P_NEXT_UNIT = 50
P_NEAR_DAY = 40
P_TODAY = 20


def _next_weekday(base: date, wd: int, mode: str) -> date:
    if mode == "next":
        monday_next = base - timedelta(days=base.weekday()) + timedelta(days=7)
        return monday_next + timedelta(days=wd)
    delta = (wd - base.weekday()) % 7
    if mode == "this":
        return base + timedelta(days=delta)
    # bare / "coming": strictly after today
    return base + timedelta(days=delta or 7)


def _unit_pattern() -> str:
    return rf"(?P<unit_day>{_words(_DAY_WORDS)})|(?P<unit_week>{_words(_WEEK_WORDS)})|(?P<unit_month>{_words(_MONTH_WORDS)})"


_NUM_RE = rf"(?P<num>\d+|{_words(_NUM_WORDS.keys())}|a|an)"
_RE_IN_N = re.compile(
    rf"{_L}(?:(?:in|within|after|inside)\s+)?{_NUM_RE}\s*(?:{_unit_pattern()}){_R}(?:\s+(?:mein|me|baad|ke\s+baad|bad|मध्ये|मध्य|में|बाद|later|from\s+now))?",
    re.IGNORECASE,
)


def _num_value(token: str) -> Optional[int]:
    token = token.lower()
    if token.isdigit():
        return int(token)
    if token in {"a", "an"}:
        return 1
    return _NUM_WORDS.get(token)


def _relative_candidates(text: str, base: date, lang: Optional[str]) -> list[ParsedDate]:
    t = _norm(text)
    out: list[ParsedDate] = []
    taken: list[tuple[int, int]] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in taken)

    def add(d: date, s: int, e: int, kind: str, prio: int, precision: str = "day") -> None:
        if free(s, e):
            taken.append((s, e))
            out.append(ParsedDate(d, precision, _orig(text, t, s, e), s, e, kind,
                                  relative=True, priority=prio))

    # Longest phrases first so "day after tomorrow" is not read as "tomorrow".
    for m in re.finditer(_L + _words(_DAY_AFTER) + _R, t):
        add(base + timedelta(days=2), m.start(), m.end(), "day_after_tomorrow", P_NEAR_DAY + 5)

    # "<next> week/month"
    for m in re.finditer(_L + _NEXT_RE + r"\s+(?:" + _words(_WEEK_WORDS) + r")" + _R, t):
        add(base + timedelta(days=7), m.start(), m.end(), "next_week", P_NEXT_UNIT)
    for m in re.finditer(_L + _NEXT_RE + r"\s+(?:" + _words(_MONTH_WORDS) + r")" + _R, t):
        add(add_months(base, 1), m.start(), m.end(), "next_month", P_NEXT_UNIT)

    # weekdays, optionally preceded by next / this / coming
    wd_pat = re.compile(
        rf"{_L}(?:(?P<mark>{_NEXT_RE}|{_LAST_RE}|this)\s+)?(?P<wd>{_WD_RE})(?:[{_SCRIPTS}]*)?(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )
    for m in wd_pat.finditer(t):
        wd_name = m.group("wd").replace("़", "")
        wd = WEEKDAYS.get(wd_name)
        if wd is None:
            continue
        mark = (m.group("mark") or "").lower()
        if mark in {x.lower() for x in _LAST_MARK}:
            delta_back = (base.weekday() - wd) % 7 or 7
            d, prio, kind = base - timedelta(days=delta_back), P_WEEKDAY, "last_weekday"
        elif mark == "this":
            d, prio, kind = _next_weekday(base, wd, "this"), P_WEEKDAY, "this_weekday"
        elif mark in {"next", "agle", "agla", "agli", "pudhchya", "pudhil", "pudhcha", "अगले", "अगला", "अगली",
                      "पुढच्या", "पुढील", "adutha", "aduttha", "அடுத்த", "తదుపరి", "thadupari"}:
            d, prio, kind = _next_weekday(base, wd, "next"), P_NEXT_WEEKDAY, "next_weekday"
        elif mark:  # coming / aane wale / yetya / vachche
            d, prio, kind = _next_weekday(base, wd, "coming"), P_NEXT_WEEKDAY, "coming_weekday"
        else:
            d, prio, kind = _next_weekday(base, wd, "bare"), P_WEEKDAY, "weekday"
        add(d, m.start(), m.end(), kind, prio)

    # in N days / weeks / months
    for m in _RE_IN_N.finditer(t):
        n = _num_value(m.group("num"))
        if n is None:
            continue
        ago = _AGO_TAIL.match(t[m.end():])
        sign = -1 if ago else 1
        if m.group("unit_day"):
            d = base + timedelta(days=sign * n)
        elif m.group("unit_week"):
            d = base + timedelta(weeks=sign * n)
        else:
            d = add_months(base, sign * n)
        # "a day" is too vague; "a" only makes sense with weeks/months
        if m.group("num") in {"a", "an"} and m.group("unit_day"):
            continue
        end = m.end() + (ago.end() if ago else 0)
        add(d, m.start(), end, "ago_n" if ago else "in_n", P_IN_N)

    # day + month without a year ("15 December", "5 जनवरी")
    for m in _RE_D_MON_Y.finditer(t):
        if m.group(3):
            continue
        mo = MONTHS.get(m.group(2).replace("़", ""))
        if not mo:
            continue
        d = _safe_date(base.year, mo, int(m.group(1)))
        if d is None:
            continue
        if d < base:
            d = _safe_date(base.year + 1, mo, int(m.group(1))) or d
        add(d, m.start(), m.end(), "day_month", P_DAY_MONTH)
    for m in re.finditer(rf"{_L}({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![\d]){_R}", t):
        mo = MONTHS.get(m.group(1).replace("़", ""))
        d = _safe_date(base.year, mo, int(m.group(2))) if mo else None
        if d is None:
            continue
        if d < base:
            d = _safe_date(base.year + 1, mo, int(m.group(2))) or d
        add(d, m.start(), m.end(), "month_day", P_DAY_MONTH)

    # "5 tarikh" / "5 तारीख" = the next 5th
    for m in re.finditer(rf"(?<![\d])(\d{{1,2}})(?:\s*(?:वीं|वी|वा|st|nd|rd|th))?\s*{_TARIKH_RE}", t):
        n = int(m.group(1))
        if not 1 <= n <= 31:
            continue
        cand = _safe_date(base.year, base.month, n)
        if cand is None or cand < base:
            nxt = add_months(date(base.year, base.month, 1), 1)
            cand = _safe_date(nxt.year, nxt.month, n)
        if cand:
            add(cand, m.start(), m.end(), "tarikh", P_TARIKH)

    # tomorrow / yesterday / kal / today
    for m in re.finditer(_L + _words(_TOMORROW) + _R, t):
        add(base + timedelta(days=1), m.start(), m.end(), "tomorrow", P_NEAR_DAY)
    for m in re.finditer(_L + _words(_YESTERDAY) + _R, t):
        add(base - timedelta(days=1), m.start(), m.end(), "yesterday", P_NEAR_DAY)
    for m in re.finditer(_L + _words(_KAL) + _R, t):
        window = t[m.end(): m.end() + 24]
        past = bool(_PAST_MARKERS.search(window)) or (lang or "").lower().startswith("mr")
        add(base + timedelta(days=-1 if past else 1), m.start(), m.end(), "kal", P_NEAR_DAY)
    for m in re.finditer(_L + _words(_TODAY) + _R, t):
        add(base, m.start(), m.end(), "today", P_TODAY)

    out.sort(key=lambda p: p.start)
    return out


def relative_dates(text: str, base: Optional[date] = None, lang: Optional[str] = None) -> list[ParsedDate]:
    """Every relative phrase found in `text` (resolved against `base`, default today in IST)."""
    return _relative_candidates(text or "", base or today_ist(), lang)


def parse_date_phrase(
    text: str,
    base: Optional[date] = None,
    lang: Optional[str] = None,
) -> Optional[ParsedDate]:
    """The most specific date in `text`: absolute dates first, then relative IST phrases (see module docs)."""
    base = base or today_ist()
    candidates: list[ParsedDate] = []
    for p in extract_dates(text or "", years=False):
        if p.precision == "day":
            candidates.append(p)
    candidates.extend(_relative_candidates(text or "", base, lang))
    if not candidates:
        return None
    return max(candidates, key=lambda p: (p.priority, -p.start))


def resolve_relative_ist_date(text: str, base_date: Optional[date] = None, lang: Optional[str] = None) -> Optional[str]:
    """Drop-in replacement for providers.llm.resolve_relative_ist_date: ISO date string or None."""
    hit = parse_date_phrase(text, base=base_date, lang=lang)
    return hit.iso if hit else None


_HEARING_ANCHORS = [
    "next hearing", "next date", "next date of hearing", "next listing", "adjourned to", "adjourned till",
    "listed on", "listed for", "matter is listed", "posted to", "posted for", "fixed for", "next date fixed",
    "agli sunwai", "agli tareekh", "agli tarikh", "agle sunwai", "अगली सुनवाई", "अगली तारीख", "पुढील सुनावणी",
    "पुढची तारीख", "తదుపరి విచారణ", "next hearing date", "அடுத்த விசாரணை",
]


def resolve_date_near(
    text: str,
    anchors: Optional[Iterable[str]] = None,
    base_date: Optional[date] = None,
    window: int = 90,
    lang: Optional[str] = None,
) -> Optional[str]:
    """The date written right after an anchor phrase ("Next hearing next Friday" -> that Friday).

    Falls back to the best date anywhere in the text when no anchor phrase is present.
    """
    base = base_date or today_ist()
    t = _norm(text or "")
    anchor_list = [a.lower() for a in (anchors or _HEARING_ANCHORS)]
    best_pos: Optional[int] = None
    for a in anchor_list:
        for m in re.finditer(_L + re.escape(a) + _R, t):
            if best_pos is None or m.end() > best_pos:
                best_pos = m.end()
    if best_pos is not None:
        tail = (text or "")
        # use the normalised text for position math, then re-parse the tail slice
        hit = parse_date_phrase(t[best_pos:best_pos + window], base=base, lang=lang)
        if hit:
            return hit.iso
    return resolve_relative_ist_date(text, base, lang)
