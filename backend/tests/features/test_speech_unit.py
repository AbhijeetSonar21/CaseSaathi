"""
Speech: pure unit tests (no network, no keys). Audio helpers, language labels, non-speech filtering, and the
deterministic Demo Mode provider.
"""

from __future__ import annotations

import random
import struct

import pytest

from providers import speech
from providers.speech import (
    MockSpeechProvider,
    TranscriptSegmentResult,
    audio_duration_seconds,
    audio_mime_type,
    compute_quality_alert,
    estimate_duration_from_text,
    estimate_pcm_snr_db,
    is_non_speech_or_error_text,
    language_label,
    wav_duration_seconds,
)
from services.languages import normalize_language


def pcm(seconds: float, sample_rate: int = 16000, amplitude: int = 3000) -> bytes:
    rnd = random.Random(7)
    n = int(seconds * sample_rate)
    return struct.pack(f"<{n}h", *[rnd.randint(-amplitude, amplitude) for _ in range(n)])


def wav(seconds: float, sample_rate: int = 16000) -> bytes:
    return speech._wrap_pcm_as_wav(pcm(seconds, sample_rate), sample_rate)


# ───────────────────────────── language labels ─────────────────────────────


@pytest.mark.parametrize(
    "code, label",
    [
        ("hi", "HI-EN"),
        ("hi-IN", "HI-EN"),
        ("mr", "MR-EN"),
        ("te-IN", "TE-EN"),
        ("Tamil", "TA-EN"),
        ("kn", "KN-EN"),
        ("en", "EN"),
        ("en-IN", "EN"),
        ("English", "EN"),
        (None, "HI-EN"),  # unknown: the long-standing default label
        ("unknown", "HI-EN"),
        ("", "HI-EN"),
    ],
)
def test_language_label(code, label):
    assert language_label(code) == label


def test_label_round_trips_to_the_registry_code():
    for code in ("hi", "mr", "te", "ta", "bn", "gu", "pa", "kn", "ml", "en"):
        assert normalize_language(language_label(code)) == code


# ───────────────────────────── durations ─────────────────────────────


@pytest.mark.parametrize("seconds, rate", [(1.0, 16000), (2.5, 16000), (0.5, 8000), (3.0, 44100)])
def test_wav_duration_from_the_header(seconds, rate):
    assert wav_duration_seconds(wav(seconds, rate)) == pytest.approx(seconds, abs=0.02)


def test_wav_duration_streamed_header_sizes_use_the_real_data_length():
    data = bytearray(wav(2.0))
    data[40:44] = b"\xff\xff\xff\xff"  # a streaming writer's "unknown size"
    assert wav_duration_seconds(bytes(data)) == pytest.approx(2.0, abs=0.02)
    data[40:44] = b"\x00\x00\x00\x00"
    assert wav_duration_seconds(bytes(data)) == pytest.approx(2.0, abs=0.02)


def test_wav_duration_skips_extra_chunks_before_the_data():
    base = wav(1.0)
    extra = b"LIST" + struct.pack("<I", 5) + b"abcde" + b"\x00"  # odd size + pad byte
    with_list = base[:36] + extra + base[36:]
    assert wav_duration_seconds(with_list) == pytest.approx(1.0, abs=0.02)


@pytest.mark.parametrize("data", [b"", b"RIFF", b"not audio at all" * 10, b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 10])
def test_wav_duration_is_none_for_anything_else(data):
    assert wav_duration_seconds(data) is None


def test_audio_duration_only_guesses_for_raw_pcm_when_told():
    raw = pcm(2.0)
    assert audio_duration_seconds(raw) is None
    assert audio_duration_seconds(raw, assume_pcm_16k=True) == pytest.approx(2.0, abs=0.01)
    assert audio_duration_seconds(wav(1.5)) == pytest.approx(1.5, abs=0.02)
    assert audio_duration_seconds(b"") == 0.0


@pytest.mark.parametrize("head", [b"\x1aE\xdf\xa3", b"OggS", b"fLaC", b"ID3\x03", b"\x00\x00\x00\x18ftypmp42"])
def test_audio_duration_never_guesses_for_compressed_containers(head):
    blob = head + b"\x00" * 4000
    assert audio_duration_seconds(blob, assume_pcm_16k=True) is None


def test_estimate_duration_from_text_has_a_floor():
    assert estimate_duration_from_text("") == 2.0
    assert estimate_duration_from_text("hello") == 2.0
    assert estimate_duration_from_text("word " * 25) == pytest.approx(10.0, abs=0.1)


# ───────────────────────────── mime types ─────────────────────────────


@pytest.mark.parametrize(
    "filename, head, mime",
    [
        ("a.bin", b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav"),
        ("a.wav", b"\x1aE\xdf\xa3....", "audio/webm"),  # the bytes win over the name
        ("a.bin", b"OggS....", "audio/ogg"),
        ("a.bin", b"fLaC....", "audio/flac"),
        ("a.bin", b"\x00\x00\x00\x18ftypM4A ", "audio/mp4"),
        ("a.bin", b"ID3\x03....", "audio/mpeg"),
        ("a.bin", b"\xff\xfb\x90\x00", "audio/mpeg"),
        ("note.webm", b"", "audio/webm"),
        ("note.MP3", b"", "audio/mpeg"),
        ("note.m4a", b"", "audio/mp4"),
        ("note.opus", b"", "audio/ogg"),
        ("note.aac", b"", "audio/aac"),
        ("mystery", b"", "audio/wav"),
        (None, b"", "audio/wav"),
    ],
)
def test_audio_mime_type(filename, head, mime):
    assert audio_mime_type(filename, head) == mime


# ───────────────────────────── non-speech and quality ─────────────────────────────


@pytest.mark.parametrize(
    "text",
    ["", "   ", "(no speech detected)", "[Inaudible]", "Error: boom", "Speech API temporarily unreachable", "ConnectTimeout", "The audio is silent."],
)
def test_non_speech_text_is_recognised(text):
    assert is_non_speech_or_error_text(text)


@pytest.mark.parametrize("text", ["Sale deed 2015 mere paas hai", "నాకు నోటీసు వచ్చింది", "Section 138 notice served on 3 March"])
def test_real_speech_is_not_filtered(text):
    assert not is_non_speech_or_error_text(text)


def test_quality_alerts():
    assert "noise" in compute_quality_alert(0.95, 10.0, 0.0).lower()
    assert "[01:05]" in compute_quality_alert(0.5, 30.0, 65.0)
    assert compute_quality_alert(0.95, 30.0, 0.0) is None


def test_snr_estimate_is_bounded_and_orders_loud_above_quiet():
    quiet, loud = estimate_pcm_snr_db(pcm(1.0, amplitude=20)), estimate_pcm_snr_db(pcm(1.0, amplitude=12000))
    assert 10.0 <= quiet < loud <= 38.0
    assert estimate_pcm_snr_db(b"") == 26.0
    assert estimate_pcm_snr_db(b"\x00" * 3200) == 12.0


# ───────────────────────────── the Demo Mode provider ─────────────────────────────


@pytest.mark.parametrize("hint, prefix", [("hi", "HI"), ("te", "TE"), ("mr", "MR"), ("ta", "TA"), ("en", "EN")])
async def test_mock_provider_is_deterministic_and_carries_language_codes(hint, prefix):
    provider = MockSpeechProvider()
    first = await provider.transcribe_audio(b"\x00" * 400, language_hint=hint)
    second = await provider.transcribe_audio(b"\x00" * 400, language_hint=hint)
    assert [s.original_text for s in first.segments] == [s.original_text for s in second.segments]
    assert first.provider == "mock" and first.error_kind is None
    assert first.segments
    last_end = -1.0
    for seg in first.segments:
        assert isinstance(seg, TranscriptSegmentResult)
        assert seg.original_text and seg.translated_text
        assert seg.language in (prefix, f"{prefix}-EN", "EN")  # code-switched turns, or plain English turns
        assert seg.language_code == normalize_language(seg.language)
        assert seg.start_time >= last_end - 0.6 and seg.end_time > seg.start_time
        last_end = seg.start_time
    assert any(s.language.startswith(prefix) for s in first.segments)


async def test_mock_chunk_transcription_needs_no_keys():
    provider = MockSpeechProvider()
    seg = await provider.transcribe_chunk(pcm(2.0), segment_index=0, start_time=4.0, language_hint="hi")
    assert seg.original_text and seg.start_time == 4.0 and seg.end_time > 4.0
    assert seg.language_code == "hi"


def test_merge_of_only_silence_gives_an_empty_segment_with_a_real_duration():
    silent = TranscriptSegmentResult("x", "Client", "EN", "(no speech detected)", "", 0.0, 1.0)
    merged = speech._merge_chunk_segments([silent], pcm(3.0), 2, 12.0)
    assert merged.original_text == "" and merged.source_segment_id == "seg_03"
    assert merged.start_time == 12.0 and merged.end_time == pytest.approx(15.0, abs=0.1)


def test_factory_prefers_sarvam_then_gemini_then_the_mock(monkeypatch):
    monkeypatch.setattr(speech.settings, "SARVAM_API_KEY", "s")
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "g")
    assert speech.get_speech_provider().provider_name == "sarvam"
    monkeypatch.setattr(speech.settings, "SARVAM_API_KEY", "")
    assert speech.get_speech_provider().provider_name == "gemini"
    monkeypatch.setattr(speech.settings, "GEMINI_API_KEY", "")
    assert speech.get_speech_provider().provider_name == "mock"


def test_user_facing_speech_messages_have_no_vendor_or_jargon():
    for msg in (speech.MSG_REQUEST_REJECTED, speech.MSG_BUSY, speech.MSG_BACKUP_USED):
        low = msg.lower()
        assert not any(w in low for w in ("sarvam", "gemini", "model", "llm", "api", "token"))
