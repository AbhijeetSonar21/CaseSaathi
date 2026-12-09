"""Live session stream (B-15): auth, no lost audio, errors that do not end the session, off the record, stop.

The handler runs in the test's own event loop with a stand-in for the socket, so the whole server-side
logic is exercised without a network.
"""

from __future__ import annotations

import asyncio
import json
import math
import struct
import uuid

import pytest
from sqlalchemy import text

from config import settings
from database import async_session_factory
from routers import consultations as C
from storage import storage

pytestmark = pytest.mark.asyncio(loop_scope="session")


class FakeSocket:
    def __init__(self, token: str | None):
        self.query_params = {"token": token} if token else {}
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self.accepted = False
        self._queue: asyncio.Queue = asyncio.Queue()

    async def accept(self):
        self.accepted = True

    async def close(self, code: int = 1000, reason: str = ""):
        self.closed = (code, reason)

    async def send_json(self, data):
        self.sent.append(json.loads(json.dumps(data)))

    async def receive(self):
        return await self._queue.get()

    def push_audio(self, data: bytes):
        self._queue.put_nowait({"type": "websocket.receive", "bytes": data})

    def push(self, **command):
        self._queue.put_nowait({"type": "websocket.receive", "text": json.dumps(command)})

    def hang_up(self):
        self._queue.put_nowait({"type": "websocket.disconnect", "code": 1006})

    def frames(self, kind: str) -> list[dict]:
        return [f for f in self.sent if f.get("type") == kind]

    async def wait_for(self, kind: str, count: int = 1, timeout: float = 15.0):
        end = asyncio.get_running_loop().time() + timeout
        while len(self.frames(kind)) < count:
            if asyncio.get_running_loop().time() > end:
                raise AssertionError(f"waited for {count} '{kind}' frame(s); got {[f.get('type') for f in self.sent]}")
            await asyncio.sleep(0.02)
        return self.frames(kind)


def tone(seconds: float = 1.0, amplitude: int = 8000) -> bytes:
    n = int(16000 * seconds)
    return struct.pack(f"<{n}h", *[int(amplitude * math.sin(2 * math.pi * 220 * i / 16000)) for i in range(n)])


async def connect(ctx, consultation_id: str, user: str = "sharma", token: str | None = "use-user") -> tuple[FakeSocket, asyncio.Task]:
    tok = ctx.tokens[user] if token == "use-user" else token
    sock = FakeSocket(tok)
    task = asyncio.create_task(C.consultation_websocket(sock, uuid.UUID(consultation_id)))
    return sock, task


async def finish(task: asyncio.Task):
    await asyncio.wait_for(task, timeout=20)


async def _db(sql: str, **params):
    async with async_session_factory() as s:
        return (await s.execute(text(sql), params)).all()


async def test_connection_checks(ctx, api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})

    sock, task = await connect(ctx, c["id"], token=None)
    await finish(task)
    assert sock.closed and sock.closed[0] == 4001 and not sock.accepted

    sock, task = await connect(ctx, c["id"], token="not-a-real-token")
    await finish(task)
    assert sock.closed[0] == 4001

    sock, task = await connect(ctx, str(uuid.uuid4()))
    await finish(task)
    assert sock.closed[0] == 4004

    # client consent still pending: no connection
    live = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    sock, task = await connect(ctx, live["id"])
    await finish(task)
    assert sock.closed[0] == 4003 and "consent" in sock.closed[1].lower()

    # a finished session cannot be re-opened for capture
    done = await api.dictation_session(case_a.id, [("Client", "Finished before the connection.")])
    await api.ok("POST", f"/api/consultations/{done['id']}/stop")
    sock, task = await connect(ctx, done["id"])
    await finish(task)
    assert sock.closed[0] == 4009


async def test_people_off_the_case_and_trashed_cases_are_refused(ctx, api, case_a):
    tag = uuid.uuid4().hex[:8]
    r = await ctx.client.post("/api/auth/register", json={
        "full_name": "Adv. Stranger", "email": f"stranger-{tag}@example.com", "phone": f"+9197{int(tag, 16) % 100000000:08d}",
        "password": "stranger123", "role": "junior_advocate"})
    ctx.tokens["stranger"] = r.json()["access_token"]
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    sock, task = await connect(ctx, c["id"], user="stranger")
    await finish(task)
    assert sock.closed[0] == 4003 and not sock.accepted


async def test_audio_is_transcribed_saved_and_the_recording_survives_a_dropped_connection(ctx, api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted"})
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    assert sock.frames("connected")[0]["off_the_record"] is False

    chunk = tone(1.0)
    for _ in range(3):
        sock.push_audio(chunk)
    segs = await sock.wait_for("segment", 3)
    assert [s["segment"]["segment_index"] for s in segs] == [0, 1, 2]
    assert all("quality_alerts" in s for s in segs)

    # the connection drops without a "stop"
    sock.hang_up()
    await finish(task)

    rows = await _db("SELECT audio_path, status FROM consultations WHERE id = :i", i=c["id"])
    path, status = rows[0]
    assert str(status).endswith("RECORDING") or "RECORDING" in str(status), "a dropped connection does not end the session"
    assert path and path.endswith("session.wav"), "the audio heard so far is saved as one recording"
    data = await storage.read_file(path)
    assert data[:4] == b"RIFF" and len(data) >= 3 * len(chunk), "nothing that was streamed is missing"

    # reconnecting continues the same recording: numbering carries on, and the file grows
    sock2, task2 = await connect(ctx, c["id"])
    await sock2.wait_for("connected")
    sock2.push_audio(chunk)
    nxt = await sock2.wait_for("segment")
    assert nxt[0]["segment"]["segment_index"] == 3
    sock2.hang_up()
    await finish(task2)
    data2 = await storage.read_file((await _db("SELECT audio_path FROM consultations WHERE id = :i", i=c["id"]))[0][0])
    assert len(data2) >= 4 * len(chunk)


async def test_live_without_audio_keeps_no_recording(ctx, api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "live_no_audio"})
    await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted"})
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push_audio(tone(1.0))
    await sock.wait_for("segment")
    sock.hang_up()
    await finish(task)
    assert (await _db("SELECT audio_path FROM consultations WHERE id = :i", i=c["id"]))[0][0] is None
    assert await storage.read_live_audio(c["id"]) == b""


async def test_a_failed_step_does_not_end_the_session(ctx, api, case_a, monkeypatch):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    real = C.get_speech_provider()
    calls = {"n": 0}

    class Flaky:
        provider_name = "mock"

        async def transcribe_chunk(self, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("speech service hiccup")
            return await real.transcribe_chunk(*a, **k)

        def get_demo_stream_segments(self, *a, **k):
            return real.get_demo_stream_segments(*a, **k)

    monkeypatch.setattr(C, "get_speech_provider", lambda: Flaky())
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push_audio(tone(1.0))
    err = await sock.wait_for("error")
    assert err[0]["code"] == "transcription_failed" and "still on" in err[0]["message"]
    assert "hiccup" not in err[0]["message"]
    sock.push_audio(tone(1.0))
    await sock.wait_for("segment")
    sock.hang_up()
    await finish(task)


async def test_off_the_record_pauses_capture_and_survives_reconnects(ctx, api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "full_recording"})
    await api.ok("POST", f"/api/consultations/{c['id']}/consent", json={"consent_status": "granted"})
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push_audio(tone(1.0))
    await sock.wait_for("segment")
    sock.push(action="off_the_record", enabled=True)
    marker = await sock.wait_for("segment", 2)
    assert marker[1]["off_the_record"] is True and "OFF THE RECORD" in marker[1]["segment"]["original_text"]
    before = len(await storage.read_live_audio(c["id"]))
    sock.push_audio(tone(1.0))
    await asyncio.sleep(0.3)
    assert len(sock.frames("segment")) == 2, "nothing is transcribed while off the record"
    assert len(await storage.read_live_audio(c["id"])) == before, "and no audio is kept"
    sock.hang_up()
    await finish(task)
    assert (await _db("SELECT off_the_record FROM consultations WHERE id = :i", i=c["id"]))[0][0] is True

    # reconnecting must NOT silently resume
    sock2, task2 = await connect(ctx, c["id"])
    first = (await sock2.wait_for("connected"))[0]
    assert first["off_the_record"] is True
    sock2.push_audio(tone(1.0))
    await asyncio.sleep(0.3)
    assert sock2.frames("segment") == []
    sock2.push(action="off_the_record", enabled=False)
    await sock2.wait_for("status")
    sock2.push_audio(tone(1.0))
    await sock2.wait_for("segment")
    sock2.hang_up()
    await finish(task2)
    audit = await api.ok("GET", f"/api/cases/{case_a.id}/audit", params={"action": "off_the_record_toggled"})
    assert len(audit) >= 2 and "off the record" in audit[0]["description"]


async def test_stop_prepares_the_summary(ctx, api, case_a):
    c = await api.dictation_session(case_a.id, [("Client", "The landlord refuses to return the deposit of Rs. 50,000.")])
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push(action="stop")
    done = await sock.wait_for("processing_complete")
    assert done[0]["summary"]["brief_id"] and sock.frames("processing")
    await finish(task)
    assert (await api.ok("GET", f"/api/consultations/{c['id']}/status"))["ready"] is True


async def test_stop_that_fails_tells_the_client_plainly(ctx, api, case_a, monkeypatch):
    c = await api.dictation_session(case_a.id, [("Client", "A short statement for the failing summary.")])

    async def broken(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(C, "generate_consultation_summary", broken)
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push(action="stop")
    failed = await sock.wait_for("processing_failed")
    assert failed[0]["can_retry"] is True and "transcript is safe" in failed[0]["message"].lower()
    await finish(task)
    assert (await api.ok("GET", f"/api/consultations/{c['id']}/status"))["status"] == "failed"


async def test_stopping_an_empty_live_session_closes_it(ctx, api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push(action="stop")
    failed = await sock.wait_for("processing_failed")
    assert failed[0]["state"] == "empty" and not failed[0]["can_retry"]
    await finish(task)
    assert (await api.ok("GET", f"/api/consultations/{c['id']}/status"))["status"] == "abandoned"


async def test_simulation_in_demo_mode_and_refusal_when_live(ctx, api, case_a, monkeypatch):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    real = C.get_speech_provider()

    class Trimmed:
        provider_name = "mock"

        def get_demo_stream_segments(self, *a, **k):
            return real.get_demo_stream_segments(*a, **k)[:2]

    monkeypatch.setattr(C, "get_speech_provider", lambda: Trimmed())
    sock, task = await connect(ctx, c["id"])
    await sock.wait_for("connected")
    sock.push(action="simulate_demo", language="hi")
    await sock.wait_for("simulation_complete")
    assert len(sock.frames("segment")) == 2
    sock.hang_up()
    await finish(task)

    class Live(Trimmed):
        provider_name = "sarvam"

    monkeypatch.setattr(C, "get_speech_provider", lambda: Live())
    sock2, task2 = await connect(ctx, c["id"])
    await sock2.wait_for("connected")
    sock2.push(action="simulate_demo")
    err = await sock2.wait_for("error")
    assert err[0]["code"] == "simulation_unavailable" and err[0]["status"] == 409
    assert "demo mode" in err[0]["message"].lower()
    sock2.hang_up()
    await finish(task2)
    detail = await api.ok("GET", f"/api/consultations/{c['id']}")
    assert len(detail["segments"]) == 2, "the refused simulation added nothing"
