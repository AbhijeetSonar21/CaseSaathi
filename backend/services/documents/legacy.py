"""
Plain-text drafts written before the document IR existed become IR on first open, so every
old draft gets the same editor, preview and exports. Conservative: headings are ALL-CAPS lines,
numbered paragraphs start "1." / "1)", everything else is a paragraph.
"""

from __future__ import annotations

import re
from typing import Optional

from .ir import (
    Document,
    Heading,
    NumberedPara,
    PageSpec,
    Para,
    Run,
    renumber,
)

_NUM_RE = re.compile(r"^\s*(\d{1,3})\s*[.)]\s+(.*\S)\s*$")


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90 or s.endswith((".", ",", ";", ":")):
        return False
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 3:
        return False
    # Latin ALL-CAPS only; Indic scripts have no case, so they stay paragraphs.
    if not all(c.isupper() for c in letters if c.isascii()):
        return False
    return any(c.isascii() for c in letters)


def ir_from_text(
    content: str,
    doc_type: str,
    title: str,
    language: str = "en",
    *,
    page: Optional[PageSpec] = None,
    template_id: Optional[str] = None,
    fields: Optional[dict] = None,
    meta: Optional[dict] = None,
) -> Document:
    blocks: list = []
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _NUM_RE.match(line)
        if m:
            blocks.append(NumberedPara(number=int(m.group(1)), runs=[Run(text=m.group(2).strip())]))
        elif _is_heading(line):
            blocks.append(Heading(level=1, align="center", runs=[Run(text=line.strip())]))
        else:
            blocks.append(Para(runs=[Run(text=line.strip())]))
    doc = Document(
        doc_type=doc_type or "case_brief",
        language=language or "en",
        template_id=template_id,
        title=title or "",
        page=page or PageSpec(),
        fields=dict(fields or {}),
        blocks=blocks,
        meta={**(meta or {}), "from_text": True},
    )
    renumber(doc)
    return doc
