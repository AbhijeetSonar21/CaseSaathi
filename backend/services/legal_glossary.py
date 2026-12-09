"""
Protected legal glossary for translation.

Machine translation mangles Indian legal vocabulary in direction-dependent ways ("vakalatnama" became
"power of attorney", "भारतीय न्याय संहिता" came back as "Indian Penal Code", "7/12 उतारा" became
"7/12 summary"). So these terms are *protected*: they are swapped for opaque tokens before the text
goes to a translation engine, and swapped back afterwards with a fixed rendering for the target
language. Because the swap-back is deterministic, the term cannot be mistranslated, and a missing
token is detected (and retried) instead of being shipped.

Renderings exist where we are confident of the standard written form (hi, mr, te, ta). Everywhere
else the term stays in its familiar Latin form ("vakalatnama", "BNS"), which is how it is commonly
printed in Indian court papers anyway.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional


@dataclass(frozen=True)
class GlossaryTerm:
    key: str
    canonical: str  # Latin form used when no rendering exists for the target language
    patterns: tuple[str, ...]  # regexes (case-insensitive) matching the term in any supported source form
    renderings: dict = field(default_factory=dict)  # target language code -> written form
    acronym: bool = False  # a Latin acronym that is kept exactly as written in the source
    extra_forms: tuple = ()  # other acceptable written forms in a translation (e.g. the full Latin name)

    def accepted_forms(self, target: str, matched: Iterable[str] = ()) -> set[str]:
        """Every written form that counts as 'this term survived' in a translation into `target`."""
        forms = {self.canonical, *self.extra_forms}
        r = self.renderings.get(target)
        if r:
            forms.add(r)
            forms.add(re.sub(r"\s*\(.*?\)", "", r).strip())
        for m in matched:
            if re.fullmatch(r"[A-Za-z0-9 .\-/]+", m.strip()):
                forms.add(m.strip())
        return {f for f in forms if f}

    def render(self, target: str, matched: str) -> str:
        m = matched.strip()
        latin = bool(re.fullmatch(r"[A-Za-z0-9 .\-/]+", m))
        if self.acronym and re.fullmatch(r"[A-Za-z][A-Za-z.]{1,8}(?: Act)?", m):
            return m  # an acronym written as an acronym stays exactly as written
        if latin and target == "en":
            return m  # English to English: never rewrite the writer's wording
        return self.renderings.get(target) or self.canonical


def _cs(pattern: str) -> str:
    """Case-sensitive island inside the otherwise case-insensitive glossary patterns (FIR, not 'fir')."""
    return f"(?-i:{pattern})"


def _t(key, canonical, patterns, renderings=None, acronym=False, extra=()) -> GlossaryTerm:
    return GlossaryTerm(key, canonical, tuple(patterns), renderings or {}, acronym, tuple(extra))


# Order matters only for overlapping matches; longer, more specific patterns win automatically.
GLOSSARY: tuple[GlossaryTerm, ...] = (
    _t(
        "vakalatnama",
        "vakalatnama",
        [r"\bvakalat\s?-?nama\b", r"वकालत\s?नामा", r"వకాలత్\s?‌?నామా", r"வக்காலத்து\s?நாமா", r"ವಕಾಲತ್\s?ನಾಮ", r"വക്കാലത്ത്\s?നാമ"],
        {"hi": "वकालतनामा", "mr": "वकालतनामा", "te": "వకాలత్నామా", "ta": "வக்காலத்துநாமா"},
    ),
    _t(
        "satbara_utara",
        "7/12 utara",
        [
            r"\b7\s?/\s?12\s+(?:utara|utar|extract|उतारा|उतार)\b",
            r"7\s?/\s?12\s+(?:उतारा|उतार|ఉతారా|உதாரா)",
            r"७\s?/\s?१२\s+(?:उतारा|उतार)",
            r"\bsat\s?-?bara(?:\s+(?:utara|extract))?\b",
            r"सात\s?-?बारा(?:\s+उतारा)?",
        ],
        {"hi": "7/12 उतारा", "mr": "7/12 उतारा", "te": "7/12 ఉతారా"},
    ),
    _t(
        "panchnama",
        "panchnama",
        [r"\bpanch\s?-?nama\b", r"पंच\s?नामा", r"पंचनामा", r"పంచనామా", r"பஞ்சநாமா"],
        {"hi": "पंचनामा", "mr": "पंचनामा", "te": "పంచనామా", "ta": "பஞ்சநாமா"},
    ),
    _t(
        "tehsildar",
        "tehsildar",
        [r"\btahsil\s?dar\b", r"\btehsil\s?dar\b", r"तहसीलदार", r"తహసీల్దార్", r"தாசில்தார்"],
        {"hi": "तहसीलदार", "mr": "तहसीलदार", "te": "తహసీల్దార్", "ta": "தாசில்தார்"},
    ),
    _t(
        "stay_order",
        "stay order",
        [r"\bstay\s+order\b", r"स्थगन\s+आदेश", r"स्थगिती\s+आदेश", r"స్టే\s+ఆర్డర్", r"தடை\s+உத்தரவு"],
        {"hi": "स्थगन आदेश", "mr": "स्थगिती आदेश", "te": "స్టే ఆర్డర్", "ta": "தடை உத்தரவு"},
    ),
    _t(
        "fir",
        "FIR",
        [_cs(r"\bF\.?I\.?R\.?\b")],
        {},
        acronym=True,
    ),
    _t(
        "bns",
        "BNS",
        [
            _cs(r"\bBNS\b"),
            r"\bBharatiya\s+Nyaya\s+Sanhita\b",
            r"भारतीय\s+न्याय\s+संहिता",
            r"భారతీయ\s+న్యాయ\s+సంహిత",
            r"பாரதிய\s+நியாய\s+சம்ஹிதா",
        ],
        {"hi": "भारतीय न्याय संहिता (BNS)", "mr": "भारतीय न्याय संहिता (BNS)"},
        acronym=True,
        extra=("Bharatiya Nyaya Sanhita",),
    ),
    _t(
        "bnss",
        "BNSS",
        [
            _cs(r"\bBNSS\b"),
            r"\bBharatiya\s+Nagarik\s+Suraksha\s+Sanhita\b",
            r"भारतीय\s+नागरिक\s+सुरक्षा\s+संहिता",
            r"భారతీయ\s+నాగరిక\s+సురక్ష\s+సంహిత",
        ],
        {"hi": "भारतीय नागरिक सुरक्षा संहिता (BNSS)", "mr": "भारतीय नागरिक सुरक्षा संहिता (BNSS)"},
        acronym=True,
        extra=("Bharatiya Nagarik Suraksha Sanhita",),
    ),
    _t(
        "bsa",
        "BSA",
        [_cs(r"\bBSA\b"), r"\bBharatiya\s+Sakshya\s+Adhiniyam\b", r"भारतीय\s+साक्ष्य\s+अधिनियम"],
        {"hi": "भारतीय साक्ष्य अधिनियम (BSA)", "mr": "भारतीय साक्ष्य अधिनियम (BSA)"},
        acronym=True,
        extra=("Bharatiya Sakshya Adhiniyam",),
    ),
    _t(
        "ipc",
        "IPC",
        [_cs(r"\bI\.?P\.?C\.?\b"), r"\bIndian\s+Penal\s+Code\b", r"भारतीय\s+दंड\s+संहिता", r"భారతీయ\s+శిక్షా\s+స్మృతి", r"இந்திய\s+தண்டனைச்\s+சட்டம்"],
        {"hi": "भारतीय दंड संहिता (IPC)", "mr": "भारतीय दंड संहिता (IPC)"},
        acronym=True,
        extra=("Indian Penal Code",),
    ),
    _t(
        "crpc",
        "CrPC",
        [_cs(r"\bCr\.?\s?P\.?\s?C\.?\b"), r"\bCode\s+of\s+Criminal\s+Procedure\b", r"दंड\s+प्रक्रिया\s+संहिता", r"फौजदारी\s+प्रक्रिया\s+संहिता"],
        {"hi": "दंड प्रक्रिया संहिता (CrPC)", "mr": "फौजदारी प्रक्रिया संहिता (CrPC)"},
        acronym=True,
        extra=("Code of Criminal Procedure", "Cr.P.C."),
    ),
    _t(
        "cpc",
        "CPC",
        [_cs(r"\bC\.?P\.?C\.?\b"), r"\bCode\s+of\s+Civil\s+Procedure\b", r"सिविल\s+प्रक्रिया\s+संहिता", r"दीवानी\s+प्रक्रिया\s+संहिता"],
        {"hi": "सिविल प्रक्रिया संहिता (CPC)", "mr": "दिवाणी प्रक्रिया संहिता (CPC)"},
        acronym=True,
        extra=("Code of Civil Procedure",),
    ),
    _t("ni_act", "NI Act", [_cs(r"\bN\.?I\.?\s+Act\b"), r"\bNegotiable\s+Instruments\s+Act\b"], {}, acronym=True),
    _t("tpa", "TPA", [_cs(r"\bTPA\b"), r"\bTransfer\s+of\s+Property\s+Act\b"], {}, acronym=True),
    _t("pocso", "POCSO", [_cs(r"\bPOCSO\b")], {}, acronym=True),
    _t("rera", "RERA", [_cs(r"\bRERA\b")], {}, acronym=True),
    _t("caveat", "caveat", [r"\bcaveat\b", r"कैविएट", r"कॅव्हिएट", r"కేవియట్"], {"hi": "कैविएट", "mr": "कॅव्हिएट", "te": "కేవియట్", "ta": "கேவியட்"}),
    _t(
        "chargesheet",
        "chargesheet",
        [r"\bcharge\s?-?sheet\b", r"आरोप\s?पत्र", r"दोषारोप\s?पत्र", r"అభియోగ\s?పత్రం", r"குற்றப்\s?பத்திரிகை"],
        {"hi": "आरोपपत्र", "mr": "दोषारोपपत्र", "te": "అభియోగ పత్రం", "ta": "குற்றப் பத்திரிகை"},
    ),
    _t(
        "anticipatory_bail",
        "anticipatory bail",
        [r"\banticipatory\s+bail\b", r"अग्रिम\s+जमानत", r"अटकपूर्व\s+जामीन", r"ముందస్తు\s+బెయిల్", r"முன்ஜாமீன்"],
        {"hi": "अग्रिम जमानत", "mr": "अटकपूर्व जामीन", "te": "ముందస్తు బెయిల్", "ta": "முன்ஜாமீன்"},
    ),
)

_COMPILED: list[tuple[GlossaryTerm, re.Pattern]] = [
    (term, re.compile("|".join(f"(?:{p})" for p in term.patterns), re.IGNORECASE)) for term in GLOSSARY
]


@dataclass
class Span:
    start: int
    end: int
    kind: str  # "glossary" | "identifier" | "contact"
    text: str
    term: Optional[GlossaryTerm] = None


_IDENT_RES: list[tuple[str, re.Pattern]] = [
    # RCS/2026/412, OS/2026/189, CRL.M.P./1234/2024, FC/2026/771, WP-1234/2024
    (
        "identifier",
        re.compile(r"(?<![\w/])[A-Za-z]{1,8}(?:[.\-/][A-Za-z]{1,8}){0,3}\.?[/\-]\d{1,7}(?:[/\-]\d{1,7}){1,3}(?![\w/])"),
    ),
    ("contact", re.compile(r"https?://[^\s]+")),
    ("contact", re.compile(r"(?<![\w.])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("contact", re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")),
]


def find_protected_spans(text: str) -> list[Span]:
    """All protected spans in `text`, non-overlapping, ordered by position."""
    spans: list[Span] = []
    for term, rx in _COMPILED:
        for m in rx.finditer(text):
            spans.append(Span(m.start(), m.end(), "glossary", m.group(0), term))
    for kind, rx in _IDENT_RES:
        for m in rx.finditer(text):
            spans.append(Span(m.start(), m.end(), kind, m.group(0)))
    # Longest match first, then earliest; drop anything overlapping an accepted span.
    spans.sort(key=lambda s: (-(s.end - s.start), s.start))
    chosen: list[Span] = []
    for s in spans:
        if all(s.end <= c.start or s.start >= c.end for c in chosen):
            chosen.append(s)
    chosen.sort(key=lambda s: s.start)
    return chosen


def terms_present(text: str) -> list[GlossaryTerm]:
    seen: dict[str, GlossaryTerm] = {}
    for s in find_protected_spans(text):
        if s.term is not None:
            seen[s.term.key] = s.term
    return list(seen.values())


def glossary_lines(terms: list[GlossaryTerm], target: str) -> list[str]:
    """Human-readable 'term -> rendering' lines for a Gemini prompt."""
    return [f"{t.canonical} -> {t.renderings.get(target) or t.canonical}" for t in terms]
