"""
On-device engines behind the gateway (providers/local_ai.py + services/ai_gateway.py).

These run in every mode against a fake OpenAI-compatible runner (httpx.MockTransport), so they need no model:
- AI_MODE decides which engines may run (auto / cloud / local / demo).
- AI_MODE=local: every writing purpose answers from the on-device model, with the same schema validation.
- AI_MODE=auto: the on-device model is the automatic backup when every cloud model fails or is out of quota.
- Prompts that carry files go to on-device models only as their text-only alternative.
- Search vectors come from one engine at a time, are stamped with its id and fitted to the column width.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Optional

import httpx
import pytest
from pydantic import BaseModel, Field

from config import settings
from providers import local_ai
from services import ai_gateway as gw


class _Answer(BaseModel):
    found: bool
    answer: str = Field(description="One short sentence.")
    quotes: list[str] = Field(default_factory=list)


class _Inner(BaseModel):
    label: str


class _Outer(BaseModel):
    items: list[_Inner]
    note: Optional[str] = None


class FakeRunner:
    """Scripted OpenAI-compatible runner. `replies` are returned in order for chat calls."""

    def __init__(self, replies=None, *, down: bool = False, embed_dim: int = 768, speech: Optional[dict] = None, reply_fn=None):
        self.replies = list(replies or [])
        self.speech = speech
        self.reply_fn = reply_fn
        self.down = down
        self.embed_dim = embed_dim
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path.endswith("/audio/transcriptions"):
            body = {}
        else:
            body = json.loads(request.content or b"{}") if request.method == "POST" else {}
            self.requests.append({"path": request.url.path, "body": body})
        if request.url.path.endswith("/audio/transcriptions"):
            self.requests.append({"path": request.url.path, "body": {"multipart": request.content[:400].decode("latin-1")}})
            return httpx.Response(200, json=self.speech or {"text": "", "segments": []})
        if request.url.path.endswith("/chat/completions"):
            if callable(self.reply_fn):
                return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": self.reply_fn(body)}, "finish_reason": "stop"}]})
            reply = self.replies.pop(0) if self.replies else "{}"
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}]})
        if request.url.path.endswith("/embeddings"):
            data = []
            for i, text in enumerate(body["input"]):
                vec = [0.0] * self.embed_dim
                vec[len(text) % self.embed_dim] = 1.0
                vec[(i * 7) % self.embed_dim] += 0.5
                data.append({"index": i, "embedding": vec})
            return httpx.Response(200, json={"data": data})
        if request.url.path.endswith("/models/create"):
            lines = [
                '{&#34;type&#34;:&#34;progress&#34;,&#34;message&#34;:&#34;Downloaded 1 GB&#34;,&#34;total&#34;:4000,&#34;pulled&#34;:1000}',
                '{"type":"progress","message":"Downloaded 3 GB","total":4000,"pulled":3000}',
                '{"type":"success","message":"Model pulled successfully","total":4000,"pulled":4000}',
            ]
            return httpx.Response(200, content=("\n".join(lines) + "\n").encode())
        if request.url.path.endswith("/engines/_configure"):
            return httpx.Response(202)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "ai/test-model"}, {"id": "ai/test-embed:latest"}]})
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "ready": ["hi", "en"]})
        return httpx.Response(404, json={"error": "not found"})


@pytest.fixture
def runner(monkeypatch):
    """Point the on-device client at a FakeRunner; returns a factory so each test scripts its own replies."""
    monkeypatch.setattr(gw, "_cache_dir", lambda kind: None)
    gw.reset_state()
    local_ai.reset_state()
    gw._embed_cache_clear()

    def make(replies=None, **kw) -> FakeRunner:
        fake = FakeRunner(replies, **kw)
        client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        monkeypatch.setattr(local_ai, "_client", lambda: client)
        return fake

    yield make
    gw.reset_state()
    local_ai.reset_state()
    gw._embed_cache_clear()


def _local_only(monkeypatch, *, embed: bool = False):
    monkeypatch.setattr(settings, "AI_MODE", "local")
    monkeypatch.setattr(settings, "LOCAL_LLM_URL", "http://runner.test/engines/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "ai/test-model")
    monkeypatch.setattr(settings, "LOCAL_EMBEDDING_URL", "")
    monkeypatch.setattr(settings, "LOCAL_EMBEDDING_MODEL", "ai/test-embed" if embed else "")
    monkeypatch.setattr(settings, "LOCAL_TRANSLATE_MODEL", "")
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "")


# ─────────────────────────────────────────────────────────────────────────────
# Modes
# ─────────────────────────────────────────────────────────────────────────────


def test_ai_mode_decides_which_engines_run(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "k")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "k")
    monkeypatch.setattr(settings, "LOCAL_LLM_URL", "http://runner.test/engines/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "ai/test-model")
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")

    monkeypatch.setattr(settings, "AI_MODE", "auto")
    assert settings.has_gemini and settings.has_sarvam and settings.has_local_llm and settings.has_local_speech
    assert not settings.is_demo_mode and not settings.local_only
    chain = gw.model_chain("qa")
    assert chain[-1] == "local:ai/test-model" and len(chain) > 1, "cloud first, on-device last"

    monkeypatch.setattr(settings, "AI_MODE", "local")
    assert not settings.has_gemini and not settings.has_sarvam and settings.has_local_llm
    assert settings.local_only and gw.ai_live()
    assert gw.model_chain("qa") == ["local:ai/test-model"]
    assert settings.llm_provider_name == "local" and settings.speech_provider_name == "local"

    monkeypatch.setattr(settings, "AI_MODE", "cloud")
    assert settings.has_gemini and not settings.has_local_llm
    assert all(not m.startswith("local:") for m in gw.model_chain("qa"))

    monkeypatch.setattr(settings, "AI_MODE", "demo")
    assert settings.is_demo_mode and not gw.ai_live()


# ─────────────────────────────────────────────────────────────────────────────
# Writing purposes on the on-device model
# ─────────────────────────────────────────────────────────────────────────────


async def test_local_only_json_is_validated_and_schema_is_sent(monkeypatch, runner):
    _local_only(monkeypatch)
    fake = runner([json.dumps({"found": True, "answer": "The next hearing is on 22 Dec 2026.", "quotes": ["22 Dec 2026"]})])
    res = await gw.generate_json("qa", prompt="When is the next hearing?", schema=_Answer, system="Answer from the records.")
    assert res.ok and res.data.found and "22 Dec" in res.data.answer
    assert res.model == "local:ai/test-model" and not res.fallback_used and not res.degraded
    body = fake.requests[-1]["body"]
    assert body["model"] == "ai/test-model"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["properties"]["answer"]["description"] == "One short sentence."
    assert body["messages"][0]["role"] == "system" and "JSON Schema" in body["messages"][0]["content"]
    assert body["temperature"] == gw.PURPOSE_TEMPERATURE["qa"]


async def test_invalid_json_gets_one_repair_retry(monkeypatch, runner):
    _local_only(monkeypatch)
    fake = runner(["not json at all", json.dumps({"found": False, "answer": "Not found in the records."})])
    res = await gw.generate_json("qa", prompt="What is the client's blood group?", schema=_Answer)
    assert res.ok and res.data.found is False
    assert len(fake.requests) == 2
    assert "FAILED VALIDATION" in fake.requests[1]["body"]["messages"][-1]["content"]


async def test_text_generation_strips_reasoning_blocks(monkeypatch, runner):
    _local_only(monkeypatch)
    runner(["<think>planning the reply</think>\nनमस्ते, आपकी अगली सुनवाई 22 दिसंबर को है।"])
    res = await gw.generate_text("client_update", prompt="Write a one-line update in Hindi.")
    assert res.ok and res.data.startswith("नमस्ते") and "<think>" not in res.data


async def test_runner_down_fails_cleanly_and_cools_down(monkeypatch, runner):
    _local_only(monkeypatch)
    runner(down=True)
    res = await gw.generate_text("summary", prompt="Summarise.", mock=lambda: "sample")
    assert not res.ok and "cannot reach" in (res.error or "")
    assert local_ai.is_down(local_ai.llm_url())


async def test_media_prompt_uses_the_text_alternative(monkeypatch, runner):
    _local_only(monkeypatch)
    pdf_part = SimpleNamespace(inline_data=SimpleNamespace(data=b"%PDF-1.7 ...", mime_type="application/pdf"), text=None)

    runner([])
    res = await gw.generate_text("extract", prompt=[pdf_part, "Read this file."])
    assert not res.ok and "cannot read application/pdf" in (res.error or "")

    fake = runner(["affidavit"])
    res = await gw.generate_text("template", prompt=[pdf_part, "What kind of document?"], local_prompt=["DOCUMENT TEXT:\nAFFIDAVIT", "What kind of document?"])
    assert res.ok and res.data == "affidavit"
    assert "AFFIDAVIT" in fake.requests[-1]["body"]["messages"][-1]["content"]


async def test_auto_mode_falls_back_to_local_when_the_cloud_is_out_of_quota(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "AI_MODE", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "model-a")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "model-a")

    calls = []

    async def generate_content(*, model, contents, config):
        calls.append(model)
        raise RuntimeError("429 RESOURCE_EXHAUSTED {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'retryDelay': '3600s'}")

    monkeypatch.setattr(gw, "_get_client", lambda: SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))))
    runner(["Hearing adjourned to 22 Dec 2026."])
    res = await gw.generate_text("summary", prompt="Summarise the hearing.")
    assert res.ok and res.model == "local:ai/test-model" and res.fallback_used
    assert calls == ["model-a"]

    # the cloud model is now marked out of quota: the next call goes straight to the on-device model
    runner(["Second answer."])
    res = await gw.generate_text("summary", prompt="Summarise again.")
    assert res.ok and res.data == "Second answer." and calls == ["model-a"]


def test_nested_schemas_are_inlined_for_the_runner():
    js = local_ai.json_schema_for(_Outer)
    dumped = json.dumps(js)
    assert "$ref" not in dumped and "$defs" not in dumped and '"title"' not in dumped
    assert js["properties"]["items"]["items"]["properties"]["label"]["type"] == "string"


# ─────────────────────────────────────────────────────────────────────────────
# Search vectors
# ─────────────────────────────────────────────────────────────────────────────


async def test_local_embeddings_are_stamped_fitted_and_prefixed(monkeypatch, runner):
    _local_only(monkeypatch, embed=True)
    monkeypatch.setattr(settings, "LOCAL_EMBEDDING_MODEL", "ai/embeddinggemma")
    fake = runner(embed_dim=1024)
    assert gw.embedding_backend() == "local" and gw.embeddings_live()
    assert gw.current_embedding_model() == f"local:ai/embeddinggemma@{settings.EMBEDDING_DIMENSION}"
    vecs, live = await gw.embed_texts(["Boundary wall built 3 feet inside the plot."])
    assert live and len(vecs[0]) == settings.EMBEDDING_DIMENSION
    assert abs(sum(v * v for v in vecs[0]) - 1.0) < 1e-6
    qvec, qlive = await gw.embed_query("दीवार के बारे में क्लाइंट ने क्या कहा?")
    assert qlive and len(qvec) == settings.EMBEDDING_DIMENSION
    sent = [r["body"]["input"][0] for r in fake.requests if r["path"].endswith("/embeddings")]
    assert sent[0].startswith("title: none | text: ") and sent[1].startswith("task: search result | query: ")


async def test_cloud_vectors_stay_when_asked(monkeypatch, runner):
    _local_only(monkeypatch, embed=True)
    monkeypatch.setattr(settings, "AI_MODE", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "cloud")
    assert gw.embedding_backend() == "gemini"
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "auto")
    assert gw.embedding_backend() == "local", "auto prefers on-device vectors: no quota, so the index never goes stale"


async def test_failed_local_embedding_reports_not_live(monkeypatch, runner):
    _local_only(monkeypatch, embed=True)
    runner(down=True)
    vecs, live = await gw.embed_texts(["anything"])
    assert not live and len(vecs) == 1, "a stand-in vector is returned but marked not live, so it is never stored"


async def test_status_reports_without_raising(monkeypatch, runner):
    _local_only(monkeypatch, embed=True)
    runner()
    st = await local_ai.status()
    assert st["mode"] == "local" and st["writing"]["reachable"] and st["writing"]["ready"]
    assert st["search"]["ready"]


# ─────────────────────────────────────────────────────────────────────────────
# Speech on this computer, and the dedicated translator
# ─────────────────────────────────────────────────────────────────────────────


def _wav(seconds: float = 2.0) -> bytes:
    import io as _io
    import math as _math
    import struct as _struct
    import wave as _wave

    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        frames = b"".join(_struct.pack("<h", int(8000 * _math.sin(i / 8.0))) for i in range(int(16000 * seconds)))
        w.writeframes(frames)
    return buf.getvalue()


def _english_reply(body: dict) -> str:
    system = body["messages"][0]["content"] if body["messages"][0]["role"] == "system" else ""
    if "Translate the text below to English" in system:
        return "The next hearing is on 22 December 2026."
    if "Translate the text below to Telugu" in system:
        return "తదుపరి విచారణ 22 డిసెంబర్ 2026న ఉంది."
    return "My neighbour built a wall three feet inside my land. The next hearing is on the twenty-second."


async def test_local_speech_keeps_timing_and_adds_english(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    from providers import speech as S

    fake = runner(
        speech={
            "text": "मेरे पड़ोसी ने दीवार बना दी है अगली सुनवाई बाईस दिसंबर को है",
            "language": "hi",
            "duration": 9.5,
            "segments": [
                {"id": 0, "start": 0.0, "end": 4.2, "text": "मेरे पड़ोसी ने दीवार बना दी है"},
                {"id": 1, "start": 4.6, "end": 9.5, "text": "अगली सुनवाई बाईस दिसंबर को है"},
            ],
        },
        reply_fn=_english_reply,
    )
    provider = S.get_speech_provider()
    assert provider.provider_name == "local"
    res = await provider.transcribe_audio(_wav(), language_hint="hi", filename="clip.wav")
    assert res.error_kind is None and res.provider == "local"
    assert [s.start_time for s in res.segments] == [0.0, 4.6] and res.segments[-1].end_time == 9.5
    assert res.segments[0].original_text.startswith("मेरे") and res.segments[0].language_code == "hi"
    english = " ".join(s.translated_text for s in res.segments)
    assert "wall" in english and "hearing" in english
    sent = [r for r in fake.requests if r["path"].endswith("/audio/transcriptions")]
    assert sent and 'name="language"' in sent[0]["body"]["multipart"]


async def test_english_speech_on_a_hindi_case_comes_back_as_english(monkeypatch, runner):
    """The case's language is only a hint: the speech service heard English and used its English model."""
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    from providers import speech as S

    said = "What's the real status with the case, and what's the real issue here?"
    fake = runner(speech={"text": said, "language": "en", "detected_language": "en", "segments": [{"start": 0.0, "end": 4.1, "text": said}]})
    res = await S.get_speech_provider().transcribe_audio(_wav(), language_hint="hi", filename="clip.wav")
    assert res.segments and res.segments[0].original_text == said
    assert res.segments[0].language_code == "en" and res.segments[0].translated_text == said
    assert not [r for r in fake.requests if r["path"].endswith("/chat/completions")]  # nothing to translate


async def test_local_speech_drops_silence_hallucinations(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    from providers import speech as S

    runner(speech={"text": "धन्यवाद", "language": "hi", "segments": [{"start": 0.0, "end": 2.0, "text": "धन्यवाद", "no_speech_prob": 0.92, "avg_logprob": -1.6}]})
    res = await S.get_speech_provider().transcribe_audio(_wav(), language_hint="hi")
    assert all(not s.original_text for s in res.segments)


async def test_local_speech_down_says_unavailable(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    from providers import speech as S

    runner(down=True)
    res = await S.get_speech_provider().transcribe_audio(_wav(), language_hint="hi")
    assert res.error_kind == "unavailable"


async def test_sarvam_out_of_credit_falls_back_to_this_computer(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "AI_MODE", "auto")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "fake")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    from providers import speech as S

    monkeypatch.setattr(S, "_sarvam_account_blocked", lambda: True)
    runner(speech={"text": "Next hearing is on 22 December.", "language": "en", "segments": [{"start": 0.0, "end": 3.0, "text": "Next hearing is on 22 December."}]})
    provider = S.get_speech_provider()
    assert provider.provider_name == "sarvam"
    res = await provider.transcribe_audio(_wav(), language_hint="en")
    assert res.provider == "local" and res.segments[0].original_text.startswith("Next hearing")
    assert S.MSG_BACKUP_USED in res.warnings


async def test_dedicated_translator_goes_through_english_between_indian_languages(monkeypatch, runner):
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_TRANSLATE_MODEL", "ai/test-translate")
    from services import translation as T

    fake = runner(reply_fn=_english_reply)
    out = await T.translate_text("पुढची सुनावणी 22 डिसेंबर 2026 रोजी आहे.", "te", source_language="mr", use_cache=False)
    assert out.engine == "local:ai/test-translate", out.engine
    assert "22" in out.text and any("\u0c00" <= ch <= "\u0c7f" for ch in out.text)
    systems = [r["body"]["messages"][0]["content"] for r in fake.requests if r["path"].endswith("/chat/completions")]
    assert systems == ["Translate the text below to English.", "Translate the text below to Telugu."]


def test_ocr_tidy_removes_trailing_zero_width_joiners():
    from services import local_ocr

    raw = "நான்\u200c முருகன்\u200c, சென்னை\nஎண்\u200c 77/1.\u200c"
    assert local_ocr.tidy(raw) == "நான் முருகன், சென்னை\nஎண் 77/1."
    assert local_ocr.tidy("क्\u200cष") == "क्\u200cष", "a joiner inside a word is meaningful and stays"


# ─────────────────────────── installation check and one-time set-up ───────────────────────────


async def test_probe_records_what_is_installed_and_auto_mode_only_uses_installed_engines(runner, monkeypatch):
    from config import LOCAL_READY

    runner()
    _local_only(monkeypatch, embed=True)
    monkeypatch.setattr(settings, "LOCAL_SPEECH_URL", "http://speech.test")
    for key in ("writer", "search", "speech"):
        monkeypatch.setitem(LOCAL_READY, key, None)

    found = await local_ai.probe()
    assert found["runner_reachable"] and found["manageable"]
    assert (found["writer"], found["search"], found["speech"]) == (True, True, True)  # "ai/test-embed:latest" counts

    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "ai/not-downloaded")
    found = await local_ai.probe()
    assert found["writer"] is False
    monkeypatch.setattr(settings, "AI_MODE", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "")
    # Not installed: a fresh workspace without keys opens in Demo Mode, not half on this computer.
    assert not settings.has_local_llm and not settings.has_local_speech and settings.is_demo_mode
    # Chosen explicitly: always on, so a stopped runner shows as unavailable rather than as sample content.
    monkeypatch.setattr(settings, "AI_MODE", "local")
    assert settings.has_local_llm and not settings.is_demo_mode


async def test_probe_without_a_runner_marks_nothing_installed(runner, monkeypatch):
    from config import LOCAL_READY

    runner(down=True)
    _local_only(monkeypatch, embed=True)
    for key in ("writer", "search", "speech"):
        monkeypatch.setitem(LOCAL_READY, key, None)
    found = await local_ai.probe()
    assert found == {**found, "runner_reachable": False, "manageable": False, "writer": False, "search": False}


async def test_download_reports_progress_and_configures_the_context(runner, monkeypatch):
    fake = runner()
    _local_only(monkeypatch)
    seen: list[float] = []
    await local_ai.pull("hf.co/Org/Model-GGUF:Q4_K_M", seen.append)
    assert seen == [0.25, 0.75, 1.0, 1.0]
    created = [r for r in fake.requests if r["path"].endswith("/models/create")]
    assert created[0]["body"] == {"from": "hf.co/org/model-gguf:q4_k_m"}  # the runner stores lower-case names

    monkeypatch.setattr(settings, "LOCAL_LLM_CONTEXT", 16384)
    await local_ai.configure_writer()
    conf = [r for r in fake.requests if r["path"].endswith("/engines/_configure")]
    assert conf[-1]["body"] == {"model": "ai/test-model", "context-size": 16384}


async def test_other_runners_cannot_be_set_up_from_the_app(runner, monkeypatch):
    runner()
    _local_only(monkeypatch)
    monkeypatch.setattr(settings, "LOCAL_LLM_URL", "http://ollama.test:11434/v1")
    assert local_ai.runner_admin_url() is None
    with pytest.raises(local_ai.LocalUnavailable):
        await local_ai.pull("gemma3")


def test_installed_models_are_recognised_whatever_the_runner_calls_them():
    """Docker Model Runner pulls 'hf.co/...' but lists it as 'huggingface.co/...' (and adds ':latest' to untagged
    models); a downloaded engine must still count as installed."""
    listed = [
        "huggingface.co/unsloth/gemma-4-e4b-it-gguf:q4_k_m",
        "huggingface.co/ggml-org/embeddinggemma-300m-gguf:latest",
    ]
    assert local_ai._have(listed, "hf.co/unsloth/gemma-4-e4b-it-gguf:q4_k_m") is True
    assert local_ai._have(listed, "hf.co/ggml-org/embeddinggemma-300m-gguf") is True
    assert local_ai._have(listed, "local:hf.co/ggml-org/EmbeddingGemma-300m-GGUF") is True
    assert local_ai._have(["docker.io/ai/gemma3:latest"], "ai/gemma3") is True
    assert local_ai._have(listed, "hf.co/someone/other-model") is False
    assert local_ai._have(None, "ai/gemma3") is None
