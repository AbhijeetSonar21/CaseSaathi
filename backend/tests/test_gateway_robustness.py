"""Gemini gateway robustness with a scripted fake client: overload, hangs, repair, breaker, quota, fallbacks.

No network. The fake client replaces the gateway's client, so the tests also hold in Demo Mode.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from config import settings
from services import ai_gateway as gw


# Recorded from a real free-tier response (per-minute). The per-day string has the same shape; its quota id, limit and
# retry delay are the ones the provider reported when the daily budget of gemini-3.5-flash-lite ran out.
QUOTA_MINUTE = (
    "ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your plan and "
    "billing details. For more information on this error, head to: https://aistudio.google.com/docs/rate-limits. To monitor your current "
    "usage, head to: https://ai.dev/rate-limit. \\n* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
    "limit: 15, model: gemini-3.5-flash-lite, description: Generate content requests per minute limit exceeded on Free Tier. See "
    "https://aistudio.google.com/docs/rate-limits.\\nPlease retry in 2.081720664s.', 'status': 'RESOURCE_EXHAUSTED', 'details': "
    "[{'@type': 'type.googleapis.com/google.rpc.Help', 'links': [{'description': 'Learn more about Gemini API quotas', 'url': "
    "'https://aistudio.google.com/docs/rate-limits'}]}, {'@type': 'type.googleapis.com/google.rpc.QuotaFailure', 'violations': "
    "[{'description': 'Generate content requests per minute limit exceeded on Free Tier. See https://aistudio.google.com/docs/rate-limits.', "
    "'quotaMetric': 'generativelanguage.googleapis.com/generate_content_free_tier_requests', 'quotaId': "
    "'GenerateRequestsPerMinutePerProjectPerModel-FreeTier', 'quotaDimensions': {'location': 'global', 'model': 'gemini-3.5-flash-lite'}, "
    "'quotaValue': '15'}]}, {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '2s'}]}}"
)
QUOTA_DAY = (
    QUOTA_MINUTE.replace("limit: 15", "limit: 500").replace("requests per minute limit", "requests per day limit")
    .replace("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    .replace("'quotaValue': '15'", "'quotaValue': '500'").replace("'retryDelay': '2s'", "'retryDelay': '37000s'")
    .replace("Please retry in 2.081720664s.", "Please retry in 37000.5s.")
)


class Out(BaseModel):
    value: str


class FakeModels:
    def __init__(self, script: dict[str, list]):
        self.script = script  # model -> list of behaviours, consumed in order, last one repeats
        self.calls: list[str] = []
        self.embed_calls: list[int] = []

    def _next(self, model: str):
        beh = self.script.get(model, ["ok"])
        return beh.pop(0) if len(beh) > 1 else beh[0]

    async def generate_content(self, *, model, contents, config):
        self.calls.append(model)
        b = self._next(model)
        if b == "503":
            raise RuntimeError("503 UNAVAILABLE: model is overloaded")
        if b == "429":
            raise RuntimeError("429 RESOURCE_EXHAUSTED: quota")
        if b == "429-day":
            raise RuntimeError(QUOTA_DAY)
        if b == "429-minute":
            raise RuntimeError(QUOTA_MINUTE)
        if b == "400":
            raise RuntimeError("400 INVALID_ARGUMENT: bad schema")
        if b == "hang":
            await asyncio.sleep(120)
        if b == "garbage":
            return SimpleNamespace(text="this is not json", parsed=None)
        if b == "empty":
            return SimpleNamespace(text="", parsed=None)
        return SimpleNamespace(text='{"value": "fine"}', parsed=None)

    async def embed_content(self, *, model, contents, config):
        n = len(contents) if isinstance(contents, list) else 1
        self.embed_calls.append(n)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.3] * settings.EMBEDDING_DIMENSION) for _ in range(n)])


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "model-a")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "model-b,model-c")
    monkeypatch.setattr(settings, "GEMINI_TIMEOUT_SECONDS", 6.0)
    monkeypatch.setattr(gw, "_cache_dir", lambda kind: None)  # no disk caches: every call must reach the fake client
    gw.reset_state()
    gw._embed_cache_clear()
    gw._embed_limiter_reset()

    def make(script):
        models = FakeModels(script)
        client = SimpleNamespace(aio=SimpleNamespace(models=models))
        monkeypatch.setattr(gw, "_get_client", lambda: client)
        return models

    yield make
    gw.reset_state()


async def _run(**kw):
    return await gw.generate_json("qa", prompt="hi", schema=Out, **kw)


async def test_overloaded_primary_falls_back_to_the_next_model(fake):
    m = fake({"model-a": ["503"], "model-b": ["ok"]})
    t0 = time.perf_counter()
    res = await _run()
    assert res.ok and res.data.value == "fine"
    assert res.model == "model-b" and res.fallback_used
    assert m.calls[:2] == ["model-a", "model-b"]
    assert time.perf_counter() - t0 < 3


async def test_hanging_model_is_bounded_and_does_not_block_the_request(fake):
    m = fake({"model-a": ["hang"], "model-b": ["ok"]})
    t0 = time.perf_counter()
    res = await _run(timeout_s=3, deadline_s=14)
    took = time.perf_counter() - t0
    assert res.ok and res.model == "model-b"
    assert took < 8, f"hang was not bounded: {took:.1f}s"


async def test_a_hanging_model_leaves_time_for_the_next_one_on_quick_steps(fake, monkeypatch):
    """Seen in cloud mode (9 Dec): the question rewrite waited 12.3 s on one overloaded model and the 14 s budget had no
    room left for the next, so the rewrite was lost. Quick steps give each attempt at most half of what is left."""
    monkeypatch.setattr(settings, "GEMINI_TIMEOUT_SECONDS", 60.0)
    m = fake({"model-a": ["hang"], "model-b": ["ok"]})
    t0 = time.perf_counter()
    res = await gw.generate_json("query_rewrite", prompt="hi", schema=Out, deadline_s=14)
    took = time.perf_counter() - t0
    assert res.ok and res.model == "model-b", res.error
    assert m.calls[:2] == ["model-a", "model-b"]
    assert took < 9, f"{took:.1f}s"


async def test_every_model_failing_returns_not_ok_within_the_deadline(fake):
    fake({"model-a": ["503"], "model-b": ["hang"], "model-c": ["429"]})
    t0 = time.perf_counter()
    res = await _run(timeout_s=3, deadline_s=10)
    assert not res.ok and res.data is None
    assert time.perf_counter() - t0 < 14


async def test_mock_on_failure_is_marked_degraded(fake):
    fake({"model-a": ["503"], "model-b": ["503"], "model-c": ["503"]})
    res = await _run(mock=lambda: Out(value="extractive"), mock_on_failure=True, timeout_s=3, deadline_s=10)
    assert res.ok and res.degraded and res.model == "mock" and res.data.value == "extractive"


async def test_live_failure_without_opt_in_never_returns_canned_content(fake):
    fake({"model-a": ["503"], "model-b": ["503"], "model-c": ["503"]})
    res = await _run(mock=lambda: Out(value="canned demo content"), timeout_s=3, deadline_s=10)
    assert not res.ok and res.data is None


async def test_circuit_breaker_skips_a_failing_model_on_the_next_call(fake):
    m = fake({"model-a": ["503"], "model-b": ["ok"]})
    await _run()
    m.calls.clear()
    res = await _run()
    assert res.ok
    assert "model-a" not in m.calls, f"cooling-down model was called again: {m.calls}"


async def test_invalid_json_gets_one_corrective_retry_on_the_same_model(fake):
    m = fake({"model-a": ["garbage", "ok"]})
    res = await _run()
    assert res.ok and res.model == "model-a"
    assert m.calls == ["model-a", "model-a"]


async def test_demo_mode_never_touches_the_network(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(gw, "_get_client", lambda: (_ for _ in ()).throw(AssertionError("client used in Demo Mode")))
    res = await gw.generate_json("qa", prompt="x", schema=Out, mock=lambda: Out(value="demo"))
    assert res.ok and res.model == "mock" and res.data.value == "demo"
    vecs, live = await gw.embed_texts(["hello", "world"])
    assert not live and len(vecs) == 2 and len(vecs[0]) == settings.EMBEDDING_DIMENSION


@pytest.mark.new_api
async def test_latency_sensitive_purposes_prefer_the_fastest_model(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")  # the chain only lists engines that may be called
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite")
    assert gw.model_chain("query_rewrite")[0] == "gemini-3.1-flash-lite"
    assert gw.model_chain("grade")[0] == "gemini-3.1-flash-lite"
    assert gw.model_chain("summary")[0] == "gemini-3.5-flash-lite"
    assert gw.model_chain()[0] == "gemini-3.5-flash-lite"  # default order unchanged


@pytest.mark.new_api
async def test_embedding_free_tier_is_rate_limited_and_cached(fake, monkeypatch):
    m = fake({})
    monkeypatch.setattr(gw, "EMBED_LIMIT_PER_WINDOW", 6)
    monkeypatch.setattr(gw, "EMBED_WINDOW_S", 1.0)
    gw._embed_limiter_reset()
    gw._embed_cache_clear()
    texts = [f"passage number {i}" for i in range(14)]
    t0 = time.perf_counter()
    vecs, live = await gw.embed_texts(texts)
    took = time.perf_counter() - t0
    assert live and len(vecs) == 14
    assert took >= 1.5, f"14 texts at 6 per second must take >= 2 windows, took {took:.2f}s"
    assert abs(sum(v * v for v in vecs[0]) - 1.0) < 1e-6  # unit length
    calls_before = sum(m.embed_calls)
    vecs2, live2 = await gw.embed_texts(texts)  # all cached: no new calls, no waiting
    assert live2 and sum(m.embed_calls) == calls_before
    assert vecs2 == vecs


@pytest.mark.new_api
async def test_answers_stay_available_when_every_model_is_down(ctx, fake, monkeypatch):
    """The Q&A endpoint answers from the records (extractively, marked degraded) instead of hanging or failing."""
    fake({"model-a": ["hang"], "model-b": ["503"], "model-c": ["429"]})
    monkeypatch.setattr(gw, "PURPOSE_TIMEOUT_S", {**gw.PURPOSE_TIMEOUT_S, "qa": 3, "query_rewrite": 3, "grade": 3, "verify": 3})
    t0 = time.perf_counter()
    res, _ = await ctx.ask("patil", "What is the FIR number and which police station registered it?")
    took = time.perf_counter() - t0
    assert took < 25, f"took {took:.1f}s"
    assert res["found_in_records"] and "234/2021" in res["answer"]
    assert res.get("degraded") is True
    assert res["citations"]


def _unanswerable_items():
    from tests.gold import GOLD, HANDOVER_GOLD
    return [pytest.param(g, id=g["id"]) for g in GOLD + HANDOVER_GOLD
            if g.get("answerable") is False and not g.get("decline") and g.get("lang") == "en"]


@pytest.mark.new_api
@pytest.mark.parametrize("item", _unanswerable_items())
async def test_unanswerable_question_stays_not_found_when_every_model_is_down(ctx, fake, monkeypatch, item):
    """With the grader unreachable, the strict checks still apply: a question the records cannot answer is never answered
    from a stray handover or client-update line."""
    models = fake({"model-a": ["503"], "model-b": ["503"], "model-c": ["429"]})

    async def embeddings_down(*, model, contents, config):
        raise RuntimeError("503 UNAVAILABLE: model is overloaded")

    monkeypatch.setattr(models, "embed_content", embeddings_down)
    monkeypatch.setattr(gw, "PURPOSE_TIMEOUT_S", {**gw.PURPOSE_TIMEOUT_S, "qa": 3, "query_rewrite": 3, "grade": 3, "verify": 3})
    res, _ = await ctx.ask(item["case"], item["q"], user=item.get("user", "sharma"), scope=item.get("scope", "case"), history=item.get("history"))
    assert res["found_in_records"] is False, res["answer"]
    assert res["answer"] == "Not found in the records. Confirm with the client."


# ───────────────────────── quota handling ─────────────────────────

def test_a_daily_quota_error_is_read_as_exhausted_until_the_retry_delay():
    q = gw.parse_quota_error(QUOTA_DAY)
    assert q is not None and q.kind == "day"
    assert q.quota_id == "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    assert q.retry_after_s == 37000.0


def test_a_per_minute_quota_error_is_a_short_cooldown():
    q = gw.parse_quota_error(QUOTA_MINUTE)
    assert q is not None and q.kind == "minute"
    assert q.quota_id == "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
    assert 2.0 <= q.retry_after_s <= 5.0


def test_a_daily_cooldown_is_capped_at_24_hours_and_defaults_to_the_next_reset():
    huge = QUOTA_DAY.replace("37000s", "900000s")
    assert gw.parse_quota_error(huge).retry_after_s == gw.DAILY_QUOTA_CAP_S
    no_delay = QUOTA_DAY.replace("'retryDelay': '37000s'", "'x': 1").replace("Please retry in 37000.5s.", "")
    q = gw.parse_quota_error(no_delay)
    assert q.kind == "day" and 60 <= q.retry_after_s <= gw.DAILY_QUOTA_CAP_S


def test_a_quota_error_without_details_cools_down_for_thirty_seconds():
    q = gw.parse_quota_error("429 RESOURCE_EXHAUSTED: quota")
    assert q is not None and q.kind == "other" and q.retry_after_s == gw.MINUTE_QUOTA_DEFAULT_S


def test_other_errors_are_not_quota_errors():
    assert gw.parse_quota_error("503 UNAVAILABLE: model is overloaded") is None
    assert gw.parse_quota_error(RuntimeError("404 NOT_FOUND")) is None


@pytest.mark.parametrize("purpose", ["qa", "grade", "query_rewrite", "draft"])
async def test_a_model_out_of_daily_quota_is_skipped_instantly_for_every_purpose(fake, purpose):
    m = fake({"model-a": ["429-day"], "model-b": ["ok"], "model-c": ["ok"]})
    first = await gw.generate_json(purpose, prompt="hi", schema=Out)
    assert first.ok and first.model == "model-b" and m.calls == ["model-a", "model-b"]
    m.calls.clear()
    for p in ("qa", "grade", "draft", "summary"):
        r = await gw.generate_json(p, prompt="again", schema=Out)
        assert r.ok and r.model != "model-a"
    assert "model-a" not in m.calls, "an exhausted model must not be called again"


async def test_a_rate_limited_model_does_not_cool_down_the_others(fake):
    m = fake({"model-a": ["429-minute"], "model-b": ["ok"], "model-c": ["ok"]})
    t0 = time.perf_counter()
    r = await _run()
    assert r.ok and r.model == "model-b"
    assert time.perf_counter() - t0 < 1.0, "no pause between models on a quota error"
    assert gw._cooldown_until.get("model-b", 0) == 0 and gw._cooldown_until.get("model-a", 0) == 0  # quota is tracked separately
    assert gw.quota_exhausted("model-a") and not gw.quota_exhausted("model-b")


async def test_every_model_out_of_quota_fails_fast_without_calling_anything(fake):
    m = fake({"model-a": ["429-day"], "model-b": ["429-day"], "model-c": ["429-day"]})
    first = await _run()
    assert not first.ok and m.calls == ["model-a", "model-b", "model-c"]
    m.calls.clear()
    t0 = time.perf_counter()
    again = await _run()
    assert not again.ok and m.calls == [] and time.perf_counter() - t0 < 0.5
    assert "out of quota" in (again.error or "")


async def test_an_exhausted_model_is_tried_again_once_its_time_is_over(fake):
    m = fake({"model-a": ["429-minute", "ok"], "model-b": ["ok"], "model-c": ["ok"]})
    assert (await _run()).model == "model-b"
    gw._quota_until["model-a"] = time.monotonic() - 1  # the retry delay has passed
    m.calls.clear()
    assert (await _run()).model == "model-a"


async def test_embedding_quota_exhaustion_falls_back_to_keywords_and_stops_calling(fake, monkeypatch):
    m = fake({})

    async def boom(*, model, contents, config):
        m.embed_calls.append(1)
        raise RuntimeError(QUOTA_DAY)

    monkeypatch.setattr(m, "embed_content", boom)
    vecs, live = await gw.embed_texts(["quota probe one"])
    assert live is False and len(vecs) == 1
    calls = len(m.embed_calls)
    vecs, live = await gw.embed_texts(["quota probe two"])
    assert live is False and len(m.embed_calls) == calls, "no further embedding calls while the quota is exhausted"
