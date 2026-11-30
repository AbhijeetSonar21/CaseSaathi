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
from typing import Optional

import httpx

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]

from config import settings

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


@dataclass
class SpeechTranscriptionResult:
    """Aggregate transcription result for a complete audio clip or session."""

    segments: list[TranscriptSegmentResult]
    detected_languages: list[str]
    provider: str
    warnings: list[str] = field(default_factory=list)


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

class MockSpeechProvider(SpeechProvider):
    """
    Deterministic mock speech provider for Demo Mode.
    Streams realistic Hindi-English and Telugu-English legal dialogues
    with code-switching, speaker turns, and simulated courtroom noise alerts.
    """

    provider_name = "mock"

    _HI_EN_DIALOGUE = [
        (
            "Client",
            "HI-EN",
            "Namaste madam, 2021 mein Deshmukh ne hamare Kothrud plot ke 500 sq ft hisse par boundary wall todkar construction shuru kar diya.",
            "Hello madam, in 2021 Deshmukh broke the boundary wall and started construction on 500 sq ft of our Kothrud plot.",
            0.0,
            8.5,
            0.94,
            27.5,
        ),
        (
            "Advocate",
            "HI-EN",
            "Ramesh ji, kya aapke paas updated 7/12 utara aur 2015 ka registered sale deed hai?",
            "Ramesh ji, do you have the updated 7/12 extract and the 2015 registered sale deed?",
            9.0,
            15.5,
            0.97,
            32.0,
        ),
        (
            "Client",
            "HI-EN",
            "Sale deed 2015 mere paas hai, 2.5 acre ka area likha hai. Lekin tehsildar office se naya 7/12 utara abhi tak nahi mila hai.",
            "I have the 2015 sale deed showing 2.5 acres total area. However, I have not received the updated 7/12 extract from the tehsildar office yet.",
            16.0,
            26.0,
            0.92,
            24.5,
        ),
        (
            "Client",
            "HI-EN",
            "March 2022 mein police panchnama hua tha aur Kothrud station mein FIR 234/2021 bhi darj hai... [corridor noise] ...witnesses mein Sharma ji bhi the.",
            "In March 2022 a police panchnama was conducted and FIR 234/2021 is also registered at Kothrud station... Sharma ji was also among the witnesses.",
            26.5,
            36.0,
            0.68,
            13.8,
        ),
        (
            "Advocate",
            "EN",
            "Thank you. Since there was corridor noise, please repeat the witness name after the session. Meanwhile, we will seek an urgent stay order and permanent injunction.",
            "Thank you. Since there was corridor noise, please repeat the witness name after the session. Meanwhile, we will seek an urgent stay order and permanent injunction.",
            36.5,
            46.0,
            0.98,
            34.0,
        ),
    ]

    _TE_EN_DIALOGUE = [
        (
            "Client",
            "TE-EN",
            "Namaskaram sir, Rao garu commercial lease agreement violate chesaru. Banjara Hills property ki last 18 months ga rent pay cheyatle.",
            "Hello sir, Mr. Rao has violated the commercial lease agreement. He has not paid rent for the Banjara Hills property for the last 18 months.",
            0.0,
            9.5,
            0.93,
            26.5,
        ),
        (
            "Advocate",
            "TE-EN",
            "Srinivas garu, lease agreement 2020 lo register ayyindi kada? Monthly rent entha fix chesaru?",
            "Mr. Srinivas, the lease agreement was registered in 2020, right? How much monthly rent was fixed?",
            10.0,
            17.0,
            0.96,
            31.5,
        ),
        (
            "Client",
            "TE-EN",
            "Avunu sir, Sub-Registrar Banjara Hills lo register chesamu. Monthly rent 50,000 rupees, total 9 lakhs pending undi.",
            "Yes sir, we registered it at Sub-Registrar Banjara Hills. Monthly rent is 50,000 rupees, and a total of 9 lakhs is pending.",
            17.5,
            27.0,
            0.91,
            24.0,
        ),
        (
            "Client",
            "TE-EN",
            "Adhe kakunda, Rao garu permission lekunda oka garments shop ki property sublease chesaru... [background chatter] ...clause 7 lo clearly prohibited undi.",
            "Apart from that, Mr. Rao subleased the property to a garments shop without permission... Clause 7 clearly prohibits subleasing.",
            27.5,
            37.5,
            0.67,
            13.5,
        ),
        (
            "Advocate",
            "EN",
            "Understood. We will issue a formal legal notice under Section 106 of the Transfer of Property Act and file for eviction and recovery of 9 lakhs arrears.",
            "Understood. We will issue a formal legal notice under Section 106 of the Transfer of Property Act and file for eviction and recovery of 9 lakhs arrears.",
            38.0,
            48.0,
            0.98,
            33.5,
        ),
    ]

    _MR_EN_DIALOGUE = [
        (
            "Client",
            "MR-EN",
            "Namaskar saheb, 2022 madhe Kulkarni ne amchya Nashik plot var boundary todun encroachment kele aahe.",
            "Hello sir, in 2022 Kulkarni broke the boundary and encroached upon our Nashik plot.",
            0.0,
            8.5,
            0.94,
            28.0,
        ),
        (
            "Advocate",
            "MR-EN",
            "Tumchyakade registered sale deed ani adyavat 7/12 utara aahe ka? Legal notice pathavli hoti ka?",
            "Do you have the registered sale deed and updated 7/12 extract? Was a legal notice sent?",
            9.0,
            16.5,
            0.96,
            31.5,
        ),
        (
            "Client",
            "MR-EN",
            "Ho saheb, sale deed 2018 cha aahe, pan tehsildar karyalayatun nava 7/12 utara ajun milala nahi. Last month notice pathavli hoti pan reply nahi aala.",
            "Yes sir, the sale deed is from 2018, but we have not received the updated 7/12 extract from the tehsildar office yet. Notice was sent last month without any reply.",
            17.0,
            27.5,
            0.92,
            26.0,
        ),
    ]

    _TA_EN_DIALOGUE = [
        (
            "Client",
            "TA-EN",
            "Vanakkam sir, Chennai T-Nagar commercial shop-ku 2021-la lease agreement sign pannom, aana last 14 months-aa rent varala.",
            "Hello sir, we signed a lease agreement in 2021 for the Chennai T-Nagar commercial shop, but rent has not been paid for the last 14 months.",
            0.0,
            9.0,
            0.93,
            27.0,
        ),
        (
            "Advocate",
            "TA-EN",
            "Monthly rent evvalavu? Registered lease copy irukka, illai Section 106 notice anuppinoma?",
            "How much is the monthly rent? Do you have the registered lease copy, or did we send a Section 106 notice?",
            9.5,
            17.0,
            0.96,
            31.0,
        ),
        (
            "Client",
            "TA-EN",
            "Monthly rent 40,000 rupees sir, total 5.6 lakhs pending irukku. Sub-Registrar office copy en kitta irukku.",
            "Monthly rent is 40,000 rupees sir, total 5.6 lakhs is pending. I have the Sub-Registrar office copy.",
            17.5,
            26.5,
            0.91,
            25.5,
        ),
    ]

    _EN_DIALOGUE = [
        (
            "Advocate",
            "EN",
            "Recording post-consultation dictation. Client reports ongoing encroachment of approximately 500 square feet since 2021 despite registered sale deed.",
            "Recording post-consultation dictation. Client reports ongoing encroachment of approximately 500 square feet since 2021 despite registered sale deed.",
            0.0,
            9.0,
            0.97,
            33.0,
        ),
        (
            "Advocate",
            "EN",
            "Key action items: obtain certified 7/12 utara from the tehsildar office, verify FIR 234/2021 status, and prepare stay order application before next hearing.",
            "Key action items: obtain certified 7/12 utara from the tehsildar office, verify FIR 234/2021 status, and prepare stay order application before next hearing.",
            9.5,
            19.0,
            0.96,
            32.0,
        ),
    ]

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
        )

    def get_demo_stream_segments(
        self,
        case_language: str = "hi",
        case_context: Optional[str] = None,
    ) -> list[TranscriptSegmentResult]:
        lang = (case_language or "hi").lower()
        if lang.startswith("te") or (case_context and "reddy" in case_context.lower()):
            rows = self._TE_EN_DIALOGUE
        elif lang.startswith("mr"):
            rows = self._MR_EN_DIALOGUE
        elif lang.startswith("ta"):
            rows = self._TA_EN_DIALOGUE
        elif lang.startswith("en"):
            rows = self._EN_DIALOGUE
        else:
            rows = self._HI_EN_DIALOGUE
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
        )


# ═══════════════════════════════════════════════════════
#  SARVAM AI SPEECH PROVIDER (LIVE OPTION A — BEST INDIAN ACCURACY)
# ═══════════════════════════════════════════════════════

_sarvam_clients: dict[tuple[int, bool, bool], httpx.AsyncClient] = {}
_sarvam_failures = 0
_sarvam_cooldown_until = 0.0
_SARVAM_COOLDOWN_SECONDS = 90.0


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
    global _sarvam_failures, _sarvam_cooldown_until
    _sarvam_failures = 0
    _sarvam_cooldown_until = 0.0


def _mark_sarvam_network_failure(exc: Exception) -> None:
    global _sarvam_failures, _sarvam_cooldown_until
    _sarvam_failures += 1
    if _sarvam_failures >= 2:
        _sarvam_cooldown_until = time.monotonic() + _SARVAM_COOLDOWN_SECONDS
        logger.warning(
            "Sarvam STT unreachable (%r); entering %.0fs Gemini Native Audio failover cooldown",
            exc,
            _SARVAM_COOLDOWN_SECONDS,
        )


def _merge_chunk_segments(
    segments: list[TranscriptSegmentResult],
    chunk_bytes: bytes,
    segment_index: int,
    start_time: float,
) -> TranscriptSegmentResult:
    duration = max(2.0, round(len(chunk_bytes) / 32000.0, 1))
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
    )


class SarvamSpeechProvider(SpeechProvider):
    """
    Live Indian Speech-to-Text via Sarvam AI (`model="saaras:v4"`).
    Runs dual-mode codemix + translate calls and biases vocabulary with Indian legal keyterms.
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
        if not code:
            return "HI-EN"
        c = code.lower()
        if c.startswith("hi"):
            return "HI-EN"
        if c.startswith("mr"):
            return "MR-EN"
        if c.startswith("te"):
            return "TE-EN"
        if c.startswith("ta"):
            return "TA-EN"
        if c.startswith("en"):
            return "EN"
        return code.upper()

    async def _call_sarvam_stt(
        self,
        audio_bytes: bytes,
        mode: str,
        filename: str = "audio.wav",
    ) -> dict:
        headers = {"api-subscription-key": self.api_key}
        data = {
            "model": self.model,
            "language_code": "unknown",
            "mode": mode,
            "prompt": ", ".join(self.keyterms),
        }
        files = {"file": (filename, audio_bytes, "audio/wav")}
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
                if resp.status_code >= 400:
                    logger.warning(
                        "Sarvam API HTTP %d: %s", resp.status_code, resp.text[:300]
                    )
                resp.raise_for_status()
                _mark_sarvam_success()
                return resp.json()
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                last_exc = exc
                continue
        assert last_exc is not None
        _mark_sarvam_network_failure(last_exc)
        raise last_exc

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
    ) -> SpeechTranscriptionResult:
        if time.monotonic() < _sarvam_cooldown_until:
            if settings.has_gemini and genai is not None:
                gemini_stt = GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip())
                return await gemini_stt.transcribe_audio(
                    audio_bytes, language_hint=language_hint, filename=filename
                )

        codemix_res, translate_res = await asyncio.gather(
            self._call_sarvam_stt(audio_bytes, mode="codemix", filename=filename),
            self._call_sarvam_stt(audio_bytes, mode="translate", filename=filename),
            return_exceptions=True,
        )

        cm_dict = codemix_res if isinstance(codemix_res, dict) else None
        tr_dict = translate_res if isinstance(translate_res, dict) else None

        if cm_dict is None and tr_dict is None:
            exc = codemix_res if isinstance(codemix_res, Exception) else translate_res
            logger.warning(
                "Sarvam STT request failed (%r); checking Gemini Native Audio failover",
                exc,
            )
            if settings.has_gemini and genai is not None:
                gemini_stt = GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip())
                return await gemini_stt.transcribe_audio(
                    audio_bytes, language_hint=language_hint, filename=filename
                )

            snr = estimate_pcm_snr_db(audio_bytes)
            err_seg = TranscriptSegmentResult(
                source_segment_id="seg_01",
                speaker="Client",
                language="EN",
                original_text="",
                translated_text="",
                start_time=0.0,
                end_time=max(2.0, round(len(audio_bytes) / 32000.0, 1)),
                confidence=0.0,
                snr_db=snr,
                quality_alert="Speech API temporarily unreachable — chunk skipped.",
            )
            return SpeechTranscriptionResult(
                segments=[err_seg],
                detected_languages=[],
                provider=self.provider_name,
                warnings=[err_seg.quality_alert],
            )

        primary_dict = cm_dict or tr_dict or {}
        orig_text = (cm_dict.get("transcript") if cm_dict else primary_dict.get("transcript") or "").strip()
        trans_text = (tr_dict.get("transcript") if tr_dict else orig_text).strip()
        if is_non_speech_or_error_text(orig_text):
            orig_text = ""
        if is_non_speech_or_error_text(trans_text):
            trans_text = orig_text

        detected = self._normalize_lang(primary_dict.get("language_code") or language_hint)
        snr = estimate_pcm_snr_db(audio_bytes)
        conf = float(primary_dict.get("confidence", 0.92)) if orig_text else 0.0
        alert = compute_quality_alert(conf, snr, 0.0) if orig_text else None

        seg = TranscriptSegmentResult(
            source_segment_id="seg_01",
            speaker="Client",
            language=detected,
            original_text=orig_text,
            translated_text=trans_text or orig_text,
            start_time=0.0,
            end_time=max(2.0, round(len(audio_bytes) / 32000.0, 1)),
            confidence=conf,
            snr_db=snr,
            quality_alert=alert,
        )
        return SpeechTranscriptionResult(
            segments=[seg],
            detected_languages=[detected] if orig_text else [],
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
#  GEMINI NATIVE AUDIO PROVIDER (LIVE OPTION B — 1-KEY FALLBACK)
# ═══════════════════════════════════════════════════════

class GeminiSpeechProvider(SpeechProvider):
    """
    1-Key fallback using Gemini Native Audio via google-genai when GEMINI_API_KEY
    is provided without SARVAM_API_KEY.
    """

    provider_name = "gemini"

    def __init__(self, api_key: str):
        if genai is None:
            raise RuntimeError("google-genai package is required for GeminiSpeechProvider")
        self.client = genai.Client(api_key=api_key)
        self.model = settings.GEMINI_MODEL
        self._fallback = MockSpeechProvider()

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        language_hint: Optional[str] = None,
        filename: str = "audio.wav",
    ) -> SpeechTranscriptionResult:
        mime = "audio/wav"
        if filename.lower().endswith(".webm"):
            mime = "audio/webm"
        elif filename.lower().endswith(".mp3"):
            mime = "audio/mpeg"

        prompt = (
            "You are an Indian legal court transcription assistant supporting Hindi, Marathi, Telugu, Tamil, English, "
            "and mid-sentence code-switching. Legal vocabulary hints: "
            + ", ".join(settings.SARVAM_KEYTERMS)
            + ". ONLY transcribe actual spoken human dialogue. If the audio is silent, unclear, or background noise, "
            "return an empty JSON array [] — NEVER write placeholder phrases like 'No speech detected', 'inaudible', or error notes. "
            "Return a JSON array of objects with keys: "
            "speaker (Advocate or Client), language (HI, MR, TE, TA, EN, HI-EN, MR-EN, TE-EN, or TA-EN), "
            "original_text, translated_text (faithful English), start_time (float seconds), "
            "end_time (float seconds), confidence (0..1)."
        )
        last_exc: Optional[Exception] = None
        for _ in range(2):
            try:
                response = await self.client.aio.models.generate_content(
                    model=self.model,
                    contents=[
                        types.Part.from_bytes(data=audio_bytes, mime_type=mime),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                raw = json.loads(response.text or "[]")
                if not isinstance(raw, list):
                    raw = []
                snr = estimate_pcm_snr_db(audio_bytes)
                segments: list[TranscriptSegmentResult] = []
                warnings: list[str] = []
                for idx, item in enumerate(raw):
                    if not isinstance(item, dict):
                        continue
                    orig = (item.get("original_text") or "").strip()
                    if is_non_speech_or_error_text(orig):
                        continue
                    trans = (item.get("translated_text") or orig).strip()
                    if is_non_speech_or_error_text(trans):
                        trans = orig
                    start_t = float(item.get("start_time", idx * 5.0))
                    end_t = float(item.get("end_time", start_t + 5.0))
                    conf = float(item.get("confidence", 0.90))
                    alert = compute_quality_alert(conf, snr, start_t)
                    if alert:
                        warnings.append(alert)
                    segments.append(
                        TranscriptSegmentResult(
                            source_segment_id=f"seg_{len(segments) + 1:02d}",
                            speaker=item.get("speaker", "Client"),
                            language=item.get("language", "HI-EN"),
                            original_text=orig,
                            translated_text=trans,
                            start_time=start_t,
                            end_time=end_t,
                            confidence=conf,
                            snr_db=snr,
                            quality_alert=alert,
                        )
                    )
                if segments:
                    return SpeechTranscriptionResult(
                        segments=segments,
                        detected_languages=sorted({s.language for s in segments}),
                        provider=self.provider_name,
                        warnings=warnings,
                    )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc

        if last_exc:
            logger.warning("Gemini audio transcription failed (%r); skipping chunk without injecting error text", last_exc)

        empty_seg = TranscriptSegmentResult(
            source_segment_id="seg_01",
            speaker="Client",
            language="EN",
            original_text="",
            translated_text="",
            start_time=0.0,
            end_time=max(2.0, round(len(audio_bytes) / 32000.0, 1)),
            confidence=0.0,
            snr_db=estimate_pcm_snr_db(audio_bytes),
            quality_alert="Speech failover temporary error — chunk skipped." if last_exc else None,
        )
        return SpeechTranscriptionResult(
            segments=[empty_seg],
            detected_languages=[],
            provider=self.provider_name,
            warnings=[empty_seg.quality_alert] if empty_seg.quality_alert else [],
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
#  FACTORY
# ═══════════════════════════════════════════════════════

def get_speech_provider() -> SpeechProvider:
    """Select active Stage 1 SpeechProvider based on configured API keys."""
    if settings.has_sarvam:
        return SarvamSpeechProvider(api_key=settings.SARVAM_API_KEY.strip())
    if settings.has_gemini:
        return GeminiSpeechProvider(api_key=settings.GEMINI_API_KEY.strip())
    return MockSpeechProvider()
