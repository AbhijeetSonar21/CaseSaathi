"""
Audio quality alerts per PRD section 9 / FR-13.

Starting thresholds (config.py, to be tuned on real audio):
  * background noise : estimated SNR below 10 dB
  * clipping         : peak above -1 dBFS (with at least a few full-scale samples)
  * low volume       : average level below -45 dBFS
  * unclear speech   : recognition confidence below 0.60

Alerts carry a timestamp and a plain-language instruction. Nothing here guesses at words:
an unclear segment is flagged for repetition, never corrected.
"""

from __future__ import annotations

import io
import math
import struct
import wave
from dataclasses import dataclass
from typing import Optional

from config import settings

FULL_SCALE = 32768.0


def format_mm_ss(seconds: float) -> str:
    total = max(0, int(seconds or 0))
    return f"{total // 60:02d}:{total % 60:02d}"


@dataclass(frozen=True)
class Alert:
    code: str  # high_noise | clipping | low_volume | unclear_speech
    message: str
    at: str  # mm:ss
    severity: str = "warning"

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "at": self.at, "severity": self.severity}


def _db(x: float) -> float:
    return 20.0 * math.log10(max(x, 1e-9))


def analyze_pcm16(pcm: bytes, sample_rate: int = 16000) -> dict:
    """Peak / average level / SNR estimate of 16-bit mono PCM."""
    n = len(pcm) // 2
    if n < 160:
        return {"peak_dbfs": None, "rms_dbfs": None, "snr_db": None, "clipped_samples": 0, "samples": n}
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    peak = max(max(samples), -min(samples))
    clipped = sum(1 for s in samples if abs(s) >= 32700)
    rms = math.sqrt(sum(s * s for s in samples) / n)

    # Frame-based SNR: loudest 30% of 20 ms frames vs quietest 10% (noise floor).
    frame = max(1, int(sample_rate * 0.02))
    energies = []
    for i in range(0, n - frame + 1, frame):
        chunk = samples[i : i + frame]
        energies.append(math.sqrt(sum(s * s for s in chunk) / frame))
    snr: Optional[float] = None
    if len(energies) >= 10:
        energies.sort()
        low = energies[: max(1, len(energies) // 10)]
        high = energies[-max(1, int(len(energies) * 0.3)) :]
        noise = max(sum(low) / len(low), 1.0)
        sig = max(sum(high) / len(high), 1.0)
        snr = round(max(0.0, min(60.0, _db(sig / noise))), 1)
    return {
        "peak_dbfs": round(_db(peak / FULL_SCALE), 1),
        "rms_dbfs": round(_db(rms / FULL_SCALE), 1),
        "snr_db": snr,
        "clipped_samples": clipped,
        "samples": n,
    }


def analyze_wav(data: bytes) -> Optional[dict]:
    """analyze_pcm16() for a PCM16 mono/stereo WAV file; None when the file is not plain PCM16 WAV."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() != 2:
                return None
            channels = w.getnchannels()
            rate = w.getframerate()
            frames = w.readframes(min(w.getnframes(), rate * 60 * 10))
        if channels > 1:
            # keep the first channel only
            n = len(frames) // 2
            vals = struct.unpack(f"<{n}h", frames[: n * 2])[::channels]
            frames = struct.pack(f"<{len(vals)}h", *vals)
        return analyze_pcm16(frames, rate)
    except Exception:
        return None


def quality_alerts(
    *,
    confidence: Optional[float] = None,
    snr_db: Optional[float] = None,
    start_time: float = 0.0,
    peak_dbfs: Optional[float] = None,
    rms_dbfs: Optional[float] = None,
    clipped_samples: int = 0,
) -> list[Alert]:
    """All alerts that apply, most important first."""
    at = format_mm_ss(start_time)
    alerts: list[Alert] = []
    if peak_dbfs is not None and peak_dbfs > settings.QUALITY_MAX_PEAK_DBFS and clipped_samples >= 3:
        alerts.append(
            Alert("clipping", f"Audio is too loud at {at} and may be distorted. Move the microphone back a little.", at)
        )
    if snr_db is not None and snr_db < settings.QUALITY_MIN_SNR_DB:
        alerts.append(
            Alert("high_noise", f"Background noise is high at {at}. Move closer to the microphone.", at)
        )
    if rms_dbfs is not None and rms_dbfs < settings.QUALITY_MIN_RMS_DBFS:
        alerts.append(
            Alert("low_volume", f"Voice is too quiet at {at}. Speak closer to the microphone.", at)
        )
    if confidence is not None and confidence < settings.QUALITY_MIN_CONFIDENCE:
        alerts.append(
            Alert("unclear_speech", f"Unclear speech at {at}. Please ask for a repeat; nothing has been guessed.", at)
        )
    return alerts


def compute_quality_alert(confidence: float, snr_db: Optional[float], start_time: float) -> Optional[str]:
    """First applicable alert message (drop-in for providers.speech.compute_quality_alert)."""
    alerts = quality_alerts(confidence=confidence, snr_db=snr_db, start_time=start_time)
    return alerts[0].message if alerts else None
