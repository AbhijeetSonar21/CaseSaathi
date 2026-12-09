"""
Selection / block rewriting for court drafts. The result is ALWAYS a suggestion: nothing is
written here. The caller shows original vs proposal; Accept sends the returned `apply` operation
to PATCH (which versions it, with the instruction as the note).

Guard rails (live and Demo Mode alike):
  - the prompt carries the document type, the passages before and after, and the verified case
    record, and says the passage may not gain facts that are not in them;
  - the proposal is linted for dates, amounts, statutory sections and names that are neither in the
    case record nor in the passage being replaced ("not in the case record") and gets one repair
    attempt before the remaining findings are returned for the advocate to see;
  - typed or spoken replacement text (`replace_with`) is used verbatim, no model involved.

Demo Mode: deterministic, rule-based edits (see `mock_rewrite`) so the feature is demonstrable
and testable without keys.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import BaseModel

from services import ai_gateway
from services import languages as langs

from . import extract, fonts, openers
from .doctypes import get_spec
from .ir import (
    AI_LABEL,
    Document,
    block_text,
    container_block,
    container_text,
    find_container,
    iter_containers,
)
from .lint import Finding, lint_proposal
from .record import CaseRecord, KnownValues
from .translate import translate_texts

ACTIONS = ("rephrase", "formal", "shorter", "longer", "fix_grammar", "translate", "custom")
MAX_TARGETS = 12
MAX_INSTRUCTION = 1500


class ReviseError(ValueError):
    """A request problem with a message safe to show (code is machine readable)."""

    def __init__(self, message: str, code: str = "bad_request", status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


class RewriteOut(BaseModel):
    text: str


@dataclass
class Target:
    block_id: str
    container_id: str
    start: int
    end: int
    original: str
    whole: bool  # the whole container is being replaced
    full_text: str  # the container's whole text (context for a partial selection)


# ─────────────────────────────── resolving targets ───────────────────────────────


def _containers_of(doc: Document, any_id: str) -> list[Any]:
    """Containers addressed by a block id or a container id."""
    c = find_container(doc, any_id)
    if c is not None:
        return [c]
    blk = doc.block(any_id)
    if blk is None:
        return []
    t = blk.type
    if t in ("heading", "para", "numbered_para", "verification"):
        return [blk]
    if t in ("prayer_list", "annexure_list"):
        return [i for i in blk.items if container_text(i).strip()]
    if t == "table":
        return [c for row in blk.rows for c in row if container_text(c).strip()]
    return []


def resolve_targets(doc: Document, block_ids: list[str], selection: Optional[dict]) -> list[Target]:
    targets: list[Target] = []
    if selection:
        cid = str(selection.get("block_id") or selection.get("container_id") or "")
        conts = _containers_of(doc, cid)
        if len(conts) != 1:
            raise ReviseError("The selected text is not part of this document any more. Select it again.", "selection_gone", 409)
        c = conts[0]
        full = container_text(c)
        try:
            s, e = int(selection.get("start", 0)), int(selection.get("end", 0))
        except (TypeError, ValueError):
            raise ReviseError("The selection is not valid. Select the text again.", "bad_selection")
        sel_text = selection.get("text")
        if not (0 <= s < e <= len(full)) or (sel_text is not None and full[s:e] != sel_text):
            # The text moved: find it again if it is unambiguous.
            if sel_text and full.count(sel_text) == 1:
                s = full.index(sel_text)
                e = s + len(sel_text)
            else:
                raise ReviseError("This passage changed since you selected it. Select it again.", "selection_stale", 409)
        owner = container_block(doc, c.id)
        targets.append(Target(owner.id if owner else c.id, c.id, s, e, full[s:e], s == 0 and e == len(full), full))
    for bid in block_ids:
        conts = _containers_of(doc, bid)
        if not conts:
            raise ReviseError("That part of the document can't be rewritten (or no longer exists).", "block_not_found", 404)
        for c in conts:
            if any(t.container_id == c.id for t in targets):
                continue
            full = container_text(c)
            if not full.strip():
                continue
            owner = container_block(doc, c.id)
            targets.append(Target(owner.id if owner else c.id, c.id, 0, len(full), full, True, full))
    if not targets:
        raise ReviseError("Select some text, or choose a paragraph to rewrite.", "nothing_selected")
    if len(targets) > MAX_TARGETS:
        raise ReviseError(f"Select at most {MAX_TARGETS} paragraphs at a time.", "too_many")
    return targets


def _context(doc: Document, target: Target) -> tuple[str, str]:
    """Plain text of up to two blocks before and after the target's block."""
    idx = next((i for i, b in enumerate(doc.blocks) if b.id == target.block_id), None)
    if idx is None:
        return "", ""

    def txt(rng) -> str:
        out = []
        for i in rng:
            if 0 <= i < len(doc.blocks) and doc.blocks[i].type != "page_break":
                t = block_text(doc.blocks[i]).strip()
                if t:
                    out.append(t[:700])
        return "\n".join(out)

    return txt(range(idx - 2, idx)), txt(range(idx + 1, idx + 3))


# ─────────────────────────────── Demo Mode rewriting ───────────────────────────────

_SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+")

_FORMAL = [
    (r"\bdon't\b", "do not"), (r"\bdoesn't\b", "does not"), (r"\bdidn't\b", "did not"), (r"\bcan't\b", "cannot"),
    (r"\bwon't\b", "will not"), (r"\bisn't\b", "is not"), (r"\baren't\b", "are not"), (r"\bwasn't\b", "was not"),
    (r"\bweren't\b", "were not"), (r"\bhasn't\b", "has not"), (r"\bhaven't\b", "have not"), (r"\bit's\b", "it is"),
    (r"\bgot\b", "obtained"), (r"\btold\b", "informed"), (r"\basked\b", "requested"), (r"\bsaid\b", "stated"),
    (r"\bbought\b", "purchased"), (r"\bpaid\b", "remitted"), (r"\bbut\b", "however"), (r"\bso\b", "therefore"),
    (r"\babout\b", "approximately"), (r"\bstarted\b", "commenced"), (r"\bshowed\b", "demonstrated"),
    (r"\bhelp\b", "assist"), (r"\buse\b", "utilise"), (r"\bneeds?\b", "requires"), (r"\bbegan\b", "commenced"),
    (r"\bend\b", "conclude"), (r"\bbefore\b", "prior to"), (r"\bafter\b", "subsequent to"), (r"\bget\b", "obtain"),
    (r"\bkept\b", "retained"), (r"\bsent\b", "dispatched"), (r"\bstopped\b", "ceased"), (r"\btried\b", "attempted"),
]
_PLAIN = [
    (r"\bprior to\b", "before"), (r"\bsubsequent to\b", "after"), (r"\bcommenced\b", "began"),
    (r"\bapproximately\b", "about"), (r"\binformed\b", "told"), (r"\brequested\b", "asked"),
    (r"\bpurchased\b", "bought"), (r"\bobtained\b", "got"), (r"\bthereafter\b", "then"),
    (r"\bin order to\b", "to"), (r"\bfailed to\b", "did not"), (r"\bdemonstrated\b", "showed"),
    (r"\bremitted\b", "paid"), (r"\bdispatched\b", "sent"), (r"\bretained\b", "kept"),
    (r"\bat the time of\b", "when"), (r"\bin the event that\b", "if"), (r"\bwith regard to\b", "about"),
]
_TYPOS = {
    "teh": "the", "recieve": "receive", "recieved": "received", "occured": "occurred", "seperate": "separate",
    "defendent": "defendant", "untill": "until", "wich": "which", "adress": "address", "thier": "their",
    "definately": "definitely", "agreemnt": "agreement", "paymnet": "payment", "plaintif": "plaintiff",
    "judgement": "judgment", "alledged": "alleged", "accomodation": "accommodation", "begining": "beginning",
    "goverment": "government", "tenent": "tenant", "landlrod": "landlord", "dont": "don't", "cant": "can't",
    "wont": "won't", "didnt": "didn't", "doesnt": "doesn't",
}
_FILLERS = re.compile(r"\b(?:also|moreover|furthermore|in addition|additionally|very|really|basically|actually|clearly)\b,?\s*", re.I)
_LONGER = {
    "en": "The above is submitted for the kind consideration of this Hon'ble Court.",
    "hi": "उपरोक्त बातें माननीय न्यायालय के सदय विचारार्थ प्रस्तुत हैं।",
    "mr": "वरील बाबी माननीय न्यायालयाच्या सदय विचारार्थ सादर आहेत.",
    "te": "పై విషయాలు గౌరవనీయ న్యాయస్థానం దయతో పరిశీలించడానికి సమర్పించబడుతున్నాయి.",
    "ta": "மேற்கண்டவை மாண்புமிகு நீதிமன்றத்தின் கனிவான பரிசீலனைக்குச் சமர்ப்பிக்கப்படுகின்றன.",
}
_COMMON_STARTS = {
    "the", "this", "these", "that", "a", "an", "on", "in", "as", "at", "by", "for", "from", "with", "after",
    "before", "during", "since", "when", "while", "he", "she", "they", "it", "his", "her", "their", "its",
    "there", "despite", "although", "because", "upon",
}
_CHANGE_RE = re.compile(
    r"\b(?:change|replace|make|set|correct|update|edit)\s+(?:the\s+)?(?P<what>.+?)\s+(?:to|with|as|into|by)\s+(?P<new>.+?)\s*[.।]?\s*$",
    re.I | re.S,
)
_KEYWORDS = {
    "shorter": ("shorter", "shorten", "short", "brief", "concise", "condense", "trim", "छोटा", "छोटी", "संक्षिप्त", "संक्षेप", "लहान", "थोडक्यात", "చిన్న", "సంక్షిప్త", "சுருக்க"),
    "formal": ("formal", "formally", "legalese", "professional", "औपचारिक", "ఫార్మల్", "முறையான"),
    "longer": ("longer", "elaborate", "expand", "detail", "lengthen", "विस्तार", "विस्तृत", "सविस्तर", "వివరంగా", "விரிவாக"),
    "fix_grammar": ("grammar", "spelling", "typo", "proofread", "व्याकरण", "वर्तनी", "व्याकरणाच्या", "వ్యాకరణ", "இலக்கண"),
    "rephrase": ("rephrase", "reword", "simpler", "simple", "plain", "clearer", "rewrite", "सरल", "आसान", "सोपे", "सोप्या", "సులభ", "எளிய"),
}


def _first_alpha_upper(s: str) -> str:
    for i, ch in enumerate(s):
        if ch.isalpha():
            return s[:i] + ch.upper() + s[i + 1:]
    return s


def _lower_first_common(s: str) -> str:
    m = re.match(r"\s*([A-Za-z']+)", s)
    if m and m.group(1).lower() in _COMMON_STARTS:
        i = m.start(1)
        return s[:i] + s[i].lower() + s[i + 1:]
    return s


def _apply_table(text: str, table: list[tuple[str, str]]) -> str:
    out = text
    for pat, rep in table:
        def _sub(m: re.Match, rep=rep) -> str:
            w = m.group(0)
            return rep.capitalize() if w[:1].isupper() else rep

        out = re.sub(pat, _sub, out, flags=re.I)
    return out


def _tidy(s: str) -> str:
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([,.;:!?।])", r"\1", s)
    s = re.sub(r"([,;:])(?=[^\s\d])", r"\1 ", s)
    return s.strip()


def _script_lang(text: str, doc_lang: str) -> str:
    sc = fonts.dominant_script(text)
    if sc == "Deva":
        return "mr" if doc_lang == "mr" else "hi"
    if sc == "Telu":
        return "te"
    if sc == "Taml":
        return "ta"
    return "en"


def _shorter(text: str) -> str:
    sents = [s for s in _SENT_SPLIT.split(text.strip()) if s]
    if len(sents) > 1:
        out = " ".join(sents[: max(1, (len(sents) + 1) // 2)])
    else:
        out = text.strip()
        m = re.search(r"\s*[,;]\s+(?:which|and|but|while|whereas|although|however|despite)\b.*$", out, re.I)
        if m and len(out[: m.start()].split()) >= 6:
            out = out[: m.start()].rstrip(",;") + "."
    out = _FILLERS.sub("", out)
    return _tidy(_first_alpha_upper(out) if text[:1].isupper() else out)


def _formal(text: str, doc_lang: str) -> str:
    out = _apply_table(text, _FORMAL)
    if out == text and not re.match(r"\s*that\b", out, re.I) and _script_lang(out, doc_lang) == "en":
        out = "It is respectfully submitted that " + _lower_first_common(out)
    return _tidy(out)


def _rephrase(text: str, doc_lang: str) -> str:
    out = _apply_table(text, _PLAIN)
    if out == text:
        out = _apply_table(text, _FORMAL)
    if out == text and _script_lang(out, doc_lang) == "en" and not re.match(r"\s*that\b", out, re.I):
        out = "To put it differently, " + _lower_first_common(out)
    return _tidy(out)


def _longer(text: str, doc_lang: str) -> str:
    add = _LONGER.get(_script_lang(text, doc_lang), _LONGER["en"])
    t = text.rstrip()
    if add in t:
        return t
    if t and t[-1] not in ".!?।":
        t += "."
    return f"{t} {add}"


def _fix_grammar(text: str) -> str:
    out = re.sub(r"[ \t]{2,}", " ", text)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    out = re.sub(r"([,;:])(?=[A-Za-z])", r"\1 ", out)
    out = re.sub(r"\b(\w+)\s+\1\b", r"\1", out, flags=re.I)

    def typo(m: re.Match) -> str:
        w = m.group(0)
        rep = _TYPOS.get(w.lower())
        if rep is None:
            return w
        return rep.capitalize() if w[:1].isupper() else rep

    out = re.sub(r"[A-Za-z']+", typo, out)
    out = re.sub(r"\bi\b", "I", out)
    out = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
    out = out.strip()
    if out and out[-1].isalnum() and len(out.split()) >= 4 and "\n" not in out:
        out += "."
    return out


def _custom(text: str, instruction: str, doc_lang: str) -> tuple[str, Optional[str]]:
    """Returns (proposed, note)."""
    ins = (instruction or "").strip()
    low = ins.lower()
    m = _CHANGE_RE.search(ins)
    if m:
        what = m.group("what").strip().strip("\"'“”‘’")
        new = m.group("new").strip().strip("\"'“”‘’")
        if what and new:
            i = text.lower().find(what.lower())
            if i >= 0:
                return text[:i] + new + text[i + len(what):], None
            wl = what.lower()
            if "date" in wl:
                d = [x for x in extract.extract_dates(text) if x.kind != "year"]
                if d:
                    return text[: d[0].start] + new + text[d[0].end:], None
            if any(k in wl for k in ("amount", "sum", "price", "rent", "consideration", "figure")):
                a = extract.extract_amounts(text)
                if a:
                    return text[: a[0].start] + new + text[a[0].end:], None
            if "age" in wl:
                am = re.search(r"\b\d{1,3}(?=\s*(?:years|yrs))", text)
                if am:
                    return text[: am.start()] + new + text[am.end():], None
            return text, f"“{what}” was not found in this passage."
    for action in ("shorter", "formal", "longer", "fix_grammar", "rephrase"):
        if any(k in low for k in _KEYWORDS[action]):
            return mock_rewrite(text, action, "", doc_lang)[0], None
    return _rephrase(text, doc_lang), None


def mock_rewrite(text: str, action: str, instruction: str = "", doc_lang: str = "en") -> tuple[str, Optional[str]]:
    """Deterministic Demo Mode rewrite. Returns (proposed_text, note)."""
    if action == "shorter":
        return _shorter(text), None
    if action == "formal":
        return _formal(text, doc_lang), None
    if action == "longer":
        return _longer(text, doc_lang), None
    if action == "fix_grammar":
        return _fix_grammar(text), None
    if action == "rephrase":
        return _rephrase(text, doc_lang), None
    return _custom(text, instruction, doc_lang)


# ─────────────────────────────── live rewriting ───────────────────────────────

SYSTEM = (
    "You are the drafting editor inside an Indian advocate's court-document tool. You rewrite ONE passage of a draft at a time. "
    "You never add facts: no new dates, amounts, names, places, statutory sections, case numbers or events. Use only what the passage "
    "and the case record contain. If the instruction needs a detail you do not have, keep a bracketed placeholder such as [Date of agreement]. "
    "Keep the register of an Indian court filing (formal, precise). Keep every existing placeholder in square brackets. Keep paragraph "
    "numbers and cross-references as they are. Never begin the passage with a paragraph number or list marker such as \"1.\", \"1)\" or \"(a)\": "
    "the document adds numbering itself, so return the text of the paragraph only. In Hindi pleadings paragraphs open with \"यह कि\" and in Marathi "
    "with \"की,\" (never \"द कि\"). Do not add commentary, headings, markdown or quotation marks around the result."
)

_ACTION_TEXT = {
    "rephrase": "Rephrase the passage in clearer words. Same meaning, same facts, similar length.",
    "formal": "Rewrite the passage in a more formal, court-appropriate register. Same meaning and facts.",
    "shorter": "Make the passage shorter and tighter. Keep every fact that matters; remove repetition and filler.",
    "longer": "Make the passage fuller by explaining what it already says more completely. Do not add any new fact.",
    "fix_grammar": "Fix grammar, spelling and punctuation only. Do not change wording or meaning beyond that.",
    "custom": "Change the passage as the advocate instructs below.",
}


def _build_prompt(doc: Document, record: CaseRecord, t: Target, action: str, instruction: str, before: str, after: str,
                  repair: Optional[list[Finding]] = None) -> str:
    spec = get_spec(doc.doc_type)
    label = spec.label if spec else doc.doc_type
    lang = langs.english_name(doc.language)
    parts = [
        f"DOCUMENT: {label}, written in {lang}.",
        "",
        "CASE RECORD (the only facts you may rely on):",
        record.prompt_block(max_chars=5500),
        "",
    ]
    if before:
        parts += ["TEXT JUST BEFORE THE PASSAGE (context only):", before, ""]
    if after:
        parts += ["TEXT JUST AFTER THE PASSAGE (context only):", after, ""]
    if not t.whole:
        parts += ["THE FULL PARAGRAPH THE SELECTION IS PART OF (context only):", t.full_text, ""]
    parts += ["PASSAGE TO REWRITE (return the replacement for exactly this text):", t.original, ""]
    parts.append("TASK: " + _ACTION_TEXT.get(action, _ACTION_TEXT["custom"]))
    if instruction:
        parts.append("ADVOCATE'S INSTRUCTION (may be in any language; follow it): " + instruction)
    parts.append(
        "Keep the passage in its own language and script unless the instruction asks for another language. "
        "Do not start the text with a paragraph number or list marker (\"1.\", \"(a)\"); numbering is added by the document. "
        "Return JSON with one field, text: the replacement for the passage only."
    )
    if repair:
        vals = "; ".join(f"“{f.text}”" for f in repair[:8])
        parts.append(
            f"CORRECTION: your previous attempt contained values that are not in the case record or the passage: {vals}. "
            "Rewrite again without them (use a bracketed placeholder if a detail is needed)."
        )
    return "\n".join(parts)


def _clean(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"^```[a-z]*\n?|\n?```$", "", t).strip()
    if len(t) >= 2 and t[0] in "\"“'" and t[-1] in "\"”'" and t.count(t[0]) == 1 and t[0] not in t[1:-1]:
        t = t[1:-1].strip()
    return t


def _tidy_proposal(doc: Document, t: Target, text: str, lang: Optional[str] = None) -> str:
    """Deterministic clean-up of a proposal: no leading "1." (the page numbers paragraphs itself) and the
    right Hindi / Marathi opener. Only when the proposal replaces the START of a paragraph."""
    if t.start != 0:
        return text
    out = openers.strip_enumeration(text, t.original)
    owner = container_block(doc, t.container_id)
    if owner is not None and owner.type == "numbered_para":
        out = openers.fix_opener(out, lang or doc.language)
    return out


@dataclass
class Change:
    block_id: str
    container_id: str
    start: int
    end: int
    original: str
    proposed: str
    unchanged: bool
    findings: list[Finding]
    warnings: list[str]
    apply: dict

    def to_dict(self) -> dict:
        return {
            "block_id": self.block_id,
            "container_id": self.container_id,
            "start": self.start,
            "end": self.end,
            "original": self.original,
            "proposed": self.proposed,
            "unchanged": self.unchanged,
            "lint": [f.to_dict() for f in self.findings],
            "warnings": self.warnings,
            "apply": self.apply,
        }


def _apply_op(t: Target, proposed: str) -> dict:
    if t.whole:
        return {"op": "set_text", "id": t.container_id, "text": proposed, "expect": t.original}
    return {"op": "replace_range", "id": t.container_id, "start": t.start, "end": t.end, "text": proposed, "expect": t.original}


async def _propose_one(
    doc: Document,
    record: CaseRecord,
    known: KnownValues,
    t: Target,
    *,
    action: str,
    instruction: str,
    replace_with: Optional[str],
    target_language: Optional[str],
) -> Change:
    before, after = _context(doc, t)
    allow = "\n".join([t.original, before, after])
    warnings: list[str] = []
    proposed: str

    if replace_with is not None and replace_with.strip():
        proposed = replace_with.strip()
    elif action == "translate":
        tl = langs.normalize_language(target_language or "")
        if not tl:
            raise ReviseError("Choose the language to translate into.", "no_target_language")
        out, ok, _err = await translate_texts([t.original], tl, None, context="a passage of an Indian court document", allow_preview=True)
        proposed = _tidy_proposal(doc, t, out[0], lang=tl) if out else t.original
        if not ok:
            warnings.append("translation_preview" if proposed.strip() != t.original.strip() else "translation_unavailable")
    else:
        proposed = ""
        note: Optional[str] = None

        def _mock() -> RewriteOut:
            nonlocal note
            txt, note = mock_rewrite(t.original, action, instruction, doc.language)
            return RewriteOut(text=txt)

        prompt = _build_prompt(doc, record, t, action, instruction, before, after)
        res = await ai_gateway.generate_json(
            "rewrite", prompt=prompt, schema=RewriteOut, system=SYSTEM, mock=_mock, timeout_s=30, max_output_tokens=2500,
        )
        if not res.ok or res.data is None:
            raise ReviseError("The suggestion could not be prepared right now. Please try again in a moment.", "unavailable", 503)
        proposed = _tidy_proposal(doc, t, _clean(res.data.text))
        if res.model == "mock":
            if note:
                warnings.append(note)
        else:
            findings = lint_proposal(allow, proposed, known)
            if findings:
                res2 = await ai_gateway.generate_json(
                    "rewrite",
                    prompt=_build_prompt(doc, record, t, action, instruction, before, after, repair=findings),
                    schema=RewriteOut, system=SYSTEM, timeout_s=30, max_output_tokens=2500,
                )
                if res2.ok and res2.data is not None and _clean(res2.data.text):
                    proposed = _tidy_proposal(doc, t, _clean(res2.data.text))
        if not proposed:
            raise ReviseError("The suggestion came back empty. Please try again.", "empty")

    findings = lint_proposal(allow, proposed, known)
    return Change(
        block_id=t.block_id,
        container_id=t.container_id,
        start=t.start,
        end=t.end,
        original=t.original,
        proposed=proposed,
        unchanged=proposed.strip() == t.original.strip(),
        findings=findings,
        warnings=warnings,
        apply=_apply_op(t, proposed),
    )


async def revise(
    doc: Document,
    record: CaseRecord,
    *,
    block_ids: Optional[list[str]] = None,
    selection: Optional[dict] = None,
    instruction: str = "",
    action: Optional[str] = None,
    target_language: Optional[str] = None,
    replace_with: Optional[str] = None,
    base_version: int = 1,
    instructions_on_file: str = "",
) -> dict:
    instruction = (instruction or "").strip()[:MAX_INSTRUCTION]
    action = (action or ("custom" if instruction else "rephrase")).strip().lower()
    if action not in ACTIONS:
        raise ReviseError("That kind of change isn't available.", "bad_action")
    if action == "custom" and not instruction and not (replace_with or "").strip():
        raise ReviseError("Say what should change, or choose a quick rewrite.", "no_instruction")
    targets = resolve_targets(doc, list(block_ids or []), selection)
    if replace_with and len(targets) != 1:
        raise ReviseError("Replacement text can only be used for one selection at a time.", "bad_request")

    # Values the advocate states in an instruction (here or when the draft was created) are theirs.
    # Spoken or typed replacement text is NOT trusted the same way: a mis-heard date should be flagged.
    rec = dataclasses.replace(record, extra_text="\n".join(x for x in (record.extra_text, instructions_on_file, instruction) if x))
    known = KnownValues.build(rec)

    sem = asyncio.Semaphore(4)

    async def run(t: Target) -> Change:
        async with sem:
            return await _propose_one(
                doc, rec, known, t, action=action, instruction=instruction,
                replace_with=replace_with, target_language=target_language,
            )

    changes = await asyncio.gather(*(run(t) for t in targets))
    mode = "demo" if not ai_gateway.ai_live() else "live"
    return {
        "suggestion_id": uuid.uuid4().hex[:12],
        "base_version": base_version,
        "action": action,
        "instruction": instruction or None,
        "scope": "selection" if selection else "blocks",
        "mode": mode,
        "changes": [c.to_dict() for c in changes],
        "any_change": any(not c.unchanged for c in changes),
        "needs_review": any(c.findings for c in changes),
        "ai_label": AI_LABEL,
        "apply": [c.apply for c in changes if not c.unchanged],
        "note_for_history": instruction or action.replace("_", " "),
    }
