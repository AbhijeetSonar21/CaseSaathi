"""
Speech when the recognition account has no credit left (HTTP 402), and the Demo Mode conversation scripts.

402 is not the audio's fault and not an outage: it must never be a 500, must never say "couldn't read this audio",
must fall over to the backup recogniser when there is one, and must stop calling the account after the first
refusal. Demo scripts must follow the case and the language, never the language alone.
"""

from __future__ import annotations

import asyncio
import json
import struct
import uuid

import httpx
import pytest

from providers import speech
from providers.speech import MSG_BACKUP_USED, MSG_UNAVAILABLE, MSG_UNAVAILABLE_SAVED, SarvamSpeechProvider
from services import ai_gateway


def wav(seconds: float = 2.0) -> bytes:
    n = int(seconds * 16000)
    return speech._wrap_pcm_as_wav(struct.pack(f"<{n}h", *[(i * 37) % 4000 - 2000 for i in range(n)]))


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.setattr(speech, "_sarvam_failures", 0)
    monkeypatch.setattr(speech, "_sarvam_cooldown_until", 0.0)
    monkeypatch.setattr(speech, "_sarvam_account_blocked_until", 0.0)
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "")


class Account:
    """Stands in for the recognition service; `status` is what every request gets back."""

    def __init__(self, monkeypatch, status: int = 402):
        self.status = status
        self.requests: list[httpx.Request] = []

        def routed(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.status == 200:
                return httpx.Response(200, json={"transcript": "मला नोटीस मिळाली आहे", "language_code": "mr-IN", "language_probability": 0.9})
            return httpx.Response(self.status, json={"error": {"message": "No credits available"}})

        monkeypatch.setattr(speech, "_get_sarvam_client", lambda use_env, force_ipv4: httpx.AsyncClient(transport=httpx.MockTransport(routed)))


def _backup(monkeypatch, text="मला नोटीस मिळाली आहे", english="I received a notice"):
    out = speech._GeminiSpeechOutput(
        language_code="mr", segments=[speech._GeminiSpeechSegment(speaker="Client", original_text=text, english_text=english)]
    )
    calls = []

    async def generate_json(purpose, **kw):
        calls.append(purpose)
        return ai_gateway.LLMResult(ok=True, data=out, model="fake")

    monkeypatch.setattr(ai_gateway, "generate_json", generate_json)
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")
    return calls


# ───────────────────────────── no credit ─────────────────────────────


async def test_no_credit_without_a_backup_is_a_plain_message_not_an_error(monkeypatch):
    acct = Account(monkeypatch, 402)
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.error_kind == "unavailable" and res.warnings == [MSG_UNAVAILABLE]
    assert res.segments[0].original_text == "" and res.segments[0].reason == "unavailable"  # nothing invented
    assert speech._sarvam_account_blocked()
    first_round = len(acct.requests)
    assert first_round >= 1

    again = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert again.warnings == [MSG_UNAVAILABLE]
    assert len(acct.requests) == first_round  # the account is not called again while it is blocked


async def test_no_credit_falls_over_to_the_backup_recogniser(monkeypatch):
    Account(monkeypatch, 402)
    calls = _backup(monkeypatch)
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.provider == "gemini" and res.error_kind is None
    assert res.warnings[0] == MSG_BACKUP_USED
    assert res.segments[0].original_text == "मला नोटीस मिळाली आहे"
    assert len(calls) == 1


async def test_blocked_account_goes_straight_to_the_backup_without_calling(monkeypatch):
    acct = Account(monkeypatch, 402)
    _backup(monkeypatch)
    p = SarvamSpeechProvider(api_key="k")
    await p.transcribe_audio(wav(), language_hint="mr")
    n = len(acct.requests)
    res = await p.transcribe_audio(wav(), language_hint="mr")
    assert res.provider == "gemini" and len(acct.requests) == n


async def test_live_chunks_degrade_the_same_way(monkeypatch):
    Account(monkeypatch, 402)
    seg = await SarvamSpeechProvider(api_key="k").transcribe_chunk(b"\x01\x02" * 8000, 0, 0.0, language_hint="mr")
    assert seg.original_text == ""  # empty chunk, no exception
    assert seg.quality_alert == MSG_UNAVAILABLE and seg.reason == "unavailable"


async def test_a_working_account_clears_the_block(monkeypatch):
    acct = Account(monkeypatch, 200)
    monkeypatch.setattr(speech, "_sarvam_account_blocked_until", speech.time.monotonic() - 1)  # block already over
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.error_kind is None and res.segments[0].original_text == "मला नोटीस मिळाली आहे"
    assert not speech._sarvam_account_blocked() and acct.requests


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_is_an_account_problem_like_no_credit(monkeypatch, status):
    """401/403 (key not accepted) must not tell the user "couldn't read this audio": the audio is fine."""
    acct = Account(monkeypatch, status)
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.error_kind == "unavailable" and res.warnings == [MSG_UNAVAILABLE] and res.segments[0].reason == "unavailable"
    assert speech._sarvam_account_blocked()
    n = len(acct.requests)
    again = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert again.error_kind == "unavailable" and len(acct.requests) == n  # skipped while blocked: no repeated refused calls


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_fails_over_to_the_backup_recogniser(monkeypatch, status):
    acct = Account(monkeypatch, status)
    calls = _backup(monkeypatch)
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.provider == "gemini" and res.error_kind is None and res.segments[0].original_text == "मला नोटीस मिळाली आहे"
    assert len(calls) == 1 and acct.requests


async def test_live_chunks_with_a_refused_key_are_unavailable_too(monkeypatch):
    Account(monkeypatch, 401)
    seg = await SarvamSpeechProvider(api_key="k").transcribe_chunk(b"\x01\x02" * 8000, 0, 0.0, language_hint="mr")
    assert seg.original_text == "" and seg.reason == "unavailable" and seg.quality_alert == MSG_UNAVAILABLE


async def test_both_recognisers_out_is_unavailable_not_unreadable(monkeypatch):
    Account(monkeypatch, 402)

    async def generate_json(purpose, **kw):
        return ai_gateway.LLMResult(ok=False, error="429 RESOURCE_EXHAUSTED: quota")

    monkeypatch.setattr(ai_gateway, "generate_json", generate_json)
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.error_kind == "unavailable" and res.warnings == [MSG_UNAVAILABLE]


async def test_a_plain_busy_reply_is_still_busy(monkeypatch):
    Account(monkeypatch, 429)
    res = await SarvamSpeechProvider(api_key="k").transcribe_audio(wav(), language_hint="mr")
    assert res.error_kind == "busy" and not speech._sarvam_account_blocked()


def test_message_names_no_vendor():
    for msg in (MSG_UNAVAILABLE, MSG_UNAVAILABLE_SAVED):
        low = msg.lower()
        assert not any(w in low for w in ("sarvam", "gemini", "credit", "402", "api", "model", "quota"))
        assert "couldn't read" not in low  # that sentence is only for audio that really cannot be read
    assert "saved" in MSG_UNAVAILABLE_SAVED.lower() and "saved" not in MSG_UNAVAILABLE.lower()


# ───────────────────────────── Demo Mode scripts ─────────────────────────────


def _text(segs) -> str:
    return " ".join(f"{s.original_text} {s.translated_text}" for s in segs).lower()


def test_each_seeded_case_replays_its_own_consultation():
    p = speech.MockSpeechProvider()
    cases = {
        "Patil vs. Deshmukh — Land Encroachment Dispute": ("kothrud", ["nashik", "banjara", "thane"]),
        "Reddy vs. Rao — Commercial Lease Violation & Rent Recovery": ("banjara", ["kothrud", "nashik", "thane"]),
        "Joshi vs. Kulkarni — Plot Boundary Encroachment, Nashik": ("gangapur", ["kothrud", "banjara", "thane"]),
        "Mehta vs. Mehta — Divorce, Maintenance and Custody": ("aanya", ["kothrud", "banjara", "nashik"]),
    }
    for title, (own, others) in cases.items():
        for lang in ("hi", "mr", "te", "ta", "en"):
            text = _text(p.get_demo_stream_segments(case_language=lang, case_context=title))
            assert own in text, (title, lang)
            assert not [o for o in others if o in text], (title, lang)


def test_a_case_that_only_resembles_a_seeded_one_gets_the_neutral_script():
    p = speech.MockSpeechProvider()
    for title in ("Patil vs. Sharma — Cheque Bounce", "Singh vs. Singh — Divorce Petition", "Mehta Traders vs. State"):
        text = _text(p.get_demo_stream_segments(case_language="hi", case_context=title))
        assert not any(w in text for w in ("deshmukh", "kothrud", "aanya", "rohan", "thane", "nashik")), title
        assert "legal notice" in text


def test_the_language_changes_the_wording_not_the_story():
    p = speech.MockSpeechProvider()
    title = "Reddy vs. Rao — Commercial Lease Violation & Rent Recovery"
    en = p.get_demo_stream_segments(case_language="en", case_context=title)
    te = p.get_demo_stream_segments(case_language="te", case_context=title)
    hi = p.get_demo_stream_segments(case_language="hi", case_context=title)
    assert len(en) == len(te) == len(hi)
    assert [s.translated_text for s in en] == [s.translated_text for s in te] == [s.translated_text for s in hi]  # same story in English
    assert all(s.language == "EN" and s.original_text == s.translated_text for s in en)
    assert any(s.language == "TE-EN" for s in te)
    assert any("ऀ" <= ch <= "ॿ" for s in hi for ch in s.original_text)  # Devanagari for the Hindi reading


def test_one_turn_is_replayed_as_hard_to_hear():
    segs = speech.MockSpeechProvider().get_demo_stream_segments(case_language="hi", case_context="Patil vs. Deshmukh")
    assert [s for s in segs if s.quality_alert]


async def test_audio_without_a_case_is_neutral(monkeypatch):
    p = speech.MockSpeechProvider()
    for lang in ("hi", "mr", "te", "ta", "en", "kn"):
        res = await p.transcribe_audio(b"\x00" * 4000, language_hint=lang)
        text = _text(res.segments)
        assert "legal notice" in text and not any(w in text for w in ("deshmukh", "kothrud", "nashik", "mehta"))
        chunk = await p.transcribe_chunk(b"\x00" * 4000, 1, 0.0, language_hint=lang)
        assert chunk.original_text


def test_missing_script_file_still_gives_a_neutral_english_conversation(monkeypatch, tmp_path):
    monkeypatch.setattr(speech, "_DIALOGUE_FILE", tmp_path / "missing.json")
    monkeypatch.setattr(speech, "_dialogues_cache", None)
    segs = speech.MockSpeechProvider().get_demo_stream_segments(case_language="te", case_context="Patil vs. Deshmukh")
    text = _text(segs)
    assert segs and "legal notice" in text and "deshmukh" not in text
    monkeypatch.setattr(speech, "_dialogues_cache", None)  # do not leak the fallback into other tests


def test_script_file_is_valid_and_complete():
    path = speech._DIALOGUE_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["cases"]) == {"patil", "reddy", "joshi", "mehta"}
    for key, script in data["cases"].items():
        assert script["match"] and script["segments"], key
        for seg in script["segments"]:
            assert seg["speaker"] in ("Client", "Advocate") and seg["original"] and seg["en"]
            assert 0 < seg["confidence"] <= 1 and seg["end"] > seg["start"]
    for seg in data["neutral"]["segments"]:
        assert seg["en"] and seg["t"].get("hi") and seg["t"].get("te")


# ───────────────────────────── the live stream says so, with a reason ─────────────────────────────


class _Socket:
    """The handler runs in the test's loop with this stand-in for the browser's socket."""

    def __init__(self, token):
        self.query_params = {"token": token}
        self.sent: list[dict] = []
        self.closed = None
        self._queue: asyncio.Queue = asyncio.Queue()

    async def accept(self):
        pass

    async def close(self, code=1000, reason=""):
        self.closed = (code, reason)

    async def send_json(self, data):
        self.sent.append(json.loads(json.dumps(data)))

    async def receive(self):
        return await self._queue.get()

    def push_audio(self, data):
        self._queue.put_nowait({"type": "websocket.receive", "bytes": data})

    def push(self, **command):
        self._queue.put_nowait({"type": "websocket.receive", "text": json.dumps(command)})

    def frames(self, kind):
        return [f for f in self.sent if f.get("type") == kind]

    async def wait_for(self, kind, timeout=15.0):
        end = asyncio.get_running_loop().time() + timeout
        while not self.frames(kind):
            if asyncio.get_running_loop().time() > end:
                raise AssertionError(f"waited for a '{kind}' frame; got {[f.get('type') for f in self.sent]}")
            await asyncio.sleep(0.02)
        return self.frames(kind)


async def test_the_live_stream_and_the_stop_say_unavailable_with_a_reason(ctx, monkeypatch):
    from routers import consultations as C

    h = ctx.headers("sharma")
    made = await ctx.client.post(
        "/api/cases",
        headers=h,
        json={"case_number": f"FEAT/{uuid.uuid4().hex[:6]}", "title": "Speech credit test", "court": "Pune Civil Court", "case_type": "Civil", "language": "en", "client_name": "Client X"},
    )
    assert made.status_code == 201, made.text
    body = made.json()
    cid = body.get("id") or body["case"]["id"]
    try:
        c = (await ctx.client.post(f"/api/cases/{cid}/consultations", headers=h, json={"session_type": "dictation"})).json()

        class Down:
            provider_name = "sarvam"

            async def transcribe_chunk(self, *a, **k):
                return speech.TranscriptSegmentResult(
                    source_segment_id="s", speaker="Client", language="HI", original_text="", translated_text="", start_time=0.0, end_time=1.0,
                    confidence=0.0, quality_alert=MSG_UNAVAILABLE, reason="unavailable",
                )

            def get_demo_stream_segments(self, *a, **k):
                return []

        monkeypatch.setattr(C, "get_speech_provider", lambda: Down())
        sock = _Socket(ctx.tokens["sharma"])
        task = asyncio.create_task(C.consultation_websocket(sock, uuid.UUID(c["id"])))
        await sock.wait_for("connected")
        n = 16000
        sock.push_audio(struct.pack(f"<{n}h", *[(i * 37) % 4000 - 2000 for i in range(n)]))
        err = await sock.wait_for("error")
        assert err[0]["code"] == "transcription_unavailable" and err[0]["reason"] == "unavailable" and err[0]["message"] == MSG_UNAVAILABLE
        assert "couldn't read" not in err[0]["message"].lower()

        sock.push(action="stop")
        failed = await sock.wait_for("processing_failed")
        assert failed[0]["state"] == "empty" and failed[0]["reason"] == "unavailable" and failed[0]["can_retry"] is True
        assert failed[0]["message"] == MSG_UNAVAILABLE and "nobody" not in failed[0]["message"].lower()
        closing = [f for f in sock.frames("error") if f.get("code") == "processing_failed"]
        assert closing and closing[0]["reason"] == "unavailable"
        await asyncio.wait_for(task, 20)
    finally:
        await ctx.client.post(f"/api/cases/{cid}/trash", headers=h)
        await ctx.client.delete(f"/api/cases/{cid}/permanent", headers=h)
