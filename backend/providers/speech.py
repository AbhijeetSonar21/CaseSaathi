"""
CaseSaathi Stage 1: SpeechProvider — Voice-to-Text + Language ID + Translation.

Supports:
  - Live Option A: Sarvam AI (model="saaras:v4") with codemix + translate + Indian legal keyterms
  - Live Option B: Gemini Native Audio (google-genai) 1-key fallback
  - Default (No Key): MockSpeechProvider with realistic HI-EN, TE-EN, EN dialogue & quality alerts
"""

from __future__ import annotations

import abc
import asyncio
import base64
import json
import logging
import math
import re
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, Field

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]

from config import settings
from services.languages import english_name, get_language, normalize_language, sarvam_code

logger = logging.getLogger(__name__)

_NON_SPEECH_PATTERNS = (
    "(no speech detected)",
    "[no speech detected]",
    "no speech detected",
    "no spoken words",
    "no spoken dialogue",
    "no clear speech",
    "no dialogue detected",
    "(inaudible)",
    "[inaudible]",
    "(silence)",
    "[silence]",
    "[background noise]",
    "(background noise)",
    "background noise only",
    "only background noise",
    "audio is silent",
    "there is no speech",
    "unable to transcribe",
    "cannot transcribe",
    "could not transcribe",
    "failed to transcribe",
    "speech api temporarily unreachable",
    "sarvam stt request failed",
    "connection timeout",
    "connecttimeout",
    "connecterror",
)


def is_non_speech_or_error_text(text: Optional[str]) -> bool:
    """Return True if STT output represents silence, noise, or an API/provider error."""
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return True
    if cleaned.startswith(("error:", "exception:", "[error", "(error")):
        return True
    return any(pat in cleaned for pat in _NON_SPEECH_PATTERNS)


# ═══════════════════════════════════════════════════════
#  DATA STRUCTURES
# ═══════════════════════════════════════════════════════

@dataclass
class TranscriptSegmentResult:
    """Normalized output of Stage 1 for a single dialogue turn."""

    source_segment_id: str
    speaker: str
    language: str  # HI, TE, EN, HI-EN, TE-EN
    original_text: str
    translated_text: str
    start_time: float
    end_time: float
    confidence: float = 0.94
    snr_db: Optional[float] = 28.0
    quality_alert: Optional[str] = None
    # Registry code of the spoken language ("hi", "mr", "te"...), None when unknown.
    language_code: Optional[str] = None
    # Why there is no text, when the recogniser could not run: "request" (the audio could not be read),
    # "busy" (try again in a moment) or "unavailable" (no credit or quota left, or an outage). None when fine.
    reason: Optional[str] = None


@dataclass
class SpeechTranscriptionResult:
    """Aggregate transcription result for a complete audio clip or session."""

    segments: list[TranscriptSegmentResult]
    detected_languages: list[str]
    provider: str
    warnings: list[str] = field(default_factory=list)
    # None when fine; "request" (audio rejected, retrying won't help), "busy" (try again shortly) or
    # "unavailable" (no credit or quota left, or an outage: typing is the way forward for now).
    error_kind: Optional[str] = None


def format_mm_ss(seconds: float) -> str:
    """Format seconds into MM:SS string."""
    total_sec = max(0, int(seconds))
    mins = total_sec // 60
    secs = total_sec % 60
    return f"{mins:02d}:{secs:02d}"


def compute_quality_alert(
    confidence: float,
    snr_db: Optional[float],
    start_time: float,
) -> Optional[str]:
    """Generate courtroom audio quality alert when noise or low confidence is detected."""
    if snr_db is not None and snr_db < 15.0:
        return "High background noise. Move closer to the microphone."
    if confidence < 0.72:
        return f"Unclear speech at [{format_mm_ss(start_time)}]. Tap to ask for a repeat."
    return None


def estimate_pcm_snr_db(pcm_bytes: bytes) -> float:
    """Estimate rough SNR in dB from 16-bit mono PCM audio bytes."""
    if len(pcm_bytes) < 4:
        return 26.0
    sample_count = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{sample_count}h", pcm_bytes[: sample_count * 2])
    if not samples:
        return 26.0
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    if rms < 1.0:
        return 12.0
    # Normalize against 16-bit floor; scale into realistic 12..36 dB range
    db = 20.0 * math.log10(max(rms, 1.0) / 32768.0) + 52.0
    return round(max(10.0, min(38.0, db)), 1)


# ═══════════════════════════════════════════════════════
#  AUDIO + LANGUAGE HELPERS
# ═══════════════════════════════════════════════════════

def language_label(code: Optional[str]) -> str:
    """Transcript-segment language label: "EN" for English, "<CODE>-EN" for an Indian language
    (speakers code-switch with English; this is the style existing consumers already expect)."""
    norm = normalize_language(code)
    if not norm:
        return "HI-EN"
    return "EN" if norm == "en" else f"{norm.upper()}-EN"


def wav_duration_seconds(data: bytes) -> Optional[float]:
    """Duration from a RIFF/WAVE header (data size / byte rate). None if it isn't a readable WAV."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    byte_rate: Optional[int] = None
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = pos + 8
        if chunk_id == b"fmt " and body + 16 <= len(data):
            _tag, _channels, _rate, byte_rate, _align, _bits = struct.unpack("<HHIIHH", data[body : body + 16])
        elif chunk_id == b"data":
            available = len(data) - body
            # Streamed WAVs write 0 or 0xFFFFFFFF as the size: use what is actually there.
            data_size = size if 0 < size <= available else available
            if byte_rate:
                return round(data_size / byte_rate, 2)
            return None
        pos = body + size + (size & 1)
    return None


def audio_duration_seconds(data: bytes, *, assume_pcm_16k: bool = False) -> Optional[float]:
    """Seconds of audio. WAV: read from the header. Raw PCM (no container): only when the caller says it
    is 16 kHz mono 16-bit (live microphone chunks). Any other container (webm, mp3, ogg, m4a): unknown."""
    if not data:
        return 0.0
    wav = wav_duration_seconds(data)
    if wav is not None:
        return wav
    if assume_pcm_16k and not _looks_like_container(data):
        return round(len(data) / 32000.0, 2)
    return None


def _looks_like_container(data: bytes) -> bool:
    head = data[:12]
    return (
        head[:4] in (b"RIFF", b"OggS", b"fLaC", b"\x1aE\xdf\xa3", b"ID3\x03", b"ID3\x04")
        or head[4:8] == b"ftyp"
        or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    )


def estimate_duration_from_text(text: str) -> float:
    """Spoken-length estimate (about 2.5 words a second) for containers whose length we can't read."""
    words = len((text or "").split())
    return max(2.0, round(words / 2.5, 1))


def audio_mime_type(filename: Optional[str], data: bytes = b"") -> str:
    """MIME type from the magic bytes first, then the file name. Defaults to WAV."""
    head = data[:12]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "audio/webm"
    if head[:4] == b"OggS":
        return "audio/ogg"
    if head[:4] == b"fLaC":
        return "audio/flac"
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    name = (filename or "").lower()
    for ext, mime in (
        (".webm", "audio/webm"),
        (".mp3", "audio/mpeg"),
        (".ogg", "audio/ogg"),
        (".opus", "audio/ogg"),
        (".m4a", "audio/mp4"),
        (".mp4", "audio/mp4"),
        (".flac", "audio/flac"),
        (".aac", "audio/aac"),
        (".wav", "audio/wav"),
    ):
        if name.endswith(ext):
            return mime
    return "audio/wav"


# ═══════════════════════════════════════════════════════
#  PROVIDER INTERFACE
# ═══════════════════════════════════════════════════════

class SpeechProvider(abc.ABC):
    """Abstract interface for Stage 1 Speech-to-Text providers."""

    provider_name: str = "base"

    @abc.abstractmethod
    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
    ) -> SpeechTranscriptionResult:
        """Transcribe an uploaded audio file into timestamped segments."""

    @abc.abstractmethod
    async def transcribe_chunk(
        self,
        chunk_bytes: bytes,
        segment_index: int,
        start_time: float,
        language_hint: Optional[str] = None,
    ) -> TranscriptSegmentResult:
        """Transcribe a single live microphone audio chunk."""

    @abc.abstractmethod
    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        """Return realistic code-switched dialogue segments for live demo streaming."""


# ═══════════════════════════════════════════════════════
#  MOCK SPEECH PROVIDER (ZERO-KEY DEMO MODE)
# ═══════════════════════════════════════════════════════

# ── Demo Mode conversation scripts ──────────────────────────────────────────────
# A seeded case replays its own seeded consultation (so what is "heard" matches its record); any other case,
# and audio with no case attached, gets a neutral consultation naming no person, place or case number. The
# language picks the wording: the seed language keeps the original code-switched text, English is plain
# English, other core languages use verified translations. Built by scripts/build_demo_dialogues.py.

_DIALOGUE_FILE = Path(__file__).resolve().parents[1] / "data" / "demo_dialogues.json"
_dialogues_cache: Optional[dict] = None

DEMO_NEUTRAL_EN: list[tuple[str, str]] = [
    ("Client", "Good morning, sir. I received a legal notice dated 3 March 2026 and I am worried about it."),
    ("Advocate", "Please show me the notice. Does it ask for a reply within a fixed time?"),
    ("Client", "Yes, it asks for a reply within 15 days. I have the notice and the agreement we signed."),
    ("Client", "I also have the payment receipts. The messages with the other side are on my phone, and I can share them today."),
    ("Advocate", "Good. I will prepare the reply and send it by registered post. Please keep all the original papers safe until our next meeting."),
    ("Advocate", "Before we meet again, please write down the dates of every payment and every conversation, in order."),
]
DEMO_NEUTRAL_TIMES: list[tuple[float, float]] = [(0.0, 8.0), (8.5, 14.0), (14.5, 26.0), (26.5, 38.0), (38.5, 52.0), (52.5, 62.0)]
DEMO_NOISY_INDEX = 3  # one turn is replayed as hard to hear, to show the audio-quality alert
DEMO_NOISY_CONFIDENCE = 0.68
DEMO_NOISY_SNR = 13.8


def _builtin_neutral_script() -> dict:
    segments = []
    for i, ((speaker, en), (start, end)) in enumerate(zip(DEMO_NEUTRAL_EN, DEMO_NEUTRAL_TIMES)):
        noisy = i == DEMO_NOISY_INDEX
        segments.append({
            "speaker": speaker, "language": "EN", "original": en, "en": en, "t": {}, "start": start, "end": end,
            "confidence": DEMO_NOISY_CONFIDENCE if noisy else 0.96, "snr": DEMO_NOISY_SNR if noisy else 30.0,
        })
    return {"seed_language": "en", "segments": segments}


def _load_demo_dialogues() -> dict:
    """{"cases": {key: script}, "neutral": script}. Falls back to the built-in neutral script (English only)."""
    global _dialogues_cache
    if _dialogues_cache is None:
        try:
            data = json.loads(_DIALOGUE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        neutral = data.get("neutral") or _builtin_neutral_script()
        _dialogues_cache = {"cases": data.get("cases") or {}, "neutral": neutral}
    return _dialogues_cache


def _demo_script_for(case_context) -> dict:
    """The seeded script whose identifying words ALL occur in the case title/context, else the neutral script."""
    if isinstance(case_context, dict):
        haystack = " ".join(str(v) for v in case_context.values() if v)
    else:
        haystack = str(case_context or "")
    haystack = haystack.lower()
    data = _load_demo_dialogues()
    for script in data["cases"].values():
        words = [w.lower() for w in script.get("match") or []]
        if words and all(re.search(rf"\b{re.escape(w)}\b", haystack) for w in words):
            return script
    return data["neutral"]


def _demo_rows(script: dict, lang_code: str) -> list[tuple]:
    """Segment rows (speaker, label, original, english, start, end, confidence, snr) for one language."""
    rows = []
    for seg in script.get("segments") or []:
        translations = seg.get("t") or {}
        if lang_code == "en":
            original, label = seg["en"], "EN"
        elif lang_code in translations:
            original, label = translations[lang_code], language_label(lang_code)
        else:
            original, label = seg["original"], seg["language"]
        rows.append((seg["speaker"], label, original, seg["en"], float(seg["start"]), float(seg["end"]),
                     float(seg.get("confidence", 0.94)), float(seg.get("snr", 28.0))))
    return rows


class MockSpeechProvider(SpeechProvider):
    """
    Deterministic speech provider for Demo Mode (no keys).
    Replays a scripted consultation with speaker turns, code-switching and one hard-to-hear turn (so the
    audio-quality alert can be shown). The script follows the CASE and the chosen language, never the
    language alone: see _demo_script_for. Audio with no case attached gets the neutral consultation.
    """

    provider_name = "mock"

    def _to_segment(
        self,
        index: int,
        row: tuple[str, str, str, str, float, float, float, float],
    ) -> TranscriptSegmentResult:
        speaker, lang, orig, trans, start_t, end_t, conf, snr = row
        alert = compute_quality_alert(conf, snr, start_t)
        return TranscriptSegmentResult(
            source_segment_id=f"seg_{index + 1:02d}",
            speaker=speaker,
            language=lang,
            original_text=orig,
            translated_text=trans,
            start_time=start_t,
            end_time=end_t,
            confidence=conf,
            snr_db=snr,
            quality_alert=alert,
            language_code=normalize_language(lang),
        )

    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        lang = normalize_language(case_language) or "hi"
        rows = _demo_rows(_demo_script_for(case_context), lang)
        return [self._to_segment(i, row) for i, row in enumerate(rows)]

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
    ) -> SpeechTranscriptionResult:
        segments = self.get_demo_stream_segments(case_language=language_hint or "hi")
        warnings = [s.quality_alert for s in segments if s.quality_alert]
        langs = sorted({s.language for s in segments})
        return SpeechTranscriptionResult(
            segments=segments,
            detected_languages=langs,
            provider=self.provider_name,
            warnings=warnings,
        )

    async def transcribe_chunk(
        self,
        chunk_bytes: bytes,
        segment_index: int,
        start_time: float,
        language_hint: Optional[str] = None,
    ) -> TranscriptSegmentResult:
        snr = estimate_pcm_snr_db(chunk_bytes)
        pool = self.get_demo_stream_segments(case_language=language_hint or "hi")
        template = pool[segment_index % len(pool)]
        duration = max(4.0, len(chunk_bytes) / 32000.0)
        end_time = round(start_time + duration, 1)
        conf = 0.70 if snr < 15.0 else template.confidence
        alert = compute_quality_alert(conf, snr, start_time)
        return TranscriptSegmentResult(
            source_segment_id=f"seg_{segment_index + 1:02d}",
            speaker=template.speaker,
            language=template.language,
            original_text=template.original_text,
            translated_text=template.translated_text,
            start_time=round(start_time, 1),
            end_time=end_time,
            confidence=conf,
            snr_db=snr,
            quality_alert=alert,
            language_code=template.language_code,
        )


# ═══════════════════════════════════════════════════════
#  SARVAM AI SPEECH PROVIDER (LIVE OPTION A — BEST INDIAN ACCURACY)
# ═══════════════════════════════════════════════════════

_sarvam_clients: dict[tuple[int, bool, bool], httpx.AsyncClient] = {}
_sarvam_failures = 0
_sarvam_cooldown_until = 0.0
_SARVAM_COOLDOWN_SECONDS = 90.0
# HTTP 402 means the account has no credit left: every call would fail the same way, so Sarvam is skipped for
# a while (the backup recogniser is used when there is one) instead of being tried, and failing, on each request.
_sarvam_account_blocked_until = 0.0
_SARVAM_ACCOUNT_BLOCK_SECONDS = 600.0

# Plain-language messages shown to the user. No vendor or model names.
MSG_REQUEST_REJECTED = "Speech recognition couldn't read this audio. Try again, or type it."
MSG_BUSY = "Speech recognition is busy. Try again in a moment."
MSG_BACKUP_USED = "Transcribed with the backup recogniser. Please review."
MSG_UNAVAILABLE = "Voice transcription is temporarily unavailable. Type it instead, or try again later."
# Used only where the audio really was kept (a full recording), so the sentence is true.
MSG_UNAVAILABLE_SAVED = "Voice transcription is temporarily unavailable. Your audio is saved. Type or try again later."


class SarvamRequestError(Exception):
    """Sarvam rejected the request (4xx other than 429). Retrying the same audio will not help."""

    def __init__(self, status_code: int, message: str = ""):
        super().__init__(f"HTTP {status_code}: {message[:200]}")
        self.status_code = status_code


class SarvamBusyError(Exception):
    """Sarvam is rate limiting or failing (429 / 5xx). Worth failing over to another recogniser."""

    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _get_sarvam_client(use_env: bool, force_ipv4: bool) -> httpx.AsyncClient:
    """Return a loop-scoped pooled HTTP/1.1 AsyncClient for Sarvam STT."""
    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, use_env, force_ipv4)
    client = _sarvam_clients.get(key)
    if client is None or client.is_closed:
        transport = (
            httpx.AsyncHTTPTransport(local_address="0.0.0.0")
            if force_ipv4
            else httpx.AsyncHTTPTransport()
        )
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=5.0),
            http2=False,
            follow_redirects=True,
            trust_env=use_env,
            transport=transport,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        _sarvam_clients[key] = client
    return client


def _mark_sarvam_success() -> None:
    global _sarvam_failures, _sarvam_cooldown_until, _sarvam_account_blocked_until
    _sarvam_failures = 0
    _sarvam_cooldown_until = 0.0
    _sarvam_account_blocked_until = 0.0


def _sarvam_account_blocked() -> bool:
    return time.monotonic() < _sarvam_account_blocked_until


def _mark_sarvam_account_blocked(status: int = 402) -> None:
    """402 (no credit left) or 401/403 (key not accepted): an account problem. Not an outage of the service and not the audio's fault."""
    global _sarvam_account_blocked_until
    if not _sarvam_account_blocked():
        logger.warning("Sarvam STT account problem (HTTP %d: no credit or key not accepted); using the backup recogniser for %.0fs", status, _SARVAM_ACCOUNT_BLOCK_SECONDS)
    _sarvam_account_blocked_until = time.monotonic() + _SARVAM_ACCOUNT_BLOCK_SECONDS


def _mark_sarvam_network_failure(exc: Exception) -> None:
    """Count a network / 5xx failure. 4xx and 429 are not outages and never open the cooldown."""
    global _sarvam_failures, _sarvam_cooldown_until
    _sarvam_failures += 1
    if _sarvam_failures >= 2:
        _sarvam_cooldown_until = time.monotonic() + _SARVAM_COOLDOWN_SECONDS
        logger.warning(
            "Sarvam STT unreachable (%r); entering %.0fs failover cooldown",
            exc,
            _SARVAM_COOLDOWN_SECONDS,
        )


def _merge_chunk_segments(
    segments: list[TranscriptSegmentResult],
    chunk_bytes: bytes,
    segment_index: int,
    start_time: float,
) -> TranscriptSegmentResult:
    duration = max(2.0, round(audio_duration_seconds(chunk_bytes, assume_pcm_16k=True) or 0.0, 1))
    valid = [s for s in segments if not is_non_speech_or_error_text(s.original_text)]
    if not valid:
        base = segments[0]
        base.source_segment_id = f"seg_{segment_index + 1:02d}"
        base.original_text = ""
        base.translated_text = ""
        base.start_time = round(start_time, 1)
        base.end_time = round(start_time + duration, 1)
        return base

    primary = valid[0]
    merged_orig = " ".join(s.original_text.strip() for s in valid if s.original_text.strip())
    merged_trans = " ".join(
        (s.translated_text or s.original_text).strip()
        for s in valid
        if (s.translated_text or s.original_text).strip()
    )
    avg_conf = sum(s.confidence for s in valid) / len(valid)
    merged_alert = next((s.quality_alert for s in valid if s.quality_alert), None)
    return TranscriptSegmentResult(
        source_segment_id=f"seg_{segment_index + 1:02d}",
        speaker=primary.speaker,
        language=primary.language,
        original_text=merged_orig,
        translated_text=merged_trans or merged_orig,
        start_time=round(start_time, 1),
        end_time=round(start_time + duration, 1),
        confidence=round(avg_conf, 3),
        snr_db=primary.snr_db,
        quality_alert=merged_alert or compute_quality_alert(avg_conf, primary.snr_db, start_time),
        language_code=primary.language_code,
    )


def _empty_result(
    provider: str,
    audio_bytes: bytes,
    *,
    message: Optional[str] = None,
    error_kind: Optional[str] = None,
    language_code: Optional[str] = None,
) -> SpeechTranscriptionResult:
    """No usable text. `message` (plain language) is surfaced as the warning; nothing is invented."""
    dur = audio_duration_seconds(audio_bytes, assume_pcm_16k=False) or 2.0
    seg = TranscriptSegmentResult(
        source_segment_id="seg_01",
        speaker="Client",
        language="EN",
        original_text="",
        translated_text="",
        start_time=0.0,
        end_time=max(2.0, round(dur, 1)),
        confidence=0.0,
        snr_db=estimate_pcm_snr_db(audio_bytes),
        quality_alert=message,
        language_code=language_code,
        reason=error_kind,
    )
    return SpeechTranscriptionResult(
        segments=[seg],
        detected_languages=[],
        provider=provider,
        warnings=[message] if message else [],
        error_kind=error_kind,
    )


class SarvamSpeechProvider(SpeechProvider):
    """
    Live Indian Speech-to-Text via Sarvam AI (`model="saaras:v4"`).
    Runs `codemix` (as spoken) and `translate` (English) calls in parallel and biases vocabulary
    with Indian legal keyterms (documented JSON-array field).
    """

    provider_name = "sarvam"

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_url = settings.SARVAM_BASE_URL.rstrip("/")
        self.model = settings.SARVAM_STT_MODEL
        self.keyterms = settings.SARVAM_KEYTERMS
        self._fallback = MockSpeechProvider()

    @staticmethod
    def _normalize_lang(code: Optional[str]) -> str:
        """Transcript-segment language label, e.g. "HI-EN" (kept for existing consumers)."""
        return language_label(normalize_language(code))

    def _keyterms_field(self) -> Optional[str]:
        """JSON array string, max 50 terms x 64 chars (saaras:v4 only), as documented."""
        if not str(self.model).startswith("saaras:v4"):
            return None
        terms: list[str] = []
        for t in self.keyterms or []:
            t = (t or "").strip()
            if t and len(t) <= 64 and t not in terms:
                terms.append(t)
            if len(terms) >= 50:
                break
        return json.dumps(terms, ensure_ascii=False) if terms else None

    async def _call_sarvam_stt(
        self,
        audio_bytes: bytes,
        mode: str,
        filename: str = "audio.wav",
        language_code: str = "unknown",
        use_keyterms: bool = True,
    ) -> dict:
        headers = {"api-subscription-key": self.api_key}
        data = {
            "model": self.model,
            "language_code": language_code or "unknown",
            "mode": mode,
        }
        kt = self._keyterms_field() if use_keyterms else None
        if kt:
            data["keyterms"] = kt
        files = {"file": (filename, audio_bytes, audio_mime_type(filename, audio_bytes))}
        last_exc: Optional[Exception] = None
        for use_env, force_ipv4 in ((False, True), (True, False)):
            try:
                client = _get_sarvam_client(use_env=use_env, force_ipv4=force_ipv4)
                resp = await client.post(
                    f"{self.base_url}/speech-to-text",
                    headers=headers,
                    data=data,
                    files=files,
                )
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                last_exc = exc
                continue
            except httpx.TransportError as exc:
                last_exc = exc
                continue

            if resp.status_code >= 400:
                logger.warning("Sarvam STT HTTP %d: %s", resp.status_code, resp.text[:200])
                if resp.status_code == 429:
                    raise SarvamBusyError(429)
                if resp.status_code in (401, 402, 403):
                    # no credit (402), or the key is not accepted (401/403): the same account problem, whatever the audio is
                    _mark_sarvam_account_blocked(resp.status_code)
                    raise SarvamBusyError(resp.status_code)
                if resp.status_code >= 500:
                    _mark_sarvam_network_failure(SarvamBusyError(resp.status_code))
                    raise SarvamBusyError(resp.status_code)
                raise SarvamRequestError(resp.status_code, resp.text)
            _mark_sarvam_success()
            try:
                return resp.json()
            except ValueError as exc:
                raise SarvamBusyError(502) from exc
        assert last_exc is not None
        _mark_sarvam_network_failure(last_exc)
        raise last_exc

    async def _gemini_failover(
        self, audio_bytes: bytes, language_hint: Optional[str], filename: str
    ) -> Optional[SpeechTranscriptionResult]:
        """The backup recognisers, in order: on this computer (no quota, nothing leaves the machine), then Gemini."""
        if settings.has_local_speech:
            local = await LocalSpeechProvider().transcribe_audio(
                audio_bytes, language_hint=language_hint, filename=filename, _failover=True
            )
            if local.error_kind is None or not (settings.has_gemini and types is not None):
                return local
        if not (settings.has_gemini and types is not None):
            return None
        gemini_stt = GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip())
        return await gemini_stt.transcribe_audio(
            audio_bytes, language_hint=language_hint, filename=filename, _failover=True
        )

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
    ) -> SpeechTranscriptionResult:
        if not audio_bytes or len(audio_bytes) < 100:
            return _empty_result(self.provider_name, audio_bytes or b"", message=MSG_REQUEST_REJECTED, error_kind="request")

        if _sarvam_account_blocked():
            failover = await self._gemini_failover(audio_bytes, language_hint, filename)
            if failover is not None:
                return failover
            return _empty_result(self.provider_name, audio_bytes, message=MSG_UNAVAILABLE, error_kind="unavailable")

        if time.monotonic() < _sarvam_cooldown_until:
            failover = await self._gemini_failover(audio_bytes, language_hint, filename)
            if failover is not None:
                return failover

        hint_code = normalize_language(language_hint)
        sar_lang = sarvam_code(hint_code) if hint_code else None
        sar_lang = sar_lang or "unknown"
        english_only = hint_code == "en"

        calls = [self._call_sarvam_stt(audio_bytes, mode="codemix", filename=filename, language_code=sar_lang)]
        if not english_only:
            calls.append(self._call_sarvam_stt(audio_bytes, mode="translate", filename=filename, language_code=sar_lang))
        outcomes = await asyncio.gather(*calls, return_exceptions=True)
        hint_lang = get_language(hint_code) if hint_code else None
        if hint_lang is not None and hint_lang.tier != "core" and all(isinstance(o, SarvamRequestError) for o in outcomes):
            # An extended language the service may not take by code (Bodo, Santali...): once, let it detect the language.
            # Core languages are never retried: there a rejection means the audio itself was refused.
            logger.info("speech service refused language %s; retrying with automatic detection", sar_lang)
            sar_lang = "unknown"
            calls = [self._call_sarvam_stt(audio_bytes, mode="codemix", filename=filename, language_code=sar_lang)]
            if not english_only:
                calls.append(self._call_sarvam_stt(audio_bytes, mode="translate", filename=filename, language_code=sar_lang))
            outcomes = await asyncio.gather(*calls, return_exceptions=True)
        codemix_res = outcomes[0]
        translate_res = outcomes[1] if len(outcomes) > 1 else None

        cm_dict = codemix_res if isinstance(codemix_res, dict) else None
        tr_dict = translate_res if isinstance(translate_res, dict) else None
        if english_only and cm_dict is not None:
            tr_dict = cm_dict

        # Vocabulary hints bias recognition so strongly that noise can come back as a legal term
        # (a tone decoded as "BNS."). A very short result is therefore double-checked without the hints:
        # if nothing is heard without them, it was not speech and nothing is recorded.
        if cm_dict is not None and self._keyterms_field():
            short_text = (cm_dict.get("transcript") or "").strip()
            if short_text and len(short_text.split()) <= 4:
                try:
                    plain = await self._call_sarvam_stt(
                        audio_bytes, mode="codemix", filename=filename, language_code=sar_lang, use_keyterms=False
                    )
                    if is_non_speech_or_error_text((plain.get("transcript") or "").strip()):
                        logger.info("dropped a short transcript that only appeared with vocabulary hints")
                        cm_dict = {**cm_dict, "transcript": ""}
                        tr_dict = cm_dict if english_only else ({**tr_dict, "transcript": ""} if tr_dict else None)
                except Exception as exc:  # keep the original result if the check itself fails
                    logger.debug("keyterm double-check skipped: %r", exc)

        if cm_dict is None and tr_dict is None:
            errors = [o for o in outcomes if isinstance(o, BaseException)]
            all_rejected = bool(errors) and all(isinstance(e, SarvamRequestError) for e in errors)
            if all_rejected:
                logger.warning("Sarvam STT rejected the audio: %r", errors[0])
                return _empty_result(self.provider_name, audio_bytes, message=MSG_REQUEST_REJECTED, error_kind="request")
            logger.warning("Sarvam STT unavailable (%r); checking backup recogniser", errors[0] if errors else None)
            failover = await self._gemini_failover(audio_bytes, language_hint, filename)
            if failover is not None:
                return failover
            if _sarvam_account_blocked() or time.monotonic() < _sarvam_cooldown_until:
                # no credit, or an outage that has already repeated: say so, instead of "busy, try again in a moment"
                return _empty_result(self.provider_name, audio_bytes, message=MSG_UNAVAILABLE, error_kind="unavailable")
            return _empty_result(self.provider_name, audio_bytes, message=MSG_BUSY, error_kind="busy")

        primary_dict = cm_dict or tr_dict or {}
        if cm_dict is not None:
            orig_text = (cm_dict.get("transcript") or "").strip()
            trans_text = ((tr_dict or {}).get("transcript") or orig_text).strip() if tr_dict else orig_text
            lang_src = cm_dict.get("language_code") or (tr_dict or {}).get("language_code")
        else:
            # Only the English translation came back: the original wording is unavailable.
            orig_text = (tr_dict.get("transcript") or "").strip()
            trans_text = orig_text
            lang_src = None
            hint_code = "en"
        if is_non_speech_or_error_text(orig_text):
            orig_text = ""
        if is_non_speech_or_error_text(trans_text):
            trans_text = orig_text

        det_code = normalize_language(lang_src) or hint_code
        label = language_label(det_code) if det_code else "HI-EN"
        snr = estimate_pcm_snr_db(audio_bytes)
        prob = primary_dict.get("language_probability")
        if orig_text:
            conf = round(0.6 + 0.35 * float(prob), 3) if isinstance(prob, (int, float)) and 0.0 <= prob <= 1.0 else 0.92
        else:
            conf = 0.0
        alert = compute_quality_alert(conf, snr, 0.0) if orig_text else None
        dur = audio_duration_seconds(audio_bytes) or estimate_duration_from_text(orig_text)

        seg = TranscriptSegmentResult(
            source_segment_id="seg_01",
            speaker="Client",
            language=label,
            original_text=orig_text,
            translated_text=trans_text or orig_text,
            start_time=0.0,
            end_time=max(2.0, round(dur, 1)),
            confidence=conf,
            snr_db=snr,
            quality_alert=alert,
            language_code=det_code,
        )
        return SpeechTranscriptionResult(
            segments=[seg],
            detected_languages=[label] if orig_text else [],
            provider=self.provider_name,
            warnings=[alert] if alert else [],
        )

    async def transcribe_chunk(
        self,
        chunk_bytes: bytes,
        segment_index: int,
        start_time: float,
        language_hint: Optional[str] = None,
    ) -> TranscriptSegmentResult:
        wav_bytes = chunk_bytes if chunk_bytes[:4] == b"RIFF" else _wrap_pcm_as_wav(chunk_bytes)
        res = await self.transcribe_audio(wav_bytes, language_hint=language_hint)
        return _merge_chunk_segments(res.segments, chunk_bytes, segment_index, start_time)

    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        return self._fallback.get_demo_stream_segments(case_language, case_context)


# ═══════════════════════════════════════════════════════
#  GEMINI NATIVE AUDIO PROVIDER (LIVE OPTION B — 1-KEY / BACKUP RECOGNISER)
# ═══════════════════════════════════════════════════════

# Confidence is NOT reported by the model. Use a fixed, slightly cautious value rather than
# a model-invented number, and compute all timing locally.
_GEMINI_STT_CONFIDENCE = 0.8


class _GeminiSpeechSegment(BaseModel):
    speaker: Literal["Advocate", "Client"] = "Client"
    original_text: str = ""
    english_text: str = ""


class _GeminiSpeechOutput(BaseModel):
    language_code: Optional[str] = None
    segments: list[_GeminiSpeechSegment] = Field(default_factory=list)


class GeminiSpeechProvider(SpeechProvider):
    """
    Gemini native audio, called through the shared gateway (model fallback, bounded time).
    Used when only a Gemini key is present, and as the backup when Sarvam is unavailable.
    """

    provider_name = "gemini"

    def __init__(self, api_key: str):
        # The gateway owns the Gemini client; the key argument is kept for interface compatibility.
        self.api_key = api_key
        self._fallback = MockSpeechProvider()

    @staticmethod
    def _instruction(language_hint: Optional[str]) -> str:
        hint = normalize_language(language_hint)
        hint_line = (
            f" The speaker is most likely using {english_name(hint)} (code {hint})." if hint else ""
        )
        return (
            "You are an Indian legal court transcription assistant. The audio may be in any Indian language "
            "or English, with mid-sentence code-switching." + hint_line + " Legal vocabulary hints: "
            + ", ".join(settings.SARVAM_KEYTERMS)
            + ". Transcribe ONLY actual spoken human speech. Return JSON with: language_code (short code of the main "
            "language: en, hi, mr, te, ta, kn, ml, gu, bn, pa, od, ur, ...), and segments: a list in time order, one per "
            "speaker turn or natural group of sentences, each with speaker (Advocate or Client), original_text (exactly as "
            "spoken: Indian-language words in their native script, English words in Latin script; copy names, numbers, "
            "dates and section numbers exactly) and english_text (a faithful English translation). If the audio is silent, "
            "unclear, or only background noise, return an empty segments list. NEVER write placeholder phrases such as "
            "'no speech detected' or 'inaudible'."
        )

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
        _failover: bool = False,
    ) -> SpeechTranscriptionResult:
        if not audio_bytes or len(audio_bytes) < 100:
            return _empty_result(self.provider_name, audio_bytes or b"", message=MSG_REQUEST_REJECTED, error_kind="request")
        if types is None:
            return _empty_result(self.provider_name, audio_bytes, message=MSG_BUSY, error_kind="busy")

        from services import ai_gateway  # local import: keeps module import order simple

        mime = audio_mime_type(filename, audio_bytes)
        result = await ai_gateway.generate_json(
            "intake",
            prompt=[types.Part.from_bytes(data=audio_bytes, mime_type=mime), self._instruction(language_hint)],
            schema=_GeminiSpeechOutput,
            temperature=0.0,
            timeout_s=45,
            mock=None,
        )
        if not result.ok or result.data is None:
            logger.warning("Gemini audio transcription failed: %s", result.error)
            err = str(result.error or "").lower()
            out_of_quota = any(w in err for w in ("resource_exhausted", "quota", "billing", "credit", "429"))
            if out_of_quota or (_failover and _sarvam_account_blocked()):
                return _empty_result(self.provider_name, audio_bytes, message=MSG_UNAVAILABLE, error_kind="unavailable")
            return _empty_result(self.provider_name, audio_bytes, message=MSG_BUSY, error_kind="busy")

        out: _GeminiSpeechOutput = result.data
        det_code = normalize_language(out.language_code) or normalize_language(language_hint)
        label = language_label(det_code) if det_code else "HI-EN"
        usable = [s for s in out.segments if s.original_text.strip() and not is_non_speech_or_error_text(s.original_text)]
        if not usable:
            return _empty_result(self.provider_name, audio_bytes)

        total_dur = audio_duration_seconds(audio_bytes) or estimate_duration_from_text(
            " ".join(s.original_text for s in usable)
        )
        total_dur = max(2.0, total_dur)
        weights = [max(1, len(s.original_text)) for s in usable]
        total_w = float(sum(weights))
        snr = estimate_pcm_snr_db(audio_bytes)
        segments: list[TranscriptSegmentResult] = []
        cursor = 0.0
        warnings: list[str] = []
        for idx, (s, w) in enumerate(zip(usable, weights)):
            start_t = round(total_dur * cursor / total_w, 1)
            cursor += w
            end_t = round(total_dur * cursor / total_w, 1)
            orig = s.original_text.strip()
            trans = (s.english_text or "").strip() or orig
            if is_non_speech_or_error_text(trans):
                trans = orig
            alert = compute_quality_alert(_GEMINI_STT_CONFIDENCE, snr, start_t)
            if alert:
                warnings.append(alert)
            segments.append(
                TranscriptSegmentResult(
                    source_segment_id=f"seg_{idx + 1:02d}",
                    speaker=s.speaker,
                    language=label,
                    original_text=orig,
                    translated_text=trans,
                    start_time=start_t,
                    end_time=max(end_t, round(start_t + 0.5, 1)),
                    confidence=_GEMINI_STT_CONFIDENCE,
                    snr_db=snr,
                    quality_alert=alert,
                    language_code=det_code,
                )
            )
        if _failover:
            warnings.insert(0, MSG_BACKUP_USED)
        return SpeechTranscriptionResult(
            segments=segments,
            detected_languages=[label],
            provider=self.provider_name,
            warnings=warnings,
        )

    async def transcribe_chunk(
        self,
        chunk_bytes: bytes,
        segment_index: int,
        start_time: float,
        language_hint: Optional[str] = None,
    ) -> TranscriptSegmentResult:
        # Wrap raw 16kHz mono PCM in a minimal WAV header if not already WAV
        wav_bytes = chunk_bytes if chunk_bytes[:4] == b"RIFF" else _wrap_pcm_as_wav(chunk_bytes)
        res = await self.transcribe_audio(wav_bytes, language_hint=language_hint)
        return _merge_chunk_segments(res.segments, chunk_bytes, segment_index, start_time)

    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        return self._fallback.get_demo_stream_segments(case_language, case_context)


def _wrap_pcm_as_wav(pcm_data: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes with a 44-byte RIFF/WAV header."""
    data_size = len(pcm_data)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + pcm_data


# ═══════════════════════════════════════════════════════
#  ON-DEVICE RECOGNISER (LIVE OPTION C — RUNS ON THIS COMPUTER)
# ═══════════════════════════════════════════════════════

# A segment the recogniser itself thinks is silence, and is not confident about, is dropped: this is how
# Whisper-family models hallucinate stock phrases ("Thank you for watching", "धन्यवाद") over silence.
_LOCAL_NO_SPEECH = 0.6
_LOCAL_LOW_LOGPROB = -1.0


def _local_confidence(seg: dict) -> float:
    lp = seg.get("avg_logprob")
    if isinstance(lp, (int, float)):
        return round(max(0.3, min(0.97, math.exp(float(lp)))), 3)
    conf = seg.get("confidence")
    return round(float(conf), 3) if isinstance(conf, (int, float)) else 0.85


class LocalSpeechProvider(SpeechProvider):
    """
    Speech-to-text on this computer: the `speech` container (OpenAI-compatible /v1/audio/transcriptions).
    The English rendering comes from the translation service (on-device model when no cloud engine is set),
    so a transcript has the same two columns as with the cloud recogniser.
    """

    provider_name = "local"

    def __init__(self) -> None:
        self._fallback = MockSpeechProvider()

    async def _english(self, text: str, code: Optional[str]) -> str:
        if not text or not code or code == "en":
            return text
        try:
            from services import translation as T

            out = await asyncio.wait_for(T.translate_text(text, "en", source_language=code, use_cache=True), timeout=60)
            return (out.text or "").strip() or text
        except Exception as exc:  # the original wording is still recorded; English can be produced later
            logger.info("on-device transcript translation skipped: %r", exc)
            return text

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
        _failover: bool = False,
    ) -> SpeechTranscriptionResult:
        from providers import local_ai

        if not audio_bytes or len(audio_bytes) < 100:
            return _empty_result(self.provider_name, audio_bytes or b"", message=MSG_REQUEST_REJECTED, error_kind="request")
        hint = normalize_language(language_hint)
        mime = audio_mime_type(filename, audio_bytes)
        dur_guess = audio_duration_seconds(audio_bytes) or 30.0
        try:
            data = await local_ai.transcribe(
                audio_bytes, filename=filename, mime=mime, language=hint, timeout_s=max(60.0, min(900.0, dur_guess * 3.0))
            )
        except local_ai.LocalUnavailable as exc:
            logger.warning("on-device speech recogniser unavailable: %s", exc)
            return _empty_result(self.provider_name, audio_bytes, message=MSG_UNAVAILABLE, error_kind="unavailable")
        except ValueError as exc:
            logger.warning("on-device speech recogniser rejected the audio: %s", exc)
            return _empty_result(self.provider_name, audio_bytes, message=MSG_REQUEST_REJECTED, error_kind="request")

        det_code = normalize_language(data.get("language")) or hint
        label = language_label(det_code) if det_code else "HI-EN"
        raw_segments = data.get("segments") or []
        if not raw_segments and (data.get("text") or "").strip():
            raw_segments = [{"start": 0.0, "end": float(data.get("duration") or dur_guess), "text": data.get("text")}]
        usable: list[dict] = []
        for seg in raw_segments:
            text = (seg.get("text") or "").strip()
            if not text or is_non_speech_or_error_text(text):
                continue
            nsp, lp = seg.get("no_speech_prob"), seg.get("avg_logprob")
            if isinstance(nsp, (int, float)) and isinstance(lp, (int, float)) and nsp > _LOCAL_NO_SPEECH and lp < _LOCAL_LOW_LOGPROB:
                continue
            usable.append(seg)
        if not usable:
            return _empty_result(self.provider_name, audio_bytes, language_code=det_code)

        snr = estimate_pcm_snr_db(audio_bytes)
        english = await self._english(" ".join((s.get("text") or "").strip() for s in usable), det_code)
        segments: list[TranscriptSegmentResult] = []
        warnings: list[str] = []
        # One English rendering for the clip, split back over the segments by length so each row keeps its timing.
        eng_parts = _split_like(english, [(s.get("text") or "").strip() for s in usable]) if english else []
        for idx, seg in enumerate(usable):
            orig = (seg.get("text") or "").strip()
            conf = _local_confidence(seg)
            start_t = round(float(seg.get("start") or 0.0), 1)
            end_t = round(float(seg.get("end") or start_t + 0.5), 1)
            alert = compute_quality_alert(conf, snr, start_t)
            if alert:
                warnings.append(alert)
            trans = eng_parts[idx] if idx < len(eng_parts) and eng_parts[idx] else orig
            segments.append(
                TranscriptSegmentResult(
                    source_segment_id=f"seg_{idx + 1:02d}",
                    speaker="Client",
                    language=label,
                    original_text=orig,
                    translated_text=trans,
                    start_time=start_t,
                    end_time=max(end_t, round(start_t + 0.5, 1)),
                    confidence=conf,
                    snr_db=snr,
                    quality_alert=alert,
                    language_code=det_code,
                )
            )
        if _failover:
            warnings.insert(0, MSG_BACKUP_USED)
        return SpeechTranscriptionResult(
            segments=segments, detected_languages=[label], provider=self.provider_name, warnings=warnings
        )

    async def transcribe_chunk(
        self,
        chunk_bytes: bytes,
        segment_index: int,
        start_time: float,
        language_hint: Optional[str] = None,
    ) -> TranscriptSegmentResult:
        wav_bytes = chunk_bytes if chunk_bytes[:4] == b"RIFF" else _wrap_pcm_as_wav(chunk_bytes)
        res = await self.transcribe_audio(wav_bytes, language_hint=language_hint)
        if res.error_kind and settings.has_gemini and types is not None:
            res = await GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip()).transcribe_audio(
                wav_bytes, language_hint=language_hint, _failover=True
            )
        return _merge_chunk_segments(res.segments, chunk_bytes, segment_index, start_time)

    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        return self._fallback.get_demo_stream_segments(case_language, case_context)


class _LocalFirstProvider(LocalSpeechProvider):
    """On-device recogniser as the primary one, with Gemini as its backup (no Sarvam key)."""

    async def transcribe_audio(self, audio_bytes: bytes, language_hint: Optional[str] = None, filename: str = "audio.wav", _failover: bool = False) -> SpeechTranscriptionResult:
        res = await super().transcribe_audio(audio_bytes, language_hint=language_hint, filename=filename, _failover=_failover)
        if res.error_kind in ("unavailable", "busy") and settings.has_gemini and types is not None:
            return await GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip()).transcribe_audio(
                audio_bytes, language_hint=language_hint, filename=filename, _failover=True
            )
        return res


def _split_like(text: str, originals: list[str]) -> list[str]:
    """Split one translated text into len(originals) pieces at sentence/word boundaries, in proportion to the
    originals' lengths. One piece per original when there is only one."""
    n = len(originals)
    if n <= 1:
        return [text]
    words = text.split()
    total = sum(max(1, len(o)) for o in originals)
    out: list[str] = []
    cursor = 0
    for i, o in enumerate(originals):
        if i == n - 1:
            out.append(" ".join(words[cursor:]))
            break
        take = max(1, round(len(words) * max(1, len(o)) / total))
        out.append(" ".join(words[cursor : cursor + take]))
        cursor += take
    return out


# ═══════════════════════════════════════════════════════
#  FACTORY
# ═══════════════════════════════════════════════════════

def get_speech_provider() -> SpeechProvider:
    """Select the recogniser: Sarvam (backups: on-device, then Gemini), else on-device (backup: Gemini), else
    Gemini, else the Demo Mode script."""
    if settings.has_sarvam:
        return SarvamSpeechProvider(api_key=settings.SARVAM_API_KEY.strip())
    if settings.has_local_speech:
        return _LocalFirstProvider()
    if settings.has_gemini:
        return GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip())
    return MockSpeechProvider()
