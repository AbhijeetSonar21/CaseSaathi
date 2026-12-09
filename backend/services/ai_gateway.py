"""
The single entry point for every Gemini call in CaseSaathi.

Why one choke point:
- Bounded time. Every call is wrapped in asyncio.wait_for and the SDK's own HTTP
  timeout, and SDK-level retries are disabled so there is exactly one retry
  ladder (ours). Overloaded models used to hang requests for minutes.
- Model fallback. GEMINI_MODEL is tried first, then GEMINI_FALLBACK_MODELS. A model
  that returns 429/500/503/504 or times out is put on a short cooldown (circuit
  breaker) so the next request goes straight to a healthy model.
- Demo Mode. With no Gemini key the caller-supplied `mock` is used, so every
  feature runs offline through the same code path.
- No silent fake content in live mode. If every live model fails we return
  ok=False instead of the demo mock, unless the caller explicitly opts in with
  `mock_on_failure=True` for mocks that are content-neutral. (Canned demo content
  in a live case is how unrelated case text ended up in real records.)
- Quota awareness. A 429 is parsed: a daily quota marks that model exhausted until its
  retry delay is over (capped at 24 h) and every purpose skips it instantly; a per-minute
  quota cools the model down for the retry delay. Neither trips the breaker of other models.
- Fail-open is loud: report_fail_open() logs a structured line for every
  permissive fallback.

Usage:
    res = await generate_json("translate", prompt=..., schema=MyModel, mock=lambda: MyModel(...))
    if res.ok: use(res.data)
"""

from __future__ import annotations

import array
import asyncio
import hashlib
import inspect
import json
import logging
import math
import os
import random
import re
import sqlite3
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Generic, Optional, Type, TypeVar, Union

from pydantic import BaseModel, ValidationError

from config import settings
from providers import local_ai

try:  # pragma: no cover - import guard for environments without the SDK
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover
    genai = None  # type: ignore
    types = None  # type: ignore

logger = logging.getLogger("casesaathi.ai")

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

MockFn = Callable[[], Union[T, Awaitable[T]]]

# ─────────────────────────────────────────────────────────────────────────────
# Per-purpose settings. Classification/extraction run cold; writing a little warmer.
# Timeouts are per attempt; they are clamped to settings.GEMINI_TIMEOUT_SECONDS.
# ─────────────────────────────────────────────────────────────────────────────

PURPOSE_TEMPERATURE: dict[str, float] = {
    "classify": 0.0,
    "extract": 0.0,
    "intake": 0.0,
    "command": 0.0,
    "query_rewrite": 0.0,
    "grade": 0.0,
    "verify": 0.0,
    "template": 0.0,
    "translate": 0.1,
    "qa": 0.15,
    "summary": 0.2,
    "snapshot": 0.1,
    "handover": 0.2,
    "client_update": 0.3,
    "draft": 0.3,
    "rewrite": 0.4,
}

PURPOSE_TIMEOUT_S: dict[str, float] = {
    "classify": 12,
    "command": 15,
    "intake": 20,
    "query_rewrite": 12,
    "grade": 15,
    "verify": 20,
    "translate": 40,
    "rewrite": 25,
    "qa": 35,
    "template": 45,
    "summary": 50,
    "snapshot": 50,
    "handover": 50,
    "client_update": 40,
    "draft": 60,
    "extract": 40,
}

DEFAULT_TIMEOUT_S = 30.0
COOLDOWN_SECONDS = 60.0
_TRANSIENT_MARKERS = ("429", "500", "502", "503", "504", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE", "overloaded", "timed out", "Timeout")


@dataclass
class LLMResult(Generic[T]):
    ok: bool
    data: Optional[T] = None
    model: Optional[str] = None  # model id, or "mock"
    fallback_used: bool = False  # a non-primary model or the mock produced this
    degraded: bool = False  # live mode, but the content came from the mock
    error: Optional[str] = None
    latency_ms: int = 0


# ─────────────────────────────────────────────────────────────────────────────
# Logging helpers
# ─────────────────────────────────────────────────────────────────────────────


def report_fail_open(site: str, reason: str, severity: str = "QUALITY", detail: Optional[str] = None) -> None:
    """Structured log line for a permissive fallback (SAFETY or QUALITY)."""
    logger.warning("model_fail_open site=%s reason=%s severity=%s detail=%s", site, reason, severity, (detail or "")[:300])


def ai_live() -> bool:
    """A real writing engine is available: a cloud model, an on-device model, or both."""
    return settings.has_gemini or settings.has_local_llm


# ─────────────────────────────────────────────────────────────────────────────
# Client + circuit breaker
# ─────────────────────────────────────────────────────────────────────────────

_client: Any = None
_cooldown_until: dict[str, float] = {}   # circuit breaker: transient failures (overload, timeouts)
_quota_until: dict[str, float] = {}      # monotonic time until a quota-exhausted model may be tried again
_quota_state: dict[str, "QuotaInfo"] = {}
_embed_quota_until: float = 0.0

DAILY_QUOTA_CAP_S = 24 * 3600.0
MINUTE_QUOTA_DEFAULT_S = 30.0
MINUTE_QUOTA_CAP_S = 180.0


@dataclass
class QuotaInfo:
    kind: str                      # "day" | "minute" | "other"
    retry_after_s: float           # how long the provider asked us to wait (already capped)
    quota_id: str = ""
    wall_until: float = 0.0        # epoch seconds, for the log line


_QUOTA_ID = re.compile(r"""['"]?quotaId['"]?\s*:\s*['"]([^'"]+)['"]""")
_RETRY_DELAY = re.compile(r"""['"]?retryDelay['"]?\s*:\s*['"]?([\d.]+)\s*(ms|s|m|h)?['"]?""", re.I)
_RETRY_IN = re.compile(r"retry in ([\d.]+)\s*(ms|s|m|h)?", re.I)


def _seconds(value: str, unit: Optional[str]) -> float:
    n = float(value)
    return n * {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}.get((unit or "s").lower(), 1.0)


def _seconds_to_pacific_midnight() -> float:
    """The free-tier daily quota resets at midnight Pacific time."""
    try:
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("America/Los_Angeles"))
        nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
        return max(60.0, (nxt - now).total_seconds())
    except Exception:
        return 6 * 3600.0


def parse_quota_error(exc: Union[BaseException, str]) -> Optional[QuotaInfo]:
    """Read a 429 / RESOURCE_EXHAUSTED error. None when it is not a quota error.

    `PerDay` in the quota id -> daily quota: the model is unusable until the provider's retry delay is over (capped at 24 h;
    without a delay, until the next Pacific midnight). `PerMinute` (or anything else) -> cool down for the retry delay,
    30 s when none is given."""
    text = exc if isinstance(exc, str) else f"{type(exc).__name__} {exc}"
    if "429" not in text and "RESOURCE_EXHAUSTED" not in text:
        return None
    m = _QUOTA_ID.search(text)
    quota_id = m.group(1) if m else ""
    low = f"{quota_id} {text}".lower()
    if "perday" in low or "per day" in low or "requests per day" in low:
        kind = "day"
    elif "perminute" in low or "per minute" in low:
        kind = "minute"
    else:
        kind = "other"
    delay: Optional[float] = None
    m = _RETRY_DELAY.search(text)
    if m:
        delay = _seconds(m.group(1), m.group(2))
    else:
        m = _RETRY_IN.search(text)
        if m:
            delay = _seconds(m.group(1), m.group(2))
    if "limit: 0" in text:  # the key has no quota for this model at all: not coming back this hour
        return QuotaInfo("day", 3600.0, quota_id, time.time() + 3600.0)
    if kind == "day":
        wait = min(delay if delay is not None else _seconds_to_pacific_midnight(), DAILY_QUOTA_CAP_S)
    else:
        wait = min(max(delay, 2.0) if delay is not None else MINUTE_QUOTA_DEFAULT_S, MINUTE_QUOTA_CAP_S)
    return QuotaInfo(kind, wait, quota_id, time.time() + wait)


def _ist_clock(epoch: float) -> str:
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return datetime.fromtimestamp(epoch, ZoneInfo("Asia/Kolkata")).strftime("%H:%M")
    except Exception:
        return time.strftime("%H:%M", time.gmtime(epoch + 19800))


def _mark_quota(model: str, info: QuotaInfo) -> None:
    """Remember that `model` is out of quota, and log the state change once."""
    was = _quota_until.get(model, 0) > time.monotonic()
    _quota_until[model] = time.monotonic() + info.retry_after_s
    _quota_state[model] = info
    if not was:
        what = "daily quota" if info.kind == "day" else "rate limit"
        logger.warning("ai_gateway model=%s exhausted (%s) until %s IST", model, what, _ist_clock(info.wall_until))


def quota_exhausted(model: str) -> bool:
    until = _quota_until.get(model, 0)
    if until <= 0:
        return False
    if until > time.monotonic():
        return True
    _quota_until.pop(model, None)
    _quota_state.pop(model, None)
    logger.info("ai_gateway model=%s available again", model)
    return False


def reset_state() -> None:
    """Forget cooldowns and quota state (tests, and a key change)."""
    global _embed_quota_until
    _cooldown_until.clear()
    _quota_until.clear()
    _quota_state.clear()
    _embed_quota_until = 0.0


def _get_client() -> Any:
    global _client
    if _client is None:
        if genai is None:
            raise RuntimeError("google-genai is not installed")
        http_options = types.HttpOptions(
            timeout=int(settings.GEMINI_TIMEOUT_SECONDS * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        _client = genai.Client(api_key=(settings.GEMINI_API_KEY or "").strip(), http_options=http_options)
    return _client


def _reset_client() -> None:
    global _client
    _client = None


# Purposes where a second of latency matters more than the last bit of quality: the fastest model goes first.
FAST_PURPOSES = {"query_rewrite", "grade", "classify", "command", "verify"}
FASTEST_MODEL_HINT = "3.1-flash-lite"


def model_chain(purpose: Optional[str] = None) -> list[str]:
    """GEMINI_MODEL, then GEMINI_FALLBACK_MODELS, then the on-device model ("local:<id>") as the last resort.
    Latency-sensitive purposes try the fastest cloud model first. AI_MODE=local leaves only the on-device model."""
    chain: list[str] = []
    if settings.has_gemini:
        for m in [settings.GEMINI_MODEL, *settings.GEMINI_FALLBACK_MODELS.split(",")]:
            m = (m or "").strip()
            if m and m not in chain:
                chain.append(m)
        if purpose in FAST_PURPOSES:
            fast = [m for m in chain if FASTEST_MODEL_HINT in m]
            chain = fast + [m for m in chain if m not in fast]
    if settings.has_local_llm:
        chain.append(local_ai.LOCAL_PREFIX + settings.LOCAL_LLM_MODEL.strip())
    return chain


def _available_models(purpose: Optional[str] = None) -> list[str]:
    """Models worth calling now. Quota-exhausted models are skipped outright (they would only answer 429 again);
    breaker-cooled models are skipped while a healthy one exists."""
    now = time.monotonic()
    chain = [m for m in model_chain(purpose) if not quota_exhausted(m)]
    healthy = [m for m in chain if _cooldown_until.get(m, 0) <= now]
    # If everything left is cooling down after transient errors, still try the one that recovers soonest.
    return healthy or sorted(chain, key=lambda m: _cooldown_until.get(m, 0))[:1]


def pace(purpose: Optional[str] = None) -> float:
    """How much slower than a cloud model the engine that would answer next is: 1.0 for a cloud model,
    LOCAL_TIMEOUT_FACTOR when the on-device model is next (AI_MODE=local, or every cloud model is out of quota).
    Callers with their own overall budgets multiply them by this; per-call deadlines stay in cloud seconds (the
    gateway stretches those itself)."""
    models = _available_models(purpose)
    return float(settings.LOCAL_TIMEOUT_FACTOR) if models and local_ai.is_local(models[0]) else 1.0


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, asyncio.TimeoutError):
        return True
    text = f"{type(exc).__name__} {exc}"
    return any(marker.lower() in text.lower() for marker in _TRANSIENT_MARKERS)


async def _resolve_mock(mock: Optional[MockFn[T]]) -> Optional[T]:
    if mock is None:
        return None
    value = mock()
    if inspect.isawaitable(value):
        value = await value  # type: ignore[assignment]
    return value  # type: ignore[return-value]


def _timeout_for(purpose: str, timeout_s: Optional[float]) -> float:
    t = timeout_s if timeout_s is not None else PURPOSE_TIMEOUT_S.get(purpose, DEFAULT_TIMEOUT_S)
    return max(3.0, min(float(t), float(settings.GEMINI_TIMEOUT_SECONDS)))


def _local_timeout_for(purpose: str, timeout_s: Optional[float]) -> float:
    """On-device models write more slowly than cloud ones: the same purpose gets LOCAL_TIMEOUT_FACTOR times longer."""
    t = timeout_s if timeout_s is not None else PURPOSE_TIMEOUT_S.get(purpose, DEFAULT_TIMEOUT_S)
    return max(8.0, min(float(t) * float(settings.LOCAL_TIMEOUT_FACTOR), float(settings.LOCAL_TIMEOUT_SECONDS)))


# ─────────────────────────────────────────────────────────────────────────────
# Blocked responses, permanent quota errors, optional response cache
# ─────────────────────────────────────────────────────────────────────────────


class ModelRefusal(Exception):
    """The model answered, but the answer was blocked (safety, recitation, no candidates). Retrying the same text is pointless."""


_PERMANENT_MARKERS = ("limit: 0", "no longer available", "NOT_FOUND", "404")
_BLOCK_REASONS = ("SAFETY", "RECITATION", "PROHIBITED", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "OTHER")


def _check_not_blocked(response: Any) -> None:
    """Turn a blocked / empty-candidate response into ModelRefusal instead of an empty string."""
    feedback = getattr(response, "prompt_feedback", None)
    reason = getattr(feedback, "block_reason", None)
    if reason:
        raise ModelRefusal(f"prompt blocked: {reason}")
    cands = getattr(response, "candidates", None)
    if cands:
        finish = getattr(cands[0], "finish_reason", None)
        name = str(getattr(finish, "name", finish) or "")
        if name and any(b in name.upper() for b in _BLOCK_REASONS) and not (getattr(response, "text", None) or "").strip():
            raise ModelRefusal(f"response blocked: {name}")


def _safety_settings() -> Optional[list[Any]]:
    """Legal files discuss violence and abuse; the default filters block summaries of ordinary police complaints."""
    if types is None:
        return None
    try:
        cats = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")
        return [types.SafetySetting(category=c, threshold="BLOCK_ONLY_HIGH") for c in cats]
    except Exception:  # pragma: no cover - SDK differences
        return None


def _cache_dir(kind: str) -> Optional[str]:
    """Where responses/embeddings are cached on disk. Embeddings always (restarts must not re-embed);
    generated text only when CS_AI_CACHE_DIR is set (evaluation runs)."""
    explicit = os.environ.get("CS_AI_CACHE_DIR")
    if kind == "gen":
        return explicit or None
    return explicit or os.path.join(settings.STORAGE_PATH, "ai_cache")


_db_handles: dict[str, sqlite3.Connection] = {}


def _cache_db(kind: str) -> Optional[sqlite3.Connection]:
    directory = _cache_dir(kind)
    if not directory:
        return None
    path = os.path.join(directory, f"{kind}.sqlite")
    conn = _db_handles.get(path)
    if conn is None:
        try:
            os.makedirs(directory, exist_ok=True)
            conn = sqlite3.connect(path, timeout=5, check_same_thread=False)
            conn.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v BLOB)")
            conn.commit()
            _db_handles[path] = conn
        except Exception as exc:  # unwritable storage must never break a request
            logger.warning("ai_cache disabled (%s): %s", path, exc)
            return None
    return conn


def _cache_get(kind: str, key: str) -> Optional[bytes]:
    conn = _cache_db(kind)
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return bytes(row[0]) if row else None
    except Exception:
        return None


def _cache_put(kind: str, key: str, value: bytes) -> None:
    conn = _cache_db(kind)
    if conn is None:
        return
    try:
        conn.execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", (key, value))
        conn.commit()
    except Exception:
        pass


def _gen_key(purpose: str, prompt: Any, system: Optional[str], schema_name: str, temperature: float) -> str:
    # The engine chain is part of the key: an evaluation of the on-device model must never read cloud answers.
    raw = json.dumps(
        [purpose, prompt if isinstance(prompt, str) else repr(prompt), system, schema_name, temperature, model_chain(purpose)],
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


# ─────────────────────────────────────────────────────────────────────────────
# Core call
# ─────────────────────────────────────────────────────────────────────────────


async def _call_models(
    purpose: str,
    *,
    contents: Any,
    config_kwargs: dict[str, Any],
    parse: Callable[[Any], T],
    timeout_s: Optional[float],
    deadline_s: Optional[float],
    local_contents: Any = None,
) -> LLMResult[T]:
    """Try each healthy model once (plus one schema-repair retry on the same model)."""
    started = time.monotonic()
    per_call = _timeout_for(purpose, timeout_s)
    overall = deadline_s if deadline_s is not None else per_call * 2.5
    primary = model_chain(purpose)[0] if model_chain(purpose) else None
    last_error: Optional[str] = None

    models = _available_models(purpose)
    if not models:
        soonest = min((_quota_until.get(m, 0) - time.monotonic() for m in model_chain(purpose)), default=0)
        return LLMResult(ok=False, error=f"every model is out of quota (back in {max(0, int(soonest))} s)", latency_ms=_ms(started))
    for model in models:
        if local_ai.is_local(model):
            res = await _call_local(
                model, purpose, contents=local_contents if local_contents is not None else contents, config_kwargs=config_kwargs,
                parse=parse, timeout_s=timeout_s, deadline_s=deadline_s, started=started, primary=primary,
            )
            if res.ok:
                return res
            last_error = res.error
            continue
        repair_note: Optional[str] = None
        for attempt in range(2):  # attempt 1 = schema repair only
            remaining = overall - (time.monotonic() - started)
            if remaining < 2.0:
                return LLMResult(ok=False, error=f"deadline exceeded: {last_error}", latency_ms=_ms(started))
            call_contents = contents
            if repair_note:
                call_contents = _append_text(contents, repair_note)
            attempt_limit = min(per_call, remaining)
            if purpose in FAST_PURPOSES and model != models[-1]:
                # a quick step that is not back in half its budget is stuck on an overloaded model: leave the other half
                # for the next one (seen: the rewrite waited 12 s on one model and the 14 s budget had nothing left)
                attempt_limit = max(3.0, min(attempt_limit, remaining / 2))
            try:
                response = await asyncio.wait_for(
                    _get_client().aio.models.generate_content(
                        model=model,
                        contents=call_contents,
                        config=types.GenerateContentConfig(**config_kwargs),
                    ),
                    timeout=attempt_limit,
                )
                data = parse(response)
                return LLMResult(
                    ok=True,
                    data=data,
                    model=model,
                    fallback_used=model != primary,
                    latency_ms=_ms(started),
                )
            except ModelRefusal as exc:
                last_error = f"{model}: {exc}"
                logger.warning("ai_gateway purpose=%s model=%s refused: %s", purpose, model, exc)
                break  # the same text will be refused again: next model, no repair retry
            except (ValidationError, ValueError) as exc:
                last_error = f"{model}: invalid output: {str(exc)[:300]}"
                logger.warning("ai_gateway purpose=%s model=%s invalid output (attempt %d): %s", purpose, model, attempt + 1, str(exc)[:300])
                repair_note = (
                    "\n\nYOUR PREVIOUS OUTPUT FAILED VALIDATION: "
                    f"{str(exc)[:400]}\nReturn ONLY valid JSON that matches the schema exactly."
                )
                continue
            except Exception as exc:  # transport / provider errors
                last_error = f"{model}: {type(exc).__name__}: {str(exc)[:300]}"
                transient = _is_transient(exc)
                quota = parse_quota_error(exc)
                if quota is not None:
                    # out of quota: not a breaker event for the other models, and no pause before the next one
                    logger.info("ai_gateway purpose=%s model=%s quota (%s) retry_in=%ds", purpose, model, quota.kind, int(quota.retry_after_s))
                    _mark_quota(model, quota)
                    break
                logger.warning("ai_gateway purpose=%s model=%s failed transient=%s: %s", purpose, model, transient, last_error)
                if any(m in str(exc) for m in _PERMANENT_MARKERS):
                    _cooldown_until[model] = time.monotonic() + 3600  # 404 / quota limit 0: not coming back this hour
                elif transient:
                    _cooldown_until[model] = time.monotonic() + COOLDOWN_SECONDS
                else:
                    _reset_client()
                await asyncio.sleep(0.2 + random.random() * 0.3)
                break  # next model
    return LLMResult(ok=False, error=last_error or "no model available", latency_ms=_ms(started))


_JSON_RULES = (
    "Reply with one JSON object only (no prose, no code fences) that matches this JSON Schema exactly. "
    "Field descriptions in the schema say what each field must contain.\nJSON Schema: "
)


async def _call_local(
    model: str,
    purpose: str,
    *,
    contents: Any,
    config_kwargs: dict[str, Any],
    parse: Callable[[Any], T],
    timeout_s: Optional[float],
    deadline_s: Optional[float],
    started: float,
    primary: Optional[str],
) -> LLMResult[T]:
    """One on-device model: the same prompt, schema and validation as the cloud path, over an OpenAI-compatible API.

    The schema is enforced by the runner (grammar-constrained decoding) and also shown to the model, because a
    small model cannot see field descriptions through the grammar alone. Time limits are LOCAL_TIMEOUT_FACTOR x
    longer; a caller's deadline is stretched by the same factor (an on-device answer late beats no answer)."""
    from types import SimpleNamespace

    per_call = _local_timeout_for(purpose, timeout_s)
    if deadline_s is not None:
        deadline = started + max(deadline_s * float(settings.LOCAL_TIMEOUT_FACTOR), 8.0)
    else:
        deadline = max(time.monotonic() + per_call * 1.6, started + per_call)
    schema = config_kwargs.get("response_schema")
    system = config_kwargs.get("system_instruction")
    js: Optional[dict] = None
    if schema is not None:
        js = local_ai.json_schema_for(schema)
        system = (f"{system}\n\n" if system else "") + _JSON_RULES + local_ai.dumps(js)
    try:
        messages = local_ai.build_messages(contents, system, allow_images=False)
    except local_ai.LocalMediaUnsupported as exc:
        return LLMResult(ok=False, error=f"{model}: {exc}", latency_ms=_ms(started))

    last_error: Optional[str] = None
    sem = local_ai.semaphore("llm")
    for attempt in range(2):  # attempt 1 = schema repair only
        remaining = deadline - time.monotonic()
        if remaining < 3.0:
            return LLMResult(ok=False, error=f"deadline exceeded: {last_error or model}", latency_ms=_ms(started))
        try:
            await asyncio.wait_for(sem.acquire(), timeout=max(1.0, remaining - 3.0))
        except asyncio.TimeoutError:
            return LLMResult(ok=False, error=f"{model}: busy with other requests", latency_ms=_ms(started))
        try:
            remaining = deadline - time.monotonic()
            raw = await asyncio.wait_for(
                local_ai.chat(
                    model=model,
                    messages=messages,
                    temperature=float(config_kwargs.get("temperature", 0.2)),
                    max_tokens=config_kwargs.get("max_output_tokens"),
                    json_schema=js,
                    schema_name=getattr(schema, "__name__", "output"),
                ),
                timeout=max(2.0, min(per_call, remaining)),
            )
            if not raw:
                raise ValueError("empty response")
            data = parse(SimpleNamespace(text=raw, parsed=None, candidates=None, prompt_feedback=None))
            return LLMResult(ok=True, data=data, model=model, fallback_used=model != primary, latency_ms=_ms(started))
        except (ValidationError, ValueError) as exc:
            last_error = f"{model}: invalid output: {str(exc)[:300]}"
            logger.warning("ai_gateway purpose=%s model=%s invalid output (attempt %d): %s", purpose, model, attempt + 1, str(exc)[:300])
            note = f"YOUR PREVIOUS OUTPUT FAILED VALIDATION: {str(exc)[:400]}\nReturn ONLY valid JSON that matches the schema exactly."
            messages = [*messages[:-1], {**messages[-1], "content": f"{messages[-1]['content']}\n\n{note}"}] if isinstance(messages[-1].get("content"), str) else messages
            continue
        except local_ai.LocalUnavailable as exc:
            last_error = f"{model}: {exc}"
            logger.warning("ai_gateway purpose=%s on-device model unavailable: %s", purpose, str(exc)[:300])
            _cooldown_until[model] = time.monotonic() + local_ai.DOWN_SECONDS
            break
        except asyncio.TimeoutError:
            last_error = f"{model}: timed out after {int(per_call)} s"
            logger.warning("ai_gateway purpose=%s on-device model timed out (%ds)", purpose, int(per_call))
            break
        finally:
            sem.release()
    return LLMResult(ok=False, error=last_error or f"{model}: failed", latency_ms=_ms(started))


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _append_text(contents: Any, note: str) -> Any:
    if isinstance(contents, str):
        return contents + note
    if isinstance(contents, list):
        return [*contents, note]
    return contents


async def _finish(
    purpose: str,
    result: LLMResult[T],
    mock: Optional[MockFn[T]],
    mock_on_failure: bool,
) -> LLMResult[T]:
    if result.ok:
        return result
    if mock_on_failure and mock is not None:
        report_fail_open(f"ai_gateway.{purpose}", "live_failed_mock_used", "QUALITY", result.error)
        data = await _resolve_mock(mock)
        return LLMResult(ok=data is not None, data=data, model="mock", fallback_used=True, degraded=True, error=result.error, latency_ms=result.latency_ms)
    report_fail_open(f"ai_gateway.{purpose}", "live_failed", "QUALITY", result.error)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────


async def generate_json(
    purpose: str,
    *,
    prompt: Any,
    schema: Type[M],
    system: Optional[str] = None,
    temperature: Optional[float] = None,
    timeout_s: Optional[float] = None,
    deadline_s: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
    mock: Optional[MockFn[M]] = None,
    mock_on_failure: bool = False,
    local_prompt: Any = None,
) -> LLMResult[M]:
    """Structured output validated against a Pydantic schema.

    `prompt` may be a string or a list of parts (e.g. text + types.Part.from_bytes for audio/PDF).
    `local_prompt` is a text-only version for on-device models when `prompt` carries a file they cannot read.
    """
    if not ai_live():
        data = await _resolve_mock(mock)
        return LLMResult(ok=data is not None, data=data, model="mock", fallback_used=False, error=None if data is not None else "demo: no mock")

    temp = PURPOSE_TEMPERATURE.get(purpose, 0.2) if temperature is None else temperature
    config_kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_schema": schema,
        "temperature": temp,
    }
    if system:
        config_kwargs["system_instruction"] = system
    if max_output_tokens:
        config_kwargs["max_output_tokens"] = max_output_tokens
    safety = _safety_settings()
    if safety:
        config_kwargs["safety_settings"] = safety

    cache_key = _gen_key(purpose, prompt, system, schema.__name__, temp) if _cache_dir("gen") else None
    if cache_key:
        hit = _cache_get("gen", cache_key)
        if hit:
            try:
                data = schema.model_validate_json(hit.decode())
                return LLMResult(ok=True, data=data, model="cache", latency_ms=0)
            except Exception:
                pass

    def parse(response: Any) -> M:
        _check_not_blocked(response)
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed
        raw = (getattr(response, "text", None) or "").strip()
        if not raw:
            raise ValueError("empty response")
        return schema.model_validate_json(_strip_fences(raw))

    result = await _call_models(
        purpose, contents=prompt, config_kwargs=config_kwargs, parse=parse, timeout_s=timeout_s, deadline_s=deadline_s, local_contents=local_prompt
    )
    if result.ok and cache_key and result.data is not None:
        _cache_put("gen", cache_key, result.data.model_dump_json().encode())
    return await _finish(purpose, result, mock, mock_on_failure)


async def generate_text(
    purpose: str,
    *,
    prompt: Any,
    system: Optional[str] = None,
    temperature: Optional[float] = None,
    timeout_s: Optional[float] = None,
    deadline_s: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
    mock: Optional[MockFn[str]] = None,
    mock_on_failure: bool = False,
    local_prompt: Any = None,
) -> LLMResult[str]:
    """Free text output. `local_prompt`: see generate_json."""
    if not ai_live():
        data = await _resolve_mock(mock)
        return LLMResult(ok=data is not None, data=data, model="mock", error=None if data is not None else "demo: no mock")

    temp = PURPOSE_TEMPERATURE.get(purpose, 0.2) if temperature is None else temperature
    config_kwargs: dict[str, Any] = {"temperature": temp}
    if system:
        config_kwargs["system_instruction"] = system
    if max_output_tokens:
        config_kwargs["max_output_tokens"] = max_output_tokens
    safety = _safety_settings()
    if safety:
        config_kwargs["safety_settings"] = safety

    cache_key = _gen_key(purpose, prompt, system, "text", temp) if _cache_dir("gen") else None
    if cache_key:
        hit = _cache_get("gen", cache_key)
        if hit:
            return LLMResult(ok=True, data=hit.decode(), model="cache", latency_ms=0)

    def parse(response: Any) -> str:
        _check_not_blocked(response)
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise ValueError("empty response")
        return text

    result = await _call_models(
        purpose, contents=prompt, config_kwargs=config_kwargs, parse=parse, timeout_s=timeout_s, deadline_s=deadline_s, local_contents=local_prompt
    )
    if result.ok and cache_key and result.data:
        _cache_put("gen", cache_key, result.data.encode())
    return await _finish(purpose, result, mock, mock_on_failure)


def _strip_fences(raw: str) -> str:
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    return raw.strip()


# ─────────────────────────────────────────────────────────────────────────────
# Embeddings
# ─────────────────────────────────────────────────────────────────────────────


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


DETERMINISTIC_MODEL_ID = "deterministic-v1"
EMBED_WINDOW_S = 60.0
EMBED_LIMIT_PER_WINDOW: Optional[int] = None  # None -> settings.EMBED_TEXTS_PER_MINUTE (free tier: 100 texts/minute)
EMBED_MEM_MAX = 8000

_embed_used: deque = deque()
_embed_lock: Optional[asyncio.Lock] = None
_embed_mem: "OrderedDict[str, list[float]]" = OrderedDict()


def embedding_backend() -> str:
    """Which engine makes search vectors: "local", "gemini" or "none" (offline keyword vectors).

    One engine at a time, because vectors from two engines can never be compared. With both available the
    on-device model wins by default (EMBEDDING_PROVIDER=auto): it has no quota, so the index never goes stale
    halfway through a day the way a cloud quota can leave it."""
    pref = (settings.EMBEDDING_PROVIDER or "auto").strip().lower()
    local_ok, cloud_ok = settings.has_local_embedding, settings.has_gemini
    if pref == "cloud" and cloud_ok:
        return "gemini"
    if local_ok:
        return "local"
    if cloud_ok:
        return "gemini"
    return "none"


def embeddings_live() -> bool:
    """Real (semantic) search vectors are expected, whichever engine makes them."""
    return embedding_backend() != "none"


def current_embedding_model() -> str:
    """Id stamped on stored vectors. Vectors from different ids are never compared with each other."""
    backend = embedding_backend()
    if backend == "local":
        return f"local:{settings.LOCAL_EMBEDDING_MODEL.strip()}@{settings.EMBEDDING_DIMENSION}"[:80]
    if backend == "gemini":
        return f"{settings.GEMINI_EMBEDDING_MODEL}@{settings.EMBEDDING_DIMENSION}"
    return DETERMINISTIC_MODEL_ID


def _embed_limit() -> int:
    return max(1, int(EMBED_LIMIT_PER_WINDOW or settings.EMBED_TEXTS_PER_MINUTE))


def _embed_limiter_reset() -> None:
    _embed_used.clear()


def _embed_cache_clear(disk: bool = False) -> None:
    _embed_mem.clear()
    if disk:
        conn = _cache_db("emb")
        if conn is not None:
            conn.execute("DELETE FROM kv")
            conn.commit()


async def _embed_acquire(n: int, max_wait_s: Optional[float]) -> bool:
    """Reserve `n` embedding calls in the rolling window. Waits (up to max_wait_s) when the quota is used up."""
    global _embed_lock
    if _embed_lock is None:
        _embed_lock = asyncio.Lock()
    started = time.monotonic()
    while True:
        async with _embed_lock:
            now = time.monotonic()
            while _embed_used and _embed_used[0][0] <= now - EMBED_WINDOW_S:
                _embed_used.popleft()
            used = sum(c for _, c in _embed_used)
            if used + n <= _embed_limit():
                _embed_used.append((now, n))
                return True
            wait = max(0.05, (_embed_used[0][0] + EMBED_WINDOW_S) - now) if _embed_used else 0.05
        if max_wait_s is not None and (time.monotonic() - started) + wait > max_wait_s:
            return False
        await asyncio.sleep(min(wait, 5.0))


def _embed_key(text: str, task_type: str) -> str:
    return f"{current_embedding_model()}|{task_type}|{hashlib.sha256(text.encode()).hexdigest()}"


def _embed_cache_get(key: str) -> Optional[list[float]]:
    vec = _embed_mem.get(key)
    if vec is not None:
        _embed_mem.move_to_end(key)
        return vec
    blob = _cache_get("emb", key)
    if blob:
        arr = array.array("f")
        arr.frombytes(blob)
        if len(arr) == settings.EMBEDDING_DIMENSION:
            vec = list(arr)
            _embed_mem[key] = vec
            return vec
    return None


def _embed_cache_put(key: str, vec: list[float]) -> None:
    _embed_mem[key] = vec
    while len(_embed_mem) > EMBED_MEM_MAX:
        _embed_mem.popitem(last=False)
    _cache_put("emb", key, array.array("f", vec).tobytes())


def _mark_embed_quota(info: QuotaInfo) -> None:
    global _embed_quota_until
    was = _embed_quota_until > time.monotonic()
    _embed_quota_until = time.monotonic() + info.retry_after_s
    if not was:
        what = "daily quota" if info.kind == "day" else "rate limit"
        logger.warning("ai_gateway embeddings exhausted (%s) until %s IST; search continues on keywords", what, _ist_clock(info.wall_until))


def _retry_hint_seconds(exc: BaseException) -> Optional[float]:
    m = re.search(r"retry in ([\d.]+)\s*s", str(exc), re.I)
    return float(m.group(1)) if m else None


async def embed_texts(
    texts: list[str],
    *,
    task_type: str = "RETRIEVAL_DOCUMENT",
    timeout_s: float = 30.0,
    max_wait_s: Optional[float] = None,
) -> tuple[list[list[float]], bool]:
    """Embed a batch of texts. Returns (vectors, live) where live=False means the
    deterministic offline embedding was used (Demo Mode or a failed live call).

    task_type: RETRIEVAL_DOCUMENT for stored passages, RETRIEVAL_QUERY for questions.
    Vectors are L2-normalised (required for truncated output dimensions); stored and query vectors both come
    through here. Results are cached by text hash (memory + disk), and calls are paced to the free-tier quota
    (`EMBED_TEXTS_PER_MINUTE`). `max_wait_s` bounds how long to wait for quota (None = as long as needed).
    """
    from providers.llm import deterministic_embedding  # local import avoids a cycle

    if not texts:
        return [], embeddings_live()
    backend = embedding_backend()
    if backend == "none":
        return [deterministic_embedding(t) for t in texts], False

    keys = [_embed_key(t, task_type) for t in texts]
    found: dict[str, list[float]] = {}
    missing: list[tuple[str, str]] = []
    for k, t in zip(keys, texts):
        if k in found:
            continue
        hit = _embed_cache_get(k)
        if hit is not None:
            found[k] = hit
        elif all(k != mk for mk, _ in missing):
            missing.append((k, t))

    if backend == "local":
        return await _embed_local(texts, keys, found, missing, task_type, timeout_s)

    if missing and _embed_quota_until > time.monotonic():
        report_fail_open("ai_gateway.embed", "embedding_quota_exhausted", "QUALITY", f"back in {int(_embed_quota_until - time.monotonic())} s")
        return [deterministic_embedding(t) for t in texts], False

    try:
        batch_size = max(1, min(50, _embed_limit()))
        for start in range(0, len(missing), batch_size):
            batch = missing[start : start + batch_size]
            vectors: list[list[float]] = []
            for attempt in range(2):
                if not await _embed_acquire(len(batch), max_wait_s):
                    raise TimeoutError("embedding quota wait exceeded")
                try:
                    res = await asyncio.wait_for(
                        _get_client().aio.models.embed_content(
                            model=settings.GEMINI_EMBEDDING_MODEL,
                            contents=[t for _, t in batch],
                            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=settings.EMBEDDING_DIMENSION),
                        ),
                        timeout=timeout_s,
                    )
                    vectors = [list(e.values or []) for e in (res.embeddings or [])]
                    break
                except Exception as exc:
                    quota = parse_quota_error(exc)
                    hint = _retry_hint_seconds(exc)
                    if quota is not None and quota.kind != "day" and attempt == 0 and hint is not None and (max_wait_s is None or hint <= max_wait_s):
                        await asyncio.sleep(min(hint + 0.5, 30.0))
                        continue
                    if quota is not None:
                        _mark_embed_quota(quota)
                    raise
            if len(vectors) != len(batch) or any(not v for v in vectors):
                raise ValueError("embedding count mismatch")
            for (k, _), v in zip(batch, vectors):
                nv = _normalise(v)
                found[k] = nv
                _embed_cache_put(k, nv)
        return [found[k] for k in keys], True
    except Exception as exc:
        report_fail_open("ai_gateway.embed", "embed_failed", "QUALITY", repr(exc))
        return [deterministic_embedding(t) for t in texts], False


def _fit_dimension(vec: list[float]) -> list[float]:
    """Matryoshka-trained models keep their meaning when truncated; the stored columns are EMBEDDING_DIMENSION wide."""
    dim = settings.EMBEDDING_DIMENSION
    if len(vec) < dim:
        raise ValueError(f"the on-device embedding model returns {len(vec)} numbers; {dim} are needed")
    return _normalise(vec[:dim])


async def _embed_local(
    texts: list[str],
    keys: list[str],
    found: dict[str, list[float]],
    missing: list[tuple[str, str]],
    task_type: str,
    timeout_s: float,
) -> tuple[list[list[float]], bool]:
    """On-device embeddings: no quota, so no pacing; small batches keep each call well inside its time limit."""
    from providers.llm import deterministic_embedding

    task = "query" if task_type == "RETRIEVAL_QUERY" else "document"
    model = settings.LOCAL_EMBEDDING_MODEL.strip()
    try:
        for start in range(0, len(missing), 16):
            batch = missing[start : start + 16]
            async with local_ai.semaphore("embed"):
                vectors = await asyncio.wait_for(local_ai.embed([t for _, t in batch], model=model, task=task), timeout=max(timeout_s, 20.0))
            for (k, _), v in zip(batch, vectors):
                nv = _fit_dimension(v)
                found[k] = nv
                _embed_cache_put(k, nv)
        return [found[k] for k in keys], True
    except Exception as exc:
        report_fail_open("ai_gateway.embed", "local_embed_failed", "QUALITY", repr(exc))
        return [deterministic_embedding(t) for t in texts], False


async def embed_query(text: str) -> tuple[list[float], bool]:
    """Embed a question (interactive: waits at most a few seconds for quota, then reports live=False)."""
    vectors, live = await embed_texts([text], task_type="RETRIEVAL_QUERY", timeout_s=8.0, max_wait_s=4.0)
    return vectors[0], live
