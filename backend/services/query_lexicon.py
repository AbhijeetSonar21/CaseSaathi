"""
Deterministic language handling for search: script/language detection, a small multilingual legal lexicon
(Hindi, Marathi, Telugu, Tamil, plus romanised forms) that renders a question as English search keywords,
legal-term synonym expansion and a script-aware tokenizer.

This is the Demo Mode query translator and the fail-open path when the live rewrite call is unavailable.
Live mode asks the model for a proper English rendering and uses this module only to enrich it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional

# ───────────────────────── tokenizer ─────────────────────────

_TOKEN_RE = re.compile(r"[\wऀ-෿]+(?:[/.][\wऀ-෿]+)*", re.UNICODE)


def ascii_digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd" else c for c in text)


def normalise_text(text: str) -> str:
    t = ascii_digits(text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("‌", "").replace("‍", "")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 1,00,000 -> 100000
    t = t.replace("_", " ")  # file names: Reply_to_Notice.pdf
    return unicodedata.normalize("NFC", t)


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalise_text(text))


_EN_STOP = set(
    """a an the is are was were be been being am do does did has have had having of in on at to for from by with about as into
    and or but if then than so such that this these those there here it its it's he she they them his her their our your you
    i me my we us what which who whom whose when where why how whats what's tell please show find give any all also can could
    would should shall will may might must not no yes over under per via out up down off again further once only own same
    too very just more most some any each both few other another much many within until till since upto onwards throughout during across among""".split()
)
# Words that open a question but say nothing about the record being asked for.
_GENERIC = set(
    """case matter record records file client number name date amount details detail information info regarding mentioned
    stated said say says state get got went take taken one two""".split()
)
STOPWORDS = _EN_STOP


def stem(tok: str) -> str:
    """Very small English stemmer (plural / -ing / -ed / -ment kept intact for legal terms)."""
    if not tok.isascii() or not tok.isalpha() or len(tok) <= 3:
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    for suf in ("ing", "ed"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 4:
            tok = tok[: -len(suf)]
            if len(tok) > 3 and tok[-1] == tok[-2] and tok[-1] in "tnpgb":  # stopped -> stop, letting -> let
                tok = tok[:-1]
            break
    else:
        if tok.endswith("es") and len(tok) > 4 and tok[-3] in "sxz":
            return tok[:-2]
        if tok.endswith("s") and not tok.endswith("ss") and len(tok) > 3:
            return tok[:-1]
    return tok


def content_terms(text: str, *, keep_generic: bool = False, stemmed: bool = True) -> list[str]:
    """Stemmed content words of an English-ish string, stopwords removed."""
    out: list[str] = []
    for tok in tokenize(text):
        if tok in _EN_STOP:
            continue
        if not keep_generic and tok in _GENERIC:
            continue
        if len(tok) < 2 and not tok.isdigit():
            continue
        out.append(stem(tok) if (tok.isascii() and stemmed) else tok)
    return out


# ───────────────────────── sentence splitting ─────────────────────────

_ABBREV = {
    "no", "nos", "sr", "jr", "mr", "mrs", "ms", "dr", "smt", "shri", "sh", "hon", "rs", "re", "vs", "v", "sec", "art", "cl", "ch", "st",
    "dt", "dist", "tq", "pvt", "ltd", "co", "etc", "viz", "approx", "adv", "ors", "anr", "w", "s", "d", "r", "c", "u", "p", "o", "e", "i", "g",
    "sq", "ft", "dept", "govt", "regd", "reg", "ref", "ex", "exh", "pw", "dw", "cr", "crl", "cri", "misc", "civ", "app", "appl", "wp", "rcs", "os",
}
_TITLES = {"mr", "mrs", "ms", "dr", "smt", "shri", "sh", "hon", "adv", "sr", "jr", "prof", "capt", "col", "gen"}
_UNIT_ABBREV = {"ft", "sq", "no", "nos", "approx", "etc", "co", "ltd", "pvt", "govt", "dept"}  # end a sentence when a capitalised word follows
_SENT_END = re.compile(r"(?<=[.!?।])\s+")
_PLACEHOLDER = "\u2024"  # one dot leader: stands in for a period that does not end a sentence


def split_sentences(text: str) -> list[str]:
    """Sentence split that keeps 'FIR No. 234/2021', 'Hon'ble Judge R.K. Kulkarni' and 'Rs. 5,000' in one piece."""
    t = (text or "").replace("\r", "")

    def protect(m: re.Match) -> str:
        word, nxt = m.group(1), m.group(2)
        low = word.lower()
        if low in _TITLES or (len(word) == 1 and word.isupper()):
            return word + _PLACEHOLDER
        if low in _ABBREV and not (nxt[:1].isupper() and low in _UNIT_ABBREV and not any(ch.isdigit() for ch in nxt)):
            return word + _PLACEHOLDER
        return m.group(0)

    t = re.sub(r"\b([A-Za-z]{1,6})\.(?=\s+(\S+))", protect, t)
    out: list[str] = []
    for line in t.split("\n"):
        for piece in _SENT_END.split(line):
            piece = piece.replace(_PLACEHOLDER, ".").strip()
            if piece:
                out.append(piece)
    return out


# ───────────────────────── script / language detection ─────────────────────────

_RANGES = {
    "devanagari": (0x0900, 0x097F),
    "telugu": (0x0C00, 0x0C7F),
    "tamil": (0x0B80, 0x0BFF),
    "bengali": (0x0980, 0x09FF),
    "gujarati": (0x0A80, 0x0AFF),
    "kannada": (0x0C80, 0x0CFF),
    "malayalam": (0x0D00, 0x0D7F),
    "gurmukhi": (0x0A00, 0x0A7F),
    "odia": (0x0B00, 0x0B7F),
    "urdu": (0x0600, 0x06FF),
}
_SCRIPT_LANG = {"devanagari": "hi", "telugu": "te", "tamil": "ta", "bengali": "bn", "gujarati": "gu", "kannada": "kn", "malayalam": "ml",
                "gurmukhi": "pa", "odia": "or", "urdu": "ur"}
# the languages the built-in lexicon reads (Demo Mode); other scripts need a writer to render the question in English
BUILTIN_SCRIPTS = {"latin", "devanagari", "telugu", "tamil"}

_MR_MARKERS = {"आहे", "आहेत", "काय", "कोणती", "कोणता", "कोणत्या", "किती", "कधी", "कुठे", "झाले", "झाली", "होते", "आणि", "मध्ये", "च्या", "साठी", "पतीने", "पुढील", "मागील", "बद्दल", "सांगितले", "केली", "केले", "मला", "तुमचा", "त्यांनी", "नोटीस"}
_HI_MARKERS = {"है", "हैं", "क्या", "कौन", "कब", "कितना", "कितनी", "कितने", "कहाँ", "था", "थी", "में", "का", "की", "के", "को", "और", "यह", "किस", "हुआ", "हुई", "हुए", "नंबर", "कैसे", "लिए"}
_ROM_MARKERS = {
    "hi": {"kya", "kitna", "kitni", "kitne", "kab", "kaun", "kahan", "hai", "hain", "tha", "thi", "mein", "ki", "ka", "ke", "ko", "kabza", "zameen", "hua", "hui", "pati", "patni", "shaadi", "kiraya", "bataiye", "batao", "nahi"},
    "mr": {"kadhi", "kiti", "kay", "aahe", "ahe", "kuthe", "kon", "pathavli", "pathavla", "zhale", "zhali", "tumchi", "majhi", "ani", "madhe", "cha", "chi", "bhade", "mahinyala"},
    "te": {"enta", "entha", "ennellu", "ennella", "evaru", "ekkada", "eppudu", "undi", "ledu", "cheyaledu", "cheyatle", "nundi", "garu", "ela", "emiti", "chesaru", "chesamu", "kuda"},
    "ta": {"evvalavu", "eppo", "yaar", "enna", "enge", "irukku", "illai", "epdi", "vaadagai", "pannaanga", "irukka"},
}


def detect_language(text: str) -> tuple[str, str, bool]:
    """Return (language, script, romanised). language in en|hi|mr|te|ta|bn|gu|kn|ml|pa|or|ur; script is latin or a native script."""
    counts = {name: 0 for name in _RANGES}
    latin = 0
    for ch in text or "":
        cp = ord(ch)
        for name, (lo, hi) in _RANGES.items():
            if lo <= cp <= hi:
                counts[name] += 1
                break
        else:
            if ch.isalpha() and cp < 0x250:
                latin += 1
    best = max(counts, key=lambda k: counts[k])
    if counts[best] > 0 and counts[best] >= max(2, latin // 3):
        if best == "devanagari":
            toks = set(tokenize(text))
            mr = len(toks & _MR_MARKERS) + sum(1 for t in toks if t.endswith(("ने", "ात", "ाला")) and t not in _HI_MARKERS) * 0
            hi = len(toks & _HI_MARKERS)
            return ("mr" if mr > hi else "hi"), "devanagari", False
        return _SCRIPT_LANG[best], best, False
    # Latin script: English or romanised Indic
    toks = set(tokenize(text))
    scores = {lang: len(toks & markers) for lang, markers in _ROM_MARKERS.items()}
    lang, hits = max(scores.items(), key=lambda kv: kv[1])
    if hits >= 1 and hits >= len(toks) * 0.12:
        return lang, "latin", True
    return "en", "latin", False


# ───────────────────────── multilingual lexicon ─────────────────────────
# concept -> (English keywords, [native / romanised surface forms])

_CONCEPTS: list[tuple[list[str], list[str]]] = [
    (["fir", "first information report"], ["एफआईआर", "एफ़आईआर", "एफआयआर", "एफ़आयआर", "प्राथमिकी", "ఎఫ్‌ఐఆర్", "ఎఫ్ఐఆర్", "எப்ஐஆர்", "எஃப்ஐஆர்", "fir"]),
    (["police", "station"], ["थाने", "थाना", "ठाणे", "पुलिस", "पोलीस", "पोलिस", "పోలీసు", "పోలీస్", "காவல்", "thana", "thane"]),
    (["rent"], ["किराया", "किराए", "किरायाा", "भाड़ा", "भाडे", "भाडं", "అద్దె", "வாடகை", "வாடகையை", "kiraya", "kiraye", "bhade", "adde", "addhe", "vaadagai"]),
    (["tenant", "lessee"], ["किरायेदार", "किराएदार", "भाडेकरू", "भाडेकरी", "అద్దెదారు", "అద్దెదారుడు", "குத்தகைதாரர்", "kirayedar", "bhadekaru"]),
    (["landlord", "lessor"], ["मकान", "मालिक", "मालक", "యజమాని", "உரிமையாளர்"]),
    (["lease", "agreement"], ["पट्टा", "लीज़", "लीज", "भाडेपट्टा", "भाडेकरार", "లీజు", "ఒప్పందం", "குத்தகை", "ஒப்பந்தம்", "karar"]),
    (["sublease", "sublet", "subletting"], ["सबलीज़", "सबलीज", "उपपट्टा", "ఉపలీజు", "ఉప", "சப்லீஸ்", "sublease"]),
    (["garments", "shop"], ["कपड़ों", "कपड्यांचे", "कपड़े", "దుస్తుల", "ఆర్మెంట్స్", "ஆடை", "दुकान", "దుకాణం", "கடை", "dukan", "garments"]),
    (["month", "monthly"], ["मासिक", "महीना", "महीने", "महिना", "महिने", "महिन्याला", "महिन्याचे", "నెలవారీ", "నెల", "నెలలు", "నెలలుగా", "నెలలు", "மாத", "மாதம்", "மாதங்கள்", "மாதங்களாக", "mahina", "mahine", "mahinyala", "ennellu", "ennella", "nelalu"]),
    (["how much", "amount"], ["कितना", "कितनी", "कितने", "किती", "ఎంత", "எவ்வளவு", "kitna", "kitni", "kitne", "kiti", "enta", "entha", "evvalavu"]),
    (["how many"], ["ఎన్ని", "எத்தனை", "kitne", "ethanai"]),
    (["when"], ["कब", "कधी", "ఎప్పుడు", "எப்போது", "kab", "kadhi", "eppudu", "eppo"]),
    (["date"], ["तारीख", "तारिख", "दिनांक", "తేదీ", "தேதி", "tarikh", "tareekh", "tarikhe"]),
    (["hearing", "listed"], ["सुनवाई", "सुनावणी", "విచారణ", "விசாரணை", "sunwai", "sunavani", "vicharana"]),
    (["next"], ["अगली", "अगला", "पुढील", "पुढची", "పుढ", "తదుపరి", "అడుగు", "அடுத்த", "agli", "agla", "pudhil", "pudhchi", "tadupari"]),
    (["last", "previous"], ["पिछली", "पिछले", "पिछला", "मागील", "गत", "గత", "முந்தைய", "pichhli", "magil"]),
    (["judge"], ["न्यायाधीश", "न्यायमूर्ति", "न्यायमूर्ती", "जज", "న్యాయమూర్తి", "నాయమూర్తి", "நீதிபதி", "nyayadhish"]),
    (["court"], ["अदालत", "न्यायालय", "कोर्ट", "కోర్టు", "நீதிமன்றம்", "adalat"]),
    (["order"], ["आदेश", "ఆదేశం", "ఉత్తర్వు", "உத்தரவு", "aadesh"]),
    (["notice", "legal notice"], ["नोटिस", "नोटीस", "नोटिसा", "నోటీసు", "నోటీస్", "நோட்டீஸ்", "notice"]),
    (["sale deed", "deed"], ["बिक्री", "सेल", "डीड", "खरेदीखत", "खरेदी", "దస్తావేజు", "விற்பனை", "பத்திரம்"]),
    (["registration", "registered"], ["पंजीकरण", "रजिस्ट्रेशन", "नोंदणी", "रजिस्टर", "నమోదు", "రిజిస్ట్రేషన్", "பதிவு"]),
    (["land", "plot"], ["जमीन", "ज़मीन", "भूमि", "प्लॉट", "प्लॉटवर", "భూమి", "ప్లాట్", "ప్లాట్‌లో", "నేల", "நிலம்", "நிலத்தின்", "zameen", "jamin"]),
    (["area", "total area", "square feet"], ["क्षेत्रफल", "पर्यंत", "విస్తీర్ణం", "பரப்பளவு", "மொத்த", "kshetra"]),
    (["square", "feet", "sq ft"], ["वर्ग", "फुट", "फीट", "चौरस", "चौरस फुटांचे", "చదరపు", "అడుగులు", "చదరపు అడుగులు", "square", "feet", "sqft"]),
    (["encroachment", "encroach", "occupied"], ["अतिक्रमण", "कब्जा", "कब्ज़ा", "कब्जे", "ఆక్రమణ", "ఆక్రమించారు", "ఆక్రమించ", "ఆక్రమిం", "ஆக்கிரமிப்பு", "ஆக்கிரமித்", "kabza", "kabja", "atikraman"]),
    (["marriage", "married"], ["शादी", "विवाह", "लग्न", "పెళ్లి", "వివాహం", "திருமணம்", "shaadi", "shadi", "vivah"]),
    (["salary", "income", "earns"], ["सैलरी", "वेतन", "पगार", "तनख्वाह", "జీతం", "சம்பளம்", "salary", "paga"]),
    (["husband"], ["पति", "पती", "पतीने", "नवरा", "భర్త", "கணவர்", "pati", "navra"]),
    (["wife"], ["पत्नी", "बायको", "భార్య", "மனைவி", "patni"]),
    (["daughter"], ["बेटी", "मुलगी", "కుమార్తె", "కూతురు", "மகள்", "beti", "mulgi"]),
    (["school", "fee"], ["स्कूल", "शाळा", "స్కూల్", "பள்ளி"]),
    (["fee", "fees"], ["फीस", "फी", "शुल्क", "ఫీజు", "கட்டணம்", "fees"]),
    (["maintenance", "alimony"], ["भरण-पोषण", "भरणपोषण", "गुजारा", "भत्ता", "पोटगी", "భరణం", "ஜீவனாம்சம்", "bharan"]),
    (["custody"], ["कस्टडी", "ताबा", "అభిరక్షణ", "కస్టడీ", "காவல்"]),
    (["unpaid", "pending", "arrears", "outstanding"], ["बकाया", "थकबाकी", "थकित", "బకాయి", "చెల్లించలేదు", "நிலுவை", "baqaya"]),
    (["paid", "pay"], ["चुकाया", "भरले", "चुकवले", "చెల్లించ", "చెల్లింపు", "செலுத்த", "pay"]),
    (["who"], ["कौन", "कोण", "ఎవరు", "யார்", "kaun", "kon", "evaru", "yaar"]),
    (["what"], ["क्या", "काय", "ఏమిటి", "ఏది", "என்ன", "kya", "kay", "emiti", "enna"]),
    (["where"], ["कहाँ", "कहां", "कुठे", "ఎక్కడ", "எங்கே", "kahan", "kuthe", "ekkada"]),
    (["commissioner"], ["कमिश्नर", "कमिशनर", "आयुक्त", "కమిషనర్", "கமிஷனர்"]),
    (["mediation"], ["मध्यस्थता", "मध्यस्थी", "మధ్యవర్తిత్వం", "மத்தியஸ்தம்"]),
    (["reply"], ["उत्तर", "उत्तरात", "जवाब", "సమాధానం", "பதில்"]),
    (["handover", "instructions"], ["हँडओव्हर", "हैंडओवर", "हँडओव्हरमध्ये", "निर्देश", "सूचना", "సూచనలు", "அறிவுறுத்தல்"]),
    (["passport"], ["पासपोर्ट", "పాస్‌పోర్ట్", "பாஸ்போர்ட்"]),
    (["damages", "compensation"], ["नुकसान", "हर्जाना", "नुकसानभरपाई", "పరిహారం", "இழப்பீடு"]),
    (["witness"], ["गवाह", "साक्षीदार", "సాక్షి", "சாட்சி"]),
    (["advocate", "counsel", "lawyer"], ["वकील", "अधिवक्ता", "वकिल", "న్యాయవాది", "வழக்கறிஞர்", "vakil"]),
    (["sent"], ["भेजी", "भेजा", "पाठवली", "पाठवला", "పంపారు", "அனுப்ப", "pathavli", "pathavla", "bheji", "bheja"]),
    (["not", "unpaid"], ["नहीं", "नाही", "లేదు", "లేదా", "இல்லை", "nahi", "nahin", "ledu", "illai", "cheyaledu", "cheyatle"]),
    (["age", "old", "years"], ["उम्र", "आयु", "वय", "వయస్సు", "வயது", "saal"]),
    (["number", "no"], ["क्रमांक", "क्रमाक", "नंबर", "नम्बर", "क्रमांकाचा", "సంఖ్య", "నంబర్", "నంబరు", "எண்", "எண்ணை", "number", "kramank"]),
    (["rent"], ["కిరాయి", "కిరాయిని", "వాడకం"]),
    (["month", "monthly"], ["నెలకు", "மாதத்திற்கு", "महीने", "mahine", "mahina"]),
    (["name"], ["नाम", "नाव", "పేరు", "பெயர்", "naam", "naav", "peru"]),
    (["address", "residing"], ["पता", "पत्ता", "చిరునామా", "முகவரி", "pata"]),
    # "पता है" / "पता था" is "is known", not "address"
    (["know"], ["पता-है", "पता-हैं", "पता-था", "पता-थी", "पता-चला", "पता-चल", "माहित-आहे", "माहिती-आहे"]),
    (["property", "flat"], ["फ्लॅट", "फ्लैट", "ఫ్లాట్", "பிளாட்", "संपत्ती", "संपत्ति", "ఆస్తి", "சொத்து"]),
    (["sale", "buy", "bought", "purchase"], ["खरीदा", "खरेदी", "కొన్నారు", "కొనుగోలు", "வாங்க", "kharida", "kharedi"]),
    (["price", "cost", "consideration"], ["कीमत", "किंमत", "ధర", "விலை", "keemat", "kimmat"]),
    (["family court"], ["फॅमिली", "फैमिली", "ఫ్యామిలీ"]),
    (["fee"], ["फीसबद्दल"]),
    (["instruction", "instructions", "senior"], ["सूचना", "सूचनाएं", "निर्देश", "జాగ్రత్త", "సూచనలు"]),
    (["verified", "verify"], ["सत्यापित", "पडताळणी", "ధృవీకరించ", "சரிபார்"]),
    (["tell", "said", "mention", "mentioned"], ["सांगितले", "बताया", "చెప్పారు", "கூறினார்"]),
    (["case"], ["केस", "मामला", "मामले", "मामल", "प्रकरण", "प्रकरणाचा", "प्रकरणात", "కేసు", "కేసులో", "வழக்கு", "வழக்கின்"]),
    (["opposing"], ["विरोधी", "विरुद्ध", "प्रतिपक्ष", "ప్రత్యర్థి", "எதிர்தரப்பு", "எதிர்"]),
    (["party", "side"], ["पक्ष", "पक्षकार", "పక్షం", "పక్షము", "தரப்பு"]),
    (["defendant", "respondent"], ["प्रतिवादी", "ప్రతివాది", "பிரதிவாதி"]),
    (["plaintiff", "petitioner"], ["वादी", "याचिकाकर्ता", "అర్జీదారు", "వాది", "வாதி"]),
    (["purpose"], ["उद्देश्य", "उद्देश", "मकसद", "हेतू", "कारण", "ఉద్దేశ్యం", "ఉద్దేశం", "நோக்கம்"]),
    (["client"], ["मुवक्किल", "अशील", "క్లయింట్", "கட்சிக்காரர்", "client"]),
    (["status"], ["स्थिति", "स्टेटस", "स्थिती", "స్థితి", "நிலை"]),
    (["language"], ["भाषा", "భాష", "மொழி"]),
    (["type", "kind"], ["प्रकार", "రకం", "வகை"]),
]

_PARTICLES = set(
    """है हैं था थी थे का की के को से पर में और या यह इस उस किस ने भी तो हो हुआ हुई हुए रहा रही रहे गया गई
    आहे आहेत होते च्या चा ची चे ला ना ही आणि हा ही हे हि ते त्या हा या ह
    ఏమిటి ఉంది ఉన్నాయి లో కి ని గారు ఈ ఆ అనే ఏ ల కు
    இது அது என்ன உள்ளது ஆக ஐ க்கு இல்""".split()
)

_NAMES = {
    "पाटील": "patil", "पाटिल": "patil", "పాటిల్": "patil", "பாட்டீல்": "patil",
    "देशमुख": "deshmukh", "దేశ్‌ముఖ్": "deshmukh", "கோத்रुड": "kothrud", "कोथरूड": "kothrud", "कोथरुड": "kothrud",
    "पुणे": "pune", "पुणेे": "pune", "పూణే": "pune", "புனே": "pune",
    "रेड्डी": "reddy", "రెడ్డి": "reddy", "ரெட்டி": "reddy", "राव": "rao", "రావు": "rao", "ராவ்": "rao",
    "हैदराबाद": "hyderabad", "హైదరాబాద్": "hyderabad", "ஹைதராபாத்": "hyderabad", "बंजारा": "banjara", "బంజారా": "banjara",
    "कुलकर्णी": "kulkarni", "कुलकर्णी": "kulkarni", "కులకర్ణి": "kulkarni",
    "जोशी": "joshi", "जोशी": "joshi", "जोशि": "joshi", "नाशिक": "nashik", "नासिक": "nashik", "నాసిక్": "nashik",
    "गंगापूर": "gangapur", "गंगापुर": "gangapur",
    "मेहता": "mehta", "మెహతా": "mehta", "மேத்தா": "mehta", "मुंबई": "mumbai", "ముంబై": "mumbai", "மும்பை": "mumbai",
    "ठाणे": "thane", "अंधेरी": "andheri", "आन्या": "aanya", "आन्या": "aanya", "रोहन": "rohan", "पूजा": "pooja",
    "सुनीता": "sunita", "रमेश": "ramesh", "श्रीनिवास": "srinivas",
}

_LEX: dict[str, list[str]] = {}
for _en, _forms in _CONCEPTS:
    for _f in _forms:
        key = normalise_text(_f)
        _LEX.setdefault(key, [])
        for _w in _en:
            if _w not in _LEX[key]:
                _LEX[key].append(_w)

_SUFFIXES = ("ाचा", "ाची", "ाचे", "ाला", "ाने", "ात", "ांचे", "ांची", "ेचा", "ेची", "ामध्ये", "मध्ये", "च्या", "ने", "ला", "ना", "चा", "ची", "चे", "में", "को", "से", "का", "की", "के", "ల", "లో", "కు", "ను", "ని", "ది", "ల్లో", "ினை", "ின்", "ில்", "க்கு", "ஐ", "ை")


def _lookup(tok: str) -> Optional[list[str]]:
    if tok in _LEX:
        return _LEX[tok]
    for suf in _SUFFIXES:
        if tok.endswith(suf) and len(tok) > len(suf) + 1:
            base = tok[: -len(suf)]
            if base in _LEX:
                return _LEX[base]
    # prefix match for long native tokens (e.g. Telugu agglutination)
    if not tok.isascii() and len(tok) >= 5:
        for form, words in _LEX.items():
            if len(form) >= 4 and not form.isascii() and tok.startswith(form):
                return words
    return None


_ROM_FUNCTION_WORDS = set().union(*_ROM_MARKERS.values()) | {"cha", "chi", "che", "hai", "hain", "tha", "thi", "ne", "se", "mein", "ko", "ke", "ki", "ka", "gaya", "diya", "hua", "hui", "aahe", "ahe", "kay", "kya", "par", "pe", "ka", "kar", "kiya", "gayi", "kaun", "kaise", "aur", "ya", "wala", "wali", "liye", "hota", "hoti", "raha", "rahi", "mala", "tumhi", "cheyyali", "undi", "unnaya", "emi", "enni",
    # "ke baare mein ... bataya / kaha" (about ... told / said): how the question is asked, not what about
    "baare", "baarein", "barein", "bataya", "batayi", "bataye", "kaha", "kahaa", "boli", "bola", "sangitle", "sangitla", "sanga",
    "gurinchi", "chepparu", "cheppadu", "cheppindi"}


def to_english_keywords(text: str) -> str:
    """Render a (possibly Hindi/Marathi/Telugu/Tamil/romanised) question as English search keywords.

    English words and numbers pass through; native-script and romanised terms are mapped through the lexicon;
    transliterated names map to their Latin spelling; unknown native tokens are dropped from the keyword string."""
    out: list[str] = []
    toks = tokenize(text)
    i = 0
    while i < len(toks):
        tok = toks[i]
        if i + 1 < len(toks) and not tok.isascii():
            compound = f"{tok}-{toks[i + 1]}"
            if compound in _LEX:
                out.extend(_LEX[compound])
                i += 2
                continue
        i += 1
        if tok in _NAMES:
            out.append(_NAMES[tok])
            continue
        if tok in _PARTICLES:
            continue
        hit = _lookup(tok)
        if hit:
            out.extend(hit)
            continue
        if tok.isascii():
            if tok in _ROM_FUNCTION_WORDS and tok not in _EN_STOP and tok not in ("no", "not"):
                continue
            out.append(tok)
            continue
        base = _NAMES.get(tok)
        if base:
            out.append(base)
    # de-duplicate while keeping order
    seen: set[str] = set()
    uniq = [w for w in out if not (w in seen or seen.add(w))]
    return " ".join(uniq)


def transliterate_names(text: str) -> list[str]:
    names = []
    for tok in tokenize(text):
        if tok in _NAMES:
            names.append(_NAMES[tok])
    return names


# ───────────────────────── synonyms / legal-term expansion ─────────────────────────

SYNONYMS: dict[str, list[str]] = {
    "maintenance": ["alimony", "section 125", "interim maintenance"],
    "alimony": ["maintenance", "section 125"],
    "7/12": ["satbara", "utara", "land extract", "revenue record"],
    "satbara": ["7/12", "utara", "land extract"],
    "utara": ["7/12", "satbara", "land extract"],
    "stay": ["injunction", "status quo", "restrain"],
    "injunction": ["stay", "status quo", "restrain"],
    "sublet": ["sublease", "subletting"],
    "subletting": ["sublease", "sublet", "clause 7"],
    "sublease": ["sublet", "subletting", "clause 7"],
    "counsel": ["advocate", "lawyer"],
    "lawyer": ["advocate", "counsel"],
    "advocate": ["counsel", "lawyer", "adv"],
    "judge": ["hon'ble judge", "presiding judge"],
    "fir": ["first information report", "police station"],
    "rent": ["monthly rent", "lease"],
    "arrears": ["unpaid", "outstanding", "pending"],
    "unpaid": ["arrears", "outstanding", "pending", "not paid"],
    "tenant": ["lessee"],
    "lessee": ["tenant"],
    "landlord": ["lessor"],
    "encroachment": ["encroach", "occupied", "shed", "illegal construction"],
    "encroached": ["encroachment", "occupied", "shed"],
    "notice": ["legal notice"],
    "damages": ["compensation", "loss"],
    "compensation": ["damages"],
    "salary": ["income", "earns", "earning"],
    "income": ["salary", "earns"],
    "divorce": ["dissolution", "cruelty", "section 13"],
    "custody": ["guardianship", "child"],
    "mediation": ["conciliation", "settlement"],
    "hearing": ["court date"],
    "commissioner": ["court commissioner", "measurement"],
    "survey": ["measurement", "surveyor"],
    "surveyor": ["survey", "measurement"],
    "deed": ["sale deed", "registration"],
    "daughter": ["child", "minor"],
    "husband": ["respondent"],
    "wife": ["petitioner"],
    "defendant": ["opposing party", "respondent"],
    "plaintiff": ["petitioner", "client"],
    "square": ["sq", "sqft"],
    "feet": ["ft", "foot", "sqft"],
    "sq": ["square"],
    "ft": ["feet"],
    "monthly": ["month", "per month"],
    "month": ["monthly"],
    "yearly": ["year", "annual"],
    "daily": ["day", "per day"],
    "weekly": ["week"],
    "consideration": ["price", "paid", "amount"],
    "price": ["consideration", "cost"],
    "cost": ["price"],
    "paid": ["payment", "pay"],
    "payment": ["paid", "pay"],
    "occupy": ["occupied", "encroach", "possession"],
    "occupied": ["occupy", "encroach", "possession"],
    "possession": ["occupied", "occupy"],
    "built": ["construction", "constructed", "shed"],
    "construction": ["built", "constructed"],
    "police": ["police station"],
    "station": ["police station"],
    "defendant": ["opposing party", "respondent", "accused"],
    "opposing": ["defendant", "respondent"],
    "respondent": ["defendant", "husband"],
    "accused": ["defendant"],
    "order": ["orders passed", "directed", "direction"],
    "direct": ["directed", "direction", "order"],
    "directed": ["direction", "order"],
    "interim": ["status quo", "stay"],
    "deadline": ["due", "by"],
    "due": ["deadline"],
    "left": ["moved out", "left home", "separately"],
    "separately": ["left", "moved out"],
    "reside": ["residing", "lives", "live"],
    "wed": ["married", "marriage"],
    "married": ["marriage", "wedding"],
    "marriage": ["married", "wedding"],
    "instruction": ["instructions", "senior advocate"],
    "instructions": ["instruction", "senior advocate"],
    "instruct": ["instructions", "senior advocate"],
    "verify": ["verified", "confirm"],
    "fee": ["fees", "charges"],
    "fees": ["fee", "charges"],
    "document": ["documents", "papers"],
    "extract": ["7/12", "copy"],
    "missing": ["not received", "pending", "need", "required"],
    "pending": ["missing", "outstanding"],
    "size": ["area", "sq ft", "square feet"],
    "area": ["size", "square feet", "sq ft"],
    "big": ["size", "area"],
}

_MORE_SYNONYMS: dict[str, list[str]] = {
    # papers "attached" to a document are "annexed" or "enclosed" in a court record
    "attached": ["annexed", "annexure", "enclosed", "enclosure"],
    "attach": ["annex", "annexed", "annexure", "enclosed", "enclosure"],
    "annexed": ["attached", "annexure", "enclosed"],
    "annexure": ["attached", "annexed", "enclosed", "enclosure"],
    "enclosed": ["attached", "annexed", "annexure"],
    "arrears": ["default", "not paid", "months"],
    "price": ["bought", "purchased", "worth"],
    "cost": ["bought", "purchased"],
    "dimension": ["size", "ft", "feet", "measurement", "length", "width", "x"],
    "dimensions": ["size", "ft", "feet", "measurement", "length", "width", "x"],
    "restriction": ["prohibit", "prohibited", "prohibits", "not allowed", "bar", "forbid", "clause"],
    "restrict": ["prohibit", "prohibits", "not allowed", "bar"],
    "prohibit": ["prohibits", "prohibited", "restriction", "not allowed", "bar"],
    "statutory": ["section", "act", "legal notice"],
    "relief": ["stay", "injunction", "interim", "order", "status quo"],
    "revenue": ["7/12", "satbara", "utara", "land record"],
    "minimum": ["below", "least", "lowest", "floor", "bottom"],
    "accept": ["agree", "approve", "approval", "settlement"],
    "earn": ["salary", "income", "earns", "earning"],
    "earns": ["salary", "income", "earning"],
    "leave": ["left", "moved out", "chhod"],
    "birth": ["born", "dob"],
    "dob": ["born", "birth"],
    "place": ["at", "location"],
    "received": ["receive", "obtained", "collected", "handed"],
    "sell": ["sale", "selling", "sold", "transfer"],
    "sale": ["sell", "selling", "sold"],
    "believe": ["says", "states", "claims"],
    "count": ["number"],
    "judge": ["judicial", "bench"],
    "answer": ["reply", "replied", "response", "respond"],
    "property": ["flat", "plot", "house", "land", "apartment", "shop", "premises", "asset"],
    "payable": ["pay", "paid", "payment", "due", "monthly"],
    "tenant": ["lessee", "occupant"],
    "measure": ["survey", "surveyor", "measurement", "measuring", "commissioner"],
    "pay": ["paid", "payment", "consideration"],
    "buy": ["bought", "purchase", "purchased", "consideration", "sale deed"],
    "purchase": ["bought", "buy", "consideration", "sale deed"],
    "respond": ["reply", "replied", "written statement", "returnable", "appearance"],
    "witness": ["witnesses"],
    "inspection": ["panchnama", "spot", "visit"],
    "photograph": ["photographs", "photos"],
    "stop": ["stopped", "default", "not paid"],
    "landlord": ["lessor", "owner"],
    "grant": ["allowed", "passed", "ordered", "order passed", "issued"],
    "party": ["petitioner", "respondent", "plaintiff", "defendant", "opposite party"],
    "parties": ["petitioner", "respondent", "plaintiff", "defendant"],
    "representing": ["advocate", "counsel", "lawyer", "adv"],
}
for _k, _v in _MORE_SYNONYMS.items():
    _cur = SYNONYMS.setdefault(_k, [])
    for _w in _v:
        if _w not in _cur:
            _cur.append(_w)

_SYN_BY_STEM: dict[str, list[str]] = {}
for _k, _v in SYNONYMS.items():
    _bucket = _SYN_BY_STEM.setdefault(stem(_k), [])
    for _w in _v:
        if _w not in _bucket:
            _bucket.append(_w)


def synonyms_for(term: str) -> list[str]:
    """Synonyms of a (stemmed) content term."""
    return _SYN_BY_STEM.get(term) or SYNONYMS.get(term, [])


# Words that describe HOW a question is asked, not WHAT is asked about. A record rarely contains them, so
# their absence says nothing about whether the records answer the question.
_SOFT_RAW = """last previous latest recent already still yet before after believe believed place
ask asking asked according mention give given make made need needed want wanted tell told know think say happen happened
take took come came go went begin new old current first second final total exact whole every per kind type sort way time
thing person following regarding concerning related relating whether whom whose summarise summarize summary overview senior junior handover
ever never really actually exactly currently presently usually often always also even else rather quite maybe perhaps
mentioned stated says said states tell do does did done get gets got let lets use used using long short big small high low""".split()
# content-bearing verbs: a record may not contain them, so their absence must not block an answer, but they are not discourse noise
GATE_EXEMPT_RAW = ("earn earned earns leave plan planned planning accept accepted grant granted file filed filing start started "
                   "day days week weeks month months year years date dates time long full whole entire exact exactly").split()
SOFT_TERMS = {stem(w) for w in _SOFT_RAW}
GATE_EXEMPT = {stem(w) for w in GATE_EXEMPT_RAW}


# discourse verbs: they must not pull in "says / states / claims" style synonyms, which occur in every passage
SOFT_NO_EXPAND = {stem(w) for w in "believe say tell mention ask give make need want know think happen come go take get state".split()}


def is_legal_word(word: str) -> bool:
    """A capitalised word that is ordinary legal vocabulary (Subletting, Prohibited, Lessee), so not a person's name."""
    low = word.lower()
    return low in SYNONYMS or stem(low) in _SYN_BY_STEM or low in _LEX or low in STOPWORDS


def is_gate_exempt(term: str) -> bool:
    return term in GATE_EXEMPT or is_soft(term)


def is_soft(term: str) -> bool:
    return term in SOFT_TERMS or (term.isascii() and term.endswith("ly") and len(term) > 4)


# Everyday wording -> the legal phrase it usually stands for (used to widen a search once).
PHRASE_MAP: dict[str, str] = {
    "as it is": "status quo",
    "kept as it is": "status quo",
    "stopped": "stay",
    "not allowed": "prohibited",
    "kicked out": "eviction",
    "throw out": "eviction",
    "pay back": "refund recovery",
    "went away": "left",
    "ran away": "left",
    "keep the land": "status quo",
    "freeze": "status quo",
    "measure the land": "survey measurement commissioner",
    "fight the case": "hearing",
    "court date": "hearing",
    "next date": "next hearing",
    "complaint": "fir",
    "police case": "fir",
    "written reply": "reply written statement",
    "who is against us": "defendant opposing party",
}


def expand_terms(terms: Iterable[str]) -> list[str]:
    """Synonym / legal-term expansion of already-normalised content terms and phrases."""
    out: list[str] = []
    seen: set[str] = set()
    for t in terms:
        for s in synonyms_for(t):
            if s not in seen:
                seen.add(s)
                out.append(s)
    return out


# ───────────────────────── intent heuristics (language-independent after translation) ─────────────────────────

_CASE = r"(this|the|our) (case|matter)"
_SUMMARY_PAT = re.compile(
    r"\b(what is (this|the) case about|summar(y|ise|ize)|overview|brief(ly)?|tell me about (this|the) case|gist|background|"
    r"case status|status (of|with|on|in) " + _CASE + r"|"
    # "what's the current status?" (of the case), but not "the status of the 7/12 extract"
    r"(current|latest|real|overall|present) status\b(?! of (?!" + _CASE + r"))|"
    r"where (does|do|is) (" + _CASE + r"|we|things) stand|"
    r"(update|progress) (on|in) " + _CASE + r"|"
    r"what'?s? ?(is )?(going on|happening) (with|in) " + _CASE + r"|"
    # "the real issue here", "the main issue in this case", but not "an issue with the rent receipts"
    r"(real|main|core|key|actual|central) (issue|problem|dispute|question)s?\b(?! (with|about|regarding) (?!" + _CASE + r")))",
    re.I,
)
_COMPARE_PAT = re.compile(r"\b(compare|difference|differ|versus|vs\.?|contradict|conflict|inconsisten)", re.I)
_SCOPE_PAT = re.compile(
    r"\b(will (we|i|he|she|they|the (court|client)) (win|lose|succeed)|chances? (of|that)|likely (to|that)|should (we|i|the client) (settle|accept|reject|file|appeal)|"
    r"what (compensation|damages|sentence|punishment) will|predict|guarantee|outcome of (this|the) case|legal advice|what does (the )?(law|section|act) say|explain section)\b", re.I)
_DATE_PAT = re.compile(r"\b(when|date|deadline|due|which day|what day)\b", re.I)
_PRONOUN_PAT = re.compile(r"\b(it|its|that|this one|those|them|they|he|she|his|her|their|the same|previous one|earlier one|first one|second one|third one|last one|other one|and what|what about|how about|and the|and who|and when|and how)\b", re.I)


_SAY_WORDS = r"(say|said|says|state|stated|tell|told|mention|mentioned|explain|explained|describe|described|complain|complained|bataya|kaha|bola|sangitle)"
_CLIENT_SAID = re.compile(r"\bclient'?s?\b.{0,40}\b" + _SAY_WORDS + r"\b|\b" + _SAY_WORDS + r"\b.{0,40}\bclient\b", re.I)
_CLIENT_NATIVE = ("क्लाइंट", "मुवक्किल", "अशील", "క్లయింట్", "கிளையன்ட்")
_SAID_NATIVE = ("कहा", "बताया", "बोला", "सांगितले", "सांगितलं", "చెప్పారు", "చెప్పాడు", "కూడా చెప్పారు", "கூறினார்", "சொன்னார்")


def asks_client_words(english: str, original: str = "") -> bool:
    """'What did the client say / tell us about ...': the client's own words in the consultation are the best evidence."""
    if _CLIENT_SAID.search(english or "") or _CLIENT_SAID.search(original or ""):
        return True
    return any(w in (original or "") for w in _CLIENT_NATIVE) and any(w in (original or "") for w in _SAID_NATIVE)


def classify_intent(english: str, original: str = "") -> str:
    text = f"{english} {original}"
    if _SCOPE_PAT.search(text):
        return "out_of_scope"
    if _SUMMARY_PAT.search(text):
        return "summary"
    if _COMPARE_PAT.search(text):
        return "comparison"
    if _DATE_PAT.search(english):
        return "date"
    return "fact_lookup"


def looks_like_followup(question: str) -> bool:
    q = (question or "").strip()
    if len(q.split()) <= 3:
        return True
    return bool(_PRONOUN_PAT.search(q)) and len(q.split()) <= 12


# ───────────────────────── English words written in an Indian script ─────────────────────────
# People say "बाउंड्री वॉल", "एग्रीमेंट", "क्लाइंट": English words written in Devanagari (or Telugu, Tamil, ...).
# The lexicon cannot list them all. Such a word is turned into a rough Latin spelling and a sound key, and matched
# against the words that actually occur in the case's own records (services.retrieval.loanword_terms).
# Unicode lays the Indian scripts out in parallel blocks, so one offset table serves all of them.

_INDIC_BASES = (0x0900, 0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00)
_IND_CONS = {
    0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "n", 0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh", 0x1E: "n",
    0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n", 0x24: "t", 0x25: "th", 0x26: "d", 0x27: "dh", 0x28: "n",
    0x29: "n", 0x2A: "p", 0x2B: "ph", 0x2C: "b", 0x2D: "bh", 0x2E: "m", 0x2F: "y", 0x30: "r", 0x31: "r", 0x32: "l",
    0x33: "l", 0x34: "l", 0x35: "v", 0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h",
}
_DEVA_NUKTA_CONS = {0x58: "q", 0x59: "kh", 0x5A: "g", 0x5B: "z", 0x5C: "r", 0x5D: "rh", 0x5E: "f", 0x5F: "y"}
_NUKTA_SHIFT = {"k": "q", "j": "z", "d": "r", "dh": "rh", "ph": "f"}
_IND_VOWEL = {0x05: "a", 0x06: "a", 0x07: "i", 0x08: "i", 0x09: "u", 0x0A: "u", 0x0B: "ri", 0x0D: "e", 0x0E: "e", 0x0F: "e",
              0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au"}
_IND_MATRA = {0x3E: "a", 0x3F: "i", 0x40: "i", 0x41: "u", 0x42: "u", 0x43: "ri", 0x45: "e", 0x46: "e", 0x47: "e", 0x48: "ai",
              0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au"}


def _indic_offset(ch: str) -> Optional[tuple[int, int]]:
    cp = ord(ch)
    for base in _INDIC_BASES:
        if base <= cp < base + 0x80:
            return base, cp - base
    return None


def indic_to_latin(word: str) -> str:
    """Rough Latin spelling of a word in an Indian script ("बाउंड्री" -> "baundri"). Latin input is returned lower-cased."""
    out: list[str] = []
    pending = False  # a consonant still carrying its inherent vowel
    for ch in word or "":
        hit = _indic_offset(ch)
        if hit is None:
            if pending:
                out.append("a")
                pending = False
            if ch.isascii() and ch.isalpha():
                out.append(ch.lower())
            continue
        base, off = hit
        cons = _DEVA_NUKTA_CONS.get(off) if base == 0x0900 else None
        cons = cons or _IND_CONS.get(off)
        if cons:
            if pending:
                out.append("a")
            out.append(cons)
            pending = True
        elif off == 0x3C:  # nukta: ज़ फ़ ड़
            if out:
                out[-1] = _NUKTA_SHIFT.get(out[-1], out[-1])
        elif off == 0x4D:  # virama: no vowel
            pending = False
        elif off in _IND_MATRA:
            out.append(_IND_MATRA[off])
            pending = False
        elif off in _IND_VOWEL:
            if pending:
                out.append("a")
                pending = False
            out.append(_IND_VOWEL[off])
        elif off in (0x01, 0x02):  # candrabindu, anusvara
            if pending:
                out.append("a")
                pending = False
            out.append("n")
    if pending:
        out.append("a")
    return "".join(out)


def _sound_spelling(latin: str) -> str:
    s = re.sub(r"[^a-z]", "", (latin or "").lower())
    s = s.replace("tion", "shn").replace("sion", "shn")
    s = re.sub(r"c(?=[eiy])", "s", s)
    s = s.replace("ck", "k").replace("qu", "kv").replace("x", "ks").replace("wh", "w").replace("ph", "f")
    s = re.sub(r"(?<=[aeiou])w", "", s)  # aw, ew, ow are vowels
    s = re.sub(r"([kgcjtdpbsr])h", r"\1", s)  # aspirates and digraphs: kh, chh, th, dh, bh, sh, rh
    s = s.replace("w", "v").replace("z", "j").replace("q", "k").replace("f", "p").replace("c", "k")
    if len(s) > 1:
        s = s[0] + s[1:].replace("y", "i")
    s = re.sub(r"n(?=[pb])", "m", s)
    return s


def phonetic_key(latin: str) -> str:
    """Consonant skeleton used to match a word across scripts: "boundary" and "baundri" both give "bndr"."""
    s = _sound_spelling(latin)
    if not s:
        return ""
    s = s[0] + re.sub(r"[aeiou]", "", s[1:]) if s[0] not in "aeiou" else re.sub(r"[aeiou]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _vowel_class(s: str) -> str:
    s = _sound_spelling(s)
    s = s.replace("aa", "a").replace("ee", "i").replace("oo", "u").replace("ai", "e").replace("au", "o").replace("ou", "u")
    return re.sub(r"(.)\1+", r"\1", s)


def loose_similarity(a: str, b: str) -> float:
    """0..1 similarity of two Latin spellings once spelling differences that do not change the sound are removed."""
    x, y = _vowel_class(a), _vowel_class(b)
    if not x or not y:
        return 0.0
    prev = list(range(len(y) + 1))
    for i, cx in enumerate(x, 1):
        cur = [i]
        for j, cy in enumerate(y, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cx != cy)))
        prev = cur
    return 1.0 - prev[-1] / max(len(x), len(y))


def is_unmapped_native(tok: str) -> bool:
    """A native-script word the lexicon does not know (not a particle, a name or a mapped term)."""
    return (
        bool(tok)
        and not tok.isascii()
        and _indic_offset(tok[0]) is not None
        and tok not in _PARTICLES
        and tok not in _NAMES
        and _lookup(tok) is None
    )
