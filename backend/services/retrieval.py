"""
Case search: one persisted, per-case index and a fusion retriever.

Index (`case_passages`): every searchable thing in a case becomes a passage with the case id on the row:
transcript lines, document pages (chunked), and structured records (case header, hearings, verified facts,
tasks, confirmed summaries, timeline, handovers, approved client updates). The index is rebuilt lazily from the
source tables and diffed by content hash, so edits, uploads and deletions show up on the next question.
Vectors are stamped with the embedding model that produced them and are only compared with a query embedded by
the same model.

Retrieval (`search`): several lanes over ONE case, fused with reciprocal-rank fusion, then reranked in code:
  vector lane  - pgvector cosine (live embeddings, or the deterministic offline ones in Demo Mode)
  lexical lane - BM25 over a script-aware tokenizer; question words are mapped to English keywords through
                 the multilingual legal lexicon, with legal synonyms (stay = injunction = status quo)
  entity lane  - exact numbers, ids, sections and dates
  name lane    - fuzzy person / place names (trigram overlap, so "Deshmukh" finds "Deshmukh's")
  document lane- the question names a document ("sale deed", "panchnama")
Then MMR diversification and +-1 neighbours around transcript hits (the answer to an advocate's question is
usually the next line).

Isolation: every SQL statement here filters on `case_id`, and `search` asserts it on the way out.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from models import (
    Brief,
    Case,
    CaseFact,
    CasePassage,
    ClientUpdate,
    Consultation,
    Document,
    Handover,
    HandoverStatus,
    Hearing,
    Task,
    TimelineEvent,
    TranscriptSegment,
    UpdateStatus,
    VerificationStatus,
)
from services import ai_gateway as gateway
from services import case_details
from services import grounding
from services import languages as langs
from services import query_lexicon as lex

logger = logging.getLogger("casesaathi.retrieval")

RRF_K = 60
INLINE_EMBED_BUDGET = 24  # texts embedded inside a request; the rest is finished in the background


def current_embedding_model() -> str:
    return gateway.current_embedding_model()


# ═══════════════════════════════════════════════════════════════════
#  1. Passage construction (source records -> PassageSpec)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class PassageSpec:
    source_type: str
    source_id: uuid.UUID
    source_key: str
    source_label: str
    location: str
    text: str
    ord: int = 0
    page: Optional[int] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    speaker: Optional[str] = None
    language: Optional[str] = None
    record_date: Optional[date] = None
    text_en: Optional[str] = None
    audience: str = "all"
    search_text: str = ""
    content_hash: str = ""


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def fmt_date(d: Optional[date]) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}" if d else ""


def _mmss(seconds: float) -> str:
    s = int(max(0, seconds or 0))
    return f"{s // 60:02d}:{s % 60:02d}"


def _clean(text: Optional[str]) -> str:
    return re.sub(r"[ \t]+", " ", (text or "").replace("\r", "")).strip()


_PAGE_RE = re.compile(r"\[Page (\d+)\]")


def split_pages(text: str) -> list[tuple[Optional[int], str]]:
    parts = _PAGE_RE.split(text or "")
    if len(parts) > 1:
        pages = []
        lead = parts[0].strip()
        if lead:
            pages.append((1, lead))
        for i in range(1, len(parts), 2):
            body = parts[i + 1].strip()
            if body:
                pages.append((int(parts[i]), body))
        return pages
    if "\f" in (text or ""):
        return [(i + 1, p.strip()) for i, p in enumerate(text.split("\f")) if p.strip()]
    return [(1, text.strip())] if (text or "").strip() else []


def sentences(text: str) -> list[str]:
    return lex.split_sentences(text)


def chunk_text(text: str, max_chars: int = 900) -> list[str]:
    """Sentence-aligned chunks of at most ~max_chars; keeps short pages whole."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    chunks: list[str] = []
    cur = ""
    for sent in sentences(text):
        if cur and len(cur) + len(sent) + 1 > max_chars:
            chunks.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip() if cur else sent
    if cur:
        chunks.append(cur)
    return chunks


def _is_latin(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return not letters or sum(1 for c in letters if ord(c) < 0x250) / len(letters) > 0.8


def _finish_spec(sp: PassageSpec, context: str) -> PassageSpec:
    parts = [f"[{context}]" if context else "", grounding.strip_instructions(sp.text)]  # an order hidden in a record is not searchable
    if sp.text_en and sp.text_en != sp.text:
        parts.append(f"| {grounding.strip_instructions(sp.text_en)}")
    elif not _is_latin(sp.text):
        kw = lex.to_english_keywords(sp.text)
        if kw:
            parts.append(f"| {kw}")
    sp.search_text = " ".join(p for p in parts if p).strip()
    h = hashlib.sha256()
    for part in (sp.source_type, sp.source_key, sp.source_label, sp.location, str(sp.page), str(sp.start_time), str(sp.end_time), str(sp.ord),
                 sp.audience, str(sp.record_date), sp.text, sp.text_en or "", sp.search_text):
        h.update(part.encode())
        h.update(b"\x1f")
    sp.content_hash = h.hexdigest()
    return sp


async def build_passages(session: AsyncSession, case_id: uuid.UUID) -> list[PassageSpec]:
    """Everything searchable for ONE case, read straight from the source tables."""
    from providers.speech import is_non_speech_or_error_text

    specs: list[PassageSpec] = []

    case = (await session.execute(select(Case).where(Case.id == case_id).options(selectinload(Case.client)))).scalar_one_or_none()
    if case is None or case.deleted_at is not None:
        return []
    hearings = (await session.execute(select(Hearing).where(Hearing.case_id == case_id).order_by(Hearing.hearing_date))).scalars().all()
    upcoming = next((h for h in hearings if case.next_hearing_date and h.hearing_date == case.next_hearing_date and h.notes), None)
    client_lang = (case.client.language if case.client else None) or case.language
    parties = re.split(r"\s+[—–-]\s+", case.title or "")[0].strip()
    lines = [
        ("Case number", case.case_number), ("Case title", case.title),
        ("Parties", parties if re.search(r"\bvs?\.?\s", parties, re.I) else None),
        ("Court", case.court), ("Judge", case.judge),
        ("Case type", case.case_type), ("Client", case.client.name if case.client else None),
        ("Client language", langs.english_name(client_lang) if client_lang else None),
        ("Case status", case.status.value if case.status else None),
        ("Next hearing date", fmt_date(case.next_hearing_date)),
        ("Next hearing purpose", _clean(upcoming.notes)[:220] if upcoming else None),
    ]
    body = "\n".join(f"{k}: {v}" for k, v in lines if v)
    specs.append(_finish_spec(PassageSpec("case", case.id, f"case:{case.id}", "Case details", "Details", body, record_date=case.next_hearing_date),
                              f"Case details {case.case_number}"))

    # ── transcripts ──
    consults = (await session.execute(select(Consultation).where(Consultation.case_id == case_id).order_by(Consultation.started_at))).scalars().all()
    for idx, c in enumerate(consults, start=1):
        label = f"Session #{idx}"
        when = c.started_at.date() if c.started_at else None
        segs = (await session.execute(select(TranscriptSegment).where(TranscriptSegment.consultation_id == c.id).order_by(TranscriptSegment.segment_index))).scalars().all()
        for s in segs:
            original = _clean(s.original_text)
            edited = _clean(s.edited_text)
            translated = _clean(s.translated_text)
            shown = edited or original
            if not shown or "[OFF THE RECORD" in shown.upper() or is_non_speech_or_error_text(shown):
                continue
            english = None if edited else (translated if translated and translated != original else None)
            sp = PassageSpec("transcript", c.id, f"seg:{s.id}", f"{label} · {fmt_date(when)}" if when else label, _mmss(s.start_time), shown,
                             ord=s.segment_index, start_time=float(s.start_time), end_time=float(s.end_time), speaker=s.speaker,
                             language=s.language, record_date=when, text_en=english)
            specs.append(_finish_spec(sp, f"{label} {s.speaker} {_mmss(s.start_time)}"))

    # ── documents ──
    docs = (await session.execute(select(Document).where(Document.case_id == case_id).order_by(Document.created_at))).scalars().all()
    for d in docs:
        n = 0
        for page, page_text in split_pages(d.extracted_text or ""):
            for j, chunk in enumerate(chunk_text(page_text)):
                loc = f"p.{page}" if page else ""
                sp = PassageSpec("document", d.id, f"doc:{d.id}:{page or 0}:{j}", d.filename, loc, chunk, ord=n, page=page,
                                 language=d.text_language, record_date=d.created_at.date() if d.created_at else None)
                specs.append(_finish_spec(sp, f"{d.filename} {('page ' + str(page)) if page else ''}".strip()))
                n += 1

    # ── verified facts ──
    facts = (await session.execute(select(CaseFact).where(CaseFact.case_id == case_id, CaseFact.verification_status == VerificationStatus.VERIFIED))).scalars().all()
    for f in facts:
        sp = PassageSpec("fact", f.id, f"fact:{f.id}", "Verified fact", "Verified fact", _clean(f.statement), start_time=f.start_time, end_time=f.end_time)
        specs.append(_finish_spec(sp, f"Verified {f.category.value.replace('_', ' ')}"))

    # ── hearings ──
    for h in hearings:
        rows = [("Hearing date", fmt_date(h.hearing_date)), ("Hearing status", h.status.value if h.status else None)]
        rows += [("Court direction", x) for x in (h.court_directions or [])]
        rows += [("Order passed", h.orders_passed)]
        rows += [("Argument made", x) for x in (h.arguments_made or [])]
        rows += [("Pending task", x) for x in (h.pending_tasks or [])]
        rows += [("Notes", h.notes), ("Next hearing date", fmt_date(h.next_hearing_date))]
        body = "\n".join(f"{k}: {_clean(str(v))}" for k, v in rows if v)
        sp = PassageSpec("hearing", h.id, f"hearing:{h.id}", f"Hearing · {fmt_date(h.hearing_date)}", fmt_date(h.hearing_date), body, record_date=h.hearing_date)
        specs.append(_finish_spec(sp, f"Hearing {fmt_date(h.hearing_date)}"))

    # ── tasks ──
    tasks = (await session.execute(select(Task).where(Task.case_id == case_id))).scalars().all()
    for t in tasks:
        rows = [("Task", t.title), ("Task details", t.description), ("Task status", t.status.value if t.status else None),
                ("Task due date", fmt_date(t.due_date)), ("Task priority", t.priority.value if t.priority else None)]
        body = "\n".join(f"{k}: {_clean(str(v))}" for k, v in rows if v)
        specs.append(_finish_spec(PassageSpec("task", t.id, f"task:{t.id}", "Task", fmt_date(t.due_date) or "Task", body, record_date=t.due_date), "Task"))

    # ── confirmed summaries and their open items ──
    briefs = (await session.execute(select(Brief).where(Brief.case_id == case_id, Brief.summary_status == "confirmed").order_by(Brief.created_at))).scalars().all()
    for b in briefs:
        n = 0
        for chunk in chunk_text(_clean(b.summary), 330):
            specs.append(_finish_spec(PassageSpec("summary", b.id, f"summary:{b.id}:{n}", "Case summary", "Summary", chunk, ord=n), "Confirmed case summary"))
            n += 1
        items = []
        items += [("Missing document", x) for x in (b.missing_documents or [])]
        items += [("Missing information", x) for x in (b.missing_information or [])]
        items += [("Suggested task", x) for x in (b.suggested_tasks or [])]
        for i, (k, v) in enumerate(items):
            specs.append(_finish_spec(PassageSpec("summary", b.id, f"openitems:{b.id}:{i}", "Open items", "Open items", f"{k}: {_clean(str(v))}", ord=n + 1 + i), "Open item from the consultation"))

    # ── timeline (confirmed events only) ──
    events = (await session.execute(select(TimelineEvent).where(TimelineEvent.case_id == case_id, TimelineEvent.source_type != "candidate").order_by(TimelineEvent.event_date.asc().nullslast()))).scalars().all()
    for e in events:
        body = f"Event date: {e.date_text}\nEvent: {_clean(e.description)}"
        specs.append(_finish_spec(PassageSpec("timeline", e.id, f"timeline:{e.id}", "Timeline", e.date_text, body, record_date=e.event_date), f"Timeline {e.date_text}"))

    # ── handovers (a draft is for the senior advocate only) ──
    handovers = (await session.execute(select(Handover).where(Handover.case_id == case_id).order_by(Handover.created_at))).scalars().all()
    for h in handovers:
        audience = "senior" if h.status == HandoverStatus.DRAFT else "all"
        label = "Handover (draft)" if h.status == HandoverStatus.DRAFT else "Handover"
        n = 0
        if h.senior_instructions:
            for chunk in chunk_text(_clean(h.senior_instructions), 360):
                specs.append(_finish_spec(PassageSpec("handover", h.id, f"handover-i:{h.id}:{n}", label, "Instructions", f"Senior advocate's instructions: {chunk}", ord=n, audience=audience, language=h.language), "Handover instructions"))
                n += 1
        if h.case_background:
            for chunk in chunk_text(_clean(h.case_background), 360):
                specs.append(_finish_spec(PassageSpec("handover", h.id, f"handover-b:{h.id}:{n}", label, "Background", f"Handover background: {chunk}", ord=n, audience=audience, language=h.language), "Handover background"))
                n += 1

    # ── client updates that were approved or sent ──
    updates = (await session.execute(select(ClientUpdate).where(ClientUpdate.case_id == case_id, ClientUpdate.status.in_([UpdateStatus.APPROVED, UpdateStatus.SENT])))).scalars().all()
    for u in updates:
        n = 0
        for chunk in chunk_text(_clean(u.content), 420):
            specs.append(_finish_spec(PassageSpec("client_update", u.id, f"update:{u.id}:{n}", f"Client update ({u.language})", "Update", chunk, ord=n, language=u.language), "Client update"))
            n += 1
    return specs


# ═══════════════════════════════════════════════════════════════════
#  2. Index sync
# ═══════════════════════════════════════════════════════════════════

@dataclass
class SyncStats:
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    embedded: int = 0
    pending_embeddings: int = 0


_locks: dict[uuid.UUID, asyncio.Lock] = {}
_bg_tasks: dict[uuid.UUID, asyncio.Task] = {}
_corpus_cache: dict[uuid.UUID, tuple[str, "Corpus"]] = {}
_doc_corpus_cache: dict[tuple[uuid.UUID, uuid.UUID], tuple[str, "Corpus"]] = {}  # (case, document) -> corpus of that one document


def _lock(case_id: uuid.UUID) -> asyncio.Lock:
    lk = _locks.get(case_id)
    if lk is None:
        lk = _locks[case_id] = asyncio.Lock()
    return lk


async def sync_case(session: AsyncSession, case_id: uuid.UUID, *, embed: bool = True, embed_budget: Optional[int] = None,
                    max_wait_s: Optional[float] = None) -> SyncStats:
    """Bring the index of one case in line with its source records, then embed what lacks a current vector."""
    stats = SyncStats()
    async with _lock(case_id):
        specs = await build_passages(session, case_id)
        rows = (await session.execute(select(CasePassage.id, CasePassage.source_key, CasePassage.content_hash).where(CasePassage.case_id == case_id))).all()
        existing = {r.source_key: r for r in rows}
        wanted = {sp.source_key: sp for sp in specs}

        gone = [r.id for k, r in existing.items() if k not in wanted]
        if gone:
            await session.execute(delete(CasePassage).where(CasePassage.case_id == case_id, CasePassage.id.in_(gone)))
            stats.deleted = len(gone)
        for key, sp in wanted.items():
            row = existing.get(key)
            if row is not None and row.content_hash == sp.content_hash:
                continue
            values = dict(
                case_id=case_id, source_type=sp.source_type, source_id=sp.source_id, source_key=sp.source_key, source_label=sp.source_label,
                location=sp.location, page=sp.page, start_time=sp.start_time, end_time=sp.end_time, ord=sp.ord, speaker=sp.speaker,
                language=sp.language, record_date=sp.record_date, text=sp.text, text_en=sp.text_en, search_text=sp.search_text,
                content_hash=sp.content_hash, audience=sp.audience, embedding=None, embedding_model=None,
            )
            stmt = pg_insert(CasePassage).values(id=uuid.uuid4(), **values)
            stmt = stmt.on_conflict_do_update(index_elements=["case_id", "source_key"], set_={k: v for k, v in values.items() if k not in ("case_id", "source_key")})
            await session.execute(stmt)
            if row is None:
                stats.inserted += 1
            else:
                stats.updated += 1
        await session.flush()

        if embed:
            model = current_embedding_model()
            todo = (await session.execute(
                select(CasePassage.id, CasePassage.search_text).where(
                    CasePassage.case_id == case_id,
                    (CasePassage.embedding.is_(None)) | (CasePassage.embedding_model.is_distinct_from(model)),
                ).order_by(CasePassage.source_type, CasePassage.ord)
            )).all()
            if todo:
                batch = todo if embed_budget is None else todo[:embed_budget]
                vectors, live = await gateway.embed_texts([t.search_text for t in batch], task_type="RETRIEVAL_DOCUMENT", max_wait_s=max_wait_s)
                if live == gateway.embeddings_live():  # never store offline vectors under the live model's name
                    for t, v in zip(batch, vectors):
                        await session.execute(
                            CasePassage.__table__.update().where(CasePassage.id == t.id, CasePassage.case_id == case_id).values(embedding=v, embedding_model=model)
                        )
                    stats.embedded = len(batch)
                stats.pending_embeddings = len(todo) - stats.embedded
        await session.commit()
        if stats.inserted or stats.updated or stats.deleted:
            _corpus_cache.pop(case_id, None)
            for k in [k for k in _doc_corpus_cache if k[0] == case_id]:
                _doc_corpus_cache.pop(k, None)
    return stats


async def _background_embed(case_id: uuid.UUID) -> None:
    from database import async_session_factory

    try:
        async with async_session_factory() as s:
            await sync_case(s, case_id, embed=True)
    except Exception as exc:  # never crash the app for an index rebuild
        gateway.report_fail_open("retrieval.background_embed", "failed", "QUALITY", repr(exc))
    finally:
        _bg_tasks.pop(case_id, None)


def _schedule_background_embed(case_id: uuid.UUID) -> None:
    if case_id not in _bg_tasks or _bg_tasks[case_id].done():
        try:
            _bg_tasks[case_id] = asyncio.get_running_loop().create_task(_background_embed(case_id))
        except RuntimeError:
            pass


async def sync_all_cases(session: Optional[AsyncSession] = None) -> dict[str, SyncStats]:
    """Start-up job: build or refresh the index of every case (re-embeds rows stamped with an old model)."""
    from database import async_session_factory

    out: dict[str, SyncStats] = {}
    async with async_session_factory() as s:
        ids = [r[0] for r in (await s.execute(select(Case.id).where(Case.deleted_at.is_(None)))).all()]
    for cid in ids:
        async with async_session_factory() as s:
            try:
                out[str(cid)] = await sync_case(s, cid, embed=True)
            except Exception as exc:
                gateway.report_fail_open("retrieval.sync_all_cases", "case_failed", "QUALITY", f"{cid}: {exc!r}")
    return out


# ═══════════════════════════════════════════════════════════════════
#  3. In-memory corpus of one case (tokens, df) for the lexical lanes
# ═══════════════════════════════════════════════════════════════════

@dataclass
class Passage:
    id: uuid.UUID
    case_id: uuid.UUID
    source_type: str
    source_id: uuid.UUID
    source_label: str
    location: str
    page: Optional[int]
    start_time: Optional[float]
    end_time: Optional[float]
    ord: int
    speaker: Optional[str]
    language: Optional[str]
    record_date: Optional[date]
    text: str
    text_en: Optional[str]
    search_text: str
    audience: str
    tokens: Counter = field(default_factory=Counter)
    norm: str = ""
    length: int = 0


class Corpus:
    def __init__(self, passages: list[Passage]):
        self.passages = passages
        self.fingerprint = ""  # changes whenever a record of the case changes (set by _load_corpus)
        self.n = len(passages)
        self.avg_len = (sum(p.length for p in passages) / self.n) if self.n else 1.0
        self.by_source: dict[uuid.UUID, list[Passage]] = {}
        for p in passages:
            self.by_source.setdefault(p.source_id, []).append(p)
        for lst in self.by_source.values():
            lst.sort(key=lambda x: x.ord)
        self._loan: Optional[tuple[dict[str, set[str]], dict[str, set[str]]]] = None
        self._proper: Optional[dict[str, str]] = None

    def proper_nouns(self) -> dict[str, str]:
        """Capitalised words of this case's records (people, places, parties), lower case -> as written. Built once per corpus."""
        if self._proper is None:
            seen: dict[str, str] = {}
            for p in self.passages:
                for w in re.findall(r"\b[A-Z][a-z]{2,}\b", f"{p.text} {p.text_en or ''}"):
                    seen.setdefault(w.lower(), w)
            self._proper = seen
        return self._proper

    def loanword_index(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """Sound keys of the Latin-script words (and word pairs) in this case's records, built once per corpus."""
        if self._loan is None:
            single: dict[str, set[str]] = {}
            pairs: dict[str, set[str]] = {}
            for p in self.passages:
                # English words only: the English rendering of a line when there is one, else records written in
                # English. Romanised Hindi or Telugu ("chesaru") would match the question's own verbs and add noise.
                lang = (p.language or "en").lower()
                english = p.text_en or (p.text if lang == "en" else "")
                toks = [t for t in lex.tokenize(english) if t.isascii() and t.isalpha()]
                for i, t in enumerate(toks):
                    if len(t) >= 4 and t not in lex.STOPWORDS:
                        k = lex.phonetic_key(t)
                        if len(k) >= 3 and len(single.setdefault(k, set())) < 6:
                            single[k].add(t)
                    if i + 1 < len(toks):
                        u = toks[i + 1]
                        if min(len(t), len(u)) >= 3 and t not in lex.STOPWORDS and u not in lex.STOPWORDS:
                            k = lex.phonetic_key(t) + lex.phonetic_key(u)
                            if len(k) >= 5 and len(pairs.setdefault(k, set())) < 4:
                                pairs[k].add(f"{t} {u}")
            self._loan = (single, pairs)
        return self._loan


def _index_tokens(text: str) -> Counter:
    c: Counter = Counter()
    for tok in lex.tokenize(text):
        if tok in lex.STOPWORDS:
            continue
        c[lex.stem(tok) if tok.isascii() else tok] += 1
    return c


async def _load_corpus(session: AsyncSession, case_id: uuid.UUID, role: str, document_id: Optional[uuid.UUID] = None) -> Corpus:
    """The searchable passages of one case; with `document_id`, only the passages of that one document of the case."""
    cols = [CasePassage.id, CasePassage.case_id, CasePassage.source_type, CasePassage.source_id, CasePassage.source_label, CasePassage.location,
            CasePassage.page, CasePassage.start_time, CasePassage.end_time, CasePassage.ord, CasePassage.speaker, CasePassage.language,
            CasePassage.record_date, CasePassage.text, CasePassage.text_en, CasePassage.search_text, CasePassage.audience, CasePassage.content_hash]
    q = select(*cols).where(CasePassage.case_id == case_id)
    if document_id is not None:
        q = q.where(CasePassage.source_type == "document", CasePassage.source_id == document_id)
    if role != "senior_advocate":
        q = q.where(CasePassage.audience == "all")
    rows = (await session.execute(q)).all()
    fp = hashlib.sha256((role + "|".join(sorted(r.content_hash for r in rows))).encode()).hexdigest()
    cache, key = (_corpus_cache, case_id) if document_id is None else (_doc_corpus_cache, (case_id, document_id))
    cached = cache.get(key)
    if cached and cached[0] == fp:
        return cached[1]
    passages = []
    for r in rows:
        p = Passage(r.id, r.case_id, r.source_type, r.source_id, r.source_label, r.location, r.page, r.start_time, r.end_time, r.ord,
                    r.speaker, r.language, r.record_date, r.text, r.text_en, r.search_text, r.audience)
        p.tokens = _index_tokens(r.search_text)
        p.length = sum(p.tokens.values()) or 1
        p.norm = lex.normalise_text(r.search_text)
        passages.append(p)
    corpus = Corpus(passages)
    corpus.fingerprint = fp
    cache[key] = (fp, corpus)
    return corpus


async def data_version(session: AsyncSession, case_id: uuid.UUID, role: str, document_id: Optional[uuid.UUID] = None) -> str:
    """A token that changes whenever anything searchable in the case changes (the index is brought up to date first).
    An answer remembered under an old token is never reused."""
    await sync_case(session, case_id, embed=False)
    return (await _load_corpus(session, case_id, role, document_id)).fingerprint


async def name_corrections(session: AsyncSession, case_id: uuid.UUID, names: Iterable[str], *, role: str = "senior_advocate",
                           document_id: Optional[uuid.UUID] = None) -> dict[str, str]:
    """Misspelt names mapped to the spelling this case's records use ("Deshmuk" -> "Deshmukh", "Mehtha" -> "Mehta").

    Only names that occur nowhere in the case are touched, only against capitalised words of this case's own records, and only
    when the spelling is a near-certain match (same first letter, similar length, edit similarity >= 0.85): "Patel" does not
    become "Patil", and a party of another case (absent from this one) stays absent, so it is still "not found"."""
    import difflib

    out: dict[str, str] = {}
    wanted = [w for nm in names for w in re.split(r"\s+", nm) if w]
    if not wanted:
        return out
    vocab = (await _load_corpus(session, case_id, role, document_id)).proper_nouns()
    if not vocab:
        return out
    for w in wanted:
        low = re.sub(r"['’]s$", "", w).strip(".'’-").lower()
        if len(low) < 4 or not low.isascii() or low in vocab or low in lex.STOPWORDS:
            continue
        best, best_r = None, 0.0
        for cand in vocab:
            if cand[0] != low[0] or abs(len(cand) - len(low)) > 2:
                continue
            r = difflib.SequenceMatcher(None, low, cand).ratio()
            if r > best_r:
                best, best_r = cand, r
        if best is not None and best_r >= 0.85:
            out[re.sub(r"['’]s$", "", w).strip(".'’-")] = vocab[best]
    return out


async def loanword_terms(session: AsyncSession, case_id: uuid.UUID, text: str, *, role: str = "senior_advocate",
                         document_id: Optional[uuid.UUID] = None) -> list[str]:
    """English (or romanised) words of this case's records that the question wrote in an Indian script.

    "क्लाइंट ने बाउंड्री वॉल के बारे में क्या कहा?" -> ["client", "boundary wall"]. Only words the lexicon cannot map are
    considered, and only words that occur in this case's own records can come back, so nothing from outside the
    case is introduced. Short sound keys must match as a pair of words or also look alike with vowels counted."""
    toks = lex.tokenize(text or "")
    unknown = [lex.is_unmapped_native(t) for t in toks]
    if not any(unknown):
        return []
    corpus = await _load_corpus(session, case_id, role, document_id)
    if not corpus.n:
        return []
    single, pairs = corpus.loanword_index()
    out: list[str] = []
    i = 0
    while i < len(toks):
        if not unknown[i]:
            i += 1
            continue
        lat = lex.indic_to_latin(toks[i])
        key = lex.phonetic_key(lat)
        if i + 1 < len(toks) and unknown[i + 1]:
            lat2 = lex.indic_to_latin(toks[i + 1])
            key2 = lex.phonetic_key(lat2)
            phrases = pairs.get(key + key2) if key and key2 and len(key + key2) >= 5 else None
            good = [ph for ph in sorted(phrases or []) if lex.loose_similarity(lat + lat2, ph.replace(" ", "")) >= 0.45]
            if good:
                out.extend(good[:2])
                i += 2
                continue
        if len(key) >= 3:
            need = 0.45 if len(key) >= 4 else 0.6
            words = sorted(w for w in single.get(key, ()) if lex.loose_similarity(lat, w) >= need)
            out.extend(words[:3])
        i += 1
    return list(dict.fromkeys(out))


# ═══════════════════════════════════════════════════════════════════
#  4. Query terms
# ═══════════════════════════════════════════════════════════════════

@dataclass
class Group:
    """One concept of the question: a word plus its synonyms. A passage 'has' the concept if it has any member."""
    key: str
    tokens: set[str]
    phrases: list[str] = field(default_factory=list)
    kind: str = "word"  # word | number | name
    weight: float = 1.0
    idf: float = 1.0
    df: int = 0
    soft: bool = False  # says how the question is asked, not what it asks about
    variant: bool = False  # added by query widening, not a word of the question itself
    verbal: bool = False   # a verb of the question (claimed, hearing, scheduled): says what happens, not what is asked about
    quiet_if_absent: bool = False  # a word only a wordy rephrasing added: when no record uses it, it says nothing either way

    @property
    def wi(self) -> float:
        """Weight in coverage scores: the idf of the word, except for discourse words, whose rarity means nothing."""
        return self.weight * (1.5 if self.soft else self.idf)

    def matches(self, p: Passage) -> bool:
        if any(t in p.tokens for t in self.tokens):
            return True
        if self.kind == "number":
            return any(t in p.norm for t in self.tokens)
        for ph in self.phrases:
            if ph in p.norm:
                return True
        for t in self.tokens:  # prefix match for long native-script words (suffix inflection)
            if len(t) >= 5 and not t.isascii() and any(pt.startswith(t[:5]) for pt in p.tokens if not pt.isascii()):
                return True
        return False


_NUM_RE = re.compile(r"\d[\d,./\-]*\d|\d")


def _clean_number(tok: str) -> str:
    return tok.strip(".,-/").replace(",", "")


_REQUEST_VERBS = {lex.stem(w) for w in (
    "provide", "identify", "state", "specify", "mention", "describe", "indicate", "give", "list", "explain", "tell", "share",
    "detail", "details", "associated", "regarding", "pertaining", "related", "please", "kindly", "outline", "clarify",
)}


_HONORIFICS = {"mr", "mrs", "ms", "dr", "smt", "shri", "sri", "sh", "hon", "adv", "prof"}  # part of a name ("Mr. Rao"), not a topic word


def build_groups(english: str, original: str = "", variants: Iterable[str] = (), names: Iterable[str] = (), numbers: Iterable[str] = (),
                 *, wordy_variants: bool = False) -> list[Group]:
    """`wordy_variants`: the rephrasings come from the on-device writer, which pads them ("Please provide / identify the
    ... associated with this case", "periodic rent"). Its request verbs are dropped, and its words that no record uses stop
    diluting the question's own words (seen on device: coverage 0.27 for "FIR number", every record below the floor)."""
    groups: dict[str, Group] = {}
    names = list(names)
    verbal_stems = {lex.stem(t) for t in lex.tokenize(english) if t.isascii() and len(t) > 4 and (t.endswith("ed") or t.endswith("ing"))}
    name_parts = {lex.stem(t) for nm in names for t in lex.tokenize(nm)}

    def add_word(term: str, *, weight: float = 1.0) -> None:
        if not term or term in groups:
            return
        toks = {term}
        phrases: list[str] = []
        for syn in ([] if term in lex.SOFT_NO_EXPAND else lex.synonyms_for(term)):
            parts = lex.content_terms(syn, keep_generic=True)
            if len(parts) == 1:
                toks.add(parts[0])
            elif parts:
                phrases.append(lex.normalise_text(syn))
        soft = lex.is_soft(term)
        groups[term] = Group(term, toks, phrases, weight=min(weight, 0.35) if soft else weight, soft=soft, variant=weight < 1.0 and not soft, verbal=term in verbal_stems)

    seen_tokens: set[str] = set()
    for term in lex.content_terms(english):
        if _NUM_RE.fullmatch(term) or term in name_parts or term in _HONORIFICS:
            continue
        if term in seen_tokens and term not in groups:
            continue  # a synonym of a word already in the question ('lessee' after 'tenant'): one concept, one group
        add_word(term)
        if term in groups:
            seen_tokens |= groups[term].tokens
    covered = {t for g in groups.values() for t in g.tokens}
    for v in variants:
        for term in lex.content_terms(v):
            if wordy_variants and term in _REQUEST_VERBS:
                continue  # "Please provide / identify / state the ...": how a rephrasing asks, not what it asks about
            if not _NUM_RE.fullmatch(term) and term not in groups and term not in name_parts and term not in covered:
                add_word(term, weight=0.6)  # variants widen the search but count less than the question's own words
                if wordy_variants and term in groups:
                    groups[term].quiet_if_absent = True
                covered |= groups[term].tokens if term in groups else set()
    # native-script words that the lexicon could not map: keep them as they are
    toks_all = lex.tokenize(original)
    in_compound = set()
    for a, b in zip(toks_all, toks_all[1:]):
        if f"{a}-{b}" in lex._LEX:
            in_compound |= {a, b}
    for tok in toks_all:
        if not tok.isascii() and tok not in lex._PARTICLES and tok not in in_compound and lex._lookup(tok) is None and tok not in lex._NAMES and len(tok) >= 3:
            groups.setdefault(tok, Group(tok, {tok}, weight=0.35, soft=True))  # unknown native word: helps when a record uses it, never hurts
    for n in list(numbers) + _NUM_RE.findall(lex.normalise_text(original + " " + english)):
        n = _clean_number(n)
        if n and (len(n) >= 2 or "/" in n):
            groups.setdefault("#" + n, Group("#" + n, {n}, kind="number", weight=1.6))
    for nm in names:
        key = lex.normalise_text(nm)
        if key and len(key) >= 3:
            groups.setdefault("@" + key, Group("@" + key, {lex.stem(key)}, phrases=[key], kind="name", weight=1.5))
    return list(groups.values())


def _score_groups(groups: list[Group], corpus: Corpus) -> None:
    n = max(1, corpus.n)
    for g in groups:
        g.df = sum(1 for p in corpus.passages if g.matches(p))
        g.idf = math.log(1.0 + (n - g.df + 0.5) / (g.df + 0.5))
        if g.df == 0:
            g.idf = math.log(1.0 + (n + 0.5) / 0.5)


def _informative(g: Group) -> bool:
    """A soft word, or a word only an on-device rephrasing added, that appears nowhere in the case says nothing about which
    passage answers the question. (The question's own missing words still count: they are what makes 'Not found'.)"""
    return not (g.df == 0 and (g.soft or g.quiet_if_absent or lex.is_gate_exempt(g.key)))


def coverage(groups: list[Group], p: Passage) -> float:
    total = sum(g.wi for g in groups if _informative(g))
    if total <= 0:
        return 0.0
    got = sum(g.wi for g in groups if g.matches(p) and _informative(g))
    return got / total


def bm25(groups: list[Group], p: Passage, corpus: Corpus, k1: float = 1.2, b: float = 0.75) -> tuple[float, float]:
    score = 0.0
    ceiling = 0.0
    for g in groups:
        tf = sum(p.tokens.get(t, 0) for t in g.tokens)
        if tf == 0 and g.matches(p):
            tf = 1
        w = g.wi if _informative(g) else 0.0
        ceiling += w * (k1 + 1)
        if tf:
            score += w * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * p.length / corpus.avg_len))
    return score, (score / ceiling if ceiling else 0.0)


def _trigrams(s: str) -> set[str]:
    s = f"  {s} "
    return {s[i : i + 3] for i in range(len(s) - 2)}


def name_similarity(a: str, b: str) -> float:
    ta, tb = _trigrams(a), _trigrams(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


# ═══════════════════════════════════════════════════════════════════
#  5. Search
# ═══════════════════════════════════════════════════════════════════

@dataclass
class Candidate:
    id: uuid.UUID
    case_id: uuid.UUID
    source_type: str
    source_id: uuid.UUID
    source_label: str
    location: str
    page: Optional[int]
    start_time: Optional[float]
    end_time: Optional[float]
    ord: int
    speaker: Optional[str]
    language: Optional[str]
    record_date: Optional[date]
    text: str
    text_en: Optional[str]
    audience: str
    score: float = 0.0  # final relevance in [0, 1]
    coverage: float = 0.0
    bm25: float = 0.0
    vector: Optional[float] = None
    entity: float = 0.0
    lanes: dict[str, int] = field(default_factory=dict)  # lane -> rank
    rrf: float = 0.0
    sub: int = 0  # which sub-question it answers best
    sub_scores: dict[int, float] = field(default_factory=dict)  # relevance to each sub-question (a record can answer several)
    meta_subs: set[int] = field(default_factory=set)  # sub-questions about the case itself that this Case details record answers
    neighbour: bool = False


@dataclass
class SearchResult:
    candidates: list[Candidate]
    lanes: dict[str, int] = field(default_factory=dict)  # lane -> hits
    lanes_with_hits: set[str] = field(default_factory=set)
    vector_live: bool = False
    corpus_size: int = 0
    groups: list[str] = field(default_factory=list)
    group_objs: list[Group] = field(default_factory=list)
    meta_fields: list[set[str]] = field(default_factory=list)  # per sub-question: the case-detail fields it asks for (judge, court, ...)

    @property
    def lanes_used(self) -> int:
        return len(self.lanes_with_hits)

    @property
    def top_score(self) -> float:
        real = [c.score for c in self.candidates if not c.neighbour]
        return max(real) if real else 0.0


def _to_candidate(p: Passage) -> Candidate:
    return Candidate(p.id, p.case_id, p.source_type, p.source_id, p.source_label, p.location, p.page, p.start_time, p.end_time, p.ord,
                     p.speaker, p.language, p.record_date, p.text, p.text_en, p.audience)


async def _vector_lane(session: AsyncSession, case_id: uuid.UUID, role: str, qvec: list[float], limit: int = 30,
                       document_id: Optional[uuid.UUID] = None) -> dict[uuid.UUID, float]:
    model = current_embedding_model()
    dist = CasePassage.embedding.cosine_distance(qvec)
    q = select(CasePassage.id, (1 - dist).label("sim")).where(
        CasePassage.case_id == case_id, CasePassage.embedding.is_not(None), CasePassage.embedding_model == model
    )
    if document_id is not None:
        q = q.where(CasePassage.source_type == "document", CasePassage.source_id == document_id)
    if role != "senior_advocate":
        q = q.where(CasePassage.audience == "all")
    rows = (await session.execute(q.order_by(dist).limit(limit))).all()
    return {r.id: float(r.sim) for r in rows}


# Cosine bands (unrelated ceiling, clearly relevant) per vector space, calibrated on tests/gold.py.
# Each engine spreads similarities differently, so one band cannot serve all of them.
VECTOR_BANDS: dict[str, tuple[float, float]] = {
    "gemini": (0.52, 0.80),  # task-typed Gemini: relevant 0.60-0.85, unrelated 0.45-0.58
    "local": (0.30, 0.50),   # on-device EmbeddingGemma with task prompts: best relevant median 0.46 / p75 0.52, top
                             # unrelated p75 0.40 (scripts/calibrate_vector_band.py). Widened on 9 Dec: with (0.40, 0.53)
                             # many relevant records (cosine 0.30-0.45) got no vector credit at all; over 168 gold
                             # questions the right record cleared the bar for 125/136 instead of 116/136, and only one
                             # more unanswerable question had a record over the bar (13/27), which the later checks refuse
    "none": (0.10, 0.55),    # offline keyword vectors are much sparser
}


def _vector_relevance(sim: float, live: bool) -> float:
    """Cosine -> [0, 1] using the band of the engine that made the vectors."""
    lo, hi = VECTOR_BANDS[gateway.embedding_backend() if live else "none"]
    return max(0.0, min(1.0, (sim - lo) / (hi - lo)))


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


async def search(
    session: AsyncSession,
    case_id: uuid.UUID,
    query: Any,
    *,
    scope: str = "case",
    role: str = "senior_advocate",
    limit: int = 16,
    neighbours: bool = True,
    embed_inline: bool = True,
    use_vector: bool = True,
    document_id: Optional[uuid.UUID] = None,
) -> SearchResult:
    """Retrieve evidence for one question inside one case, or inside one document of that case (`document_id`: the
    lexical lanes and the vector lane only ever see that document's passages).

    `query` is a string or a services.query_understanding.QueryPlan. The result lists candidates above the
    candidate floor, best first, with +-1 transcript neighbours marked `neighbour=True`.
    """
    from services import query_understanding as qu

    plan = query if not isinstance(query, str) else qu.quick_plan(query)

    if embed_inline:
        stats = await sync_case(session, case_id, embed=True, embed_budget=INLINE_EMBED_BUDGET if gateway.embedding_backend() == "gemini" else None, max_wait_s=3.0)
        if stats.pending_embeddings:
            _schedule_background_embed(case_id)
    corpus = await _load_corpus(session, case_id, role, document_id)
    if not corpus.n:
        return SearchResult([], corpus_size=0)

    subs = plan.sub_questions if len(plan.sub_questions) > 1 else [None]
    live_model = gateway.embeddings_live()
    qvec: Optional[list[float]] = None
    vec_live = False
    query_texts = [plan.standalone or plan.english or plan.original]
    if live_model and gateway.embedding_backend() == "local" and plan.english and not lex.normalise_text(query_texts[0]).isascii():
        # the on-device search model matches an Indian-script question to mostly English / romanised records weakly
        # (cosine ~0.3 against ~0.45 for the English rendering): search with both and keep the better match per passage
        query_texts.append(plan.english)
    extra_vecs: list[list[float]] = []
    if use_vector:
        try:
            if len(query_texts) > 1:  # one call for both phrasings
                vecs, vec_live = await gateway.embed_texts(query_texts, task_type="RETRIEVAL_QUERY", timeout_s=8.0, max_wait_s=4.0)
                qvec, extra_vecs = vecs[0], vecs[1:]
            else:
                qvec, vec_live = await gateway.embed_query(query_texts[0])
            if vec_live != live_model:  # fail-open vectors are in the wrong space for live-stamped rows
                qvec, extra_vecs = None, []
        except Exception as exc:
            gateway.report_fail_open("retrieval.embed_query", "query_embedding_failed", "QUALITY", repr(exc))

    sim_by_id: dict[uuid.UUID, float] = {}
    if qvec is not None:
        sim_by_id = await _vector_lane(session, case_id, role, qvec, document_id=document_id)
        for xvec in extra_vecs:
            for pid, sim in (await _vector_lane(session, case_id, role, xvec, document_id=document_id)).items():
                sim_by_id[pid] = max(sim, sim_by_id.get(pid, -1.0))

    fused: dict[uuid.UUID, Candidate] = {}
    meta_fields: list[set[str]] = []
    details_passage = next((p for p in corpus.passages if p.source_type == "case"), None)
    lane_hits: Counter = Counter()
    all_group_keys: list[str] = []
    all_groups: list[Group] = []

    for si, sub in enumerate(subs):
        sub_plan = plan if sub is None else plan.for_sub(sub)
        groups = build_groups(sub_plan.english, sub_plan.original, sub_plan.variants, sub_plan.names, sub_plan.numbers,
                              wordy_variants=getattr(sub_plan, "on_device", False))
        _score_groups(groups, corpus)
        all_group_keys += [g.key for g in groups]
        all_groups += groups
        asked = case_details.asked_fields(sub_plan.english, sub_plan.original) if details_passage is not None else set()
        client_words = lex.asks_client_words(sub_plan.english, sub_plan.original)
        meta_fields.append(asked)
        if not groups and not sim_by_id and not asked:
            continue

        scored: list[tuple[Passage, float, float, float]] = []  # passage, coverage, bm25 norm, entity
        for p in corpus.passages:
            cov = coverage(groups, p)
            raw, bnorm = bm25(groups, p, corpus)
            ent_groups = [g for g in groups if g.kind in ("number", "name")]
            ent = (sum(1 for g in ent_groups if g.matches(p)) / len(ent_groups)) if ent_groups else 0.0
            scored.append((p, cov, bnorm, ent))

        lanes: dict[str, list[tuple[Passage, float]]] = {}
        lanes["lexical"] = sorted(((p, b) for p, c, b, e in scored if b > 0), key=lambda x: -x[1])[:30]
        lanes["entity"] = sorted(((p, e) for p, c, b, e in scored if e > 0), key=lambda x: -x[1])[:30] if any(g.kind in ("number", "name") for g in groups) else []
        name_keys = [g.key[1:] for g in groups if g.kind == "name"]
        if name_keys:
            nm = []
            for p, c, b, e in scored:
                words = [w for w in lex.tokenize(p.search_text) if w.isascii() and len(w) >= 4]
                best = max((name_similarity(k, w) for k in name_keys for w in words), default=0.0)
                if best >= 0.55:
                    nm.append((p, best))
            lanes["name"] = sorted(nm, key=lambda x: -x[1])[:20]
        doc_words = {t for g in groups if g.kind == "word" for t in g.tokens}
        doc_hits = []
        for p in corpus.passages:
            if p.source_type == "document":
                label_tokens = {lex.stem(t) for t in lex.tokenize(p.source_label)}
                overlap = len(label_tokens & doc_words) / max(1, len(label_tokens - {"pdf", "txt", "docx"}))
                if overlap >= 0.5:
                    doc_hits.append((p, overlap))
        if doc_hits:
            lanes["document"] = sorted(doc_hits, key=lambda x: -x[1])[:20]
        if sim_by_id:
            by_id = {p.id: p for p in corpus.passages}
            lanes["vector"] = [(by_id[i], s) for i, s in sorted(sim_by_id.items(), key=lambda x: -x[1]) if i in by_id]

        info = {p.id: (c, b, e) for p, c, b, e in scored}
        for lane, ranked in lanes.items():
            if ranked:
                lane_hits[lane] += len(ranked)
            for rank, (p, _) in enumerate(ranked, start=1):
                cand = fused.get(p.id)
                if cand is None:
                    cand = _to_candidate(p)
                    cand.sub = si
                    fused[p.id] = cand
                cand.lanes[f"{lane}{si}" if si else lane] = rank
                cand.rrf += 1.0 / (RRF_K + rank)
        for pid, cand in fused.items():
            if pid in info:
                c, b, e = info[pid]
                sim = sim_by_id.get(pid)
                vrel = _vector_relevance(sim, vec_live) if sim is not None else None
                if live_model:
                    rel = 0.50 * c + 0.30 * (vrel if vrel is not None else c) + 0.12 * e + 0.08 * b
                else:
                    rel = 0.80 * c + 0.04 * (vrel or 0.0) + 0.10 * e + 0.06 * b
                if live_model and vrel is not None and vrel > 0.8 and c < 0.3:  # semantic match with no shared words (paraphrase / other language)
                    rel = max(rel, 0.55 * vrel)
                if scope == "handover" and cand.source_type in ("handover", "client_update"):
                    rel = min(1.0, rel + 0.12)
                if client_words and c >= 0.5 and cand.source_type == "transcript" and (cand.speaker or "").lower() == "client":
                    rel = min(1.0, rel + 0.08)  # "what did the client say about X": the client's own words on X come first
                if rel > cand.sub_scores.get(si, 0.0):
                    cand.sub_scores[si] = rel
                if rel > cand.score:
                    cand.score, cand.coverage, cand.bm25, cand.entity = rel, c, b, e
                    cand.vector = sim
                    cand.sub = si
        if asked and details_passage is not None:
            # the question is about the case itself (judge, court, case number, next date, parties ...): the Case details record is
            # evidence for it by construction, whatever the words or the embeddings say
            cand = fused.get(details_passage.id)
            if cand is None:
                cand = _to_candidate(details_passage)
                cand.sub = si
                fused[details_passage.id] = cand
            cand.lanes["details"] = 1
            cand.meta_subs.add(si)
            cand.rrf = max(cand.rrf, 1.0 / (RRF_K + 1))
            forced = case_details.score_for(asked)
            cand.sub_scores[si] = max(cand.sub_scores.get(si, 0.0), forced)
            if forced > cand.score:
                cand.score, cand.sub = forced, si
            lane_hits["details"] += 1

    pool = [c for c in fused.values() if c.score >= settings.QA_CANDIDATE_FLOOR]
    pool.sort(key=lambda c: -(c.score + 2.0 * c.rrf))

    # MMR: keep the best, then prefer passages that add something new; keep top results of every sub-question
    token_sets = {c.id: set(t for t in lex.tokenize(c.text) if len(t) > 2) for c in pool}
    selected: list[Candidate] = []
    remaining = pool[:]
    per_sub_floor = max(2, limit // max(1, len(subs)))
    while remaining and len(selected) < limit:
        best, best_val = None, -1e9
        for c in remaining:
            sim = max((_jaccard(token_sets[c.id], token_sets[s.id]) for s in selected), default=0.0)
            val = 0.78 * c.score - 0.22 * sim
            if len(subs) > 1 and sum(1 for s in selected if s.sub == c.sub) < per_sub_floor:
                val += 0.2
            if val > best_val:
                best, best_val = c, val
        assert best is not None
        selected.append(best)
        remaining.remove(best)
    selected.sort(key=lambda c: -c.score)

    # neighbours: the line before and after a transcript hit (questions and answers are usually in adjacent lines)
    final = list(selected)
    if neighbours:
        have = {c.id for c in final}
        for c in selected[:6]:
            if c.source_type != "transcript":
                continue
            siblings = corpus.by_source.get(c.source_id, [])
            pos = next((i for i, p in enumerate(siblings) if p.id == c.id), None)
            if pos is None:
                continue
            for j in (pos - 1, pos + 1):
                if 0 <= j < len(siblings) and siblings[j].id not in have:
                    n = _to_candidate(siblings[j])
                    n.neighbour, n.score, n.sub = True, c.score * 0.5, c.sub
                    final.append(n)
                    have.add(n.id)

    assert all(c.case_id == case_id for c in final), "cross-case passage in search result"
    return SearchResult(final, dict(lane_hits), {k for k, v in lane_hits.items() if v}, vec_live and qvec is not None, corpus.n, all_group_keys, all_groups, meta_fields)


async def overview_candidates(session: AsyncSession, case_id: uuid.UUID, *, role: str = "senior_advocate", scope: str = "case", limit: int = 6,
                              document_id: Optional[uuid.UUID] = None) -> list[Candidate]:
    """The passages that describe the case as a whole (confirmed summary, case details, verified facts, handover background).
    Used for broad questions such as 'What is this case about?' where no single passage matches the words.
    For one document: its opening passages in reading order."""
    await sync_case(session, case_id, embed=False)
    corpus = await _load_corpus(session, case_id, role, document_id)
    if document_id is not None:
        out = []
        for p in sorted(corpus.passages, key=lambda p: (p.page or 0, p.ord))[:limit]:
            c = _to_candidate(p)
            c.score = 0.9 - 0.02 * len(out)
            out.append(c)
        assert all(c.case_id == case_id for c in out)
        return out
    order = {"summary": 0, "case": 1, "handover": 2 if scope == "handover" else 9, "fact": 3}
    picked = [p for p in corpus.passages if p.source_type in order and order[p.source_type] < 9 and p.source_label != "Open items"]
    if scope == "handover":
        picked = [p for p in picked if p.source_type in ("handover", "summary", "case")]
    picked.sort(key=lambda p: (order[p.source_type], p.ord))
    out = []
    for p in picked[:limit]:
        c = _to_candidate(p)
        c.score = 0.9 - 0.02 * len(out)
        out.append(c)
    assert all(c.case_id == case_id for c in out)
    return out
