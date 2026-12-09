"""
Deterministic lint over the document IR. No model is involved: the checks are regular
expressions and set lookups against the case record, so a finding means the same thing
every time.

Two severities:
  blocking  Finalise is refused until fixed (unfilled placeholders and blanks, empty
            document or paragraph, citations that point outside this case).
  review    A value the case record does not contain (date, amount, statutory section,
            person name), a paragraph with no linked record, a stale cross-reference.
            Finalise needs the advocate to acknowledge each one.

Messages are plain language for the advocate; none mentions how the draft was produced.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional

from . import extract, openers
from .ir import (
    BLANK_RE,
    Document,
    block_text,
    container_text,
    find_placeholders,
    iter_containers,
    numbered_para_count,
)
from .record import CaseRecord, KnownValues

BLOCKING = "blocking"
REVIEW = "review"

FINDING_TYPES: dict[str, str] = {
    "placeholder": BLOCKING,
    "blank_in_text": BLOCKING,
    "empty_document": BLOCKING,
    "empty_block": BLOCKING,
    "unknown_source": BLOCKING,
    "date_not_in_record": REVIEW,
    "amount_not_in_record": REVIEW,
    "section_not_in_record": REVIEW,
    "name_not_in_record": REVIEW,
    "unverified_source": REVIEW,
    "no_source": REVIEW,
    "bad_cross_reference": REVIEW,
    "case_number_mismatch": REVIEW,
    "banned_phrase": REVIEW,
    "bad_opener": REVIEW,
}

BANNED_PHRASES = [
    "as an ai", "language model", "i cannot", "i can't", "lorem ipsum", "todo", "tbd",
    "as per my knowledge cutoff", "[insert", "xxx",
]

_PARA_REF_RE = re.compile(r"\bparagraphs?\s+(\d+)(?:\s*(?:to|and|&|-|–)\s*(\d+))?", re.I)


@dataclass
class Finding:
    id: str
    type: str
    severity: str
    block_id: str
    container_id: Optional[str]
    start: Optional[int]
    end: Optional[int]
    text: str
    message: str
    suggestion: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class LintResult:
    findings: list[Finding] = field(default_factory=list)

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCKING]

    @property
    def review(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == REVIEW]

    @property
    def can_finalize(self) -> bool:
        return not self.blocking

    def placeholders(self) -> list[str]:
        seen: list[str] = []
        for f in self.findings:
            if f.type in ("placeholder",) and f.text not in seen:
                seen.append(f.text)
        return seen

    def to_dict(self) -> dict:
        return {
            "can_finalize": self.can_finalize,
            "blocking_count": len(self.blocking),
            "review_count": len(self.review),
            "findings": [f.to_dict() for f in self.findings],
        }


def _fid(type_: str, block_id: str, container_id: Optional[str], text: str) -> str:
    return hashlib.sha1(f"{type_}|{block_id}|{container_id}|{text}".encode("utf-8")).hexdigest()[:10]


def _mk(type_: str, block_id: str, container_id: Optional[str], start: Optional[int], end: Optional[int], text: str, message: str, suggestion: Optional[str] = None) -> Finding:
    return Finding(
        id=_fid(type_, block_id, container_id, text),
        type=type_,
        severity=FINDING_TYPES[type_],
        block_id=block_id,
        container_id=container_id,
        start=start,
        end=end,
        text=text,
        message=message,
        suggestion=suggestion,
    )


def _owner_block_id(doc: Document) -> dict[str, str]:
    m: dict[str, str] = {}
    for b in doc.blocks:
        m[b.id] = b.id
        t = b.type
        if t in ("prayer_list", "annexure_list"):
            for i in b.items:
                m[i.id] = b.id
        elif t == "table":
            for row in b.rows:
                for c in row:
                    m[c.id] = b.id
    return m


def _structural_fields(b: Any) -> Iterable[tuple[str, str]]:
    """(container_id, text) for blocks that do not use `runs`."""
    t = b.type
    if t in ("court_header", "cause_title", "signature"):
        yield b.id, block_text(b)
    elif t == "prayer_list":
        if b.intro:
            yield b.id, b.intro
    elif t == "verification":
        if b.place:
            yield b.id, b.place


def lint_text_values(
    text: str,
    known: KnownValues,
    *,
    block_id: str,
    container_id: Optional[str],
    allow_values_in: str = "",
    check_names: bool = True,
) -> list[Finding]:
    """Date / amount / section / name findings for one piece of text. Values that also occur in
    `allow_values_in` (e.g. the original passage in a rewrite) are not flagged."""
    out: list[Finding] = []
    if not text.strip():
        return out
    allowed_dates = extract.KnownDates()
    allowed_dates.add_text(allow_values_in)
    allowed_amounts = {a.value for a in extract.extract_amounts(allow_values_in, min_value=1)}
    allowed_sections = extract.section_tokens(allow_values_in)

    for m in extract.extract_dates(text):
        if known.dates.contains(m) or allowed_dates.contains(m):
            continue
        out.append(_mk("date_not_in_record", block_id, container_id, m.start, m.end, m.text,
                       f"The date “{m.text}” is not in this case's records. Check it before relying on it.",
                       "Confirm the date from the original document, or remove it."))
    for a in extract.extract_amounts(text):
        if a.value in known.amounts or a.value in allowed_amounts:
            continue
        out.append(_mk("amount_not_in_record", block_id, container_id, a.start, a.end, a.text,
                       f"The amount “{a.text}” is not in this case's records. Check it before relying on it.",
                       "Confirm the figure from the original document, or remove it."))
    for s in extract.extract_sections(text):
        missing = [t for t in s.tokens if t not in known.sections and t not in allowed_sections]
        if not missing:
            continue
        out.append(_mk("section_not_in_record", block_id, container_id, s.start, s.end, s.text,
                       f"“{s.text}” is not mentioned anywhere in this case's records. Verify the provision before relying on it.",
                       "Confirm the provision, or remove the reference."))
    if check_names:
        allow_words = extract.word_set(allow_values_in)
        for n in extract.extract_names(text):
            if any(t in known.words or t in allow_words for t in n.tokens):
                continue
            out.append(_mk("name_not_in_record", block_id, container_id, n.start, n.end, n.text,
                           f"The name “{n.text}” does not appear in this case's records.",
                           "Check the spelling or remove the name."))
    return out


def lint_document(
    doc: Document,
    record: Optional[CaseRecord] = None,
    *,
    citation_required: bool = False,
    allowed_sections: Optional[set[str]] = None,
    known: Optional[KnownValues] = None,
) -> LintResult:
    res = LintResult()
    owner = _owner_block_id(doc)
    if known is None and record is not None:
        known = KnownValues.build(record, extra_sections=allowed_sections)
    seen_findings: set[str] = set()

    def add(f: Finding) -> None:
        if f.id not in seen_findings:
            seen_findings.add(f.id)
            res.findings.append(f)

    substantive = [b for b in doc.blocks if b.type not in ("page_break",)]
    if not any(
        (b.type in ("heading", "para", "numbered_para", "prayer_list", "table") and block_text(b).strip())
        for b in substantive
    ):
        add(_mk("empty_document", doc.blocks[0].id if doc.blocks else "doc", None, None, None, "", "The document has no content yet."))

    n_numbered = numbered_para_count(doc)

    # ── text containers ──
    for c in iter_containers(doc):
        bid = owner.get(c.id, c.id)
        block = next((b for b in doc.blocks if b.id == bid), None)
        text = container_text(c)
        composed = bool(block is not None and getattr(block, "composed", False))

        if not text.strip():
            if block is not None and block.type == "numbered_para":
                add(_mk("empty_block", bid, c.id, 0, 0, "", f"Paragraph {block.number} is empty. Write it or delete it."))
            continue

        for s, e, ph in find_placeholders(text):
            label = ph.strip("[]")
            add(_mk("placeholder", bid, c.id, s, e, ph, f"Fill in “{label}” before finalising.", "Replace the highlighted text with the actual detail."))
        if not composed:
            for m in BLANK_RE.finditer(text):
                add(_mk("blank_in_text", bid, c.id, m.start(), m.end(), m.group(0), "There is an unfilled blank (____) in this text. Fill it in or remove it."))
            low = text.lower()
            for phrase in BANNED_PHRASES:
                if phrase in low and not phrase.startswith("[insert"):
                    i = low.index(phrase)
                    add(_mk("banned_phrase", bid, c.id, i, i + len(phrase), text[i:i + len(phrase)], "This wording doesn't belong in a court draft. Rewrite it."))

        # Hindi / Marathi: a mis-written "That" opener ("द कि" instead of "यह कि" / "की,").
        if not composed and doc.language in openers.OPENER:
            bo = openers.find_bad_opener(text, doc.language)
            if bo is not None:
                s0, e0, found, expected = bo
                add(_mk("bad_opener", bid, c.id, s0, e0, found,
                        f"“{found}” looks like a mis-written paragraph opener. The usual opening here is “{expected}”.",
                        f"Change it to “{expected}”."))

        # Cross-references to paragraph numbers.
        if block is not None and block.type in ("numbered_para", "para"):
            for m in _PARA_REF_RE.finditer(text):
                hi = int(m.group(2) or m.group(1))
                if n_numbered and hi > n_numbered:
                    add(_mk("bad_cross_reference", bid, c.id, m.start(), m.end(), m.group(0),
                            f"“{m.group(0)}” refers past the last numbered paragraph ({n_numbered}). Paragraph numbers may have changed."))

        # Citations: every source id must belong to THIS case.
        if record is not None:
            for r in c.runs:
                for sid in r.source_ids:
                    src = record.sources.get(sid)
                    if src is None:
                        add(_mk("unknown_source", bid, c.id, None, None, sid,
                                "This text cites a record that is not part of this case. Remove the link."))
                    elif src.kind == "fact" and not src.verified:
                        add(_mk("unverified_source", bid, c.id, None, None, sid, "This text relies on a fact that is no longer verified."))

        # Values that must exist in the case record: only for text the code did not compose.
        if known is not None and not composed:
            for f in lint_text_values(text, known, block_id=bid, container_id=c.id):
                add(f)

        # Citation floor for fact paragraphs.
        if (
            citation_required
            and record is not None
            and block is not None
            and block.type == "numbered_para"
            and not composed
            and not any(r.source_ids for r in c.runs)
        ):
            add(_mk("no_source", bid, c.id, None, None, f"{block.number}",
                    f"Paragraph {block.number} isn't linked to anything in the case record. Check that it is supported."))

    # ── structural blocks (placeholders only; their values come from the record) ──
    for b in doc.blocks:
        for cid, text in _structural_fields(b):
            for s, e, ph in find_placeholders(text):
                label = ph.strip("[]")
                add(_mk("placeholder", b.id, cid, s, e, ph, f"Fill in “{label}” before finalising.", "Replace the highlighted text with the actual detail."))
        if b.type == "cause_title" and record is not None and b.case_line and record.case_number not in b.case_line:
            add(_mk("case_number_mismatch", b.id, b.id, None, None, b.case_line,
                    f"The case number in the cause title differs from this case's number ({record.case_number})."))

    # Resolved template fields can hold placeholders too (they print into the template).
    reported = {f.text for f in res.findings if f.type == "placeholder"}
    for k, v in ((doc.fields or {}).items() if doc.template_id else ()):
        for s, e, ph in find_placeholders(str(v)):
            if ph in reported:
                continue  # already listed against the block that prints it
            label = ph.strip("[]")
            add(_mk("placeholder", "fields", f"fields.{k}", s, e, ph, f"Fill in “{label}” (template field “{k.replace('_', ' ')}”) before finalising."))

    # Stable order: blocking first, then by block order.
    order = {b.id: i for i, b in enumerate(doc.blocks)}
    res.findings.sort(key=lambda f: (0 if f.severity == BLOCKING else 1, order.get(f.block_id, 9999), f.start or 0))
    return res


def lint_proposal(original_text: str, proposed_text: str, known: KnownValues) -> list[Finding]:
    """Findings for a rewrite proposal: only values the proposal INTRODUCES (not in the
    passage being replaced and not in the case record)."""
    return lint_text_values(proposed_text, known, block_id="proposal", container_id=None, allow_values_in=original_text)


def summarize(findings: list[Finding]) -> dict:
    return {
        "blocking": sum(1 for f in findings if f.severity == BLOCKING),
        "review": sum(1 for f in findings if f.severity == REVIEW),
    }
