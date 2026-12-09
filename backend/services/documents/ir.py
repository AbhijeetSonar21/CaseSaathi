"""
The typed document IR: ONE schema-versioned structure that the editor, the lint, the
DOCX renderer and the PDF renderer all read. Nothing renders from free text.

    Document{template_id?, doc_type, language, page{...}, fields{...}, blocks[]}
    Block = CourtHeader | CauseTitle | Heading | NumberedPara | Para | PrayerList
          | VerificationClause | SignatureBlock | AnnexureList | Table | PageBreak
    Run{text, source_ids[], bold?, italic?, underline?}

Every block has a stable `id` (opaque, survives edits and revise turns, not regeneration)
and a `composed` flag: True when CODE wrote it from the case record (court header, cause
title, verification clause, signature, annexure index, boilerplate paragraphs); False when
the model or the advocate wrote it. Editing a composed block flips it to False.

Text containers (anything with `runs`) are addressed by id for selection edits: a block id
for Heading / Para / NumberedPara / VerificationClause, an item id for prayer items,
annexure items and table cells. `container_text()` is the single definition of the character
offsets the frontend and the backend share.
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Any, Iterator, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

IR_SCHEMA_VERSION = 1

AI_LABEL = "AI-assisted · Advocate to verify"
DRAFT_FOOTER = "DRAFT · " + AI_LABEL


def new_id(prefix: str = "b") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


# ─────────────────────────────── runs ───────────────────────────────


class Run(BaseModel):
    text: str = ""
    source_ids: list[str] = Field(default_factory=list)
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None


def runs_from_text(text: str, source_ids: Optional[list[str]] = None, **fmt: Any) -> list[Run]:
    return [Run(text=text, source_ids=list(source_ids or []), **fmt)]


def runs_text(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


# ─────────────────────────────── page ───────────────────────────────


class Margins(BaseModel):
    top_mm: float = 25.4
    bottom_mm: float = 25.4
    left_mm: float = 38.1  # 1.5 in: binding margin, the Indian court convention
    right_mm: float = 25.4


PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "Legal": (215.9, 355.6),  # 8.5 x 14 in, what Word and LibreOffice call "Legal"
    "Letter": (215.9, 279.4),
}


class PageSpec(BaseModel):
    size: Literal["A4", "Legal", "Letter"] = "A4"
    margins_mm: Margins = Field(default_factory=Margins)
    font_family: str = "Times New Roman"
    font_size_pt: float = 12.0
    line_spacing: float = 1.5
    # Space after each paragraph, in points.
    paragraph_spacing_pt: float = 6.0
    align: Literal["left", "justify"] = "justify"
    # Show "Page X of Y" centred in the footer.
    page_numbers: bool = True

    @field_validator("font_size_pt")
    @classmethod
    def _font_size(cls, v: float) -> float:
        if not 6 <= v <= 28:
            raise ValueError("font size must be between 6 and 28 pt")
        return v

    @field_validator("line_spacing")
    @classmethod
    def _spacing(cls, v: float) -> float:
        if not 0.8 <= v <= 3.0:
            raise ValueError("line spacing must be between 0.8 and 3.0")
        return v


# ─────────────────────────────── blocks ───────────────────────────────


class _Block(BaseModel):
    id: str = Field(default_factory=new_id)
    composed: bool = False
    # What a composed block is (court_header, cause_title, intro, verification, signature, ...), so
    # it can be re-composed from `Document.fields` while it is still untouched. None for written text.
    kind: Optional[str] = None


class Party(BaseModel):
    name: str
    # "Plaintiff", "Defendant", "Petitioner", "Respondent", "Deponent" ...
    role: str = ""
    # Extra descriptor line(s) under the name: age, occupation, address (placeholders allowed).
    detail: str = ""


class CourtHeader(_Block):
    type: Literal["court_header"] = "court_header"
    composed: bool = True
    # e.g. ["IN THE COURT OF THE 3RD JOINT CIVIL JUDGE, SENIOR DIVISION", "PUNE"]
    lines: list[str] = Field(default_factory=list)
    subtitle: Optional[str] = None


class CauseTitle(_Block):
    type: Literal["cause_title"] = "cause_title"
    composed: bool = True
    case_line: str = ""  # "Regular Civil Suit No. RCS/2026/412"
    left: list[Party] = Field(default_factory=list)
    right: list[Party] = Field(default_factory=list)
    versus: str = "Versus"
    matter_line: Optional[str] = None  # "In the matter of ..."


class Heading(_Block):
    type: Literal["heading"] = "heading"
    level: Literal[1, 2, 3] = 1
    align: Literal["left", "center"] = "center"
    underline: bool = False
    runs: list[Run] = Field(default_factory=list)


class NumberedPara(_Block):
    type: Literal["numbered_para"] = "numbered_para"
    number: int = 1
    runs: list[Run] = Field(default_factory=list)


class Para(_Block):
    type: Literal["para"] = "para"
    align: Optional[Literal["left", "center", "right", "justify"]] = None
    style: Literal["normal", "quote", "note"] = "normal"
    indent: bool = False
    runs: list[Run] = Field(default_factory=list)


class PrayerItem(BaseModel):
    id: str = Field(default_factory=lambda: new_id("i"))
    label: str = ""  # "(a)"
    runs: list[Run] = Field(default_factory=list)


class PrayerList(_Block):
    type: Literal["prayer_list"] = "prayer_list"
    heading: Optional[str] = "PRAYER"
    intro: str = ""
    items: list[PrayerItem] = Field(default_factory=list)


class VerificationClause(_Block):
    type: Literal["verification"] = "verification"
    composed: bool = True
    heading: str = "VERIFICATION"
    runs: list[Run] = Field(default_factory=list)
    place: Optional[str] = None  # None renders a blank to fill in ink
    date: Optional[str] = None


class Signatory(BaseModel):
    label: str = "DEPONENT"
    name: str = ""
    detail: str = ""


class SignatureBlock(_Block):
    type: Literal["signature"] = "signature"
    composed: bool = True
    place: Optional[str] = None
    date: Optional[str] = None
    signatories: list[Signatory] = Field(default_factory=list)
    # e.g. "Solemnly affirmed before me ..." (notary / oath commissioner lines)
    attestation: list[str] = Field(default_factory=list)


class AnnexureItem(BaseModel):
    id: str = Field(default_factory=lambda: new_id("i"))
    label: str = ""  # "Annexure A"
    runs: list[Run] = Field(default_factory=list)
    document_id: Optional[str] = None  # a case document (uploaded file) this refers to


class AnnexureList(_Block):
    type: Literal["annexure_list"] = "annexure_list"
    composed: bool = True
    heading: str = "LIST OF DOCUMENTS / ANNEXURES"
    items: list[AnnexureItem] = Field(default_factory=list)


class TableCell(BaseModel):
    id: str = Field(default_factory=lambda: new_id("i"))
    runs: list[Run] = Field(default_factory=list)
    bold: bool = False


class Table(_Block):
    type: Literal["table"] = "table"
    header_rows: int = 1
    col_widths_pct: list[float] = Field(default_factory=list)
    borders: bool = True
    rows: list[list[TableCell]] = Field(default_factory=list)


class PageBreak(_Block):
    type: Literal["page_break"] = "page_break"


Block = Annotated[
    Union[
        CourtHeader,
        CauseTitle,
        Heading,
        NumberedPara,
        Para,
        PrayerList,
        VerificationClause,
        SignatureBlock,
        AnnexureList,
        Table,
        PageBreak,
    ],
    Field(discriminator="type"),
]

BLOCK_TYPES = (
    "court_header",
    "cause_title",
    "heading",
    "numbered_para",
    "para",
    "prayer_list",
    "verification",
    "signature",
    "annexure_list",
    "table",
    "page_break",
)


class Document(BaseModel):
    schema_version: int = IR_SCHEMA_VERSION
    doc_type: str = "affidavit"
    language: str = "en"
    template_id: Optional[str] = None
    title: str = ""
    page: PageSpec = Field(default_factory=PageSpec)
    # Resolved field values (court_name, case_number, plaintiff, deponent_name, ...). Template
    # fill reads these; the editor shows them as the "template fields" panel.
    fields: dict[str, str] = Field(default_factory=dict)
    blocks: list[Block] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    def block(self, block_id: str) -> Optional[Any]:
        for b in self.blocks:
            if b.id == block_id:
                return b
        return None


# ─────────────────────────────── text containers ───────────────────────────────


class _Container:
    """Duck-typed handle on something with `.id` and `.runs`."""

    __slots__ = ("id", "runs", "owner")

    def __init__(self, id: str, runs: list[Run], owner: Any):
        self.id = id
        self.runs = runs
        self.owner = owner


def iter_containers(doc: Document) -> Iterator[Any]:
    """Every editable text container (objects with `.id` and a mutable `.runs` list)."""
    for b in doc.blocks:
        t = b.type
        if t in ("heading", "numbered_para", "para", "verification"):
            yield b
        elif t == "prayer_list":
            yield from b.items
        elif t == "annexure_list":
            yield from b.items
        elif t == "table":
            for row in b.rows:
                yield from row


def find_container(doc: Document, container_id: str) -> Optional[Any]:
    for c in iter_containers(doc):
        if c.id == container_id:
            return c
    return None


def container_text(c: Any) -> str:
    return runs_text(c.runs)


def container_block(doc: Document, container_id: str) -> Optional[Any]:
    """The top-level block that owns a container id (the block itself, or its item/cell)."""
    for b in doc.blocks:
        if b.id == container_id:
            return b
        t = b.type
        if t in ("prayer_list", "annexure_list") and any(i.id == container_id for i in b.items):
            return b
        if t == "table" and any(c.id == container_id for row in b.rows for c in row):
            return b
    return None


def block_text(b: Any) -> str:
    """Plain text of one block (what a reader sees), used for context, search and lint."""
    t = b.type
    if t == "court_header":
        return "\n".join([*b.lines, *([b.subtitle] if b.subtitle else [])])
    if t == "cause_title":
        parts = [b.case_line]
        parts += [f"{p.name}{(', ' + p.detail) if p.detail else ''} ... {p.role}".strip() for p in b.left]
        parts.append(b.versus)
        parts += [f"{p.name}{(', ' + p.detail) if p.detail else ''} ... {p.role}".strip() for p in b.right]
        if b.matter_line:
            parts.append(b.matter_line)
        return "\n".join(x for x in parts if x)
    if t in ("heading", "para", "verification"):
        head = f"{b.heading}\n" if t == "verification" and getattr(b, "heading", "") else ""
        return head + runs_text(b.runs)
    if t == "numbered_para":
        return f"{b.number}. {runs_text(b.runs)}"
    if t == "prayer_list":
        lines = []
        if b.heading:
            lines.append(b.heading)
        if b.intro:
            lines.append(b.intro)
        lines += [f"{i.label} {runs_text(i.runs)}".strip() for i in b.items]
        return "\n".join(lines)
    if t == "signature":
        lines = []
        if b.place or b.date:
            lines.append(f"Place: {b.place or '________'}    Date: {b.date or '________'}")
        for s in b.signatories:
            lines.append("\n".join(x for x in [s.label, s.name, s.detail] if x))
        lines += b.attestation
        return "\n".join(lines)
    if t == "annexure_list":
        return "\n".join([b.heading, *[f"{i.label}: {runs_text(i.runs)}" for i in b.items]])
    if t == "table":
        return "\n".join(" | ".join(runs_text(c.runs) for c in row) for row in b.rows)
    return ""


def document_text(doc: Document) -> str:
    """Plain-text rendering of the whole document (kept in generated_documents.content)."""
    out: list[str] = []
    for b in doc.blocks:
        if b.type == "page_break":
            out.append("")
            continue
        txt = block_text(b)
        if txt:
            out.append(txt)
    return "\n\n".join(out).strip()


def renumber(doc: Document) -> None:
    """Make NumberedPara numbers consecutive in document order (cross-references in text are
    NOT rewritten; the lint reminds the advocate to check them)."""
    n = 0
    for b in doc.blocks:
        if b.type == "numbered_para":
            n += 1
            b.number = n


def numbered_para_count(doc: Document) -> int:
    return sum(1 for b in doc.blocks if b.type == "numbered_para")


def all_source_ids(doc: Document) -> set[str]:
    ids: set[str] = set()
    for c in iter_containers(doc):
        for r in c.runs:
            ids.update(r.source_ids)
    return ids


# ─────────────────────────────── placeholders ───────────────────────────────

# A visible placeholder is a short bracketed label: [Deponent's age]. A bare number in
# brackets ([1]) or a one-character mark is not one.
PLACEHOLDER_RE = re.compile(r"\[(?=[^\]\n]{2,90}\])(?![\d\s.,;:/\-]+\])[^\[\]\n]+\]")
BLANK_RE = re.compile(r"_{3,}")


def find_placeholders(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0)) for m in PLACEHOLDER_RE.finditer(text or "")]


def placeholder(label: str) -> str:
    return f"[{label}]"


# ─────────────────────────────── editing helpers ───────────────────────────────


def replace_range(runs: list[Run], start: int, end: int, new_text: str) -> list[Run]:
    """Replace characters [start, end) of the concatenated run text. The first overlapped run
    keeps its formatting and source ids and receives the new text; later overlapped runs lose
    only the overlapped part. Offsets are clamped. Returns a fresh list."""
    total = sum(len(r.text) for r in runs)
    start = max(0, min(start, total))
    end = max(start, min(end, total))
    if not runs:
        return [Run(text=new_text)] if new_text else []

    out: list[Run] = []
    pos = 0
    inserted = False
    for r in runs:
        rs, re_ = pos, pos + len(r.text)
        pos = re_
        overlaps = (start < re_ and end > rs) or (start == end and rs <= start <= re_)
        if not overlaps:
            out.append(r.model_copy(deep=True))
            continue
        pre = r.text[: max(0, min(len(r.text), start - rs))]
        post = r.text[max(0, min(len(r.text), end - rs)):]
        if not inserted:
            merged = pre + new_text + post
            inserted = True
        else:
            merged = pre + post
        if merged:
            out.append(r.model_copy(update={"text": merged}, deep=True))
    if not inserted and new_text:
        out.append(Run(text=new_text))
    return _merge_adjacent(out)


def _merge_adjacent(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        if not r.text:
            continue
        if out and (out[-1].bold, out[-1].italic, out[-1].underline, out[-1].source_ids) == (r.bold, r.italic, r.underline, r.source_ids):
            out[-1] = out[-1].model_copy(update={"text": out[-1].text + r.text})
        else:
            out.append(r)
    return out


def set_container_text(c: Any, text: str) -> None:
    """Replace the whole text of a container, keeping the first run's formatting and the union of
    the source ids already cited (an edit does not silently drop citations)."""
    keep_ids: list[str] = []
    for r in c.runs:
        for s in r.source_ids:
            if s not in keep_ids:
                keep_ids.append(s)
    first = c.runs[0] if c.runs else Run()
    c.runs = [first.model_copy(update={"text": text, "source_ids": keep_ids}, deep=True)] if text else []


def clone_with_new_ids(block: Any) -> Any:
    data = block.model_dump()
    data["id"] = new_id()

    def _fix(o: Any) -> Any:
        if isinstance(o, dict):
            if "id" in o and o is not data:
                o["id"] = new_id("i")
            for v in o.values():
                _fix(v)
        elif isinstance(o, list):
            for v in o:
                _fix(v)
        return o

    for k, v in data.items():
        if k != "id":
            _fix(v)
    return type(block).model_validate(data)


_DOC_ADAPTER: Any = None


def parse_document(data: Any) -> Document:
    """Validate an IR dict (raises pydantic.ValidationError). Re-numbers paragraphs."""
    doc = Document.model_validate(data)
    # Guard: every block gets a unique id (a client may send duplicates after a copy-paste).
    seen: set[str] = set()
    for b in doc.blocks:
        if not b.id or b.id in seen:
            b.id = new_id()
        seen.add(b.id)
    renumber(doc)
    return doc
