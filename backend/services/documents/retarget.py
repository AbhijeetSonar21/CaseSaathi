"""
Translate a whole document into another registry language.

Structural parts that CODE composed (court header, cause title, intro, competence, verification,
signature) are re-composed in the target language from the case record, so labels, legal
formulas and script are exactly what the generator would have written. Everything else
(paragraphs, headings, prayer items, table cells, annexure descriptions) goes through the
translation service in small batches. Block ids and source citations are preserved, so the
translated copy lines up with the original paragraph by paragraph.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from . import compose as cp
from . import openers
from .ir import Document, container_block, container_text, iter_containers, set_container_text
from .record import CaseRecord
from .translate import translate_texts

RECOMPOSED_KINDS = {"court_header", "intro", "competence", "verification", "cause_title", "signature"}
BATCH = 10


def _is_recomposed(block: Any) -> bool:
    return bool(block is not None and getattr(block, "composed", False) and getattr(block, "kind", None) in RECOMPOSED_KINDS)


async def translate_document(
    doc: Document, record: Optional[CaseRecord], target: str, source_record: Optional[CaseRecord] = None
) -> tuple[Document, bool, list[str]]:
    """Returns (translated copy, fully_translated, warnings). The input is not modified.

    `record` is this case's record with proper nouns already in the TARGET script (when known);
    `source_record` is the same record as the SOURCE draft was composed from (to tell which fields
    the advocate set by hand)."""
    new = doc.model_copy(deep=True)
    source = doc.language
    new.language = target
    warnings: list[str] = []

    if record is not None:
        from .doctypes import get_spec

        label = cp.person_label_for(get_spec(doc.doc_type), record)
        src_rec = source_record or record
        dn = (doc.fields.get("deponent_name") or "").strip()
        # When the deponent is simply the client (the default), let the target-language record supply the
        # name (court-script spelling) and the client's own role/address; an explicitly chosen other person
        # keeps the name exactly as written.
        explicit_deponent = dn if dn and dn.lower() != (src_rec.client_name or "").strip().lower() else None
        old_default = cp.build_fields(src_rec, source, deponent_name=explicit_deponent, person_label=label)
        fresh = cp.build_fields(record, target, deponent_name=explicit_deponent, person_label=label)
        merged = dict(fresh)
        for k, v in doc.fields.items():
            # keep anything the advocate set themselves (it differs from the generated default)
            if k in old_default and v != old_default[k] and k != "language":
                merged[k] = v
            elif k not in fresh:
                merged[k] = v
        merged["language"] = target
        new.fields = merged
        cp.recompose(new, record)
    else:
        new.fields = {**new.fields, "language": target}

    # What still needs translating: containers whose block code did not recompose.
    jobs: list[tuple[str, Any, str]] = []  # (kind, handle, text)
    for c in iter_containers(new):
        blk = container_block(new, c.id)
        if _is_recomposed(blk):
            continue
        text = container_text(c)
        if text.strip():
            jobs.append(("container", c, text))
    for b in new.blocks:
        if b.type == "prayer_list":
            if b.heading:
                jobs.append(("attr:heading", b, b.heading))
            if b.intro:
                jobs.append(("attr:intro", b, b.intro))
        elif b.type == "annexure_list" and not _is_recomposed(b) and b.heading:
            jobs.append(("attr:heading", b, b.heading))

    if not jobs:
        return new, True, warnings

    texts = [j[2] for j in jobs]
    groups = [texts[i:i + BATCH] for i in range(0, len(texts), BATCH)]
    sem = asyncio.Semaphore(3)

    async def run(g: list[str]) -> tuple[list[str], bool, Optional[str]]:
        async with sem:
            return await translate_texts(g, target, source, context="Indian court document: paragraphs of a draft", allow_preview=True)

    results = await asyncio.gather(*(run(g) for g in groups))
    out: list[str] = []
    all_ok = True
    for (translated, ok, _err), g in zip(results, groups):
        all_ok = all_ok and ok
        out.extend(translated if len(translated) == len(g) else g)

    changed_any = False
    for (kind, handle, original), new_text in zip(jobs, out):
        new_text = (new_text or "").strip()
        if not new_text or new_text == original.strip():
            continue
        changed_any = True
        if kind == "container":
            blk = container_block(new, handle.id)
            if blk is not None and blk.type == "numbered_para":
                new_text = openers.fix_opener(openers.strip_enumeration(new_text), target)
            set_container_text(handle, new_text)
        elif kind == "attr:heading":
            handle.heading = new_text
        elif kind == "attr:intro":
            handle.intro = new_text
    if not all_ok:
        warnings.append("translation_preview" if changed_any else "body_not_translated")
    new.title = doc.title
    new.meta = {**doc.meta, "translated_from_language": source}
    return new, all_ok, warnings
