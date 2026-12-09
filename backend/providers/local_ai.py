"""
On-device models: one small client for any OpenAI-compatible runner on this computer.

CaseSaathi can write, read, search and translate with models that run locally: Docker Model Runner (Docker
Desktop, Apple-GPU accelerated on a Mac), or an Ollama / llama.cpp server container. Nothing leaves the machine on
this path. The gateway (services/ai_gateway.py) treats the on-device model as one more entry in its model chain:

- AI_MODE=auto   cloud models first when keys are set; the on-device model is the automatic backup when the cloud is
                 out of quota, overloaded or unreachable.
- AI_MODE=local  on-device only: client data never leaves this computer.

This module only speaks HTTP. Prompts, schemas, retries and fallbacks stay in the gateway.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import html
import json
import logging
import re
import time
from typing import Any, Optional

import httpx

from config import settings

logger = logging.getLogger("casesaathi.local_ai")

LOCAL_PREFIX = "local:"
DOWN_SECONDS = 20.0  # after a refused connection, skip the runner this long (it is starting, or not installed)


class LocalUnavailable(Exception):
    """The runner is not reachable, or the model is not loaded/pulled. Not the request's fault."""


class LocalMediaUnsupported(Exception):
    """The prompt carries audio/PDF bytes that a text model cannot read."""


def is_local(model: Optional[str]) -> bool:
    return bool(model) and str(model).startswith(LOCAL_PREFIX)


def model_id(model: str) -> str:
    """'local:ai/gemma3' -> 'ai/gemma3'. Hugging Face references are lower-cased: Docker Model Runner stores them
    that way and answers 404 to any other spelling."""
    m = model[len(LOCAL_PREFIX):] if is_local(model) else model
    return m.lower() if m.startswith("hf.co/") else m


# ─────────────────────────────────────────────────────────────────────────────
# HTTP client, health and concurrency (one of each per event loop)
# ─────────────────────────────────────────────────────────────────────────────

_clients: dict[int, httpx.AsyncClient] = {}
_sems: dict[tuple[int, str], asyncio.Semaphore] = {}
_down_until: dict[str, float] = {}


def _loop_id() -> int:
    return id(asyncio.get_running_loop())


def _client() -> httpx.AsyncClient:
    key = _loop_id()
    c = _clients.get(key)
    if c is None or c.is_closed:
        # Read timeouts are enforced by the caller (asyncio.wait_for); the connect timeout keeps a missing runner cheap.
        c = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=3.0), limits=httpx.Limits(max_connections=16))
        _clients[key] = c
    return c


def semaphore(kind: str = "llm") -> asyncio.Semaphore:
    """Requests sent to the runner at once. llama.cpp works through a few slots; extra requests would only queue there,
    where our time limits cannot see them."""
    key = (_loop_id(), kind)
    sem = _sems.get(key)
    if sem is None:
        n = max(1, int(settings.LOCAL_LLM_CONCURRENCY)) if kind == "llm" else 4
        sem = asyncio.Semaphore(n)
        _sems[key] = sem
    return sem


def llm_url() -> str:
    return settings.LOCAL_LLM_URL.strip().rstrip("/")


def embedding_url() -> str:
    return (settings.LOCAL_EMBEDDING_URL or settings.LOCAL_LLM_URL).strip().rstrip("/")


def speech_url() -> str:
    return settings.LOCAL_SPEECH_URL.strip().rstrip("/")


def is_down(url: str) -> bool:
    return _down_until.get(url, 0.0) > time.monotonic()


def mark_down(url: str, seconds: float = DOWN_SECONDS) -> None:
    if not is_down(url):
        logger.warning("on-device runner at %s is not answering; skipping it for %.0fs", url, seconds)
    _down_until[url] = time.monotonic() + seconds


def reset_state() -> None:
    _down_until.clear()
    _sems.clear()


async def _post_json(url: str, path: str, body: dict) -> dict:
    if is_down(url):
        raise LocalUnavailable(f"runner at {url} is cooling down")
    try:
        resp = await _client().post(f"{url}{path}", json=body)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        mark_down(url)
        raise LocalUnavailable(f"cannot reach {url}: {exc}") from exc
    except httpx.TransportError as exc:
        raise LocalUnavailable(f"transport error from {url}: {exc}") from exc
    if resp.status_code == 404:
        raise LocalUnavailable(f"{path} 404 (model not pulled?): {resp.text[:200]}")
    if resp.status_code >= 500:
        raise LocalUnavailable(f"{path} HTTP {resp.status_code}: {resp.text[:300]}")
    if resp.status_code >= 400:
        raise ValueError(f"{path} HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise LocalUnavailable(f"{path} returned non-JSON") from exc


# ─────────────────────────────────────────────────────────────────────────────
# Chat (text and JSON)
# ─────────────────────────────────────────────────────────────────────────────

_THINK = re.compile(r"<think>.*?</think>\s*", re.S | re.I)


def _part_text(part: Any) -> Optional[str]:
    """A prompt part as text, or None when it is media (google-genai Part with bytes)."""
    if isinstance(part, str):
        return part
    text = getattr(part, "text", None)
    if isinstance(text, str) and text:
        return text
    return None


def _part_media(part: Any) -> Optional[tuple[bytes, str]]:
    blob = getattr(part, "inline_data", None)
    if blob is None:
        return None
    data = getattr(blob, "data", None)
    mime = getattr(blob, "mime_type", None) or "application/octet-stream"
    return (data, mime) if isinstance(data, (bytes, bytearray)) else None


def build_messages(contents: Any, system: Optional[str], *, allow_images: bool = False) -> list[dict]:
    """Gateway contents (a string, or a list of strings and media parts) as OpenAI chat messages.

    Images become image_url parts when the model can see; audio, PDF and other media raise LocalMediaUnsupported
    (callers give a text alternative, or another engine reads the file)."""
    parts = contents if isinstance(contents, list) else [contents]
    content: list[dict] = []
    for p in parts:
        if p is None or p == "":
            continue
        text = _part_text(p)
        if text is not None:
            content.append({"type": "text", "text": text})
            continue
        media = _part_media(p)
        if media and allow_images and media[1].startswith("image/"):
            b64 = base64.b64encode(bytes(media[0])).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:{media[1]};base64,{b64}"}})
            continue
        raise LocalMediaUnsupported(f"on-device model cannot read {media[1] if media else type(p).__name__}")
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    if all(c["type"] == "text" for c in content):
        messages.append({"role": "user", "content": "\n\n".join(c["text"] for c in content)})
    else:
        messages.append({"role": "user", "content": content})
    return messages


def _inline_refs(schema: dict) -> dict:
    """Resolve local $ref/$defs so every runner's JSON-schema support (llama.cpp grammar, Ollama `format`) accepts it."""
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def walk(node: Any, depth: int = 0) -> Any:
        if depth > 12:
            return {}
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/"):
                name = ref.rsplit("/", 1)[-1]
                target = copy.deepcopy(defs.get(name, {}))
                extra = {k: v for k, v in node.items() if k != "$ref"}
                return walk({**target, **extra}, depth + 1)
            return {k: walk(v, depth + 1) for k, v in node.items() if k not in ("$defs", "definitions")}
        if isinstance(node, list):
            return [walk(v, depth + 1) for v in node]
        return node

    return walk(schema)


def _drop_titles(node: Any) -> Any:
    """Pydantic adds a `title` to every property; it only costs prompt tokens."""
    if isinstance(node, dict):
        return {k: _drop_titles(v) for k, v in node.items() if not (k == "title" and isinstance(v, str))}
    if isinstance(node, list):
        return [_drop_titles(v) for v in node]
    return node


def json_schema_for(model_cls: Any) -> dict:
    return _drop_titles(_inline_refs(model_cls.model_json_schema()))


def clean_text(raw: str) -> str:
    """Strip reasoning blocks some local models emit and surrounding whitespace."""
    return _THINK.sub("", raw or "").strip()


async def chat(
    *,
    model: str,
    messages: list[dict],
    temperature: float,
    max_tokens: Optional[int] = None,
    json_schema: Optional[dict] = None,
    schema_name: str = "output",
    url: Optional[str] = None,
) -> str:
    """One chat completion. Returns the reply text (JSON text when json_schema is given).

    Raises LocalUnavailable (runner down / model missing / server error) or ValueError (the request was rejected)."""
    base = (url or llm_url())
    body: dict[str, Any] = {
        "model": model_id(model),
        "messages": messages,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens or settings.LOCAL_MAX_OUTPUT_TOKENS),
        "stream": False,
    }
    if not settings.LOCAL_LLM_THINKING:
        # Reasoning models (Gemma 4, Qwen3) otherwise spend the whole budget "thinking" before a short JSON answer.
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if json_schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": schema_name[:60] or "output", "strict": True, "schema": json_schema}}
    data = await _post_json(base, "/chat/completions", body)
    try:
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"unexpected reply shape: {str(data)[:200]}") from exc
    if choice.get("finish_reason") == "length" and (json_schema is not None or not text.strip()):
        raise ValueError("the reply was cut off before it was complete")
    return clean_text(text)


# ─────────────────────────────────────────────────────────────────────────────
# Embeddings
# ─────────────────────────────────────────────────────────────────────────────

# Models trained with task prompts score noticeably better when given them (model cards).
_EMBED_PROMPTS: list[tuple[str, str, str]] = [
    # (name fragment, query prefix, document prefix)
    ("embeddinggemma", "task: search result | query: ", "title: none | text: "),
    ("qwen3-embedding", "Instruct: Given a question about a legal case, retrieve passages from the case records that answer it\nQuery: ", ""),
    ("nomic-embed", "search_query: ", "search_document: "),
    ("e5", "query: ", "passage: "),
]


def embedding_prefixes(model: str) -> tuple[str, str]:
    low = model.lower()
    for frag, q, d in _EMBED_PROMPTS:
        if frag in low:
            return q, d
    return "", ""


async def embed(texts: list[str], *, model: str, task: str = "document") -> list[list[float]]:
    """Embed texts with the on-device embedding model (task: "document" or "query")."""
    q, d = embedding_prefixes(model)
    prefix = q if task == "query" else d
    data = await _post_json(embedding_url(), "/embeddings", {"model": model_id(model), "input": [prefix + t for t in texts]})
    rows = sorted(data.get("data") or [], key=lambda r: r.get("index", 0))
    vectors = [list(r.get("embedding") or []) for r in rows]
    if len(vectors) != len(texts) or any(not v for v in vectors):
        raise ValueError("embedding count mismatch")
    return vectors


# ─────────────────────────────────────────────────────────────────────────────
# Speech to text
# ─────────────────────────────────────────────────────────────────────────────


async def transcribe(audio: bytes, *, filename: str, mime: str, language: Optional[str] = None, timeout_s: float = 120.0) -> dict:
    """POST /v1/audio/transcriptions (verbose_json) to the local speech service. Returns its JSON."""
    url = speech_url()
    if not url:
        raise LocalUnavailable("no local speech service configured")
    if is_down(url):
        raise LocalUnavailable(f"speech service at {url} is cooling down")
    data: dict[str, str] = {"response_format": "verbose_json"}
    if settings.LOCAL_SPEECH_MODEL.strip():
        data["model"] = settings.LOCAL_SPEECH_MODEL.strip()
    if language:
        data["language"] = language
    files = {"file": (filename, audio, mime)}
    try:
        async with semaphore("speech"):
            resp = await asyncio.wait_for(_client().post(f"{url}/v1/audio/transcriptions", data=data, files=files), timeout=timeout_s)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        mark_down(url)
        raise LocalUnavailable(f"cannot reach {url}: {exc}") from exc
    except asyncio.TimeoutError as exc:
        raise LocalUnavailable("speech service timed out") from exc
    except httpx.TransportError as exc:
        raise LocalUnavailable(f"transport error: {exc}") from exc
    if resp.status_code >= 500 or resp.status_code == 404:
        raise LocalUnavailable(f"speech HTTP {resp.status_code}: {resp.text[:200]}")
    if resp.status_code >= 400:
        raise ValueError(f"speech HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError:
        return {"text": resp.text}


# ─────────────────────────────────────────────────────────────────────────────
# Status (for the health page and the setup check)
# ─────────────────────────────────────────────────────────────────────────────


async def _models_at(url: str) -> Optional[list[str]]:
    try:
        resp = await asyncio.wait_for(_client().get(f"{url}/models"), timeout=4.0)
        if resp.status_code != 200:
            return None
        return [m.get("id", "") for m in (resp.json().get("data") or [])]
    except Exception:
        return None


def _canonical(name: str) -> str:
    """One spelling for a model reference, so the configured name and the runner's listing compare equal.
    Docker Model Runner lists Hugging Face models as 'huggingface.co/...' although they are pulled as 'hf.co/...',
    and may list Docker Hub models with a 'docker.io/' prefix."""
    n = model_id(name).strip().lower()
    for prefix, repl in (("https://", ""), ("huggingface.co/", "hf.co/"), ("docker.io/", "")):
        if n.startswith(prefix):
            n = repl + n[len(prefix):]
    return n


def _have(models: Optional[list[str]], wanted: str) -> Optional[bool]:
    if models is None or not wanted:
        return None
    w = _canonical(wanted)
    base = w.split(":")[0]
    return any(_canonical(m) == w or _canonical(m).split(":")[0] == base for m in models)


async def status() -> dict:
    """What is configured and what answers right now. Never raises."""
    out: dict[str, Any] = {"mode": settings.ai_mode}
    if settings.has_local_llm:
        models = await _models_at(llm_url())
        out["writing"] = {"reachable": models is not None, "ready": _have(models, settings.LOCAL_LLM_MODEL)}
        if settings.has_local_translate:
            out["translation"] = {"ready": _have(models, settings.LOCAL_TRANSLATE_MODEL)}
    if settings.has_local_embedding:
        models = await _models_at(embedding_url())
        out["search"] = {"reachable": models is not None, "ready": _have(models, settings.LOCAL_EMBEDDING_MODEL)}
    if settings.has_local_speech:
        try:
            resp = await asyncio.wait_for(_client().get(f"{speech_url()}/health"), timeout=4.0)
            out["speech"] = {"reachable": resp.status_code == 200, "ready": resp.status_code == 200}
        except Exception:
            out["speech"] = {"reachable": False, "ready": False}
    if settings.has_local_ocr:
        out["reading"] = {"ready": ocr_available()}
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Installation: what is installed (background check) and one-time set-up through Docker Model Runner
# ─────────────────────────────────────────────────────────────────────────────

SPEECH_LANGUAGES = ["hi", "mr", "te", "en"]  # loaded during set-up; the other Indian languages load on first use


def runner_admin_url() -> Optional[str]:
    """Docker Model Runner's management API (download, configure), derived from its OpenAI-compatible address.
    None for other runners (Ollama, LM Studio): their models are installed with their own tools."""
    url = llm_url()
    suffix = "/engines/v1"
    return url[: -len(suffix)] if url.endswith(suffix) else None


async def probe() -> dict:
    """Check which on-device engines are installed and answering, and record it in config.LOCAL_READY (read by the
    settings, so in `auto` mode an engine that is not installed is never tried). Never raises."""
    from config import LOCAL_READY

    llm_models = await _models_at(llm_url()) if llm_url() else None
    emb_models = llm_models if embedding_url() == llm_url() else (await _models_at(embedding_url()) if embedding_url() else None)
    writer = bool(settings.LOCAL_LLM_MODEL.strip()) and bool(_have(llm_models, settings.LOCAL_LLM_MODEL))
    search = bool(settings.LOCAL_EMBEDDING_MODEL.strip()) and bool(_have(emb_models, settings.LOCAL_EMBEDDING_MODEL))
    speech = False
    speech_langs: list[str] = []
    if speech_url():
        try:
            resp = await asyncio.wait_for(_client().get(f"{speech_url()}/health"), timeout=4.0)
            speech = resp.status_code == 200
            speech_langs = list((resp.json() or {}).get("ready") or []) if speech else []
        except Exception:
            speech = False
    LOCAL_READY.update(writer=writer, search=search, speech=speech)
    return {
        "runner_reachable": llm_models is not None,
        "manageable": runner_admin_url() is not None and llm_models is not None,
        "writer": writer,
        "search": search,
        "speech": speech,
        "speech_languages": speech_langs,
    }


def _progress_events(line: str) -> list[dict]:
    """Docker Model Runner streams one JSON object per line while downloading (HTML-escaped in some versions)."""
    out = []
    for chunk in line.strip().splitlines():
        chunk = html.unescape(chunk.strip())
        if not chunk:
            continue
        try:
            obj = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


async def pull(model: str, on_progress: Any = None) -> None:
    """Download `model` into Docker Model Runner (no-op when it is already there). on_progress(fraction 0..1)."""
    admin = runner_admin_url()
    if not admin:
        raise LocalUnavailable("this runner installs its models with its own tools")
    async with _client().stream("POST", f"{admin}/models/create", json={"from": model_id(model)}, timeout=httpx.Timeout(None, connect=5.0)) as resp:
        if resp.status_code >= 400:
            body = (await resp.aread()).decode("utf-8", "replace")[:300]
            raise LocalUnavailable(f"download refused ({resp.status_code}): {body}")
        async for line in resp.aiter_lines():
            for ev in _progress_events(line):
                kind = str(ev.get("type") or "")
                if kind == "error":
                    raise LocalUnavailable(str(ev.get("message") or "download failed"))
                total, pulled = float(ev.get("total") or 0), float(ev.get("pulled") or 0)
                if on_progress and total > 0:
                    on_progress(min(1.0, pulled / total))
    if on_progress:
        on_progress(1.0)


async def configure_writer() -> None:
    """Ask Docker Model Runner to load the writing model with a context window big enough for evidence-heavy prompts.
    Takes effect the next time the model loads (the runner unloads it now if it is running)."""
    admin = runner_admin_url()
    if not admin or not settings.LOCAL_LLM_MODEL.strip():
        _schedule_warm()
        return
    try:
        await asyncio.wait_for(
            _client().post(f"{admin}/engines/_configure", json={"model": model_id(settings.LOCAL_LLM_MODEL), "context-size": int(settings.LOCAL_LLM_CONTEXT)}),
            timeout=15.0,
        )
    except Exception as exc:  # the default context still works for most prompts
        logger.warning("could not set the writing model's context size: %s", type(exc).__name__)
    _schedule_warm()


_warm_task: Optional[asyncio.Task] = None


def _schedule_warm() -> None:
    """Load the engines in the background (configuring unloads the writing model, and the first real question would pay for the load)."""
    global _warm_task
    if _warm_task is not None and not _warm_task.done():
        return
    try:
        _warm_task = asyncio.get_running_loop().create_task(warm())
    except RuntimeError:
        _warm_task = None


async def warm() -> None:
    """One tiny request to each on-device engine, so the first real question does not wait for the models to load. Never raises."""
    try:
        if settings.has_local_llm:
            await asyncio.wait_for(
                chat(model=settings.LOCAL_LLM_MODEL, messages=[{"role": "user", "content": "Reply with OK."}], temperature=0.0, max_tokens=4),
                timeout=float(settings.LOCAL_TIMEOUT_SECONDS),
            )
        if settings.has_local_embedding:
            await asyncio.wait_for(embed(["warm up"], model=settings.LOCAL_EMBEDDING_MODEL, task="query"), timeout=60.0)
    except Exception as exc:  # warming is an optimisation only
        logger.info("on-device engines could not be warmed: %s", type(exc).__name__)


async def prepare_speech(languages: Optional[list[str]] = None, wait_s: float = 0.0, on_progress: Any = None) -> bool:
    """Ask the speech service to load these languages (downloading once). With wait_s, wait until they are ready."""
    if not speech_url():
        return False
    langs = languages or SPEECH_LANGUAGES
    try:
        await asyncio.wait_for(_client().post(f"{speech_url()}/v1/prepare", json={"languages": langs}), timeout=10.0)
    except Exception:
        return False
    deadline = time.monotonic() + wait_s
    while True:
        try:
            resp = await asyncio.wait_for(_client().get(f"{speech_url()}/health"), timeout=5.0)
            ready = set((resp.json() or {}).get("ready") or [])
        except Exception:
            ready = set()
        if on_progress:
            on_progress(len(ready & set(langs)) / len(langs))
        if set(langs) <= ready:
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(2.0)


def ocr_available() -> bool:
    import shutil

    return shutil.which("tesseract") is not None


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
