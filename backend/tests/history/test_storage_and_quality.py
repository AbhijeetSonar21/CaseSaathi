"""File storage safety (B-06) and audio quality alerts (PRD section 9)."""

from __future__ import annotations

import io
import math
import struct
import uuid
import wave

import pytest

from services import quality
from storage import StorageService, StoragePathError, safe_filename

# ───────────────────────── storage ─────────────────────────

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\cmd.exe", "cmd.exe"),
        ("/absolute/path/file.wav", "file.wav"),
        ("recording final (1).wav", "recording final _1.wav"),
        ("", "file"),
        ("....", "file"),
        ("x" * 400 + ".wav", None),
    ],
)
def test_safe_filename(raw, expected):
    out = safe_filename(raw)
    assert "/" not in out and "\\" not in out and ".." not in out and len(out) <= 120
    if expected is not None:
        assert out == expected
    else:
        assert out.endswith(".wav")


@pytest.fixture
def store(tmp_path):
    return StorageService(str(tmp_path))


def test_paths_stay_inside_the_storage_root(store):
    for bad in ("../outside", "audio/../../outside", "/etc/passwd", "audio/\x00evil", "", "..", "a/../../b"):
        with pytest.raises(StoragePathError):
            store.resolve_inside(bad)
    inside = store.resolve_inside("audio/some/file.wav")
    assert str(inside).startswith(str(store.base_path.resolve()))


async def test_folder_ids_must_be_uuids(store):
    with pytest.raises(StoragePathError):
        await store.save_audio(b"x" * 200, consultation_id="../../escape", filename="a.wav")
    with pytest.raises(StoragePathError):
        await store.save_document(b"x" * 200, case_id="../../escape", filename="a.pdf")
    with pytest.raises(StoragePathError):
        await store.append_live_audio("not-a-uuid", b"\0\0")
    with pytest.raises(StoragePathError):
        await store.remove_folder("audio", "../../")
    with pytest.raises(StoragePathError):
        await store.remove_folder("secrets", str(uuid.uuid4()))


async def test_audio_names_are_server_generated(store):
    cid = str(uuid.uuid4())
    rel = await store.save_audio(b"RIFF" + b"\0" * 300, consultation_id=cid, filename="../../../../tmp/payload.sh")
    assert rel.startswith(f"audio/{cid}/") and rel.endswith(".wav"), "an unknown extension falls back to .wav"
    assert "payload" not in rel
    rel2 = await store.save_audio(b"x" * 300, consultation_id=cid, filename="clip.mp3")
    assert rel2.endswith(".mp3") and rel2 != rel
    assert await store.read_file(rel) == b"RIFF" + b"\0" * 300


async def test_documents_keep_a_safe_unique_name(store):
    case = str(uuid.uuid4())
    one = await store.save_document(b"a" * 200, case, "../../../evil.pdf")
    two = await store.save_document(b"b" * 200, case, "../../../evil.pdf")
    assert one != two and one.startswith(f"documents/{case}/") and ".." not in one + two


async def test_reads_and_deletes_refuse_paths_outside_the_root(store, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("top secret")
    with pytest.raises(StoragePathError):
        await store.read_file(f"../{outside.parent.name}/secret.txt")
    assert await store.delete_file("../../../../../" + str(outside).lstrip("/")) is False
    assert outside.exists()
    assert await store.file_exists("../../etc/passwd") is False


async def test_live_audio_spool_roundtrip(store):
    cid = str(uuid.uuid4())
    assert await store.read_live_audio(cid) == b""
    await store.append_live_audio(cid, b"\x01\x02" * 100)
    await store.append_live_audio(cid, b"\x03\x04" * 50)
    assert len(await store.read_live_audio(cid)) == 300
    await store.discard_live_audio(cid)
    assert await store.read_live_audio(cid) == b""
    assert await store.remove_folder("audio", cid) in (True, False)


# ───────────────────────── quality ─────────────────────────

def _pcm(seconds: float, amplitude: float, noise: float = 0.0) -> bytes:
    n = int(16000 * seconds)
    import random

    rnd = random.Random(7)
    return struct.pack(
        f"<{n}h",
        *[max(-32768, min(32767, int(amplitude * math.sin(2 * math.pi * 220 * i / 16000) + rnd.uniform(-noise, noise)))) for i in range(n)],
    )


def test_clean_speech_raises_no_alert():
    m = quality.analyze_pcm16(_pcm(2.0, 9000))
    assert m["peak_dbfs"] < -1 and m["rms_dbfs"] > -45
    assert quality.quality_alerts(confidence=0.92, snr_db=22, start_time=3, peak_dbfs=m["peak_dbfs"], rms_dbfs=m["rms_dbfs"], clipped_samples=m["clipped_samples"]) == []


def test_clipping_is_reported_with_the_time():
    loud = _pcm(1.0, 40000)  # sine clipped at full scale
    m = quality.analyze_pcm16(loud)
    assert m["peak_dbfs"] > -1 and m["clipped_samples"] >= 3
    alerts = quality.quality_alerts(confidence=0.9, snr_db=20, start_time=83, peak_dbfs=m["peak_dbfs"], rms_dbfs=m["rms_dbfs"], clipped_samples=m["clipped_samples"])
    assert [a.code for a in alerts] == ["clipping"]
    assert alerts[0].at == "01:23" and "01:23" in alerts[0].message and "microphone" in alerts[0].message


def test_one_stray_loud_sample_is_not_clipping():
    pcm = bytearray(_pcm(1.0, 3000))
    pcm[100:102] = struct.pack("<h", 32767)
    m = quality.analyze_pcm16(bytes(pcm))
    assert quality.quality_alerts(peak_dbfs=m["peak_dbfs"], clipped_samples=m["clipped_samples"]) == []


def test_quiet_voice_and_noise_and_unclear_speech():
    quiet = quality.analyze_pcm16(_pcm(1.0, 60))
    assert quiet["rms_dbfs"] < -45
    codes = [a.code for a in quality.quality_alerts(rms_dbfs=quiet["rms_dbfs"], start_time=5)]
    assert codes == ["low_volume"]
    assert [a.code for a in quality.quality_alerts(snr_db=9.9)] == ["high_noise"]
    assert quality.quality_alerts(snr_db=10.0) == []
    unclear = quality.quality_alerts(confidence=0.59, start_time=125)
    assert [a.code for a in unclear] == ["unclear_speech"] and unclear[0].at == "02:05"
    assert "repeat" in unclear[0].message and "guess" in unclear[0].message
    assert quality.quality_alerts(confidence=0.60) == []


def _speechy(noise: float) -> bytes:
    """Bursts of voice with pauses, over background noise of the given size."""
    import random

    rnd = random.Random(3)
    out = []
    for k in range(40):
        loud = (k % 4) < 2
        for i in range(320):
            sample = (9000 * math.sin(2 * math.pi * 220 * i / 16000) if loud else 0) + rnd.uniform(-noise, noise)
            out.append(int(max(-32768, min(32767, sample))))
    return struct.pack(f"<{len(out)}h", *out)


def test_snr_estimate_separates_clean_from_noisy():
    clean = quality.analyze_pcm16(_speechy(30))["snr_db"]
    noisy = quality.analyze_pcm16(_speechy(3000))["snr_db"]
    assert clean > 30 and noisy < 20 and clean > noisy + 15
    assert [a.code for a in quality.quality_alerts(snr_db=quality.analyze_pcm16(_speechy(9000))["snr_db"])] == ["high_noise"]


def test_wav_analysis_reads_the_header():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(_pcm(1.0, 9000))
    m = quality.analyze_wav(buf.getvalue())
    assert m and m["samples"] == 16000
    assert quality.analyze_wav(b"not a wav at all") is None


def test_mm_ss_and_single_message_helper():
    assert quality.format_mm_ss(0) == "00:00" and quality.format_mm_ss(3599) == "59:59" and quality.format_mm_ss(-4) == "00:00"
    assert "00:12" in quality.compute_quality_alert(0.3, 30.0, 12.0)
    assert quality.compute_quality_alert(0.95, 30.0, 12.0) is None
