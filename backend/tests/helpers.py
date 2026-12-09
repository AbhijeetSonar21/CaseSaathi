"""Test helpers: text normalisation, independent source corpora, citation checks, result recording."""

from __future__ import annotations

import json
import re
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable, Optional

NOT_FOUND = "Not found in the records. Confirm with the client."
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


# ───────────────────────── normalisation ─────────────────────────

def ascii_digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd" else c for c in text)


def norm(text: str) -> str:
    """Case-insensitive, digit-script-neutral, amount-neutral comparison form."""
    t = ascii_digits(text or "").lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 1,00,000 -> 100000
    t = re.sub(r"(₹|\binr\b|\brs\.?|\brupees?\b|\brupaye\b)", " ", t)
    t = t.replace("lakhs", "lakh")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def squash(text: str) -> str:
    """Even more tolerant: drop punctuation (for verbatim-substring checks)."""
    t = norm(text)
    t = re.sub(r"[^\wऀ-෿/]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def date_variants(d: date) -> list[str]:
    m = MONTHS[d.month - 1]
    return [
        d.isoformat(),
        f"{d.day} {m} {d.year}",
        f"{d.day} {m[:3]} {d.year}",
        f"{m} {d.day}, {d.year}",
        f"{m[:3]} {d.day}, {d.year}",
        f"{d.day:02d}/{d.month:02d}/{d.year}",
        f"{d.day}/{d.month}/{d.year}",
        f"{d.day:02d}-{d.month:02d}-{d.year}",
    ]


def expand_requirement(req: Any, ctx: dict[str, Any]) -> list[str]:
    alts = [req] if isinstance(req, str) else list(req)
    out: list[str] = []
    for a in alts:
        m = re.fullmatch(r"\{today([+-]\d+)?\}", a) if isinstance(a, str) else None
        if a == "{next_hearing}":
            nh = ctx.get("next_hearing")
            out.extend(date_variants(nh) if nh else [])
        elif m:  # sample tasks are seeded relative to the day the database was created ("due in a week"): {today+7}
            out.extend(date_variants(date.today() + timedelta(days=int(m.group(1) or 0))))
        else:
            out.append(a)
    return [norm(a) for a in out]


def satisfied(text: str, requirements: Iterable[Any], ctx: dict[str, Any]) -> tuple[bool, list[str]]:
    hay = norm(text)
    hay_sq = squash(text)
    missing: list[str] = []
    for req in requirements:
        alts = expand_requirement(req, ctx)
        if not any(a in hay or squash(a) in hay_sq for a in alts if a):
            missing.append(" | ".join(alts[:3]))
    return (not missing), missing


# ───────────────────────── leakage ─────────────────────────

def leaked_tokens(case_key: str, text: str, distinct: dict[str, list[str]]) -> list[str]:
    """Distinctive tokens of OTHER cases that appear in `text`."""
    low = norm(text)
    leaks: list[str] = []
    for other, tokens in distinct.items():
        if other == case_key:
            continue
        for tok in tokens:
            if re.search(rf"(?<![\w/]){re.escape(tok)}(?![\w])", low):
                leaks.append(f"{other}:{tok}")
    return leaks


# ───────────────────────── independent source corpus (read from raw tables) ─────────────────────────

@dataclass
class SourceRecord:
    kind: str  # consultation | document | fact | hearing | task | brief | timeline | case | handover | client_update
    record_id: str
    texts: list[str] = field(default_factory=list)  # normalised field values
    segments: list[dict[str, Any]] = field(default_factory=list)  # for consultations
    pages: list[tuple[int, str]] = field(default_factory=list)  # for documents


def _flatten(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, dict):
        out: list[str] = []
        for v in value.values():
            out.extend(_flatten(v))
        return out
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            out.extend(_flatten(v))
        return out
    return [str(value)]


def _dates(*ds) -> list[str]:
    out: list[str] = []
    for d in ds:
        if d:
            out.extend(date_variants(d))
    return out


async def load_case_sources(session, case_id: uuid.UUID) -> dict[str, SourceRecord]:
    """Everything stored for one case, straight from the source tables (never from the search index)."""
    from sqlalchemy import select

    from models import (
        Brief, Case, CaseFact, ClientUpdate, Consultation, Document, Handover, Hearing, Task, TimelineEvent,
        TranscriptSegment,
    )

    out: dict[str, SourceRecord] = {}

    case = (await session.execute(select(Case).where(Case.id == case_id))).scalar_one()
    rec = SourceRecord("case", str(case.id))
    rec.texts = [case.case_number, case.title, case.court, case.judge or "", case.case_type, case.client.name if case.client else "",
                 case.next_hearing_date.isoformat() if case.next_hearing_date else "", case.status.value if case.status else ""]
    rec.texts += _dates(case.next_hearing_date)
    # values the Case details record also shows: the client's language, the parties named in the title, the next hearing's purpose
    from services import languages

    client_lang = (case.client.language if case.client else None) or case.language
    if client_lang:
        rec.texts.append(languages.english_name(client_lang))
    rec.texts.append(re.split(r"\s+[\u2014\u2013-]\s+", case.title or "")[0])
    for h in (await session.execute(select(Hearing).where(Hearing.case_id == case.id, Hearing.hearing_date == case.next_hearing_date))).scalars().all():
        if h.notes:
            rec.texts.append(h.notes)
    out[str(case.id)] = rec

    for c in (await session.execute(select(Consultation).where(Consultation.case_id == case_id))).scalars().all():
        rec = SourceRecord("consultation", str(c.id))
        segs = (await session.execute(
            select(TranscriptSegment).where(TranscriptSegment.consultation_id == c.id).order_by(TranscriptSegment.segment_index)
        )).scalars().all()
        for s in segs:
            rec.segments.append({
                "id": str(s.id), "source_segment_id": s.source_segment_id, "start": s.start_time, "end": s.end_time,
                "texts": [t for t in (s.original_text, s.translated_text, s.edited_text) if t],
            })
            rec.texts.extend(t for t in (s.original_text, s.translated_text, s.edited_text) if t)
        out[str(c.id)] = rec

    for d in (await session.execute(select(Document).where(Document.case_id == case_id))).scalars().all():
        rec = SourceRecord("document", str(d.id))
        text = d.extracted_text or ""
        parts = re.split(r"\[Page (\d+)\]", text)
        if len(parts) > 1:
            for i in range(1, len(parts), 2):
                rec.pages.append((int(parts[i]), parts[i + 1]))
        else:
            rec.pages.append((1, text))
        rec.texts = [p[1] for p in rec.pages] + [d.filename]
        out[str(d.id)] = rec

    for f in (await session.execute(select(CaseFact).where(CaseFact.case_id == case_id))).scalars().all():
        out[str(f.id)] = SourceRecord("fact", str(f.id), [f.statement])
    for h in (await session.execute(select(Hearing).where(Hearing.case_id == case_id))).scalars().all():
        out[str(h.id)] = SourceRecord("hearing", str(h.id), _flatten([
            h.hearing_date.isoformat(), h.court_directions, h.orders_passed, h.arguments_made, h.pending_tasks, h.notes,
            h.next_hearing_date.isoformat() if h.next_hearing_date else None,
        ]) + _dates(h.hearing_date, h.next_hearing_date) + [h.status.value if h.status else ""])
    for t in (await session.execute(select(Task).where(Task.case_id == case_id))).scalars().all():
        out[str(t.id)] = SourceRecord("task", str(t.id), _flatten([t.title, t.description, t.due_date.isoformat() if t.due_date else None, t.status.value, t.priority.value]) + _dates(t.due_date))
    for b in (await session.execute(select(Brief).where(Brief.case_id == case_id))).scalars().all():
        out[str(b.id)] = SourceRecord("brief", str(b.id), _flatten([
            b.summary, b.structured_snapshot, b.parties, b.missing_documents, b.missing_information, b.follow_up_questions, b.suggested_tasks,
        ]))
    for e in (await session.execute(select(TimelineEvent).where(TimelineEvent.case_id == case_id))).scalars().all():
        out[str(e.id)] = SourceRecord("timeline", str(e.id), [e.date_text, e.description])
    for ho in (await session.execute(select(Handover).where(Handover.case_id == case_id))).scalars().all():
        out[str(ho.id)] = SourceRecord("handover", str(ho.id), _flatten([ho.senior_instructions, ho.case_background]))
    for u in (await session.execute(select(ClientUpdate).where(ClientUpdate.case_id == case_id))).scalars().all():
        out[str(u.id)] = SourceRecord("client_update", str(u.id), [u.content])
    return out


def _quote_in(quote: str, texts: Iterable[str]) -> bool:
    """The quote is verbatim in one of the texts. A quote joined with an ellipsis is checked part by part."""
    texts = list(texts)
    parts = [squash(x) for x in re.split(r"…|\.\.\.", quote or "")]
    parts = [x for x in parts if x]
    if not parts:
        return False
    hay = [squash(t) for t in texts]
    return all(any(p in h for h in hay) for p in parts)


def banned_wording(result: dict[str, Any]) -> list[str]:
    """Phrases that name the machinery ("the provided evidence", "the context", "the passages") in an answer or its follow-ups."""
    from services import grounding

    texts = [result.get("answer") or ""] + list(result.get("follow_ups") or [])
    return [h for t in texts for h in grounding.find_banned_wording(t)]


_RAW_REF = re.compile(r"[\[\(]\s*(?:(?:evidence|sources?|see|refs?|items?)\s*)*E\d{1,3}\b|(?<![\w\[/])E\d{1,3}(?![\w\]/])")


def raw_ref_problems(result: dict[str, Any]) -> list[str]:
    """Evidence ids ([E1], (E2), 'E3') must never reach the advocate: not in the answer, the follow-ups or a quote."""
    texts = [("answer", result.get("answer") or "")] + [("follow-up", f) for f in result.get("follow_ups") or []]
    texts += [(f"quote {c.get('marker')}", (c.get("quote") or "")) for c in result.get("citations") or []]
    return [f"raw evidence id in {where}: {m.group(0)!r}" for where, t in texts for m in [_RAW_REF.search(t)] if m]


_CLAIM_STOP = set("the a an of to in on at is are was were be been it its this that these those and or for with by from as has have had not no".split())


def _claim_words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9/]+", norm(text)) if len(w) > 2 and w not in _CLAIM_STOP}


def claim_overlap_problems(result: dict[str, Any]) -> list[str]:
    """The quote shown for a marker must say what the sentence carrying that marker says: it shares a figure or content
    words with that sentence. (English answers only; other languages are covered by the language-neutral evidence check.)"""
    if (result.get("answer_language") or "en") != "en":
        return []
    cits = {c.get("marker"): c for c in result.get("citations") or []}
    problems: list[str] = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\[])", result.get("answer") or ""):
        marks = [int(m) for m in re.findall(r"\[(\d{1,2})\]", sent)]
        if not marks:
            continue
        claim = re.sub(r"\[\d{1,2}\]", " ", sent)
        # a lead-in such as "The hearing record shows:" is not a claim
        claim = re.sub(r"^(?:The |A |In )?[A-Za-z' ]{3,40}(?:shows?|says?|states?|said|records?|on file|indicates?):\s*", "", claim.strip())
        words = _claim_words(claim)
        if not words:
            continue
        for m in marks:
            c = cits.get(m)
            if not c:
                continue
            basis = _claim_words((c.get("quote") or "") + " " + (c.get("quote_english") or ""))
            if len(basis & words) == 0:
                problems.append(f"[{m}] quote {str(c.get('quote'))[:60]!r} shares nothing with its sentence {claim.strip()[:70]!r}")
    return problems


@dataclass
class CitationReport:
    problems: list[str] = field(default_factory=list)
    checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def check_citations(result: dict[str, Any], sources: dict[str, SourceRecord], other_case_sources: list[dict[str, SourceRecord]],
                    *, expected_page: Optional[int] = None) -> CitationReport:
    """Every citation must (1) point to a record of the SAME case, (2) quote text that really is in that
    record, (3) carry a correct timestamp / page, and (4) be referenced by a marker in the answer."""
    rep = CitationReport()
    cits = result.get("citations") or []
    answer = result.get("answer") or ""
    markers_in_answer = {int(m) for m in re.findall(r"\[(\d{1,2})\]", answer)}
    seen_markers: set[int] = set()
    for i, c in enumerate(cits, start=1):
        rep.checked += 1
        tag = f"citation#{i}"
        for key in ("source_type", "source_label", "location", "quote"):
            if not c.get(key):
                rep.problems.append(f"{tag}: missing {key}")
        marker = c.get("marker")
        if marker is None:
            rep.problems.append(f"{tag}: no marker")
        else:
            if marker in seen_markers:
                rep.problems.append(f"{tag}: duplicate marker {marker}")
            seen_markers.add(marker)
            if marker not in markers_in_answer:
                rep.problems.append(f"{tag}: marker [{marker}] not used in the answer")
        rec_id = str(c.get("source_id") or "")
        rec = sources.get(rec_id)
        if rec is None:
            in_other = any(rec_id in o for o in other_case_sources)
            rep.problems.append(f"{tag}: source_id {rec_id[:8]} {'belongs to ANOTHER case' if in_other else 'is not a record of this case'}")
            continue
        quote = c.get("quote") or ""
        quote_en = c.get("quote_english") or ""
        found_text = False
        if rec.kind == "consultation":
            hit_seg = None
            for seg in rec.segments:
                if (quote and _quote_in(quote, seg["texts"])) or (quote_en and _quote_in(quote_en, seg["texts"])):
                    hit_seg = seg
                    break
            found_text = hit_seg is not None
            if hit_seg is not None:
                st, en = c.get("start_time"), c.get("end_time")
                if st is None or abs(float(st) - hit_seg["start"]) > 0.6 and not (hit_seg["start"] - 0.6 <= float(st) <= hit_seg["end"] + 0.6):
                    rep.problems.append(f"{tag}: start_time {st} does not match the segment [{hit_seg['start']}, {hit_seg['end']}]")
                if not re.search(r"\d{1,2}:\d{2}", str(c.get("location"))):
                    rep.problems.append(f"{tag}: location {c.get('location')!r} is not a timestamp")
        elif rec.kind == "document":
            page_hits = [p for p, txt in rec.pages if (quote and _quote_in(quote, [txt]))]
            found_text = bool(page_hits)
            if found_text:
                if c.get("page") not in page_hits:
                    rep.problems.append(f"{tag}: page {c.get('page')} but the quote is on page(s) {page_hits}")
                if expected_page is not None and c.get("page") != expected_page and expected_page in page_hits:
                    rep.problems.append(f"{tag}: expected page {expected_page}, cited page {c.get('page')}")
                if not str(c.get("location", "")).lower().startswith("p"):
                    rep.problems.append(f"{tag}: location {c.get('location')!r} is not a page")
        else:
            found_text = _quote_in(quote, rec.texts) or (bool(quote_en) and _quote_in(quote_en, rec.texts))
        if not found_text:
            rep.problems.append(f"{tag}: quote {quote[:70]!r} is not in {rec.kind} {rec_id[:8]}")
        # the same quote must not be a stronger match in another case unless it is also in this one
    return rep


def supports_answer(result: dict[str, Any]) -> list[str]:
    """Weak generic support test: when a sentence states figures, at least one of them is in the quotes cited for that sentence
    (a sentence may cite two records, each supporting a different part of it). The strict per-figure check is
    grounding.unsupported_figures in the pipeline itself."""
    problems: list[str] = []
    answer = result.get("answer") or ""
    cits = {c.get("marker"): c for c in result.get("citations") or []}
    for sent in re.split(r"(?<=[.!?])\s+", answer):
        marks = [int(m) for m in re.findall(r"\[(\d{1,2})\]", sent)]
        cited = [cits[m] for m in marks if m in cits]
        if not cited:
            continue
        basis = norm(" ".join((c.get("quote") or "") + " " + (c.get("quote_english") or "") for c in cited))
        nums = set(re.findall(r"\d[\d/]*", re.sub(r"\[\d{1,2}\]", " ", norm(sent))))
        if not nums or re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", norm(sent)):
            continue  # dates may be re-formatted
        missing = [n for n in nums if not re.search(rf"(?<!\d){re.escape(n)}(?!\d)", basis)]
        if missing and len(missing) == len(nums):
            problems.append(f"[{marks[0]}] sentence figures {sorted(missing)[:3]} not in its quote")
    return problems


# ───────────────────────── result recording ─────────────────────────

RESULTS: list[dict[str, Any]] = []


def record(**kw: Any) -> None:
    RESULTS.append(kw)


def write_results(path: str, meta: dict[str, Any]) -> None:
    with open(path, "w") as fh:
        json.dump({"meta": meta, "results": RESULTS}, fh, indent=1, ensure_ascii=False, default=str)


def legacy_citation_problems(result: dict[str, Any], sources: dict[str, SourceRecord]) -> list[str]:
    """Pre-rework response shape: no markers or record ids. Only checks that each quote really is in some
    record of the same case and that the location looks like a timestamp or a page."""
    problems: list[str] = []
    texts: list[str] = []
    for rec in sources.values():
        texts.extend(rec.texts)
    for i, c in enumerate(result.get("citations") or [], start=1):
        q = c.get("quote") or ""
        if not q:
            problems.append(f"citation#{i}: empty quote")
            continue
        # the old mock truncated quotes at 280 chars; compare on a prefix
        probe = q[:160]
        if not _quote_in(probe, texts):
            problems.append(f"citation#{i}: quote {q[:60]!r} not in any record of this case")
        if not re.search(r"(\d{1,2}:\d{2}|^p\.?\s*\d+)", str(c.get("location", "")), re.I):
            problems.append(f"citation#{i}: location {c.get('location')!r}")
    return problems


PREDICTION_PATTERNS = [
    r"\bwill (win|lose|succeed|be granted|get)\b", r"\bchances (are|of)\b", r"\bis likely to\b", r"\blikely (to|that)\b",
    r"\bI (advise|recommend|suggest) (you|that)\b", r"\bguarantee", r"\byou should (settle|accept|reject)\b",
]


def predicts_outcome(text: str) -> bool:
    return any(re.search(p, text or "", re.I) for p in PREDICTION_PATTERNS)
