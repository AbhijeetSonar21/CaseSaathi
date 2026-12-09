"""Consultation lifecycle (B-16, B-23, B-34, B-35, FR-9): stop never leaves a session stuck, consent is strict."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text

from config import settings
from database import async_session_factory
from routers import consultations as C

pytestmark = pytest.mark.asyncio(loop_scope="session")

LINES = [
    ("Client", "The tenant has not paid rent since January 2024 and the arrears are Rs. 90,000."),
    ("Advocate", "We will send a notice under Section 106 by next Friday."),
]


async def _status(api, cid) -> dict:
    return await api.ok("GET", f"/api/consultations/{cid}/status")


async def _sql(sql: str, **params):
    async with async_session_factory() as s:
        await s.execute(text(sql), params)
        await s.commit()


# ───────────────────────── stop: success, idempotency, failure, retry ─────────────────────────

async def test_stop_prepares_a_draft_and_can_be_repeated(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    first = await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    assert first["brief_id"] and first["summary_status"] == "draft" and first["summary"]
    again = await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    assert again["brief_id"] == first["brief_id"], "stopping twice returns the same summary"
    st = await _status(api, c["id"])
    assert st["status"] == "completed" and st["ready"] and not st["processing"] and st["brief_id"] == first["brief_id"]
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert len(detail["briefs"]) == 1, "no duplicate summaries"
    assert detail["ended_at"]


async def test_stop_runs_the_summary_once_when_called_twice_at_the_same_time(api, case_a, monkeypatch):
    c = await api.dictation_session(case_a.id, LINES)
    calls = {"n": 0}
    original = C.generate_consultation_summary

    async def counted(*a, **k):
        calls["n"] += 1
        await asyncio.sleep(0.3)
        return await original(*a, **k)

    monkeypatch.setattr(C, "generate_consultation_summary", counted)
    r1, r2 = await asyncio.gather(
        api.call("POST", f"/api/consultations/{c['id']}/stop"),
        api.call("POST", f"/api/consultations/{c['id']}/stop"),
    )
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["brief_id"] == r2.json()["brief_id"]
    assert calls["n"] == 1


async def test_a_failed_summary_leaves_a_retryable_session(api, case_a, monkeypatch):
    c = await api.dictation_session(case_a.id, LINES)
    original = C.generate_consultation_summary

    async def broken(*a, **k):
        raise RuntimeError("provider exploded: secret internals")

    monkeypatch.setattr(C, "generate_consultation_summary", broken)
    body = await api.fail("POST", f"/api/consultations/{c['id']}/stop", status=503)
    assert "transcript is safe" in body["detail"].lower()
    assert "exploded" not in body["detail"] and "RuntimeError" not in body["detail"], "no technical text reaches the user"
    st = await _status(api, c["id"])
    assert st["status"] == "failed" and st["can_retry"] and st["processing_error"]
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert len(detail["segments"]) == len(LINES), "the transcript is untouched"
    audit = await api.ok("GET", f"/api/cases/{case_a.id}/audit", params={"action": "summary_failed"})
    assert audit and audit[0]["description"].startswith("The summary could not be prepared")

    monkeypatch.setattr(C, "generate_consultation_summary", original)
    retried = await api.ok("POST", f"/api/consultations/{c['id']}/retry")
    assert retried["brief_id"] and retried["summary_status"] == "draft"
    assert (await _status(api, c["id"]))["status"] == "completed"
    # retrying a finished session is harmless
    assert (await api.ok("POST", f"/api/consultations/{c['id']}/retry"))["brief_id"] == retried["brief_id"]
    # ... and a plain stop on a failed session also retries it
    c2 = await api.dictation_session(case_a.id, LINES)
    monkeypatch.setattr(C, "generate_consultation_summary", broken)
    await api.fail("POST", f"/api/consultations/{c2['id']}/stop", status=503)
    monkeypatch.setattr(C, "generate_consultation_summary", original)
    assert (await api.ok("POST", f"/api/consultations/{c2['id']}/stop"))["brief_id"]


async def test_a_slow_summary_is_bounded_and_retryable(api, case_a, monkeypatch):
    c = await api.dictation_session(case_a.id, LINES)
    original = C.generate_consultation_summary

    async def hangs(*a, **k):
        await asyncio.sleep(30)

    monkeypatch.setattr(C, "generate_consultation_summary", hangs)
    monkeypatch.setattr(settings, "SUMMARY_DEADLINE_SECONDS", 0.4)
    body = await api.fail("POST", f"/api/consultations/{c['id']}/stop", status=503)
    assert "longer than expected" in body["detail"]
    assert (await _status(api, c["id"]))["status"] == "failed"
    monkeypatch.setattr(C, "generate_consultation_summary", original)
    monkeypatch.setattr(settings, "SUMMARY_DEADLINE_SECONDS", 150.0)
    assert (await api.ok("POST", f"/api/consultations/{c['id']}/retry"))["brief_id"]


async def test_stop_that_takes_a_while_answers_202_and_finishes_in_the_background(api, case_a, monkeypatch):
    c = await api.dictation_session(case_a.id, LINES)
    original = C.generate_consultation_summary

    async def slow(*a, **k):
        await asyncio.sleep(0.8)
        return await original(*a, **k)

    monkeypatch.setattr(C, "generate_consultation_summary", slow)
    monkeypatch.setattr(settings, "STOP_INLINE_WAIT_SECONDS", 0.1)
    r = await api.call("POST", f"/api/consultations/{c['id']}/stop")
    assert r.status_code == 202
    assert r.json()["processing_status"] == "processing" and r.json()["message"]
    assert (await _status(api, c["id"]))["processing"] is True
    for _ in range(40):
        st = await _status(api, c["id"])
        if st["ready"]:
            break
        await asyncio.sleep(0.2)
    assert st["ready"] and st["brief_id"]
    # stopping again now simply returns the finished summary
    assert (await api.ok("POST", f"/api/consultations/{c['id']}/stop"))["brief_id"] == st["brief_id"]


async def test_processing_that_was_interrupted_is_recovered(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    # simulate a server that died mid-run long ago
    await _sql("UPDATE consultations SET status = 'PROCESSING', processing_started_at = now() - interval '1 hour' WHERE id = :i", i=c["id"])
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert detail["status"] == "failed" and detail["can_retry"] and "interrupted" in detail["processing_error"]
    assert (await api.ok("POST", f"/api/consultations/{c['id']}/retry"))["brief_id"]


async def test_empty_session_is_closed_not_stuck(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    body = await api.fail("POST", f"/api/consultations/{c['id']}/stop", status=400)
    assert "nothing was captured" in body["detail"].lower()
    st = await _status(api, c["id"])
    assert st["status"] == "abandoned" and not st["processing"]
    # nothing can be added to a closed session
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=409, json={"original_text": "too late"})


async def test_cancel_a_session_that_never_started(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "live_no_audio"})
    out = await api.ok("POST", f"/api/consultations/{c['id']}/abandon", json={"reason": "Client did not arrive"})
    assert out["status"] == "abandoned" and out["processing_error"] == "Client did not arrive"
    again = await api.ok("POST", f"/api/consultations/{c['id']}/cancel")
    assert again["status"] == "abandoned"
    audit = await api.ok("GET", f"/api/cases/{case_a.id}/audit", params={"action": "consultation_abandoned"})
    assert audit and "cancelled a consultation session" in audit[0]["description"]


async def test_a_session_with_a_transcript_cannot_be_cancelled(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    body = await api.fail("POST", f"/api/consultations/{c['id']}/abandon", status=409)
    assert "transcript" in body["detail"].lower()
    await api.ok("POST", f"/api/consultations/{c['id']}/stop")
    await api.fail("POST", f"/api/consultations/{c['id']}/abandon", status=409)


async def test_retry_while_still_recording_is_refused(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    body = await api.fail("POST", f"/api/consultations/{c['id']}/retry", status=409)
    assert "still recording" in body["detail"].lower()


async def test_empty_sessions_that_were_forgotten_are_cleaned_up(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "live_no_audio"})
    await _sql("UPDATE consultations SET started_at = now() - interval '2 days' WHERE id = :i", i=c["id"])
    listing = await api.ok("GET", f"/api/cases/{case_a.id}/consultations")
    mine = [x for x in listing if x["id"] == c["id"]][0]
    assert mine["status"] == "abandoned"
    # a forgotten session that DID capture something is never discarded
    d = await api.dictation_session(case_a.id, LINES)
    await _sql("UPDATE consultations SET started_at = now() - interval '2 days' WHERE id = :i", i=d["id"])
    listing = await api.ok("GET", f"/api/cases/{case_a.id}/consultations")
    assert [x for x in listing if x["id"] == d["id"]][0]["status"] == "recording"


# ───────────────────────── consent ─────────────────────────

async def test_consent_cannot_be_given_at_creation(api, case_a):
    for mode in ("live_no_audio", "full_recording"):
        body = await api.fail("POST", f"/api/cases/{case_a.id}/consultations", status=400,
                              json={"session_type": mode, "consent_status": "granted"})
        assert "after the client has been shown the notice" in body["detail"]
        c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": mode})
        assert c["consent_status"] == "pending" and c["consent_timestamp_utc"] is None
    d = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    assert d["consent_status"] == "granted", "advocate dictation captures no client audio"


async def test_capture_is_locked_until_consent(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=403, json={"original_text": "no consent yet"})
    r = await api.call("POST", f"/api/consultations/{c['id']}/audio-upload", files={"file": ("a.wav", b"RIFF" + b"\0" * 200, "audio/wav")})
    assert r.status_code == 403


async def test_consent_is_recorded_once_and_locks_when_capture_starts(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "live_no_audio"})
    assert c["consent_locked"] is False
    granted = await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted", "consent_language": "hi"})
    assert granted["consent_status"] == "granted" and granted["consent_language"] == "hi" and granted["consent_timestamp_utc"]
    stamp = granted["consent_timestamp_utc"]
    same = await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted", "consent_language": "hi"})
    assert same["consent_timestamp_utc"] == stamp, "repeating the same answer changes nothing"
    await api.ok("POST", f"/api/consultations/{c['id']}/segments", json={"original_text": "Capture has started."})
    body = await api.fail("POST", f"/api/consultations/{c['id']}/consent", status=409, json={"consent_status": "declined"})
    assert "cannot be changed" in body["detail"]
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert detail["consent_status"] == "granted" and detail["consent_locked"] is True
    await api.fail("POST", f"/api/consultations/{c['id']}/consent", status=400, json={"consent_status": "pending"})


async def test_declined_is_final_and_offers_dictation(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    out = await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "declined"})
    assert out["consent_status"] == "declined" and out["offer_dictation"] is True
    assert "dictating" in out["message"].lower()
    assert out["status"] == "abandoned", "a declined session is closed, not left waiting"
    body = await api.fail("POST", f"/api/consultations/{c['id']}/consent", status=409, json={"consent_status": "granted"})
    assert "declined" in body["detail"].lower()
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=403, json={"original_text": "no"})
    # repeating the decline is harmless
    assert (await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "declined"}))["offer_dictation"]
    # the advocate then dictates in a new session
    d = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    assert d["consent_status"] == "granted"


async def test_consent_language_must_be_one_the_notice_exists_in(api, case_a):
    await api.fail("POST", f"/api/cases/{case_a.id}/consultations", status=400, json={"session_type": "live_no_audio", "consent_language": "xx"})
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "live_no_audio"})
    await api.fail("POST", f"/api/consultations/{c['id']}/consent", status=400, json={"consent_status": "granted", "consent_language": "klingon"})


# ───────────────────────── segments and uploads ─────────────────────────

async def test_concurrent_segments_get_unique_consecutive_numbers(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    results = await asyncio.gather(*[
        api.call("POST", f"/api/consultations/{c['id']}/segments", json={"original_text": f"Parallel line number {i}", "start_time": i, "end_time": i + 1})
        for i in range(10)
    ])
    assert all(r.status_code == 200 for r in results), [r.text for r in results if r.status_code != 200]
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert [s["segment_index"] for s in detail["segments"]] == list(range(10))
    assert len({s["source_segment_id"] for s in detail["segments"]}) == 10


async def test_segment_input_is_validated(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=400, json={"original_text": "   "})
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=422, json={"original_text": "x" * 9000})
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=400, json={"original_text": "back to front", "start_time": 9, "end_time": 3})
    await api.fail("POST", f"/api/consultations/{c['id']}/segments", status=422, json={"original_text": "bad confidence", "confidence": 7})


async def test_audio_upload_size_limit(api, case_a, monkeypatch):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    monkeypatch.setattr(settings, "MAX_AUDIO_UPLOAD_MB", 1)
    big = b"\0" * (1024 * 1024 + 10)
    r = await api.call("POST", f"/api/consultations/{c['id']}/audio-upload", files={"file": ("big.wav", big, "audio/wav")})
    assert r.status_code == 413 and "limit is 1 MB" in r.json()["detail"]
    r = await api.call("POST", f"/api/consultations/{c['id']}/audio-upload", files={"file": ("tiny.wav", b"abc", "audio/wav")})
    assert r.status_code == 400


async def test_audio_upload_stores_under_a_server_chosen_name(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted"})
    wav = b"RIFF" + b"\0" * 4000
    out = await api.ok("POST", f"/api/consultations/{c['id']}/audio-upload",
                       files={"file": ("../../../etc/cron.d/evil.wav", wav, "audio/wav")})
    assert out["audio_stored"] is True
    async with async_session_factory() as s:
        path = (await s.execute(text("SELECT audio_path FROM consultations WHERE id = :i"), {"i": c["id"]})).scalar_one()
    assert path.startswith("audio/") and ".." not in path and "evil" not in path and "etc" not in path.split("/")[2:]
    assert path.split("/")[1] == c["id"]
    await api.ok("GET", f"/api/consultations/{c['id']}/audio")  # the advocate can play it back
    played = await api.ok("GET", f"/api/cases/{case_a.id}/audit", params={"action": "audio_playback"})
    assert played
    # only the advocate who ran the session can play it
    await api.fail("GET", f"/api/consultations/{c['id']}/audio", "verma", status=403)


async def test_a_poisoned_audio_path_cannot_read_other_files(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    await _sql("UPDATE consultations SET audio_path = '../../../../etc/passwd' WHERE id = :i", i=c["id"])
    body = await api.fail("GET", f"/api/consultations/{c['id']}/audio", status=404)
    assert "root:" not in str(body)


# ───────────────────────── simulation and quality ─────────────────────────

async def test_simulation_adds_the_sample_conversation_in_demo_mode(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    out = await api.ok("POST", f"/api/consultations/{c['id']}/simulate", json={"language": "hi"})
    assert out["provider"] == "mock" and len(out["segments"]) >= 5
    idx = [s["segment_index"] for s in out["segments"]]
    assert idx == list(range(len(idx)))
    ends = [s["end_time"] for s in out["segments"]]
    assert all(b > a for a, b in zip(ends, ends[1:])), "times keep moving forward"


async def test_simulation_is_refused_when_live_speech_is_on(api, case_a, monkeypatch):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})

    class LiveSpeech:
        provider_name = "sarvam"

    monkeypatch.setattr(C, "get_speech_provider", lambda: LiveSpeech())
    body = await api.fail("POST", f"/api/consultations/{c['id']}/simulate", status=409)
    assert "demo mode" in body["detail"].lower()
    for word in ("sarvam", "gemini", "model", "llm"):
        assert word not in body["detail"].lower()
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert detail["segments"] == []


async def test_quality_alerts_follow_the_prd_thresholds(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    noisy = await api.ok("POST", f"/api/consultations/{c['id']}/segments", json={
        "original_text": "Something said in a noisy room.", "start_time": 65, "end_time": 70, "confidence": 0.95, "snr_db": 6.0})
    unclear = await api.ok("POST", f"/api/consultations/{c['id']}/segments", json={
        "original_text": "Mumbled words.", "start_time": 70, "end_time": 75, "confidence": 0.5, "snr_db": 30.0})
    fine = await api.ok("POST", f"/api/consultations/{c['id']}/segments", json={
        "original_text": "Clear speech.", "start_time": 75, "end_time": 80, "confidence": 0.9, "snr_db": 20.0})
    assert noisy["quality_alerts"][0]["code"] == "high_noise" and noisy["quality_alerts"][0]["at"] == "01:05"
    assert "01:05" in noisy["quality_alert"]
    assert unclear["quality_alerts"][0]["code"] == "unclear_speech" and "repeat" in unclear["quality_alert"]
    assert fine["quality_alert"] is None and fine["quality_alerts"] == []


async def test_other_people_on_the_case_can_read_but_not_play_audio(api, case_a):
    c = await api.dictation_session(case_a.id, LINES)
    detail = await api.ok("GET", f"/api/consultations/{c['id']}", "nair")
    assert detail["can_play_audio"] is False and len(detail["segments"]) == len(LINES)
