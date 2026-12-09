"""
Translation service: any Indian language to any other (and English), the core of CaseSaathi.

Public helpers (import these; do not call providers directly):

    outcome = await translate_text("...", "te", source_language="mr")
    outcome.text, outcome.needs_review, outcome.source_language, outcome.engine
    outcomes = await translate_texts([...], "hi")
    obj, meta = await translate_structure({...json...}, "ta")
    detected = await detect_language("...")
    language_instruction("mr")   # "Marathi (मराठी, Devanagari script)" for prompts that must answer in a language

How it works
  live (a Sarvam and/or Gemini key is set)
    1. The text is split into lines (bullets, numbering and blank lines are kept exactly) and packed into
       chunks under the engine's limit (paragraph, then sentence boundaries).
    2. Protected spans (case numbers, phone numbers, e-mails and the legal glossary: vakalatnama,
       7/12 utara, BNS, IPC, FIR ...) are swapped for opaque tokens and put back with a fixed rendering.
    3. Sarvam translates (sarvam-translate:v1 by default; direct Indic to Indic, no English pivot).
       A failed, malformed or overloaded response falls back to Gemini through the shared gateway.
    4. Every chunk is verified deterministically: all numbers (digits of any script are normalised),
       all identifiers, the target script, the line count and a sane length ratio. A failing chunk is
       retried once with Gemini and stricter instructions; if it still fails the result is returned
       flagged `needs_review`.
    5. Verified translations are cached in `content_translations` (hash of the text + language pair + mode
       + engine version), so viewing the same content again is instant.
  Demo Mode (no keys): exact matches come from data/translation_fixtures.json (real translations
    generated ahead of time for all seeded content, see scripts/build_translation_fixtures.py); anything
    else is returned unchanged with a small "(translation preview)" marker.

Live mode never substitutes canned text: a failure is surfaced to the caller as `TranslationUnavailable`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
import unicodedata
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from config import settings
from services import languages as L
from services.ai_gateway import ai_live, generate_text, report_fail_open
from services.legal_glossary import GlossaryTerm, find_protected_spans, glossary_lines

logger = logging.getLogger("casesaathi.translation")

ENGINE_VERSION = settings.TRANSLATION_ENGINE_VERSION
PREVIEW_MARKER = "(translation preview)"
UNAVAILABLE_MESSAGE = "Couldn't translate right now. Try again."

SARVAM_TRANSLATE_LIMIT = {"sarvam-translate:v1": 1800, "mayura:v1": 900}  # hard caps are 2000 / 1000 characters
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "data" / "translation_fixtures.json"


class TranslationUnavailable(Exception):
    """Live translation failed on every engine. The message is safe to show the user."""

    def __init__(self, detail: str = ""):
        super().__init__(UNAVAILABLE_MESSAGE)
        self.detail = detail


@dataclass
class TranslationOutcome:
    text: str
    source_language: str
    target_language: str
    engine: str = "identity"
    needs_review: bool = False
    review_reasons: list[str] = field(default_factory=list)
    cached: bool = False
    preview: bool = False  # Demo Mode placeholder (not a real translation)
    changed: bool = True  # False when the text was already in the target language

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "source_language": self.source_language,
            "target_language": self.target_language,
            "engine": self.engine,
            "needs_review": self.needs_review,
            "review_reasons": self.review_reasons,
            "cached": self.cached,
            "preview": self.preview,
        }


def translation_is_live() -> bool:
    return bool(settings.has_sarvam or ai_live())


# ─────────────────────────────────────────────────────────────────────────────
# Normalisation, hashing, number extraction
# ─────────────────────────────────────────────────────────────────────────────


def normalize_source(text: str) -> str:
    return unicodedata.normalize("NFC", (text or "").replace("\r\n", "\n").replace("\r", "\n")).strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_source(text).encode("utf-8")).hexdigest()


def ascii_digits(s: str) -> str:
    """Map digits of any script (Devanagari, Telugu, Tamil, Bengali ...) to 0-9."""
    out = []
    for ch in s:
        if not ch.isascii() and unicodedata.category(ch) == "Nd":
            out.append(str(unicodedata.decimal(ch)))
        else:
            out.append(ch)
    return "".join(out)


_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
_THOUSANDS_RE = re.compile(r"\d{1,3}(?:,\d{2,3})+")


def number_tokens(text: str) -> Counter:
    """Multiset of numbers in a text, normalised so '१५', '15', '1,00,000' and '100000' compare equal."""
    out: Counter = Counter()
    for m in _NUM_RE.finditer(ascii_digits(text)):
        tok = m.group(0)
        if _THOUSANDS_RE.fullmatch(tok):
            tok = tok.replace(",", "")
        parts = [tok] if "," not in tok else tok.split(",")
        for p in parts:
            if not p:
                continue
            if p.isdigit():
                p = str(int(p))
            out[p] += 1
    return out


def identifier_tokens(text: str) -> list[str]:
    return [s.text for s in find_protected_spans(text) if s.kind in ("identifier", "contact")]


# ─────────────────────────────────────────────────────────────────────────────
# Structure: lines, bullets and numbering survive translation untouched
# ─────────────────────────────────────────────────────────────────────────────

_PREFIX_RE = re.compile(r"^(\s*(?:#{1,6}\s+|[-*•·▪‣]\s+|\d{1,3}[.)]\s+|\(\d{1,3}\)\s+|\([a-zA-Z]\)\s+|[a-zA-Z][.)]\s+))")


@dataclass
class _Line:
    prefix: str
    body: str
    blank: bool = False


def _split_lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for raw in text.split("\n"):
        if not raw.strip():
            lines.append(_Line("", "", True))
            continue
        m = _PREFIX_RE.match(raw)
        if m and raw[m.end():].strip():
            lines.append(_Line(m.group(1), raw[m.end():]))
        else:
            lead = re.match(r"^\s*", raw).group(0)
            lines.append(_Line(lead, raw[len(lead):]))
    return lines


_SENT_SPLIT = re.compile(r"(?<=[.!?।॥۔])\s+")


def _split_long(body: str, limit: int) -> list[str]:
    """Break one over-long line into sentence-sized pieces <= limit."""
    out: list[str] = []
    cur = ""
    for sent in _SENT_SPLIT.split(body):
        while len(sent) > limit:
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if cur:
                out.append(cur)
                cur = ""
            out.append(sent[:cut])
            sent = sent[cut:].lstrip()
        if cur and len(cur) + 1 + len(sent) > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur} {sent}" if cur else sent
    if cur:
        out.append(cur)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Masking: protected spans <-> opaque tokens
# ─────────────────────────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"⟦(\d+)⟧")


@dataclass
class _Mask:
    token: str
    source: str
    final: str


def _mask_body(body: str, target: str, counter: list[int], limit: int = 12) -> tuple[str, list[_Mask]]:
    spans = find_protected_spans(body)[:limit]
    if not spans:
        return body, []
    out: list[str] = []
    masks: list[_Mask] = []
    pos = 0
    for s in spans:
        counter[0] += 1
        tok = f"⟦{counter[0]}⟧"
        final = s.term.render(target, s.text) if s.term else s.text
        masks.append(_Mask(tok, s.text, final))
        out.append(body[pos:s.start])
        out.append(tok)
        pos = s.end
    out.append(body[pos:])
    return "".join(out), masks


def _unmask(text: str, masks: list[_Mask]) -> str:
    for m in masks:
        text = text.replace(m.token, m.final)
    return text


def _tokens_intact(masked_in: str, out: str) -> bool:
    """Every token sent must come back exactly once, and nothing else of the kind may appear."""
    sent = Counter(_TOKEN_RE.findall(masked_in))
    got = Counter(_TOKEN_RE.findall(out))
    return sent == got


# ─────────────────────────────────────────────────────────────────────────────
# Verification
# ─────────────────────────────────────────────────────────────────────────────


def _script_share(text: str) -> Counter:
    c: Counter = Counter()
    for ch in text:
        if not ch.isalpha():
            continue
        s = L.script_of(ch)
        c[s or ("Latn" if ch.isascii() or "LATIN" in unicodedata.name(ch, "") else "other")] += 1
    return c


_TARGET_SCRIPTS: dict[str, set[str]] = {
    "en": {"Latn"},
    "hi": {"Deva"}, "mr": {"Deva"}, "ne": {"Deva"}, "kok": {"Deva"}, "mai": {"Deva"}, "doi": {"Deva"}, "brx": {"Deva"}, "sa": {"Deva"},
    "bn": {"Beng"}, "as": {"Beng"}, "gu": {"Gujr"}, "pa": {"Guru"}, "od": {"Orya"}, "ta": {"Taml"}, "te": {"Telu"},
    "kn": {"Knda"}, "ml": {"Mlym"}, "ur": {"Arab"}, "sd": {"Arab"}, "ks": {"Arab", "Deva"}, "mni": {"Mtei", "Beng"}, "sat": {"Olck"},
}


def _glossary_problems(src: str, out: str, target_lang: str) -> list[str]:
    seen: dict[str, tuple[GlossaryTerm, list[str]]] = {}
    for sp in find_protected_spans(src):
        if sp.term is not None:
            seen.setdefault(sp.term.key, (sp.term, []))[1].append(sp.text)
    problems = []
    low = out.lower()
    for term, matched in seen.values():
        forms = term.accepted_forms(target_lang, matched)
        if not any(f.lower() in low for f in forms):
            problems.append(f"A legal term was not kept: {term.canonical}.")
    return problems


def verify_translation(source: str, output: str, source_lang: str, target_lang: str) -> list[str]:
    """Deterministic checks. Returns a list of plain-language problems (empty = passed)."""
    problems: list[str] = []
    src = normalize_source(source)
    out = normalize_source(output)
    if not out:
        return ["The translation came back empty."]

    # 1. numbers: every number in the source must survive (digits of any script are compared as 0-9)
    src_nums, out_nums = number_tokens(src), number_tokens(out)
    missing = [n for n, c in src_nums.items() if out_nums.get(n, 0) < c]
    if missing:
        problems.append("A number is missing or changed: " + ", ".join(sorted(missing)[:6]) + ".")
    extra = [n for n, c in out_nums.items() if src_nums.get(n, 0) < c]
    if extra and not missing:
        problems.append("The translation contains a number that is not in the original: " + ", ".join(sorted(extra)[:6]) + ".")

    # 2. identifiers (case numbers, phone numbers, e-mails) must appear exactly as written
    for ident in identifier_tokens(src):
        if ident not in out:
            problems.append(f"An identifier was altered: {ident}.")
            break

    # 3. target script: foreign-script letters (other than Latin acronyms/identifiers) signal garbage
    wanted = _TARGET_SCRIPTS.get(target_lang)
    if wanted and len(out) >= 12:
        share = _script_share(out)
        total = sum(share.values()) or 1
        if target_lang == "en":
            foreign = total - share.get("Latn", 0)
        else:
            foreign = sum(v for k, v in share.items() if k not in wanted and k != "Latn")
        if foreign / total > (0.05 if target_lang == "en" else 0.04):
            problems.append("The translation mixes in text from another script.")

    # 3a. the text must actually be in the target language: an engine that hands the original back unchanged is a failure
    if wanted and target_lang != "en" and source_lang != target_lang and len(out) >= 12:
        plain = src
        for sp in sorted(find_protected_spans(src), key=lambda x: -x.start):
            plain = plain[: sp.start] + " " + plain[sp.end :]
        if sum(_script_share(plain).values()) >= 15:  # enough ordinary words in the original to expect a translation
            out_share = _script_share(out)
            in_target = sum(v for k, v in out_share.items() if k in wanted)
            if in_target / max(1, sum(out_share.values())) < 0.2:
                problems.append("The text was not translated into the requested language.")

    # 3b. legal glossary: each protected term must be present in an accepted written form
    problems.extend(_glossary_problems(src, out, target_lang))

    # 4. length sanity (catches truncation and runaway repetition)
    if len(src) >= 40:
        ratio = len(out) / max(1, len(src))
        if ratio < 0.28 or ratio > 3.6:
            problems.append("The translation length looks wrong for the original.")

    # 5. line structure
    if src.count("\n") != out.count("\n") and "\n" in src:
        problems.append("Line breaks were not preserved.")
    return problems


# ─────────────────────────────────────────────────────────────────────────────
# Language detection
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Detected:
    code: str
    script: str = "Latn"
    romanized: bool = False  # Indian language written in Latin letters ("kal sunwai hai")
    method: str = "heuristic"
    confident: bool = True


_detect_cache: "OrderedDict[str, Detected]" = OrderedDict()


def _remember(key: str, value: Detected) -> Detected:
    _detect_cache[key] = value
    if len(_detect_cache) > 512:
        _detect_cache.popitem(last=False)
    return value


async def detect_language(text: str, *, allow_remote: bool = True) -> Detected:
    """Script heuristics first; Sarvam language-ID for Latin-script and Devanagari ambiguity."""
    sample = normalize_source(text)[:600]
    if not sample:
        return Detected("en", method="empty", confident=False)
    key = hashlib.sha1(sample.encode("utf-8")).hexdigest()
    if key in _detect_cache:
        return _detect_cache[key]

    script, counts = L.dominant_script(sample)
    guess = L.guess_language_by_script(sample)

    if script != "Latn":
        if script == "Deva":
            words = set(re.findall(r"[ऀ-ॿ]+", sample))
            decisive = bool(words & (L._MARATHI_MARKERS | L._HINDI_MARKERS))
            if decisive or not (allow_remote and settings.has_sarvam):
                return _remember(key, Detected(guess or "hi", "Deva", False, "script", decisive))
            remote = await _sarvam_lid(sample)
            if remote:
                return _remember(key, Detected(remote[0], "Deva", False, "sarvam-lid"))
            return _remember(key, Detected(guess or "hi", "Deva", False, "script", False))
        return _remember(key, Detected(guess or "en", script, False, "script"))

    # Latin script: English, or an Indian language written in Latin letters
    words = re.findall(r"[a-zA-Z']+", sample.lower())
    roman_hits = sum(1 for w in words if w in L._ROMAN_INDIC)
    if roman_hits == 0:
        return _remember(key, Detected("en", "Latn", False, "heuristic"))
    if allow_remote and settings.has_sarvam:
        remote = await _sarvam_lid(sample)
        if remote:
            code, scr = remote
            return _remember(key, Detected(code, scr or "Latn", code != "en" and (scr or "Latn") == "Latn", "sarvam-lid"))
    if L.latin_text_is_probably_english(sample):
        return _remember(key, Detected("en", "Latn", False, "heuristic", False))
    return _remember(key, Detected(_roman_language_guess(words), "Latn", True, "heuristic", False))


def _roman_language_guess(words: list[str]) -> str:
    mr = {"aahe", "ahe", "ani", "kay", "kasa", "kuthe", "pudhil", "sunavani", "tumhi", "amhi", "mala", "tula", "ahet", "zale", "kele"}
    te = {"undi", "ledu", "kavali", "chesi", "cheyandi", "mariyu", "ledhu", "emiti", "eppudu", "vachindi"}
    if sum(w in mr for w in words) >= 2:
        return "mr"
    if sum(w in te for w in words) >= 2:
        return "te"
    return "hi"


# ─────────────────────────────────────────────────────────────────────────────
# Sarvam client (own httpx, bounded timeouts, rate-limited, circuit breaker)
# ─────────────────────────────────────────────────────────────────────────────

_clients: dict[int, httpx.AsyncClient] = {}
_call_times: list[float] = []
_RATE_PER_MIN = 50  # Sarvam allows 60 text requests a minute (translate + language id share it)
_sarvam_fail_streak = 0
_sarvam_down_until = 0.0
SARVAM_DOWN_SECONDS = 45.0
SARVAM_ACCOUNT_DOWN_SECONDS = 600.0  # 401/402/403: no credits left or a bad key. Retrying every call would only add latency.


class SarvamError(Exception):
    def __init__(self, message: str, *, transient: bool, status: int = 0):
        super().__init__(message)
        self.transient = transient
        self.status = status


def _client() -> httpx.AsyncClient:
    loop_id = id(asyncio.get_running_loop())
    c = _clients.get(loop_id)
    if c is None or c.is_closed:
        c = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.TRANSLATION_SARVAM_TIMEOUT_S, connect=5.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        _clients[loop_id] = c
    return c


async def _rate_wait() -> None:
    now = time.monotonic()
    while _call_times and now - _call_times[0] > 60:
        _call_times.pop(0)
    if len(_call_times) >= _RATE_PER_MIN:
        wait = 60 - (now - _call_times[0]) + 0.05
        if wait > 0:
            if wait > 8:  # don't queue behind a long backlog: let the caller fall back to Gemini
                raise SarvamError("rate limited locally", transient=True, status=429)
            await asyncio.sleep(wait)
    _call_times.append(time.monotonic())


def sarvam_available() -> bool:
    return settings.has_sarvam and time.monotonic() >= _sarvam_down_until


def _note_sarvam(ok: bool) -> None:
    global _sarvam_fail_streak, _sarvam_down_until
    if ok:
        _sarvam_fail_streak = 0
        return
    _sarvam_fail_streak += 1
    if _sarvam_fail_streak >= 3:
        _sarvam_down_until = time.monotonic() + SARVAM_DOWN_SECONDS
        _sarvam_fail_streak = 0
        logger.warning("Sarvam translate unavailable; using the backup engine for %.0fs", SARVAM_DOWN_SECONDS)


async def _sarvam_post(path: str, body: dict) -> dict:
    global _sarvam_down_until
    headers = {"api-subscription-key": (settings.SARVAM_API_KEY or "").strip(), "Content-Type": "application/json"}
    url = f"{settings.SARVAM_BASE_URL.rstrip('/')}{path}"
    last: Optional[SarvamError] = None
    for attempt in range(2):
        await _rate_wait()
        try:
            r = await _client().post(url, headers=headers, json=body)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = SarvamError(f"network: {type(exc).__name__}", transient=True)
        else:
            if r.status_code == 200:
                _note_sarvam(True)
                return r.json()
            msg = r.text[:200]
            if r.status_code in (429, 500, 502, 503, 504):
                last = SarvamError(f"http {r.status_code}", transient=True, status=r.status_code)
            elif r.status_code in (401, 402, 403):
                _sarvam_down_until = time.monotonic() + SARVAM_ACCOUNT_DOWN_SECONDS
                logger.warning("Sarvam rejected the account (http %s: no credits left or key not accepted); "
                               "translation uses the backup engine for %.0fs", r.status_code, SARVAM_ACCOUNT_DOWN_SECONDS)
                raise SarvamError(f"http {r.status_code}: {msg}", transient=False, status=r.status_code)
            else:
                _note_sarvam(True)  # a 4xx is our request's problem, not an outage
                raise SarvamError(f"http {r.status_code}: {msg}", transient=False, status=r.status_code)
        if attempt == 0:
            await asyncio.sleep(0.4 + random.random() * 0.5)
    _note_sarvam(False)
    assert last is not None
    raise last


async def _sarvam_lid(text: str) -> Optional[tuple[str, str]]:
    if not sarvam_available():
        return None
    try:
        data = await _sarvam_post("/text-lid", {"input": text[:900]})
    except SarvamError:
        return None
    code = L.normalize_language(data.get("language_code"))
    return (code, data.get("script_code") or "") if code else None


def _sarvam_model_for(source: str, target: str, mode: str, *, romanized: bool = False) -> Optional[str]:
    """Pick the Sarvam model that can do this pair, or None."""
    sl, tl = L.get_language(source), L.get_language(target)
    if not (sl and tl and sl.supports_translation and tl.supports_translation):
        return None
    if mode != "formal" or romanized:
        return "mayura:v1" if (sl.mayura and tl.mayura) else None
    primary = settings.SARVAM_TRANSLATE_MODEL
    if primary == "mayura:v1" and not (sl.mayura and tl.mayura):
        return "sarvam-translate:v1"
    return primary


async def _sarvam_translate_chunk(text: str, source: str, target: str, model: str, mode: str = "formal") -> str:
    body = {
        "input": text,
        "source_language_code": L.sarvam_code(source),
        "target_language_code": L.sarvam_code(target),
        "model": model,
        "mode": mode,
        "numerals_format": "international",
    }
    data = await _sarvam_post("/translate", body)
    out = (data.get("translated_text") or "").strip("\n")
    if not out.strip():
        raise SarvamError("empty translation", transient=True)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Gemini fallback (through the shared gateway)
# ─────────────────────────────────────────────────────────────────────────────

_GEMINI_SYSTEM = (
    "You are a professional legal translator for Indian courts and advocates. Translate faithfully and completely. "
    "Do not add, omit, explain or soften anything. Output only the translation.\n"
    "Rules:\n"
    "1. Keep every number, date, amount, section number, case number, FIR number and survey number exactly as written, "
    "using ordinary digits 0-9 (never spell numbers out and never switch to other digit scripts).\n"
    "2. Tokens such as ⟦1⟧ ⟦2⟧ stand for protected terms: copy each one unchanged, exactly once, in the right place.\n"
    "3. Keep line breaks, bullet and numbering markers exactly as in the input.\n"
    "4. Write people's and place names in the target script (transliterate), consistently.\n"
    "5. Use the standard legal register of the target language. Write only in the target language's own script, "
    "except Latin acronyms and identifiers that are already in the input.\n"
    "6. Do not wrap the answer in quotes or code fences."
)


def language_instruction(code: Optional[str]) -> str:
    """'Marathi (मराठी, Devanagari script)': for prompts that must reply in a language."""
    lang = L.get_language(code)
    if not lang:
        return "English"
    if lang.code == "en":
        return "English"
    return f"{lang.name} ({lang.native_name}, {lang.script} script)"


async def _gemini_translate_chunk(
    text: str,
    source: str,
    target: str,
    *,
    terms: list[GlossaryTerm],
    masks: Optional[list[_Mask]] = None,
    strict_reasons: Optional[list[str]] = None,
    context: Optional[str] = None,
) -> tuple[str, str]:
    lines = [f"Translate from {language_instruction(source)} to {language_instruction(target)}."]
    if masks:
        lines.append(
            "Each ⟦n⟧ token replaces a protected term. Write the token itself in its place (never the term, and never both): "
            + "; ".join(f"{m.token} = {m.source}" for m in masks)
        )
    elif terms:
        lines.append("Legal glossary (use exactly this rendering): " + "; ".join(glossary_lines(terms, target)))
    if context:
        lines.append("Case names that may appear (keep the same person recognisable, transliterate only): " + context)
    if strict_reasons:
        lines.append("A previous translation failed these checks, so be exact this time: " + " ".join(strict_reasons))
    prompt = "\n".join(lines) + "\n\nTEXT:\n" + text
    res = await generate_text("translate", prompt=prompt, system=_GEMINI_SYSTEM, temperature=0.0 if strict_reasons else 0.1)
    if not res.ok or not (res.data or "").strip():
        raise TranslationUnavailable(res.error or "gemini failed")
    out = res.data.strip("\n")
    out = re.sub(r"^```[a-z]*\n|\n```$", "", out.strip())
    return out, (res.model if str(res.model or "").startswith("local:") else f"gemini:{res.model}")


# ─────────────────────────────────────────────────────────────────────────────
# Dedicated on-device translation model (optional: LOCAL_TRANSLATE_MODEL)
# ─────────────────────────────────────────────────────────────────────────────


async def _local_translate_chunk(text: str, source: str, target: str) -> str:
    """Sarvam-Translate (open weights) on this computer. It is trained to translate to and from English, so two
    Indian languages go through English. Prompt format from the model card: "Translate the text below to <Language>."."""
    from providers import local_ai

    model = local_ai.LOCAL_PREFIX + settings.LOCAL_TRANSLATE_MODEL.strip()

    async def one(body: str, tgt: str) -> str:
        messages = [{"role": "system", "content": f"Translate the text below to {L.english_name(tgt)}."}, {"role": "user", "content": body}]
        async with local_ai.semaphore("llm"):
            raw = await asyncio.wait_for(
                local_ai.chat(model=model, messages=messages, temperature=0.0, max_tokens=min(4096, 64 + len(body) * 4)),
                timeout=float(settings.LOCAL_TIMEOUT_SECONDS),
            )
        out = re.sub(r"^```[a-z]*\n|\n```$", "", (raw or "").strip())
        if not out:
            raise ValueError("empty translation")
        return out

    if source != "en" and target != "en":
        return await one(await one(text, "en"), target)
    return await one(text, target)


# ─────────────────────────────────────────────────────────────────────────────
# Live translation of one text
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class _Chunk:
    line_idx: list[int]  # indexes into the line list (non-blank lines only)
    masked: str
    masks: list[_Mask]
    plain: str  # same chunk without masking (used when a token is lost)


def _build_chunks(lines: list[_Line], target: str, limit: int) -> tuple[list[_Chunk], dict[int, list[str]]]:
    counter = [0]
    chunks: list[_Chunk] = []
    cur_idx: list[int] = []
    cur_masked: list[str] = []
    cur_plain: list[str] = []
    cur_masks: list[_Mask] = []
    cur_len = 0
    split_pieces: dict[int, list[str]] = {}

    def flush() -> None:
        nonlocal cur_idx, cur_masked, cur_plain, cur_masks, cur_len
        if cur_idx:
            chunks.append(_Chunk(cur_idx, "\n".join(cur_masked), cur_masks, "\n".join(cur_plain)))
        cur_idx, cur_masked, cur_plain, cur_masks, cur_len = [], [], [], [], 0

    for i, ln in enumerate(lines):
        if ln.blank:
            continue
        pieces = [ln.body] if len(ln.body) <= limit else _split_long(ln.body, limit)
        if len(pieces) > 1:
            split_pieces[i] = pieces
            flush()
            for pi, piece in enumerate(pieces):
                masked, masks = _mask_body(piece, target, counter)
                chunks.append(_Chunk([i], masked, masks, piece))
            continue
        masked, masks = _mask_body(ln.body, target, counter)
        if cur_idx and cur_len + len(masked) + 1 > limit:
            flush()
        cur_idx.append(i)
        cur_masked.append(masked)
        cur_plain.append(ln.body)
        cur_masks.extend(masks)
        cur_len += len(masked) + 1
    flush()
    return chunks, split_pieces


async def _translate_chunk(
    chunk: _Chunk, source: str, target: str, *, mode: str, romanized: bool, glossary_context: Optional[str], sem: asyncio.Semaphore
) -> tuple[str, str, list[str]]:
    """Translate one chunk. Returns (text with tokens restored, engine label, remaining problems).

    Engine order: Sarvam (masked) then Gemini (masked, then a strict retry). Romanised Indian-language input
    ("kal sunwai hai") goes Gemini first, because Sarvam's code-mixed model is unreliable on it.
    """
    n_lines = chunk.plain.count("\n") + 1
    terms = list({s.term.key: s.term for s in find_protected_spans(chunk.plain) if s.term}.values())
    best: list[tuple[str, list[str], str]] = []  # (text, problems, engine)

    def check(text_out: str) -> list[str]:
        problems = verify_translation(chunk.plain, text_out, source, target)
        if n_lines > 1 and text_out.count("\n") + 1 != n_lines:
            problems.append("Line breaks were not preserved.")
        return problems

    async def run_sarvam() -> Optional[tuple[str, str]]:
        model = _sarvam_model_for(source, target, mode, romanized=romanized) if sarvam_available() else None
        if not model:
            return None
        attempts: list[tuple[str, list[_Mask]]] = [(chunk.masked, chunk.masks)]
        if chunk.masks and not terms:
            # identifiers only: an unmasked retry is cheap and verified. With legal terms present it is pointless
            # (Sarvam rewrites "BNS" as "IPC"), so the backup engine takes over instead.
            attempts.append((chunk.plain, []))
        for masked_in, masks in attempts:
            try:
                raw = await _sarvam_translate_chunk(masked_in, source, target, model, mode)
            except SarvamError as exc:
                logger.info("sarvam translate failed (%s) model=%s", exc, model)
                return None  # outage, throttle or a pair the model rejects
            if masks and not _tokens_intact(masked_in, raw):
                logger.info("sarvam dropped a protected token")
                continue
            return _unmask(raw, masks), f"sarvam:{model}"
        return None

    async def run_local_translate() -> Optional[tuple[str, str]]:
        if not settings.has_local_translate:
            return None
        from providers import local_ai

        attempts: list[tuple[str, list[_Mask]]] = [(chunk.masked, chunk.masks)]
        if chunk.masks:
            attempts.append((chunk.plain, []))
        for masked_in, masks in attempts:
            try:
                raw = await _local_translate_chunk(masked_in, source, target)
            except (local_ai.LocalUnavailable, asyncio.TimeoutError, ValueError) as exc:
                logger.info("on-device translation failed: %s", str(exc)[:200])
                return None
            if masks and not _tokens_intact(masked_in, raw):
                logger.info("on-device translation dropped a protected token")
                continue
            return _unmask(raw, masks), f"local:{settings.LOCAL_TRANSLATE_MODEL.strip()}"
        return None

    async def run_gemini() -> Optional[tuple[str, str]]:
        if not ai_live():
            return None
        reasons: Optional[list[str]] = best[-1][1] if best else None
        last: Optional[tuple[str, str]] = None
        for _ in range(2):
            try:
                raw, engine = await _gemini_translate_chunk(
                    chunk.masked, source, target, terms=terms, masks=chunk.masks, strict_reasons=reasons, context=glossary_context
                )
                if chunk.masks and not _tokens_intact(chunk.masked, raw):
                    reasons = (reasons or []) + ["Copy every ⟦n⟧ token unchanged, exactly once."]
                    raw, engine = await _gemini_translate_chunk(
                        chunk.plain, source, target, terms=terms, strict_reasons=reasons, context=glossary_context
                    )
                    restored = raw
                else:
                    restored = _unmask(raw, chunk.masks)
            except TranslationUnavailable as exc:
                logger.info("gemini translate failed: %s", exc.detail)
                break
            problems = check(restored)
            if not problems:
                return restored, engine
            best.append((restored, problems, engine))
            last = (restored, engine)
            reasons = problems
        return None

    async with sem:
        # Cloud Sarvam, then the dedicated on-device translator, then the general model (cloud or on-device).
        # Romanised input goes to the general model first: the dedicated translators are unreliable on it.
        order = (run_gemini, run_sarvam, run_local_translate) if (romanized and ai_live()) else (run_sarvam, run_local_translate, run_gemini)
        for runner in order:
            got = await runner()
            if got is None:
                continue
            text_out, engine = got
            problems = check(text_out)
            if not problems:
                return text_out, engine, []
            best.append((text_out, problems, engine))

    if best:
        text_out, problems, engine = min(best, key=lambda b: len(b[1]))
        return text_out, engine, problems
    raise TranslationUnavailable("no engine produced a translation")


async def _translate_live(
    text: str, source: str, target: str, *, mode: str, romanized: bool, glossary_context: Optional[str]
) -> TranslationOutcome:
    lines = _split_lines(text)
    use_mayura = _sarvam_model_for(source, target, mode, romanized=romanized) == "mayura:v1" and sarvam_available()
    limit = SARVAM_TRANSLATE_LIMIT["mayura:v1" if use_mayura else "sarvam-translate:v1"]
    chunks, split_pieces = _build_chunks(lines, target, limit)
    if not chunks:
        return TranslationOutcome(text, source, target, "identity", changed=False)

    sem = asyncio.Semaphore(4)
    results = await asyncio.gather(
        *[_translate_chunk(c, source, target, mode=mode, romanized=romanized, glossary_context=glossary_context, sem=sem) for c in chunks],
        return_exceptions=True,
    )
    engines: list[str] = []
    problems_all: list[str] = []
    translated_lines: dict[int, str] = {}
    pieces_by_line: dict[int, list[str]] = {}
    failed = 0
    for chunk, res in zip(chunks, results):
        if isinstance(res, Exception):
            failed += 1
            continue
        out, engine, problems = res
        if engine not in engines:
            engines.append(engine)
        problems_all.extend(p for p in problems if p not in problems_all)
        if len(chunk.line_idx) == 1 and chunk.line_idx[0] in split_pieces:
            pieces_by_line.setdefault(chunk.line_idx[0], []).append(out.replace("\n", " "))
        else:
            parts = out.split("\n")
            if len(parts) == len(chunk.line_idx):
                for i, part in zip(chunk.line_idx, parts):
                    translated_lines[i] = part
            else:  # structure lost: fall back to translating each line on its own
                translated_lines.update(
                    await _translate_lines_individually(lines, chunk.line_idx, source, target, mode, romanized, glossary_context, sem)
                )
                if "Line breaks were not preserved." not in problems_all:
                    problems_all.append("Line breaks were re-aligned.")
    if failed:
        raise TranslationUnavailable(f"{failed} of {len(chunks)} parts could not be translated")
    for i, pieces in pieces_by_line.items():
        translated_lines[i] = " ".join(pieces)

    out_lines: list[str] = []
    for i, ln in enumerate(lines):
        if ln.blank:
            out_lines.append("")
        else:
            out_lines.append(f"{ln.prefix}{translated_lines.get(i, ln.body)}")
    final = "\n".join(out_lines)
    review = bool(problems_all)
    return TranslationOutcome(final, source, target, "+".join(engines) or "unknown", needs_review=review, review_reasons=problems_all)


async def _translate_lines_individually(
    lines: list[_Line], idxs: list[int], source: str, target: str, mode: str, romanized: bool, glossary_context: Optional[str], sem: asyncio.Semaphore
) -> dict[int, str]:
    out: dict[int, str] = {}
    counter = [0]
    for i in idxs:
        masked, masks = _mask_body(lines[i].body, target, counter)
        chunk = _Chunk([i], masked, masks, lines[i].body)
        text_out, _, _ = await _translate_chunk(chunk, source, target, mode=mode, romanized=romanized, glossary_context=glossary_context, sem=sem)
        out[i] = text_out.replace("\n", " ")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Cache (content_translations)
# ─────────────────────────────────────────────────────────────────────────────


async def _cache_get_many(keys: list[tuple[str, str]], target: str, mode: str) -> dict[tuple[str, str], str]:
    """Look up (text_hash, source_lang) pairs. Uses its own short session, so the caller's transaction is never touched."""
    if not keys:
        return {}
    from sqlalchemy import func

    from database import async_session_factory
    from models import ContentTranslation as CT

    try:
        async with async_session_factory() as s:
            res = await s.execute(
                select(CT).where(
                    CT.text_hash.in_(list({h for h, _ in keys})),
                    CT.target_lang == target,
                    CT.mode == mode,
                    CT.engine_version == ENGINE_VERSION,
                )
            )
            wanted = set(keys)
            found = {(r.text_hash, r.source_lang): r for r in res.scalars().all() if (r.text_hash, r.source_lang) in wanted}
            if found:
                await s.execute(
                    update(CT).where(CT.id.in_([r.id for r in found.values()])).values(hits=CT.hits + 1, last_used_at=func.now())
                )
                await s.commit()
            return {k: r.translated_text for k, r in found.items()}
    except Exception as exc:  # a cache problem must never break translation
        logger.warning("translation cache read failed: %s", exc)
        return {}


async def _cache_put_many(rows: list[tuple[str, str, str, str, str]], target: str, mode: str) -> None:
    """rows = (text_hash, source_lang, engine, translated_text, '') ; verified translations only."""
    if not rows:
        return
    from database import async_session_factory
    from models import ContentTranslation as CT

    try:
        async with async_session_factory() as s:
            stmt = (
                pg_insert(CT)
                .values(
                    [
                        dict(
                            text_hash=h, source_lang=src, target_lang=target, mode=mode,
                            engine_version=ENGINE_VERSION, engine=engine[:60], translated_text=text,
                        )
                        for h, src, engine, text, _ in rows
                    ]
                )
                .on_conflict_do_nothing(index_elements=["text_hash", "source_lang", "target_lang", "mode", "engine_version"])
            )
            await s.execute(stmt)
            await s.commit()
    except Exception as exc:
        logger.warning("translation cache write failed: %s", exc)


async def _cache_get(h: str, source: str, target: str, mode: str) -> Optional[str]:
    return (await _cache_get_many([(h, source)], target, mode)).get((h, source))


async def _cache_put(h: str, source: str, target: str, mode: str, engine: str, translated: str) -> None:
    await _cache_put_many([(h, source, engine, translated, "")], target, mode)


# ─────────────────────────────────────────────────────────────────────────────
# Demo Mode translator (fixtures + clearly marked preview)
# ─────────────────────────────────────────────────────────────────────────────

_fixtures: Optional[dict] = None


def _load_fixtures() -> dict:
    global _fixtures
    if _fixtures is None:
        try:
            _fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8")).get("entries", {})
        except Exception:
            _fixtures = {}
    return _fixtures


def reload_fixtures() -> None:
    global _fixtures
    _fixtures = None


def fixture_lookup(text: str, target: str) -> Optional[str]:
    entry = _load_fixtures().get(text_hash(text))
    if not entry:
        return None
    if entry.get("src") == target:
        return normalize_source(text)
    return (entry.get("t") or {}).get(target)


def demo_translate(text: str, source: str, target: str) -> TranslationOutcome:
    """Deterministic Demo Mode translation: an exact fixture match, else the text plus a preview marker."""
    hit = fixture_lookup(text, target)
    if hit is not None:
        return TranslationOutcome(hit, source, target, "demo:fixture")
    body = normalize_source(text)
    # paragraph-level matches (fixtures also hold paragraphs of long handover and update texts)
    paras = body.split("\n\n")
    if len(paras) > 1:
        out, hits = [], 0
        for p in paras:
            h = fixture_lookup(p, target)
            hits += h is not None
            out.append(h if h is not None else p)
        if hits == len(paras):
            return TranslationOutcome("\n\n".join(out), source, target, "demo:fixture")
    sep = "\n\n" if "\n" in body else " "
    return TranslationOutcome(f"{body}{sep}{PREVIEW_MARKER}", source, target, "demo:preview", preview=True)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────


async def _prepare(body: str, target: str, source_language: Optional[str]) -> tuple[str, bool, Optional[TranslationOutcome]]:
    """Resolve the source language. Returns (source, romanized, early_outcome) - early when no engine call is needed."""
    source = L.normalize_language(source_language)
    detected: Optional[Detected] = None
    if not source:
        detected = await detect_language(body, allow_remote=translation_is_live())
        source = detected.code
    romanized = bool(detected.romanized) if detected else False
    if source == target and not romanized:
        return source, romanized, TranslationOutcome(body, source, target, "identity", changed=False)
    if not translation_is_live():
        return source, romanized, demo_translate(body, source, target)
    return source, romanized, None


async def _translate_uncached(
    body: str, source: str, target: str, *, mode: str, romanized: bool, glossary_names: Optional[Iterable[str]]
) -> TranslationOutcome:
    context = ", ".join(sorted({n for n in (glossary_names or []) if n}))[:400] or None
    try:
        outcome = await _translate_live(body, source, target, mode=mode, romanized=romanized, glossary_context=context)
    except TranslationUnavailable:
        raise
    except Exception as exc:  # unexpected: treat as unavailable, never leak internals
        logger.exception("translation failed")
        raise TranslationUnavailable(repr(exc)) from exc
    if outcome.needs_review:
        report_fail_open("translation.verify", "needs_review", "QUALITY", "; ".join(outcome.review_reasons)[:200])
    return outcome


async def translate_text(
    text: str,
    target_language: str,
    *,
    source_language: Optional[str] = None,
    session=None,
    mode: str = "formal",
    glossary_names: Optional[Iterable[str]] = None,
    use_cache: bool = True,
) -> TranslationOutcome:
    """Translate `text` into `target_language` (any registry language). See the module docstring.

    Raises TranslationUnavailable in live mode when no engine could translate. Never returns canned text there.
    The cache uses its own short database sessions (it never touches the caller's transaction); `session` is
    accepted for call-site compatibility and ignored. Pass `use_cache=False` outside the app (scripts).
    """
    target = L.normalize_language(target_language)
    if not target:
        raise ValueError(f"Unsupported target language: {target_language!r}")
    body = normalize_source(text)
    if not body:
        return TranslationOutcome(text or "", target, target, "identity", changed=False)
    source, romanized, early = await _prepare(body, target, source_language)
    if early is not None:
        return early
    h = text_hash(body)
    if use_cache:
        cached = await _cache_get(h, source, target, mode)
        if cached is not None:
            return TranslationOutcome(cached, source, target, "cache", cached=True)
    outcome = await _translate_uncached(body, source, target, mode=mode, romanized=romanized, glossary_names=glossary_names)
    if use_cache and not outcome.needs_review:
        await _cache_put(h, source, target, mode, outcome.engine, outcome.text)
    return outcome


async def translate_texts(
    texts: list[str],
    target_language: str,
    *,
    source_language: Optional[str] = None,
    session=None,
    mode: str = "formal",
    glossary_names: Optional[Iterable[str]] = None,
    concurrency: int = 4,
    use_cache: bool = True,
) -> list[TranslationOutcome]:
    """Translate several texts at once (duplicates are translated once, order is preserved).

    Phases: detect languages (concurrent) -> one cache lookup -> engine calls (short single-line texts share
    one call, each verified on its own; the rest run concurrently) -> one cache write.
    """
    target = L.normalize_language(target_language)
    if not target:
        raise ValueError(f"Unsupported target language: {target_language!r}")
    bodies = [normalize_source(t) for t in texts]
    unique = list(dict.fromkeys(b for b in bodies if b))
    sem = asyncio.Semaphore(concurrency)

    async def prep(b: str):
        async with sem:
            return await _prepare(b, target, source_language)

    prepared = dict(zip(unique, await asyncio.gather(*[prep(b) for b in unique])))
    results: dict[str, TranslationOutcome] = {}
    todo: list[str] = []
    pending = [b for b in unique if prepared[b][2] is None]
    for b in unique:
        if prepared[b][2] is not None:
            results[b] = prepared[b][2]
    cached = await _cache_get_many([(text_hash(b), prepared[b][0]) for b in pending], target, mode) if use_cache else {}
    for b in pending:
        hit = cached.get((text_hash(b), prepared[b][0]))
        if hit is not None:
            results[b] = TranslationOutcome(hit, prepared[b][0], target, "cache", cached=True)
        else:
            todo.append(b)

    async def run(b: str) -> TranslationOutcome:
        source, romanized, _ = prepared[b]
        async with sem:
            return await _translate_uncached(b, source, target, mode=mode, romanized=romanized, glossary_names=glossary_names)

    async def run_batch(source: str, items: list[str]) -> dict[str, TranslationOutcome]:
        """Several short single-line texts in ONE engine call (newline-joined), then verified one by one.
        Anything that does not come back clean is left for an individual retry."""
        async with sem:
            joined = await _translate_uncached("\n".join(items), source, target, mode=mode, romanized=False, glossary_names=glossary_names)
        parts = joined.text.split("\n")
        if len(parts) != len(items):
            return {}
        got: dict[str, TranslationOutcome] = {}
        for item, part in zip(items, parts):
            if part.strip() and not verify_translation(item, part, source, target):
                got[item] = TranslationOutcome(part.strip(), source, target, joined.engine)
        return got

    singles: list[str] = []
    groups: dict[str, list[str]] = {}
    for b in todo:
        source, romanized, _ = prepared[b]
        if "\n" not in b and len(b) <= BATCH_ITEM_MAX and not romanized:
            groups.setdefault(source, []).append(b)
        else:
            singles.append(b)
    batches: list[tuple[str, list[str]]] = []
    for source, items in groups.items():
        cur: list[str] = []
        size = 0
        for it in items:
            if cur and (size + len(it) + 1 > BATCH_CHARS or len(cur) >= BATCH_ITEMS):
                batches.append((source, cur))
                cur, size = [], 0
            cur.append(it)
            size += len(it) + 1
        if cur:
            batches.append((source, cur))
    results_batch: dict[str, TranslationOutcome] = {}
    real_batches = []
    for source, items in batches:
        if len(items) == 1:
            singles.append(items[0])
        else:
            real_batches.append((source, items))
    if real_batches:
        for r in await asyncio.gather(*[run_batch(s, i) for s, i in real_batches], return_exceptions=True):
            if isinstance(r, BaseException):
                raise r
            results_batch.update(r)
    for _, items in real_batches:
        singles.extend(i for i in items if i not in results_batch)
    to_cache: list[tuple[str, str, str, str, str]] = []
    for b, o in results_batch.items():
        results[b] = o
        to_cache.append((text_hash(b), prepared[b][0], o.engine, o.text, ""))

    done = await asyncio.gather(*[run(b) for b in singles], return_exceptions=True)
    for b, d in zip(singles, done):
        if isinstance(d, BaseException):
            raise d
        results[b] = d
        if not d.needs_review:
            to_cache.append((text_hash(b), prepared[b][0], d.engine, d.text, ""))
    if use_cache:
        await _cache_put_many(to_cache, target, mode)
    out: list[TranslationOutcome] = []
    for t, b in zip(texts, bodies):
        out.append(results[b] if b else TranslationOutcome(t or "", target, target, "identity", changed=False))
    return out


BATCH_ITEM_MAX = 400   # longest single-line text that may share an engine call with others
BATCH_CHARS = 1500     # characters per batched engine call (Sarvam's limit is 2000)
BATCH_ITEMS = 24

# Keys whose values are identifiers, enums or provenance, never prose to translate.
_SKIP_KEYS = {
    "id", "case_id", "brief_id", "consultation_id", "source_segment_id", "source_basis", "source_type", "category", "status",
    "confidence", "priority", "verification_status", "ai_label", "language", "speaker", "event_date", "start_time", "end_time",
    "created_at", "updated_at", "hearing_date", "next_hearing_date", "due_date", "doc_type", "entity_type", "role",
}
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")
_UUID_RE = re.compile(r"^[0-9a-fA-F-]{32,36}$")


def _translatable_string(key: Optional[str], value: str) -> bool:
    if key in _SKIP_KEYS or not value.strip():
        return False
    v = value.strip()
    if _ISO_DATE_RE.match(v) or _UUID_RE.match(v):
        return False
    if not re.search(r"[^\W\d_]", v):  # no letters at all (numbers, symbols)
        return False
    return True


def _paragraphs(value: str) -> list[str]:
    """A long text is translated paragraph by paragraph: smaller calls, shared cache, mixed languages handled."""
    parts = [p for p in re.split(r"\n\s*\n", value) if p.strip()]
    return parts if len(parts) > 1 else [value]


def _collect_strings(obj: Any, key: Optional[str], out: list[str]) -> None:
    if isinstance(obj, str):
        if _translatable_string(key, obj):
            out.extend(_paragraphs(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _collect_strings(v, k, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_strings(v, key, out)


def _apply_strings(obj: Any, key: Optional[str], mapping: dict[str, str]) -> Any:
    if isinstance(obj, str):
        if not _translatable_string(key, obj):
            return obj
        parts = _paragraphs(obj)
        if len(parts) > 1:
            return "\n\n".join(mapping.get(normalize_source(p), p) for p in parts)
        return mapping.get(normalize_source(obj), obj)
    if isinstance(obj, dict):
        return {k: _apply_strings(v, k, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_apply_strings(v, key, mapping) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_apply_strings(v, key, mapping) for v in obj)
    return obj


@dataclass
class StructureMeta:
    source_language: str
    target_language: str
    needs_review: bool = False
    preview: bool = False
    engines: list[str] = field(default_factory=list)
    count: int = 0


async def translate_structure(
    obj: Any,
    target_language: str,
    *,
    source_language: Optional[str] = None,
    session=None,
    glossary_names: Optional[Iterable[str]] = None,
    use_cache: bool = True,
) -> tuple[Any, StructureMeta]:
    """Translate every prose string in a JSON-like structure, keeping keys, ids, enums and dates as they are."""
    target = L.require_language(target_language, field="target language")
    strings: list[str] = []
    _collect_strings(obj, None, strings)
    unique = list(dict.fromkeys(normalize_source(s) for s in strings))
    meta = StructureMeta(source_language=L.normalize_language(source_language) or "", target_language=target, count=len(unique))
    if not unique:
        return obj, meta
    outcomes = await translate_texts(unique, target, source_language=source_language, glossary_names=glossary_names, use_cache=use_cache)
    mapping = {u: o.text for u, o in zip(unique, outcomes)}
    for o in outcomes:
        meta.needs_review = meta.needs_review or o.needs_review
        meta.preview = meta.preview or o.preview
        if o.engine not in meta.engines:
            meta.engines.append(o.engine)
    langs = Counter(o.source_language for o in outcomes if o.changed)
    if not meta.source_language:
        meta.source_language = (langs.most_common(1)[0][0] if langs else outcomes[0].source_language)
    return _apply_strings(obj, None, mapping), meta
