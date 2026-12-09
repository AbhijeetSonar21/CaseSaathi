"""
Speech providers: request fields, error classification, cooldown and failover. No network: Sarvam is replaced
by an httpx MockTransport and the shared Gemini gateway by a fake, so every case is deterministic.
"""

from __future__ import annotations

import json
import re
import struct
import time

import httpx
import pytest

from providers import speech
from providers.speech import (
    MSG_BACKUP_USED,
    MSG_BUSY,
    MSG_REQUEST_REJECTED,
    GeminiSpeechProvider,
    SarvamSpeechProvider,
)
from services import ai_gateway

LONG_MR = "माझ्या प्लॉटच्या सीमेची भिंत पाडून शेजाऱ्याने बांधकाम सुरू केले आहे"
LONG_EN = "my neighbour demolished the boundary wall of my plot and started construction"


def wav(seconds: float = 2.0) -> bytes:
    n = int(seconds * 16000)
    return speech._wrap_pcm_as_wav(struct.pack(f"<{n}h", *[(i * 37) % 4000 - 2000 for i in range(n)]))


def form_fields(request: httpx.Request) -> dict:
    """Fields of a multipart request. The file part is returned as {'filename', 'content_type'}."""
    boundary = request.headers["content-type"].split("boundary=")[1].encode()
    out: dict = {}
    for part in request.content.split(b"--" + boundary):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, body = part.partition(b"\r\n\r\n")
        name = re.search(rb'name="([^"]+)"', head).group(1).decode()
        fn = re.search(rb'filename="([^"]*)"', head)
        if fn:
            ct = re.search(rb"Content-Type: ([^\r\n]+)", head, re.IGNORECASE)
            out[name] = {"filename": fn.group(1).decode(), "content_type": ct.group(1).decode() if ct else None}
        else:
            out[name] = body.decode("utf-8")
    return out


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.setattr(speech, "_sarvam_failures", 0)
    monkeypatch.setattr(speech, "_sarvam_cooldown_until", 0.0)
    monkeypatch.setattr(speech.settings, "SARVAM_STT_MODEL", "saaras:v4")
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "")  # no backup unless a test adds one


class FakeSarvam:
    """Routes by `mode`; records every request."""

    def __init__(self, monkeypatch, handler):
        self.requests: list[httpx.Request] = []
        self.handler = handler

        def routed(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request, form_fields(request))

        monkeypatch.setattr(
            speech,
            "_get_sarvam_client",
            lambda use_env, force_ipv4: httpx.AsyncClient(transport=httpx.MockTransport(routed)),
        )

    @property
    def fields(self) -> list[dict]:
        return [form_fields(r) for r in self.requests]


def ok(transcript: str, code: str = "mr-IN", prob: float = 0.9) -> httpx.Response:
    return httpx.Response(200, json={"transcript": transcript, "language_code": code, "language_probability": prob})


def provider() -> SarvamSpeechProvider:
    return SarvamSpeechProvider(api_key="test-key")


class FakeGateway:
    def __init__(self, monkeypatch, output=None, ok_=True):
        self.calls: list[dict] = []
        self.output, self.ok = output, ok_

        async def generate_json(purpose, **kw):
            self.calls.append({"purpose": purpose, **kw})
            if not self.ok:
                return ai_gateway.LLMResult(ok=False, error="overloaded")
            return ai_gateway.LLMResult(ok=True, data=self.output, model="fake")

        monkeypatch.setattr(ai_gateway, "generate_json", generate_json)


# ───────────────────────────── Sarvam: what we send ─────────────────────────────


async def test_request_uses_the_documented_fields(monkeypatch):
    fake = FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR if f["mode"] == "codemix" else LONG_EN))
    res = await provider().transcribe_audio(wav(), language_hint="mr", filename="clip.wav")
    assert res.error_kind is None
    modes = sorted(f["mode"] for f in fake.fields)
    assert modes == ["codemix", "translate"]
    for f in fake.fields:
        assert f["model"] == "saaras:v4"
        assert f["language_code"] == "mr-IN"  # the real code, never a stand-in
        assert f["file"] == {"filename": "clip.wav", "content_type": "audio/wav"}
        terms = json.loads(f["keyterms"])  # a JSON array, as documented
        assert isinstance(terms, list) and 0 < len(terms) <= 50
        assert all(isinstance(t, str) and 0 < len(t) <= 64 for t in terms)
    assert all(r.headers["api-subscription-key"] == "test-key" for r in fake.requests)


async def test_unknown_language_is_sent_as_unknown(monkeypatch):
    fake = FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR))
    await provider().transcribe_audio(wav())
    assert {f["language_code"] for f in fake.fields} == {"unknown"}


async def test_english_hint_makes_a_single_call(monkeypatch):
    fake = FakeSarvam(monkeypatch, lambda req, f: ok(LONG_EN, "en-IN"))
    res = await provider().transcribe_audio(wav(), language_hint="en")
    assert [f["mode"] for f in fake.fields] == ["codemix"]
    assert fake.fields[0]["language_code"] == "en-IN"
    seg = res.segments[0]
    assert seg.language == "EN" and seg.language_code == "en" and seg.translated_text == LONG_EN


@pytest.mark.parametrize(
    "filename, head, content_type",
    [("memo.webm", b"\x1aE\xdf\xa3" + b"\x00" * 300, "audio/webm"), ("memo.m4a", b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 300, "audio/mp4"), ("memo.mp3", b"ID3\x03" + b"\x00" * 300, "audio/mpeg")],
)
async def test_the_right_mime_type_is_sent_for_each_container(monkeypatch, filename, head, content_type):
    fake = FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR))
    await provider().transcribe_audio(head, language_hint="mr", filename=filename)
    assert fake.fields[0]["file"]["content_type"] == content_type


def test_keyterms_are_limited_and_only_for_the_supported_model(monkeypatch):
    p = provider()
    monkeypatch.setattr(p, "keyterms", ["BNS", "BNS", "  ", "x" * 65] + [f"term{i}" for i in range(80)])
    terms = json.loads(p._keyterms_field())
    assert len(terms) == 50 and terms[0] == "BNS" and terms.count("BNS") == 1
    assert all(0 < len(t) <= 64 for t in terms)
    monkeypatch.setattr(p, "model", "saarika:v2.5")
    assert p._keyterms_field() is None


# ───────────────────────────── Sarvam: what we return ─────────────────────────────


async def test_result_carries_label_code_and_a_real_duration(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR if f["mode"] == "codemix" else LONG_EN))
    res = await provider().transcribe_audio(wav(2.5), language_hint="mr")
    assert res.provider == "sarvam" and res.error_kind is None and res.detected_languages == ["MR-EN"]
    seg = res.segments[0]
    assert seg.original_text == LONG_MR and seg.translated_text == LONG_EN
    assert seg.language == "MR-EN" and seg.language_code == "mr"
    assert seg.start_time == 0.0 and seg.end_time == pytest.approx(2.5, abs=0.05)  # from the WAV header
    assert 0.6 < seg.confidence < 1.0


async def test_translate_failing_still_keeps_the_original_wording(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR) if f["mode"] == "codemix" else httpx.Response(500, text="oops"))
    res = await provider().transcribe_audio(wav(), language_hint="mr")
    seg = res.segments[0]
    assert res.error_kind is None and seg.original_text == LONG_MR and seg.translated_text == LONG_MR


async def test_a_non_wav_container_does_not_get_a_made_up_duration(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR))
    res = await provider().transcribe_audio(b"\x1aE\xdf\xa3" + b"\x00" * 5000, language_hint="mr", filename="a.webm")
    # unknown from the bytes: estimated from the spoken length, never from the byte count
    assert res.segments[0].end_time == speech.estimate_duration_from_text(LONG_MR)


async def test_silence_returns_no_text_and_no_error(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: ok("", "unknown"))
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.error_kind is None and res.warnings == [] and res.detected_languages == []
    assert res.segments[0].original_text == ""


async def test_short_result_that_only_appears_with_keyterms_is_dropped(monkeypatch):
    """Vocabulary hints can turn noise into a legal term. A short result is re-checked without them."""

    def handler(req, f):
        if "keyterms" in f:
            return ok("BNS.", "hi-IN")
        return ok("", "unknown")  # nothing heard without the hints

    fake = FakeSarvam(monkeypatch, handler)
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.segments[0].original_text == "" and res.detected_languages == []
    assert any("keyterms" not in f for f in fake.fields)  # the re-check really ran without hints


async def test_short_real_speech_survives_the_recheck(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: ok("मला नोटीस मिळाली", "mr-IN"))
    res = await provider().transcribe_audio(wav(), language_hint="mr")
    assert res.segments[0].original_text == "मला नोटीस मिळाली"


async def test_audio_that_is_far_too_short_is_rejected_without_a_call(monkeypatch):
    fake = FakeSarvam(monkeypatch, lambda req, f: ok(LONG_MR))
    res = await provider().transcribe_audio(b"\x00" * 10)
    assert res.error_kind == "request" and res.warnings == [MSG_REQUEST_REJECTED]
    assert fake.requests == []


# ───────────────────────────── error classification ─────────────────────────────


@pytest.mark.parametrize("status", [400, 413, 422])  # 401/403 are account problems: see test_speech_credit.py
async def test_4xx_is_a_typed_warning_not_a_failover_and_not_an_outage(monkeypatch, status):
    gateway = FakeGateway(monkeypatch, output=speech._GeminiSpeechOutput())
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")  # a backup exists, and must NOT be used
    fake = FakeSarvam(monkeypatch, lambda req, f: httpx.Response(status, text="bad audio"))
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.error_kind == "request" and res.warnings == [MSG_REQUEST_REJECTED]
    assert res.segments[0].original_text == "" and res.provider == "sarvam"
    assert gateway.calls == []
    assert speech._sarvam_failures == 0 and speech._sarvam_cooldown_until == 0.0
    assert len(fake.requests) == 2  # one per mode, no retry loop on a rejection


async def test_429_is_busy_and_never_opens_the_cooldown(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: httpx.Response(429, text="slow down"))
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.error_kind == "busy" and res.warnings == [MSG_BUSY]
    assert speech._sarvam_failures == 0 and speech._sarvam_cooldown_until == 0.0


async def test_429_fails_over_to_the_backup_recogniser_when_there_is_one(monkeypatch):
    out = speech._GeminiSpeechOutput(
        language_code="hi",
        segments=[speech._GeminiSpeechSegment(speaker="Client", original_text="मेरे पास सेल डीड है", english_text="I have the sale deed")],
    )
    gateway = FakeGateway(monkeypatch, output=out)
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")
    FakeSarvam(monkeypatch, lambda req, f: httpx.Response(429))
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.provider == "gemini" and res.error_kind is None
    assert res.warnings[0] == MSG_BACKUP_USED
    assert res.segments[0].original_text == "मेरे पास सेल डीड है" and res.segments[0].translated_text == "I have the sale deed"
    assert len(gateway.calls) == 1
    assert speech._sarvam_failures == 0 and speech._sarvam_cooldown_until == 0.0


async def test_5xx_counts_toward_the_cooldown_and_then_skips_sarvam(monkeypatch):
    fake = FakeSarvam(monkeypatch, lambda req, f: httpx.Response(503, text="down"))
    p = provider()
    first = await p.transcribe_audio(wav(), language_hint="en")  # one call per request for English
    assert first.error_kind == "busy" and speech._sarvam_failures == 1 and speech._sarvam_cooldown_until == 0.0
    await p.transcribe_audio(wav(), language_hint="en")
    assert speech._sarvam_failures == 2 and speech._sarvam_cooldown_until > time.monotonic()
    calls_before = len(fake.requests)

    out = speech._GeminiSpeechOutput(language_code="en", segments=[speech._GeminiSpeechSegment(original_text="Hello court", english_text="Hello court")])
    FakeGateway(monkeypatch, output=out)
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")
    res = await p.transcribe_audio(wav(), language_hint="en")
    assert len(fake.requests) == calls_before  # cooldown: Sarvam is not even tried
    assert res.provider == "gemini" and res.segments[0].original_text == "Hello court"


async def test_a_success_clears_the_failure_count(monkeypatch):
    state = {"fail": True}
    FakeSarvam(monkeypatch, lambda req, f: httpx.Response(500) if state["fail"] else ok(LONG_EN, "en-IN"))
    p = provider()
    await p.transcribe_audio(wav(), language_hint="en")
    assert speech._sarvam_failures == 1
    state["fail"] = False
    res = await p.transcribe_audio(wav(), language_hint="en")
    assert res.error_kind is None and speech._sarvam_failures == 0


async def test_network_errors_count_toward_the_cooldown(monkeypatch):
    def boom(req, f):
        raise httpx.ConnectError("no route")

    FakeSarvam(monkeypatch, boom)
    res = await provider().transcribe_audio(wav(), language_hint="en")
    assert res.error_kind == "busy" and res.warnings == [MSG_BUSY]
    assert speech._sarvam_failures == 1


async def test_a_reply_that_is_not_json_is_treated_as_busy(monkeypatch):
    FakeSarvam(monkeypatch, lambda req, f: httpx.Response(200, text="<html>gateway</html>"))
    res = await provider().transcribe_audio(wav(), language_hint="hi")
    assert res.error_kind == "busy"


# ───────────────────────────── Gemini (backup) recogniser ─────────────────────────────


def _out(*texts: tuple[str, str], code: str | None = "te") -> speech._GeminiSpeechOutput:
    return speech._GeminiSpeechOutput(
        language_code=code,
        segments=[speech._GeminiSpeechSegment(speaker="Client", original_text=o, english_text=e) for o, e in texts],
    )


async def test_gemini_goes_through_the_gateway_with_a_schema_and_audio_part(monkeypatch):
    gateway = FakeGateway(monkeypatch, output=_out(("నాకు నోటీసు వచ్చింది", "I received a notice")))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav(), language_hint="te", filename="note.wav")
    assert res.provider == "gemini" and res.error_kind is None
    call = gateway.calls[0]
    assert call["purpose"] == "intake"
    assert call["schema"] is speech._GeminiSpeechOutput
    assert call["temperature"] == 0.0 and call["timeout_s"] <= 60  # bounded
    audio_part = call["prompt"][0]
    assert audio_part.inline_data.mime_type == "audio/wav"
    assert "Telugu" in call["prompt"][1]  # the language hint reaches the instruction


async def test_gemini_timing_is_computed_locally_and_is_ordered(monkeypatch):
    FakeGateway(monkeypatch, output=_out(("ఒకటి రెండు మూడు", "one two three"), ("నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది", "four five six seven eight nine")))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav(4.0), language_hint="te")
    first, second = res.segments
    assert first.start_time == 0.0 and first.end_time == pytest.approx(second.start_time, abs=0.11)
    assert second.end_time == pytest.approx(4.0, abs=0.11)
    assert first.end_time < second.end_time
    assert [s.source_segment_id for s in res.segments] == ["seg_01", "seg_02"]


async def test_gemini_segments_carry_the_code_and_the_label(monkeypatch):
    FakeGateway(monkeypatch, output=_out(("నాకు నోటీసు వచ్చింది", "I received a notice"), code="te"))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav())
    seg = res.segments[0]
    assert seg.language == "TE-EN" and seg.language_code == "te" and res.detected_languages == ["TE-EN"]
    assert seg.confidence == speech._GEMINI_STT_CONFIDENCE  # fixed, not a number invented by the model


async def test_gemini_falls_back_to_the_hint_when_it_returns_no_code(monkeypatch):
    FakeGateway(monkeypatch, output=_out(("मला नोटीस मिळाली", "I got a notice"), code=None))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav(), language_hint="mr")
    assert res.segments[0].language_code == "mr" and res.segments[0].language == "MR-EN"


async def test_gemini_drops_placeholder_phrases_instead_of_recording_them(monkeypatch):
    FakeGateway(monkeypatch, output=_out(("[inaudible]", "[inaudible]"), ("(no speech detected)", "")))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav())
    assert res.error_kind is None and res.segments[0].original_text == "" and res.detected_languages == []


async def test_gemini_failure_is_a_busy_warning_never_canned_text(monkeypatch):
    FakeGateway(monkeypatch, ok_=False)
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav())
    assert res.error_kind == "busy" and res.warnings == [MSG_BUSY]
    assert res.segments[0].original_text == "" and res.segments[0].translated_text == ""


async def test_gemini_failover_flag_adds_the_backup_notice_first(monkeypatch):
    FakeGateway(monkeypatch, output=_out(("నాకు నోటీసు వచ్చింది", "I received a notice")))
    res = await GeminiSpeechProvider("unused").transcribe_audio(wav(), _failover=True)
    assert res.warnings[0] == MSG_BACKUP_USED


async def test_gemini_rejects_audio_that_is_far_too_short(monkeypatch):
    gateway = FakeGateway(monkeypatch, output=_out())
    res = await GeminiSpeechProvider("unused").transcribe_audio(b"\x00" * 8)
    assert res.error_kind == "request" and gateway.calls == []


def test_gemini_speaker_is_limited_to_the_two_known_roles():
    with pytest.raises(Exception):
        speech._GeminiSpeechSegment(speaker="Judge", original_text="x")
