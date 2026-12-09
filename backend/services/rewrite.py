"""
Selection editing: rewrite one selected passage of a long text.

One entry point, `rewrite_selection(...)`, behind POST /api/ai/rewrite. The advocate selects words in a
summary, draft, handover note or client update and picks a quick action (rephrase, formal, simpler,
shorter, longer, fix grammar, translate) or types / speaks a "Change this..." instruction.

Rules the code enforces, whatever the writer produces
  * Only the selected text is rewritten. Nothing else of the case is read, so another case's content can
    never appear in a suggestion. `before` / `after` are context for tone only.
  * Facts must not drift: numbers, dates, amounts, section numbers and case numbers in the suggestion are
    compared with the original and every difference comes back as a plain-language warning
    ("Changed a date: 14 May -> 15 May"). The advocate sees it before pressing Accept.
  * `translate` goes through the translation service (verified numbers, names and legal terms).
  * Live mode never substitutes canned text: a failure is an error the interface can show ("Try again").
  * Demo Mode uses deterministic rules (contractions, plain-English swaps, filler removal, "change X to Y",
    spoken replacement text) and translation fixtures, so the feature works with no keys.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, Field

from config import settings
from services import languages as L
from services import translation as T
from services.ai_gateway import LLMResult, ai_live, generate_json, report_fail_open

ACTIONS = ("rephrase", "formal", "simpler", "shorter", "longer", "fix_grammar", "translate", "custom")
MAX_SELECTION_CHARS = 12000
MAX_CONTEXT_CHARS = 1200

REWRITE_UNAVAILABLE = "Couldn't make that change right now. Try again."


class RewriteError(Exception):
    """A problem the interface can show as is."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class RewriteResult:
    replacement: str
    language: str
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    preview: bool = False  # Demo Mode could not really do this change: `replacement` is the original, unchanged

    def to_dict(self) -> dict:
        d = {"replacement": self.replacement, "language": self.language}
        if self.preview:
            d["preview"] = True
        if self.notes:
            d["notes"] = self.notes
        if self.warnings:
            d["warnings"] = self.warnings
        return d


# ─────────────────────────────────────────────────────────────────────────────
# Fact-drift check (numbers, dates, identifiers)
# ─────────────────────────────────────────────────────────────────────────────

_MONTHS = (
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec"
).split()
_DATE_RE = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)?[\s\-/.]+(?:" + "|".join(_MONTHS) + r")[a-z]*\.?(?:[\s,\-/.]+\d{2,4})?\b"
    r"|\b(?:" + "|".join(_MONTHS) + r")[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b"
    r"|\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b",
    re.IGNORECASE,
)


def _dates_in(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", m.group(0)).strip() for m in _DATE_RE.finditer(T.ascii_digits(text))]


def _canon_date(s: str) -> str:
    return re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", s.lower()).replace(",", "").replace(".", "")


_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _number_diffs(src: str, out: str) -> tuple[list[str], list[str]]:
    """Numbers missing from `out` and numbers new in `out`, as written, in order of appearance."""
    s = [(m.group(0).rstrip(",").replace(",", ""), m.group(0).rstrip(",")) for m in _NUM_RE.finditer(src)]
    o = [(m.group(0).rstrip(",").replace(",", ""), m.group(0).rstrip(",")) for m in _NUM_RE.finditer(out)]

    def missing(a: list[tuple[str, str]], b: list[tuple[str, str]]) -> list[str]:
        have = Counter(v for v, _ in b)
        gone = []
        for v, raw in a:
            if have[v] > 0:
                have[v] -= 1
            else:
                gone.append(raw)
        return gone

    return missing(s, o), missing(o, s)


def fact_drift_warnings(original: str, replacement: str, *, translated: bool = False) -> list[str]:
    """Plain-language differences in case numbers, dates and numbers between two versions of a passage.

    After a translation the month names differ by language, so dates are compared as numbers only.
    """
    warnings: list[str] = []
    src, out = T.ascii_digits(original), T.ascii_digits(replacement)

    # 1. identifiers (case / FIR / sale-deed numbers)
    s_ids, o_ids = T.identifier_tokens(src), T.identifier_tokens(out)
    gone = [i for i in dict.fromkeys(s_ids) if i not in o_ids]
    new = [i for i in dict.fromkeys(o_ids) if i not in s_ids]
    if gone and new:
        warnings.append(f"Changed a case number: {gone[0]} → {new[0]}")
    elif gone:
        warnings.append(f"A case number was removed: {gone[0]}")
    elif new:
        warnings.append(f"A new case number appeared: {new[0]}")

    # 2. dates (written in the same language as the original, so they can be compared as written)
    if not translated:
        s_dates, o_dates = _dates_in(src), _dates_in(out)
        s_set, o_set = {_canon_date(d) for d in s_dates}, {_canon_date(d) for d in o_dates}
        gone_d = [d for d in s_dates if _canon_date(d) not in o_set]
        new_d = [d for d in o_dates if _canon_date(d) not in s_set]
        if gone_d and new_d:
            warnings.append(f"Changed a date: {gone_d[0]} → {new_d[0]}")
        elif gone_d:
            warnings.append(f"A date was removed: {gone_d[0]}")
        elif new_d:
            warnings.append(f"A new date appeared: {new_d[0]}")

    # 3. other numbers (amounts, sections, counts), ignoring digits already reported as a date or identifier
    def _strip(text: str) -> str:
        for token in [*T.identifier_tokens(text), *([] if translated else _dates_in(text))]:
            text = text.replace(token, " ")
        return text

    lost, added = _number_diffs(_strip(src), _strip(out))
    for old, new_ in zip(lost, added):
        warnings.append(f"Changed a number: {old} → {new_}")
    for old in lost[len(added):]:
        warnings.append(f"A number was removed: {old}")
    for new_ in added[len(lost):]:
        warnings.append(f"A new number appeared: {new_}")
    return warnings


# ─────────────────────────────────────────────────────────────────────────────
# Span fit: the suggestion must be a drop-in for exactly the selected characters
# ─────────────────────────────────────────────────────────────────────────────
#
# The interface replaces the selected span with `replacement`. A writer that answers with the whole sentence
# ("The tenant has not paid the rent for three months.") for a selection of three words ("has not paid") would
# print the neighbouring words twice. Whatever writes the suggestion, these checks run on it:
#   * words of `before` / `after` repeated at the seam are cut off;
#   * a longer chunk of the surrounding text found inside the suggestion triggers one stricter retry (live) and
#     then a warning;
#   * leading and trailing spaces and line breaks are those of the selection;
#   * a selection that starts mid-sentence keeps a lowercase start, and one that stops mid-sentence gets no full stop.

_TOKEN_RE = re.compile(r"[^\s.,;:!?()\[\]{}\"“”‘’'`।॥\-–—/\\|…•*#<>=+_]+")
_SENTENCE_END = ".!?।॥"
_STRIP_STOPS = ".।॥"  # full stops that are removed when the sentence carries on after the selection
_ECHO_CHUNK = 4  # this many consecutive words copied from outside the selection is "a meaningful chunk"
_TOO_LONG = "#too-long"
_ABBREVIATIONS = {
    "no", "nos", "rs", "sec", "secs", "dr", "mr", "mrs", "ms", "adv", "vs", "smt", "shri", "ltd", "pvt", "etc", "st", "art",
    "ex", "ors", "anr", "viz", "cr", "pc", "w", "o", "s", "u", "dt", "ch", "cl", "para", "r",
}
_FUNCTION_WORDS = {
    "the", "a", "an", "he", "she", "it", "they", "we", "you", "this", "that", "these", "those", "his", "her", "their", "our",
    "my", "your", "there", "however", "therefore", "also", "and", "but", "or", "so", "then", "thus", "hence", "if", "when",
    "while", "because", "although", "as", "at", "by", "for", "from", "in", "of", "on", "to", "with", "who", "which", "what",
    "has", "have", "had", "is", "are", "was", "were", "will", "shall", "would", "should", "can", "could", "may", "must",
    "not", "no", "all", "any", "each", "some", "such", "after", "before", "since", "under", "upon", "being", "been",
}


def _toks(text: str) -> list[tuple[str, int, int]]:
    """Words (case-folded) with their character positions. Punctuation separates words; scripts are not special-cased."""
    return [(m.group(0).casefold(), m.start(), m.end()) for m in _TOKEN_RE.finditer(text or "")]


def _starts_sentence(before: str) -> Optional[bool]:
    """True when the selection begins a sentence or list item, False when it begins mid-sentence, None when unknown."""
    if not (before or "").strip():
        return None
    b = before.rstrip(" \t")
    if not b or b[-1] in "\r\n":
        return True
    if b[-1] in _SENTENCE_END or b[-1] in ":•":
        return True
    if re.search(r"(?:^|\n)\s*(?:[-*–—]|\d{1,3}[.)])$", b):
        return True
    return False


def _after_kind(after: str) -> str:
    """How the text after the selection carries on: none | newline | punct | continues | unknown."""
    a = (after or "").lstrip(" \t")
    if not a.strip():
        return "none"
    c = a[0]
    if c in "\r\n":
        return "newline"
    if c in _SENTENCE_END:
        return "punct"
    if c in ",;:)]}-–—" or c.isdigit() or (c.isalpha() and not c.isupper()):
        return "continues"  # lowercase Latin, or a script without capitals (a new sentence there follows a danda)
    return "unknown"


def _single_word_ok(word: str) -> bool:
    return not word.isdigit()


def _trim_echo(replacement: str, original: str, before: str, after: str) -> tuple[str, bool]:
    """Cut words of `before` / `after` that the suggestion repeats at its two ends. Returns (text, changed).

    Only words the original selection did not already repeat are cut, and at least one word is always left.
    """
    rep = replacement
    orig = [t[0] for t in _toks(original)]
    bw = [t[0] for t in _toks(before)]
    aw = [t[0] for t in _toks(after)]
    changed = False

    rt = _toks(rep)
    for k in range(min(len(rt) - 1, len(bw), 80), 0, -1):
        words = [t[0] for t in rt[:k]]
        if words == bw[-k:] and orig[:k] != words and (k >= 2 or _single_word_ok(words[0])):
            rep, changed = rep[rt[k][1]:], True
            break

    rt = _toks(rep)
    for k in range(min(len(rt) - 1, len(aw), 80), 0, -1):
        words = [t[0] for t in rt[-k:]]
        if words == aw[:k] and orig[-k:] != words and (k >= 2 or _single_word_ok(words[0])):
            rep, changed = rep[: rt[-k - 1][2]], True
            break
    return (rep.strip() if changed else replacement), changed


def _echoed_chunks(replacement: str, original: str, before: str, after: str) -> list[str]:
    """Runs of `_ECHO_CHUNK` words that the suggestion copied from the text around the selection (not from the selection)."""
    n = _ECHO_CHUNK
    rt = [t[0] for t in _toks(replacement)]
    ot = [t[0] for t in _toks(original)]
    bt = [t[0] for t in _toks(before)][-60:]
    at = [t[0] for t in _toks(after)][:60]

    def grams(words: list[str]) -> set[tuple[str, ...]]:
        return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}

    outside = grams(bt) | grams(at)
    own = grams(ot)
    seen: list[str] = []
    for g in (tuple(rt[i:i + n]) for i in range(len(rt) - n + 1)):
        if g in outside and g not in own:
            s = " ".join(g)
            if s not in seen:
                seen.append(s)
    return seen


def _span_problems(replacement: str, original: str, action: str, before: str, after: str) -> tuple[str, list[str]]:
    """Trim repeated edge words, then list what is still wrong: echoed chunks, or a reply far longer than the selection."""
    fixed, _ = _trim_echo(replacement, original, before, after)
    problems = _echoed_chunks(fixed, original, before, after)
    if action in ("rephrase", "formal", "simpler", "shorter", "fix_grammar"):
        if len(_toks(fixed)) > 2.5 * len(_toks(original)) + 4:
            problems.append(_TOO_LONG)
    return fixed, problems


def _problem_warning(problems: list[str]) -> Optional[str]:
    if not problems:
        return None
    if problems[0] != _TOO_LONG:
        return "The suggestion repeats some words from around your selection. Check it before accepting."
    return "The suggestion is much longer than your selection. Check it before accepting."


def _is_abbreviation_end(text: str) -> bool:
    last = (_toks(text) or [("", 0, 0)])[-1][0]
    return last in _ABBREVIATIONS or (len(last) == 1 and last.isalpha())


def _fix_first_letter(rep: str, original: str, before: str, after: str) -> str:
    """Mid-sentence selections keep a lowercase start; sentence starts keep a capital."""
    def first_letter(s: str) -> Optional[int]:
        i = re.match(r"[\W_]*", s).end()  # skip spaces, bullets, opening quotes
        return i if i < len(s) and s[i].isalpha() else None

    oi, i = first_letter(original), first_letter(rep)
    if oi is None or i is None:
        return rep
    first = original[oi]
    word = _TOKEN_RE.match(rep[i:])
    token = word.group(0) if word else rep[i]
    if first.islower() and rep[i].isupper() and _starts_sentence(before) is False:
        if token == "I" or token.startswith("I'") or token.startswith("I’") or (len(token) > 1 and token.isupper()):
            return rep
        if not (token[1:].islower() or len(token) == 1):
            return rep  # camel case / mixed (a name or an identifier)
        pool = f"{before} {original} {after}"
        lowered = token.lower()
        capital_in_context = re.search(rf"(?<!\w){re.escape(token)}(?!\w)", pool) is not None
        lower_in_context = re.search(rf"(?<!\w){re.escape(lowered)}(?!\w)", pool) is not None
        if lowered in _FUNCTION_WORDS or lower_in_context or not capital_in_context:
            return rep[:i] + rep[i].lower() + rep[i + 1:]
        return rep
    if first.isupper() and rep[i].islower() and _starts_sentence(before) is True:
        return rep[:i] + rep[i].upper() + rep[i + 1:]
    return rep


def _fit_to_span(replacement: str, original: str, before: str, after: str) -> str:
    """Make `replacement` sit in the place of `original`: same surrounding spaces, same start and end punctuation."""
    core = replacement.strip()
    if not core:
        return replacement
    lead = original[: len(original) - len(original.lstrip())]
    trail = original[len(original.rstrip()):]

    core = _fix_first_letter(core, original, before, after)

    orig_core = original.strip()
    orig_ends = bool(orig_core) and orig_core[-1] in _SENTENCE_END
    rep_ends = core[-1] in _SENTENCE_END
    kind = _after_kind(after)
    if not orig_ends and core[-1] in _STRIP_STOPS and kind in ("continues", "punct") and not core.endswith("..."):
        stripped = core[:-1].rstrip()
        if stripped and not _is_abbreviation_end(stripped):
            core = stripped
    elif orig_ends and not rep_ends and kind in ("none", "newline", "unknown") and (core[-1].isalnum() or core[-1] in ")\"'”’"):
        core += orig_core[-1]
    return f"{lead}{core}{trail}"


# ─────────────────────────────────────────────────────────────────────────────
# Live rewrite (Gemini through the shared gateway)
# ─────────────────────────────────────────────────────────────────────────────


class _RewriteOut(BaseModel):
    replacement: str
    notes: list[str] = Field(default_factory=list)


_SYSTEM = (
    "You edit ONE selected passage inside a longer document written by an Indian advocate. "
    "Your reply is pasted over exactly the selected characters and nothing else, so it must be a drop-in "
    "replacement for that span.\n"
    "Rules:\n"
    "1. Keep every fact exactly: names, numbers, dates, amounts, section and case numbers, FIR numbers, places. "
    "Never add a fact, a date or a name that is not in the selected passage or the instruction.\n"
    "2. Write in the same language and script as the selected passage unless the instruction asks for another language.\n"
    "3. Keep the structure: line breaks, bullets and numbering stay as they are unless asked otherwise.\n"
    "4. The text before and after the selection STAYS in the document. Use it only to get the grammar, tense, tone and "
    "names right. NEVER repeat, restate or continue any words from it. Do not complete the sentence, do not add the "
    "words that already follow the selection.\n"
    "5. Same kind of unit in, same kind of unit out: a few words stay a few words (a phrase, not a sentence), a clause "
    "stays a clause, a full sentence stays a full sentence, a list item stays one list item. The reply must read "
    "correctly when it is dropped between the text before and the text after.\n"
    "6. Copy the seam of the selection. If it starts in the middle of a sentence, start with a lowercase letter "
    "(unless the first word is a name, an acronym or 'I'). If it stops before the sentence ends, do not add a full stop "
    "or any closing punctuation that the selection did not have.\n"
    "7. Legal terms (vakalatnama, panchnama, 7/12 utara, stay order, FIR, BNS, IPC, CrPC, CPC) stay as they are.\n"
    "8. Do not explain, do not add quotes or code fences. In `notes` put at most two short, plain-language remarks "
    "for the advocate (for example something ambiguous you had to decide); otherwise leave it empty."
)

_ACTION_PROMPTS = {
    "rephrase": "Rephrase the selected passage in different words. Same meaning, same length, same register.",
    "formal": "Rewrite the selected passage in a formal, professional register suitable for court papers.",
    "simpler": "Rewrite the selected passage in simple, clear, plain language that a client can understand. Keep every fact.",
    "shorter": "Make the selected passage shorter by cutting words, not facts. Keep every number, date and name.",
    "longer": "Expand the selected passage a little with clearer connecting words and fuller sentences. Add no new facts.",
    "fix_grammar": "Fix spelling, grammar and punctuation only. Do not change wording or meaning otherwise.",
}

_SURFACE_HINT = {
    "client_update": "The text is a message to a client: warm, plain and respectful.",
    "handover": "The text is an instruction from a senior advocate to a junior advocate: direct and specific.",
    "legal_draft": "The text is part of a court document: formal and precise.",
    "legal_doc": "The text is part of a court document: formal and precise.",
    "consultation_summary": "The text is part of a consultation summary of a client meeting: neutral and factual.",
    "summary": "The text is part of a consultation summary of a client meeting: neutral and factual.",
}


def _seam_hints(before: str, after: str) -> list[str]:
    """Where the selection sits in its sentence, said plainly so the writer fits the seams."""
    hints: list[str] = []
    if _starts_sentence(before) is False:
        hints.append("The selection starts in the middle of a sentence: do not start with a capital letter (unless it is a name).")
    kind = _after_kind(after)
    if kind in ("continues", "punct"):
        hints.append("The selection stops before its sentence ends: do not add a full stop at the end.")
    if hints:
        hints.append("Your reply must fit between the text before and the text after without repeating either.")
    return hints


def _live_prompt(
    text: str,
    action: str,
    instruction: Optional[str],
    before: str,
    after: str,
    surface: Optional[str],
    target_language: Optional[str],
    strict: Optional[list[str]] = None,
) -> str:
    task = _ACTION_PROMPTS.get(action) or f"Follow this instruction from the advocate exactly: {instruction}"
    if action == "custom" and not instruction:
        task = "Improve the selected passage."
    parts = [task]
    if action != "custom" and instruction:
        parts.append(f"Extra instruction from the advocate: {instruction}")
    if surface and surface in _SURFACE_HINT:
        parts.append(_SURFACE_HINT[surface])
    if target_language:
        parts.append(f"Write the result in {T.language_instruction(target_language)}.")
    parts.extend(_seam_hints(before, after))
    if before:
        parts.append(f"TEXT BEFORE THE SELECTION (stays in the document; do not repeat it):\n{before[-MAX_CONTEXT_CHARS:]}")
    parts.append(f"SELECTED PASSAGE (your reply replaces exactly this):\n{text}")
    if after:
        parts.append(f"TEXT AFTER THE SELECTION (stays in the document; do not repeat it):\n{after[:MAX_CONTEXT_CHARS]}")
    if strict:
        quoted = "; ".join(f"“{s}”" for s in strict[:3])
        parts.append(
            "CORRECTION: your last reply did not fit the selection"
            + (f" (it repeated or ran into text outside it: {quoted})" if not strict[0].startswith("#") else " (it was far longer than the selection)")
            + ". Reply again with ONLY the words that replace the SELECTED PASSAGE: the same kind of unit, "
            "no words from the text before or after it, nothing added beyond the selection."
        )
    else:
        parts.append("Reply with only the words that replace the SELECTED PASSAGE.")
    return "\n\n".join(parts)


def _clean_output(raw: str) -> str:
    out = (raw or "").strip("\n")
    out = re.sub(r"^```[a-z]*\n|\n```$", "", out.strip())
    if len(out) > 1 and out[0] == out[-1] and out[0] in "\"'“”":
        out = out[1:-1]
    return out.strip()


async def _live_rewrite(text, action, instruction, before, after, surface, target_language, strict: Optional[list[str]] = None) -> tuple[str, list[str]]:
    prompt = _live_prompt(text, action, instruction, before, after, surface, target_language, strict)
    res: LLMResult[_RewriteOut] = await generate_json("rewrite", prompt=prompt, schema=_RewriteOut, system=_SYSTEM, max_output_tokens=4096)
    if not res.ok or res.data is None or not _clean_output(res.data.replacement):
        report_fail_open("rewrite", "gemini_failed", "QUALITY", res.error)
        raise RewriteError(REWRITE_UNAVAILABLE, status=503)
    return _clean_output(res.data.replacement), [n.strip() for n in res.data.notes if n and n.strip()][:2]


# ─────────────────────────────────────────────────────────────────────────────
# Demo Mode rewrite (deterministic)
# ─────────────────────────────────────────────────────────────────────────────

_CONTRACTIONS = {
    r"\bdon't\b": "do not", r"\bdoesn't\b": "does not", r"\bdidn't\b": "did not", r"\bcan't\b": "cannot", r"\bwon't\b": "will not",
    r"\bisn't\b": "is not", r"\baren't\b": "are not", r"\bwasn't\b": "was not", r"\bweren't\b": "were not", r"\bhasn't\b": "has not",
    r"\bhaven't\b": "have not", r"\bshouldn't\b": "should not", r"\bwouldn't\b": "would not", r"\bcouldn't\b": "could not",
    r"\bit's\b": "it is", r"\bthat's\b": "that is", r"\bI'm\b": "I am", r"\bwe're\b": "we are", r"\bthey're\b": "they are",
    r"\bI'll\b": "I shall", r"\bwe'll\b": "we shall", r"\bI've\b": "I have", r"\bwe've\b": "we have",
}
_CASUAL_TO_FORMAL = {
    r"\bok(?:ay)?\b": "acceptable", r"\basap\b": "at the earliest", r"\bget back to\b": "revert to", r"\bfind out\b": "ascertain",
    r"\bask for\b": "request", r"\btold\b": "informed", r"\bsaid\b": "stated", r"\bkids\b": "children",
    r"\blots of\b": "several", r"\ba lot of\b": "several", r"\bthanks\b": "thank you", r"\bgonna\b": "going to", r"\bwanna\b": "want to",
}
_LEGALESE_TO_PLAIN = {
    r"\bhereinafter\b": "later called", r"\baforesaid\b": "above-mentioned", r"\bpursuant to\b": "under", r"\bnotwithstanding\b": "despite",
    r"\bwhereas\b": "since", r"\bthereof\b": "of it", r"\bherein\b": "here", r"\bcommence(?:d|s)?\b": "start", r"\bterminate(?:d|s)?\b": "end",
    r"\bendeavour\b": "try", r"\bprior to\b": "before", r"\bsubsequent to\b": "after", r"\bin the event that\b": "if",
    r"\bin lieu of\b": "instead of", r"\bforthwith\b": "immediately", r"\bthe said\b": "the",
    r"\bascertain\b": "find out", r"\brevert to\b": "reply to",
}
_REPHRASE = {
    r"\bdirected\b": "ordered", r"\bstated\b": "said", r"\brequested\b": "asked", r"\bregarding\b": "about", r"\bpurchased\b": "bought",
    r"\bcommenced\b": "began", r"\bobtain\b": "get", r"\bmentioned\b": "noted", r"\bsubmitted\b": "filed", r"\bensure\b": "make sure",
    r"\bconfirm\b": "verify", r"\bnext hearing\b": "next date of hearing",
}
_FILLERS = [
    r"\bvery\b ?", r"\breally\b ?", r"\bjust\b ?", r"\bbasically\b,? ?", r"\bactually\b,? ?", r"\bkindly note that\b,? ?", r"\bplease note that\b,? ?",
    r"\bit is important to note that\b,? ?", r"\bas a matter of fact\b,? ?", r"\bin my opinion\b,? ?", r"\bquite\b ?",
]
_COMPRESS = {
    r"\bin order to\b": "to", r"\bdue to the fact that\b": "because", r"\bat this point in time\b": "now", r"\bat the present time\b": "now",
    r"\bin the event of\b": "if", r"\bwith regard to\b": "about", r"\bwith respect to\b": "about", r"\bfor the purpose of\b": "for",
    r"\bin spite of the fact that\b": "although", r"\bis able to\b": "can", r"\bprior to\b": "before", r"\ba number of\b": "several",
}
_TYPOS = {
    "teh": "the", "recieve": "receive", "adress": "address", "occured": "occurred", "seperate": "separate", "definately": "definitely",
    "untill": "until", "wich": "which", "thier": "their", "acomodation": "accommodation", "tommorow": "tomorrow", "begining": "beginning",
    "dont": "don't", "cant": "can't", "wont": "won't", "didnt": "didn't", "doesnt": "doesn't", "iam": "I am",
}


def _sub_all(text: str, table: dict[str, str]) -> str:
    for pat, repl in table.items():
        def keep_case(m, repl=repl):
            word = m.group(0)
            return repl[:1].upper() + repl[1:] if word[:1].isupper() else repl
        text = re.sub(pat, keep_case, text, flags=re.IGNORECASE)
    return text


def _is_latin(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isascii() for c in letters) / len(letters) > 0.8


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([,.;:!?])(?=[A-Za-z])", r"\1 ", text)
    return text.strip()


def _fix_grammar(text: str) -> str:
    out = text
    for typo, fix in _TYPOS.items():
        out = re.sub(rf"\b{typo}\b", fix, out, flags=re.IGNORECASE)
    out = re.sub(r"\bi\b(?!['’])", "I", out)
    out = _tidy(out)
    out = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
    if out and out[-1].isalnum() and "\n" not in out:
        out += "."
    return out


def _spoken_date(text: str) -> Optional[str]:
    """A date typed or spoken in an instruction ("15 May", "15 May 2027", "May 15")."""
    m = _DATE_RE.search(T.ascii_digits(text))
    return m.group(0) if m else None


_REPLACE_WITH = re.compile(
    r"^\s*(?:(?:replace|change|make)\s+(?:the\s+)?(?:selected\s+)?(?:text|selection|this)\s+(?:with|to|into)\s*[:,\-]?\s*"
    r"|replace\s+with\s*[:,\-]?\s*|(?:say|write|type)\s*[:,\-]\s*)(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_CHANGE_X_TO_Y = re.compile(r"^\s*(?:change|replace|swap)\s+[\"“'‘]?(.+?)[\"”'’]?\s+(?:to|with|by|into)\s+[\"“'‘]?(.+?)[\"”'’]?\s*\.?\s*$", re.IGNORECASE | re.DOTALL)
_REMOVE_X = re.compile(r"^\s*(?:remove|delete|drop)\s+(?:the\s+)?(?:word\s+|words\s+|phrase\s+)?[\"“'‘]?(.+?)[\"”'’]?\s*\.?\s*$", re.IGNORECASE)
_ADD_END = re.compile(r"^\s*(?:add|append)\s+[\"“'‘]?(.+?)[\"”'’]?\s+(?:at the end|to the end|in the end|at end)\s*\.?\s*$", re.IGNORECASE)
_ADD_START = re.compile(r"^\s*(?:add|prepend)\s+[\"“'‘]?(.+?)[\"”'’]?\s+(?:at the start|at the beginning|to the beginning|in the beginning)\s*\.?\s*$", re.IGNORECASE)
_CHANGE_DATE = re.compile(r"^\s*(?:change|update|make)\s+(?:the\s+)?date\s+(?:to|as)\s+(.+?)\s*\.?\s*$", re.IGNORECASE)
_TRANSLATE_TO = re.compile(r"\btranslate\b.*?\b(?:to|into|in)\s+([A-Za-zऀ-෿]+)", re.IGNORECASE)


def _quick_action_from_words(instruction: str) -> Optional[str]:
    low = instruction.lower()
    table = [
        ("fix_grammar", ("grammar", "spelling", "typo", "correct the english", "proofread")),
        ("shorter", ("shorter", "shorten", "concise", "brief", "cut down", "trim")),
        ("longer", ("longer", "expand", "elaborate", "more detail", "lengthen")),
        ("simpler", ("simpler", "simple", "plain", "easy", "layman", "client can understand")),
        ("formal", ("formal", "professional", "court language", "legal tone")),
        ("rephrase", ("rephrase", "reword", "rewrite", "different words", "paraphrase")),
    ]
    for action, words in table:
        if any(w in low for w in words):
            return action
    return None


def _demo_apply(text: str, action: str, instruction: Optional[str]) -> tuple[str, list[str], Optional[str]]:
    """Returns (replacement, notes, delegate_language). delegate_language is set when the text needs translating."""
    notes: list[str] = []
    if action == "custom":
        ins = (instruction or "").strip()
        m = _REPLACE_WITH.match(ins)
        if m:
            return m.group(1).strip(), ["Used your words as written."], None
        m = _CHANGE_DATE.match(ins)
        if m:
            old = _spoken_date(text)
            if old:
                return text.replace(old, m.group(1).strip(), 1), [], None
        m = _CHANGE_X_TO_Y.match(ins)
        if m and m.group(1).lower() in text.lower():
            idx = text.lower().index(m.group(1).lower())
            return text[:idx] + m.group(2).strip() + text[idx + len(m.group(1)):], [], None
        m = _REMOVE_X.match(ins)
        if m and m.group(1).lower() in text.lower():
            idx = text.lower().index(m.group(1).lower())
            return _tidy(text[:idx] + text[idx + len(m.group(1)):]), [], None
        m = _ADD_END.match(ins)
        if m:
            return f"{text.rstrip()} {m.group(1).strip()}".strip(), [], None
        m = _ADD_START.match(ins)
        if m:
            return f"{m.group(1).strip()} {text.lstrip()}", [], None
        m = _TRANSLATE_TO.search(ins)
        if m:
            code = L.normalize_language(m.group(1))
            if code:
                return text, [], code
        quick = _quick_action_from_words(ins)
        if quick:
            action = quick
        else:
            return text, ["Demo Mode can only make simple changes such as “change X to Y” or “remove X”."], None

    if not _is_latin(text) and action not in ("fix_grammar",):
        return text, ["Demo Mode edits English text only. Use Translate to change the language."], None
    if action == "fix_grammar":
        return _fix_grammar(text), [], None
    if action == "formal":
        return _fix_grammar(_sub_all(_sub_all(text, _CONTRACTIONS), _CASUAL_TO_FORMAL)), [], None
    if action == "simpler":
        return _fix_grammar(_sub_all(_sub_all(text, _CONTRACTIONS), _LEGALESE_TO_PLAIN)), [], None
    if action == "shorter":
        out = text
        for pat in _FILLERS:
            out = re.sub(pat, "", out, flags=re.IGNORECASE)
        out = _sub_all(out, _COMPRESS)
        out = _tidy(out)
        if out and text.lstrip()[:1].isupper():
            out = out[0].upper() + out[1:]
        if out == text.strip():
            notes.append("This is already short.")
        return out, notes, None
    if action == "longer":
        out = _sub_all(text, _CONTRACTIONS)
        out = re.sub(r"\betc\.", "and so on", out)
        out = re.sub(r"\s&\s", " and ", out)
        if out == text:
            notes.append("Demo Mode cannot add detail to this passage. The live service can.")
        return out, notes, None
    if action == "rephrase":
        out = _sub_all(text, _REPHRASE)
        if out == text:
            notes.append("No simpler wording found for this passage.")
        return out, notes, None
    return text, notes, None


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────


async def rewrite_selection(
    *,
    text: str,
    action: str,
    instruction: Optional[str] = None,
    before: str = "",
    after: str = "",
    target_language: Optional[str] = None,
    surface: Optional[str] = None,
    glossary_names: Optional[list[str]] = None,
) -> RewriteResult:
    action = (action or "").strip().lower()
    if action not in ACTIONS:
        raise RewriteError("Choose one of the quick changes, or type what you want changed.")
    if not (text or "").strip():
        raise RewriteError("Select some text first.")
    if len(text) > MAX_SELECTION_CHARS:
        raise RewriteError("That selection is too long. Select a smaller part.", status=413)
    instruction = (instruction or "").strip() or None
    if action == "custom" and not instruction:
        raise RewriteError("Type or say what you want changed.")
    before, after = (before or "")[-MAX_CONTEXT_CHARS:], (after or "")[:MAX_CONTEXT_CHARS]
    target = L.normalize_language(target_language) if target_language else None
    if target_language and not target:
        raise RewriteError("That language isn't supported yet.")

    notes: list[str] = []
    translated = False
    preview = False
    span_warning: Optional[str] = None

    # Spoken replacement text is used as written, in both modes (the words are the advocate's own).
    spoken = _REPLACE_WITH.match(instruction or "") if action == "custom" else None
    if spoken:
        replacement, notes = spoken.group(1).strip(), ["Used your words as written."]
    elif action == "translate" or (action == "custom" and target and not _quick_action_from_words(instruction or "")):
        replacement, notes, preview = await _translate_selection(text, target or "en", glossary_names)
        translated = True
    elif ai_live():
        replacement, notes, span_warning = await _live_fitted_rewrite(text, action, instruction, before, after, surface, target)
        if replacement.strip() == text.strip() and action != "fix_grammar" and not notes:
            notes = ["Nothing needed changing."]
    else:
        replacement, notes, delegate = _demo_apply(text, action, instruction)
        if delegate:
            replacement, notes, preview = await _translate_selection(text, delegate, glossary_names)
            translated = True

    # The suggestion replaces exactly the selected characters: same spaces, same start and end as the selection.
    # (Spoken words are used as written.)
    if not spoken and not preview:
        replacement = _fit_to_span(replacement, text, before, after)

    warnings = fact_drift_warnings(text, replacement, translated=translated)
    if action == "shorter" and len(replacement) >= len(text) and replacement.strip() != text.strip():
        warnings.append("The result is not shorter than the original.")
    if span_warning:
        warnings.append(span_warning)
    return RewriteResult(replacement=replacement, language=_guess(replacement), notes=notes[:2], warnings=warnings[:4], preview=preview)


async def _live_fitted_rewrite(text, action, instruction, before, after, surface, target) -> tuple[str, list[str], Optional[str]]:
    """Live rewrite, then the span checks: repeated surrounding words are cut; a reply that still echoes the
    text around the selection (or is far longer than it) gets one stricter retry, then a warning."""
    replacement, notes = await _live_rewrite(text, action, instruction, before, after, surface, target)
    replacement, problems = _span_problems(replacement, text, action, before, after)
    if not problems:
        return replacement, notes, None
    try:
        again, again_notes = await _live_rewrite(text, action, instruction, before, after, surface, target, strict=problems)
        again, again_problems = _span_problems(again, text, action, before, after)
    except RewriteError:
        return replacement, notes, _problem_warning(problems)  # keep the first answer rather than fail
    if len(again_problems) <= len(problems):
        replacement, notes, problems = again, again_notes, again_problems
    return replacement, notes, _problem_warning(problems)


def _guess(text: str) -> str:
    """Language code of a passage: from its script, else English for Latin text."""
    return L.guess_language_by_script(text.strip()) or "en"


async def _translate_selection(text: str, target: str, names: Optional[list[str]]) -> tuple[str, list[str], bool]:
    """(replacement, notes, preview). A Demo Mode preview is never offered as a replacement: the original is returned."""
    try:
        o = await T.translate_text(text, target, glossary_names=names)
    except T.TranslationUnavailable:
        raise RewriteError(T.UNAVAILABLE_MESSAGE, status=503)
    notes: list[str] = []
    if o.preview:
        return text, ["Demo Mode can only translate the sample records. Translating your own text needs the live service."], True
    elif not o.changed:
        notes.append("The text is already in that language.")
    if o.needs_review:
        notes.append("Check the numbers and names in this translation.")
    return o.text, notes, False
