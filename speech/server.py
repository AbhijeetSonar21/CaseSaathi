"""
CaseSaathi on-device speech recogniser.

- Indian languages: AI4Bharat IndicConformer (all 22 scheduled languages, one model per language, MIT licence), ONNX
  exports for the onnx-asr runtime. English: NVIDIA Parakeet TDT 0.6B v2.
- Long recordings are split into utterances by Silero VAD, so each row has real start/end times.
- OpenAI-compatible API: POST /v1/audio/transcriptions (multipart: file, language, response_format), GET /health.
- Runs on the CPU. Nothing leaves the machine: model files are downloaded once into the /models volume and reused.

IndicConformer needs the language up front (it has no language identification); callers pass the case or
speaker language, and DEFAULT_LANGUAGE is used when they cannot.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import threading
import time
from typing import Any, Optional

import av
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("speech")

INDIC = {
    "as", "bn", "brx", "doi", "gu", "hi", "kn", "kok", "ks", "mai", "ml", "mni",
    "mr", "ne", "or", "pa", "sa", "sat", "sd", "ta", "te", "ur",
}
DRAVIDIAN = {"te", "ta", "kn", "ml"}
ALIASES = {
    "od": "or", "ori": "or", "odia": "or", "oriya": "or", "hindi": "hi", "marathi": "mr", "telugu": "te", "tamil": "ta",
    "kannada": "kn", "malayalam": "ml", "bengali": "bn", "bangla": "bn", "gujarati": "gu", "punjabi": "pa", "urdu": "ur",
    "assamese": "as", "english": "en", "eng": "en", "hinglish": "hi",
}
ENGLISH_MODEL = os.environ.get("ENGLISH_MODEL", "nemo-parakeet-tdt-0.6b-v2")
INDIC_REPO = os.environ.get("INDIC_REPO", "OpenVoiceOS/ai4bharat-indicconformer-{lang}-onnx")
QUANTIZATION = os.environ.get("QUANTIZATION", "int8").strip() or None
DEFAULT_LANGUAGE = os.environ.get("DEFAULT_LANGUAGE", "hi")
PRELOAD = [x.strip() for x in os.environ.get("PRELOAD_LANGUAGES", "").split(",") if x.strip()]
# Spoken-language check (Whisper base, about 150 MB): the language sent with a request is a hint (usually the case's
# language), but people switch to English mid-matter. English speech goes to the English model whatever the hint;
# within Indian languages the hint stands (closely related languages are easy to confuse). Empty disables the check.
LID_MODEL = os.environ.get("LID_MODEL", "whisper-base").strip()
LID_MIN_S = 1.0  # shorter clips carry too little to tell languages apart; the hint stands
# Clips up to this long are recognised in one pass (dictation); longer ones are split by VAD into utterances of at
# most UTTERANCE_MAX_S. The conformer loses the start of very long single passes (measured: an 18 s pass dropped its
# first sentence; 12-14 s pieces were word-accurate), so both stay well under that.
SHORT_CLIP_S = 14.0
UTTERANCE_MAX_S = 14.0
MAX_AUDIO_S = 3 * 3600
SAMPLE_RATE = 16000

app = FastAPI(title="CaseSaathi speech")
_models: dict[str, Any] = {}
_failed: dict[str, str] = {}
_loading: set[str] = set()
_load_lock = threading.Lock()
_vad: Any = None
_lid: Any = None
_lid_failed = ""
_run_sem = asyncio.Semaphore(int(os.environ.get("MAX_CONCURRENT", "2")))


def normalise_language(value: Optional[str]) -> str:
    raw = (value or "").strip().lower().replace("_", "-")
    if not raw or raw in ("auto", "unknown"):
        return DEFAULT_LANGUAGE
    if raw in ALIASES:
        return ALIASES[raw]
    base = raw.split("-")[0]
    base = ALIASES.get(base, base)
    if base == "en" or base in INDIC:
        return base
    return DEFAULT_LANGUAGE


def _model_name(lang: str) -> str:
    return ENGLISH_MODEL if lang == "en" else INDIC_REPO.format(lang=lang)


def _from_cache_or_download(loader: Any, *args: Any, **kwargs: Any) -> Any:
    """Load from the local model cache without touching the network; download only what was never fetched.
    Once a language has been used, recognising it again makes no outside request at all."""
    import huggingface_hub.constants as hub

    previous = hub.HF_HUB_OFFLINE
    try:
        hub.HF_HUB_OFFLINE = True
        try:
            return loader(*args, **kwargs)
        except Exception:
            hub.HF_HUB_OFFLINE = previous
            return loader(*args, **kwargs)
    finally:
        hub.HF_HUB_OFFLINE = previous


def _load(lang: str) -> Any:
    """Load (downloading on first use) the model for `lang`. Thread-safe; int8 first, full precision if int8 fails."""
    import onnx_asr

    if lang in _models:
        return _models[lang]
    with _load_lock:
        if lang in _models:
            return _models[lang]
        _loading.add(lang)
        name = _model_name(lang)
        started = time.time()
        try:
            try:
                model = _from_cache_or_download(onnx_asr.load_model, name, quantization=QUANTIZATION)
            except Exception as exc:
                if QUANTIZATION is None:
                    raise
                log.warning("%s: %s weights failed (%s); using full precision", name, QUANTIZATION, exc)
                model = _from_cache_or_download(onnx_asr.load_model, name)
            _models[lang] = model
            _failed.pop(lang, None)
            log.info("loaded %s for %s in %.1fs", name, lang, time.time() - started)
            return model
        except Exception as exc:
            _failed[lang] = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            _loading.discard(lang)


def _get_vad() -> Any:
    global _vad
    if _vad is None:
        import onnx_asr

        with _load_lock:
            if _vad is None:
                _vad = _from_cache_or_download(onnx_asr.load_vad, "silero")
    return _vad


def _get_lid() -> Any:
    """The language-identification model, or None when disabled or unavailable (the hint is then used as given)."""
    global _lid, _lid_failed
    if not LID_MODEL or _lid_failed:
        return None
    if _lid is None:
        import onnx_asr

        with _load_lock:
            if _lid is None and not _lid_failed:
                started = time.time()
                try:
                    try:
                        model = _from_cache_or_download(onnx_asr.load_model, LID_MODEL, quantization="int8")
                    except Exception:
                        model = _from_cache_or_download(onnx_asr.load_model, LID_MODEL)
                    _lid = getattr(model, "asr", model)
                    log.info("loaded %s for language detection in %.1fs", LID_MODEL, time.time() - started)
                except Exception as exc:  # recognition still works with the hint
                    _lid_failed = f"{type(exc).__name__}: {exc}"[:200]
                    log.error("language detection unavailable: %s", _lid_failed)
    return _lid


def detect_language(wave: np.ndarray) -> Optional[str]:
    """Spoken language of the first 30 s ("en", "hi", ...) or None when it cannot be told."""
    if len(wave) < LID_MIN_S * SAMPLE_RATE:
        return None
    lid = _get_lid()
    if lid is None:
        return None
    try:
        clip = np.ascontiguousarray(wave[: 30 * SAMPLE_RATE], dtype=np.float32)
        enc = lid._encode(clip[None, :], np.array([len(clip)], dtype=np.int64))
        token = lid._vocab[int(lid._decoding(enc, lid._detect_lang_input, 3)[0, 1])]
    except Exception as exc:
        log.warning("language detection failed: %s", exc)
        return None
    return token[2:-2] if token.startswith("<|") and token.endswith("|>") else None


def choose_language(hint: Optional[str], detected: Optional[str]) -> str:
    """Which recogniser to use. English speech -> English; otherwise the Indian-language hint, else what was heard."""
    raw = (hint or "").strip().lower()
    given = normalise_language(hint) if raw and raw not in ("auto", "unknown") else None
    if detected == "en":
        return "en"
    if detected is None:
        return given or DEFAULT_LANGUAGE
    if given and given != "en":
        # Close languages (Hindi / Marathi / Urdu ...) are easy to confuse, so the hint stands; but a Dravidian language
        # heard on a case marked with an Indo-Aryan one (or the reverse) is told apart reliably.
        if detected in INDIC and (detected in DRAVIDIAN) != (given in DRAVIDIAN):
            return detected
        return given
    if detected in INDIC:
        return detected
    return DEFAULT_LANGUAGE  # not English, not a language we recognise: the closest default


def decode_audio(data: bytes) -> np.ndarray:
    """Any container/codec the browser or a phone produces (webm/opus, ogg, mp4/aac, mp3, wav...) -> 16 kHz mono float32."""
    try:
        container = av.open(io.BytesIO(data))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"unreadable audio: {exc}") from exc
    try:
        if not container.streams.audio:
            raise HTTPException(status_code=400, detail="no audio stream")
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        chunks: list[np.ndarray] = []
        for frame in container.decode(container.streams.audio[0]):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"could not decode audio: {exc}") from exc
    finally:
        container.close()
    wave = np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, dtype=np.float32)
    return np.clip(wave, -1.0, 1.0)


def _recognise(lang: str, wave: np.ndarray) -> list[dict]:
    model = _load(lang)
    duration = len(wave) / SAMPLE_RATE
    if duration <= SHORT_CLIP_S:
        text = (model.recognize(wave, sample_rate=SAMPLE_RATE) or "").strip()
        return [{"start": 0.0, "end": round(duration, 2), "text": text}] if text else []
    segs = model.with_vad(_get_vad(), max_speech_duration_s=UTTERANCE_MAX_S, min_silence_duration_ms=200, speech_pad_ms=400)
    out: list[dict] = []
    for seg in segs.recognize(wave, sample_rate=SAMPLE_RATE):
        text = (seg.text or "").strip()
        if not text:
            continue
        start, end = round(float(seg.start), 2), round(float(seg.end), 2)
        if out and start < out[-1]["end"]:
            text = drop_repeated_boundary(out[-1]["text"], text)
            if not text:
                continue
        out.append({"start": start, "end": end, "text": text})
    return out


def drop_repeated_boundary(prev: str, text: str, max_words: int = 3) -> str:
    """Utterances overlap by the VAD padding, so a word at the cut can be heard twice ("... है अब" + "अब मुझे ...").
    Drop the longest run of up to `max_words` words that ends `prev` and starts `text`."""
    a, b = prev.split(), text.split()
    for n in range(min(max_words, len(a), len(b)), 0, -1):
        if a[-n:] == b[:n]:
            return " ".join(b[n:])
    return text


def _prepare_in_background(languages: list[str]) -> None:
    """Load (downloading once into the models volume) these languages and the speech detector, without blocking."""

    def work() -> None:
        for lang in languages:
            try:
                _load(normalise_language(lang))
            except Exception as exc:  # reported on /health; the language loads again on first use
                log.error("preload %s failed: %s", lang, exc)
        try:
            _get_vad()
        except Exception as exc:
            log.error("VAD load failed: %s", exc)
        _get_lid()

    threading.Thread(target=work, daemon=True).start()


@app.on_event("startup")
async def _preload() -> None:
    # Nothing is downloaded at start unless asked: the app calls /v1/prepare when on-device processing is chosen.
    if PRELOAD:
        _prepare_in_background(PRELOAD)


class PrepareRequest(BaseModel):
    languages: list[str] = ["hi", "mr", "te", "en"]


@app.post("/v1/prepare")
async def prepare(req: PrepareRequest) -> dict:
    """Start loading these languages (downloads happen once). Poll /health: `ready` lists what is loaded."""
    wanted = [normalise_language(x) for x in req.languages if x.strip()]
    todo = [x for x in dict.fromkeys(wanted) if x not in _models and x not in _loading]
    if todo or _vad is None or (LID_MODEL and _lid is None and not _lid_failed):
        _prepare_in_background(todo)
    return {"ready": sorted(_models), "loading": sorted(set(todo) | _loading), "requested": wanted}


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "ready": sorted(_models),
        "loading": sorted(_loading),
        "failed": _failed,
        "languages": sorted(INDIC | {"en"}),
        "language_detection": "ready" if _lid is not None else ("unavailable" if _lid_failed or not LID_MODEL else "loads on first use"),
        "default_language": DEFAULT_LANGUAGE,
    }


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [{"id": _model_name(l), "language": l, "loaded": l in _models} for l in sorted(INDIC | {"en"})]}


@app.post("/v1/audio/transcriptions")
async def transcriptions(
    file: UploadFile = File(...),
    language: Optional[str] = Form(None),
    model: Optional[str] = Form(None),  # accepted for API compatibility; the language picks the model
    response_format: str = Form("json"),
    prompt: Optional[str] = Form(None),  # accepted for API compatibility; not used by these models
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    wave = await asyncio.to_thread(decode_audio, data)
    duration = len(wave) / SAMPLE_RATE
    if duration > MAX_AUDIO_S:
        raise HTTPException(status_code=400, detail="recording is longer than 3 hours")
    started = time.time()
    detected = await asyncio.to_thread(detect_language, wave) if duration >= LID_MIN_S else None
    lang = choose_language(language, detected)
    if duration < 0.3:
        segments: list[dict] = []
    else:
        async with _run_sem:
            try:
                segments = await asyncio.to_thread(_recognise, lang, wave)
            except Exception as exc:
                log.exception("recognition failed (%s)", lang)
                raise HTTPException(status_code=503, detail=f"recogniser unavailable for {lang}: {exc}") from exc
    text = " ".join(s["text"] for s in segments).strip()
    log.info("lang=%s (hint=%s heard=%s) audio=%.1fs segments=%d took=%.2fs", lang, language, detected, duration, len(segments), time.time() - started)
    if response_format == "text":
        return PlainTextResponse(text)
    body: dict[str, Any] = {"text": text, "language": lang, "detected_language": detected}
    if response_format == "verbose_json":
        body.update(
            task="transcribe",
            duration=round(duration, 2),
            segments=[{"id": i, **s} for i, s in enumerate(segments)],
        )
    return JSONResponse(body)
