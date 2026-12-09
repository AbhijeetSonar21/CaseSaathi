"""
Web research for one matter, on an explicit click only.

- Cloud on: one search-grounded call (Google Search tool) that finds reported judgments and public legal sources; the links come from
  the search metadata, never from the writer's own text.
- Demo Mode: deterministic sample results, clearly marked as samples (links to public search pages only).
- This computer without the cloud: a friendly "needs the cloud" state. Nothing is scraped.

The question never contains party names, the client or the case number: only the kind of matter and its legal issues, unless the
advocate types something specific themselves.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote_plus

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import CaseInsight
from services import ai_gateway as gateway
from services import case_insights as ci

try:  # pragma: no cover
    from google.genai import types
except Exception:  # pragma: no cover
    types = None  # type: ignore

logger = logging.getLogger("casesaathi.research")
LABEL = "From the web · verify before relying"
NEEDS_CLOUD = "Web research needs the cloud to be on."
BUSY = "Web research is not available right now. Please try again a little later."
RESEARCH_TIMEOUT_S = 50.0


def default_query(d: "ci.CaseData") -> str:
    """Built from the matter's issues only: type of matter, sections cited and issue words. No names, no numbers."""
    text = ci._corpus(d.case, d.ledger)
    issues = [w for w in ci._ISSUES if w in text][:5]
    sections = sorted(ci._statutes(text))[:3]
    kind = re.sub(r"\s+", " ", re.sub(r"[—–-]", " ", d.case.case_type or "civil matter")).strip()
    parts = [f"Indian court judgments on {kind}"]
    if sections:
        parts.append("under " + ", ".join(f"Section {s}" for s in sections))
    if issues:
        parts.append("issues: " + ", ".join(issues))
    return "; ".join(parts)


def _key(query: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", query.strip().lower()).encode()).hexdigest()[:40]


def _result(query: str, *, available: bool, sample: bool = False, message: Optional[str] = None, summary: str = "", sources: Optional[list] = None,
            generated_at: Optional[datetime] = None, rid: Optional[str] = None) -> dict[str, Any]:
    return {"id": rid or _key(query), "query": query, "available": available, "sample": sample, "message": message, "summary": summary,
            "sources": sources or [], "generated_at": generated_at.isoformat() if generated_at else None, "label": LABEL}


def sample_result(query: str) -> dict[str, Any]:
    q = quote_plus(query[:180])
    return _result(
        query, available=True, sample=True, generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        message="These are sample results for Demo Mode. Turn the cloud on to search the web for real.",
        summary=("Sample only. With the cloud on, this would list reported High Court and Supreme Court judgments that deal with the issues of this matter, "
                 "with a line on what each decided and where to read it. For now, these public sites are the usual places to search."),
        sources=[
            {"title": "Indian Kanoon: search for this question", "url": f"https://indiankanoon.org/search/?formInput={q}"},
            {"title": "Supreme Court of India: judgments", "url": "https://www.sci.gov.in/judgements-judgement-date/"},
            {"title": "eCourts: High Court services", "url": "https://hcservices.ecourts.gov.in/"},
        ],
    )


def _cloud_models() -> list[str]:
    return [m for m in gateway.model_chain() if not m.startswith("local:") and not gateway.quota_exhausted(m)]


_PROMPT = (
    "You help an Indian advocate find reported judgments and public legal sources. Search the web for: {query}\n\n"
    "Write a short plain summary (at most 180 words) of the most relevant reported judgments: court, year, citation if you are sure of it, and one line on what it decided. "
    "Prefer Supreme Court and High Court judgments and sources such as Indian Kanoon. Do not invent citations: if you cannot find a judgment, say so. "
    "Do not predict how any matter will be decided and do not give legal advice."
)


async def _ask_cloud(query: str) -> tuple[Optional[str], list[dict[str, str]], Optional[str]]:
    """(summary, sources, error). Tries up to two healthy cloud models (the next one when a model is out of quota or overloaded)."""
    models = _cloud_models()[:2]
    if not models or types is None:
        return None, [], BUSY
    resp = None
    for model in models:
        try:
            resp = await asyncio.wait_for(
                gateway._get_client().aio.models.generate_content(
                    model=model, contents=_PROMPT.format(query=query),
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.2),
                ),
                timeout=RESEARCH_TIMEOUT_S / len(models),
            )
            break
        except Exception as exc:
            info = gateway.parse_quota_error(exc)
            if info is not None:
                gateway._mark_quota(model, info)
            logger.warning("web research failed on %s: %s: %s", model, type(exc).__name__, str(exc)[:200])
    if resp is None:
        return None, [], BUSY
    text = (getattr(resp, "text", None) or "").strip()
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        meta = resp.candidates[0].grounding_metadata
        for ch in (meta.grounding_chunks or []):
            web = getattr(ch, "web", None)
            uri = getattr(web, "uri", None)
            if uri and uri not in seen:
                seen.add(uri)
                sources.append({"title": (getattr(web, "title", None) or uri)[:120], "url": uri})
    except Exception:
        pass
    if not text:
        return None, sources, BUSY
    return text[:1800], sources[:8], None


def _stored(row: CaseInsight) -> dict[str, Any]:
    out = dict(row.payload)
    out["generated_at"] = (row.updated_at or row.created_at).isoformat()
    return out


async def list_cached(session: AsyncSession, case_id: uuid.UUID, limit: int = 5) -> list[dict[str, Any]]:
    rows = (await session.execute(select(CaseInsight).where(CaseInsight.case_id == case_id, CaseInsight.kind == "research")
                                  .order_by(CaseInsight.updated_at.desc()).limit(limit))).scalars().all()
    return [_stored(r) for r in rows]


async def research(session: AsyncSession, case_id: uuid.UUID, user: Any, query: Optional[str]) -> dict[str, Any]:
    d = await ci.load(session, case_id)
    q = re.sub(r"\s+", " ", (query or "").strip())[:400] or default_query(d)
    key = _key(q)
    row = await ci._row(session, case_id, "research", key)
    if row is not None and row.payload.get("available") and not row.payload.get("sample") and settings.has_gemini:
        return _stored(row)  # cached per case and question
    if settings.has_gemini:
        summary, sources, err = await _ask_cloud(q)
        if err or not summary:
            return _result(q, available=False, message=err or BUSY)
        res = _result(q, available=True, summary=summary, sources=sources, generated_at=datetime.now(timezone.utc))
        await ci.save(session, case_id, "research", key, res, None, user.id)
        return res
    if settings.has_local_llm:
        return _result(q, available=False, message=NEEDS_CLOUD)
    return sample_result(q)
