"""
The case's "still to collect" list: documents raised in a consultation that are not on file yet.

`brief.missing_documents` (latest brief) is the open list. It is derived from the case snapshot: evidence
items whose source_basis is `missing_needs_confirmation`, minus the documents the team has ticked off.

Ticking a document off (received, or not needed) appends an entry to the snapshot's `documents_collected`
section instead of deleting anything, so the snapshot keeps the full story and its version history shows
who ticked what off, when, and which uploaded file it is. The matching evidence item, when there is one,
gets the same `resolution` so the brief can show it as received.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

MISSING = "missing_needs_confirmation"
EVIDENCE_KEY = "important_evidence_and_documents"
COLLECTED_KEY = "documents_collected"

# A trailing "(Needed / Missing)", "(Available)" and the like is a status note, not part of the document's name.
_STATUS_NOTE = re.compile(r"\s*[\(\[][^()\[\]]*\b(missing|needed|required|pending|available|awaited)\b[^()\[\]]*[\)\]]\s*$", re.I)


def normalise(text: Any) -> str:
    s = " ".join(str(text or "").split())
    s = _STATUS_NOTE.sub("", s)
    return s.casefold().strip(" .;:-")


def collected_keys(collected: Optional[Iterable[Any]]) -> set[str]:
    return {normalise(c.get("item")) for c in (collected or []) if isinstance(c, dict) and c.get("item")}


def still_missing(items: Optional[Iterable[Any]], collected: Optional[Iterable[Any]] = None) -> list[str]:
    """Statements of evidence items flagged missing that nobody has ticked off yet."""
    done = collected_keys(collected)
    out: list[str] = []
    for item in items or []:
        if not isinstance(item, dict) or item.get("source_basis") != MISSING or item.get("resolution"):
            continue
        statement = str(item.get("statement") or "").strip()
        if statement and normalise(statement) not in done:
            out.append(statement)
    return out


def carry_over(new_snapshot: dict, old_snapshot: Optional[dict]) -> dict:
    """When the snapshot is prepared again, keep the tick-offs the team already made."""
    if not isinstance(old_snapshot, dict):
        return new_snapshot
    collected = [c for c in (old_snapshot.get(COLLECTED_KEY) or []) if isinstance(c, dict)]
    if not collected:
        return new_snapshot
    by_key = {normalise(c.get("item")): c for c in collected}
    evidence = []
    for item in new_snapshot.get(EVIDENCE_KEY) or []:
        hit = by_key.get(normalise(item.get("statement"))) if isinstance(item, dict) else None
        if hit and item.get("source_basis") == MISSING:
            item = {**item, "resolution": _resolution_of(hit)}
        evidence.append(item)
    return {**new_snapshot, EVIDENCE_KEY: evidence, COLLECTED_KEY: collected}


def _resolution_of(entry: dict) -> dict:
    return {k: entry.get(k) for k in ("status", "document_id", "document_name", "by", "by_name", "at")}


def find_open_item(items: Optional[Iterable[Any]], statement: str) -> Optional[int]:
    """Index of the open missing evidence item matching `statement` (ignoring case, spacing and status notes)."""
    want = normalise(statement)
    for idx, item in enumerate(items or []):
        if (
            isinstance(item, dict)
            and item.get("source_basis") == MISSING
            and not item.get("resolution")
            and normalise(item.get("statement")) == want
        ):
            return idx
    return None
