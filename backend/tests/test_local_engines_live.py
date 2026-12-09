"""
The real on-device engines, end to end (CS_AI_MODE=local; skipped otherwise).

    docker compose exec -T -e CS_AI_MODE=local backend python -m pytest tests/test_local_engines_live.py -q

Needs "This computer" set up in the app: the writer and search models in Docker Model Runner, the speech
container, and Tesseract in the backend image. Audio fixtures are synthesised speech (macOS system voices), so they
check wiring and language handling, not accuracy on real consultations.
"""

from __future__ import annotations

import io
import math
import pathlib
import time

import pytest
from pydantic import BaseModel, Field

from config import settings
from providers import local_ai
from providers.speech import get_speech_provider
from services import ai_gateway as gw
from services import local_ocr
from services import translation as T

pytestmark = [pytest.mark.local_only]

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "speech"


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


@pytest.fixture(autouse=True)
def _fresh_state():
    gw.reset_state()
    local_ai.reset_state()
    yield


def test_only_on_device_engines_are_in_use():
    assert settings.ai_mode == "local"
    assert not settings.has_gemini and not settings.has_sarvam
    assert settings.has_local_llm and settings.has_local_embedding and settings.has_local_speech
    assert gw.model_chain("qa") == [local_ai.LOCAL_PREFIX + settings.LOCAL_LLM_MODEL.strip()]
    assert gw.embedding_backend() == "local"


async def test_status_reports_every_engine_ready():
    st = await local_ai.status()
    assert st["writing"]["ready"], st
    assert st["search"]["ready"], st
    assert st["speech"]["ready"], st


class _Facts(BaseModel):
    next_hearing_date: str = Field(description="Date of the next hearing as written, e.g. 22 Dec 2026")
    court: str
    client_wants: str = Field(description="What the client wants from the court, in English, one sentence")


async def test_structured_answer_from_hindi_text():
    text = (
        "मेरे पड़ोसी ने मेरी ज़मीन पर तीन फुट अंदर दीवार बना दी है। मुझे कोर्ट से स्टे ऑर्डर चाहिए। "
        "अगली सुनवाई 22 दिसंबर 2026 को पुणे सिविल कोर्ट में है।"
    )
    started = time.monotonic()
    res = await gw.generate_json("extract", prompt=f"Read this client statement and fill the fields.\n\n{text}", schema=_Facts)
    assert res.ok, res.error
    assert res.model.startswith("local:")
    assert "22" in res.data.next_hearing_date and "Pune" in res.data.court
    assert "stay" in res.data.client_wants.lower()
    assert time.monotonic() - started < 60


async def test_translation_any_language_to_any_other():
    """Marathi handover read in Telugu (the PRD example), and back to English, with numbers kept."""
    mr = "पुढची सुनावणी 22 डिसेंबर 2026 रोजी आहे. 7/12 उतारा आणि सर्वे रिपोर्ट तयार ठेवा."
    out = await T.translate_text(mr, "te", source_language="mr", use_cache=False)
    assert out.engine.startswith("local:"), out.engine
    assert any("ఀ" <= ch <= "౿" for ch in out.text), out.text  # Telugu script
    assert "22" in out.text and "2026" in out.text and "7/12" in out.text
    en = await T.translate_text(out.text, "en", source_language="te", use_cache=False)
    assert "22" in en.text and ("survey" in en.text.lower() or "7/12" in en.text)


async def test_search_vectors_match_across_languages():
    passages = [
        "The client said the neighbour built a boundary wall three feet inside his plot.",
        "The next hearing is on 22 December 2026 before the Civil Judge, Pune.",
        "Court fee of Rs. 5,000 is payable to the Court Commissioner.",
    ]
    docs, live = await gw.embed_texts(passages)
    assert live and all(len(v) == settings.EMBEDDING_DIMENSION for v in docs)
    for question, want in (
        ("दीवार के बारे में क्लाइंट ने क्या कहा?", 0),        # Hindi
        ("తదుపరి విచారణ ఎప్పుడు?", 1),                      # Telugu
        ("कोर्ट कमिशनरची फी किती आहे?", 2),                   # Marathi
    ):
        q, qlive = await gw.embed_query(question)
        assert qlive
        sims = [_cos(q, d) for d in docs]
        assert max(range(3), key=lambda i: sims[i]) == want, (question, sims)


@pytest.mark.parametrize(
    "name,lang,must",
    [
        ("hi.wav", "hi", ["दीवार", "सुनवाई"]),
        ("te.wav", "te", ["గోడ", "విచారణ"]),
        ("en.wav", "en", ["boundary wall", "hearing"]),
    ],
)
async def test_speech_to_text_on_this_computer(name, lang, must):
    provider = get_speech_provider()
    assert provider.provider_name == "local"
    res = await provider.transcribe_audio((FIXTURES / name).read_bytes(), language_hint=lang, filename=name)
    assert res.error_kind is None, res.warnings
    text = " ".join(s.original_text for s in res.segments)
    for word in must:
        assert word in text, text
    if lang != "en":
        english = " ".join(s.translated_text for s in res.segments).lower()
        assert "wall" in english and "hearing" in english, english


async def test_long_recording_is_split_with_timestamps():
    res = await get_speech_provider().transcribe_audio((FIXTURES / "hi-long.wav").read_bytes(), language_hint="hi", filename="hi-long.wav")
    assert res.error_kind is None
    assert len(res.segments) >= 2
    starts = [s.start_time for s in res.segments]
    assert starts == sorted(starts) and res.segments[-1].end_time >= 30
    text = " ".join(s.original_text for s in res.segments)
    assert "रमेश" in text and "तहसीलदार" in text and "बाईस" in text


def _page_png(text: str, font_file: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    path = pathlib.Path("/usr/share/fonts/truetype/noto") / font_file
    if not path.exists():
        pytest.skip(f"no {font_file} in the image")
    font = ImageFont.truetype(str(path), 44)
    im = Image.new("RGB", (1700, 420), "white")
    ImageDraw.Draw(im).multiline_text((40, 40), text, fill="black", font=font, spacing=24)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "text,font_file,must",
    [
        ("शपथ पत्र\nमैं रमेश पाटिल, पुणे निवासी, शपथपूर्वक कहता हूँ कि\nसर्वे नंबर 45/2 की भूमि मेरी है।", "NotoSansDevanagari-Regular.ttf", ["रमेश", "45/2"]),
        ("ప్రమాణ పత్రం\nనేను వెంకట రెడ్డి, హైదరాబాద్ నివాసి\nసర్వే నంబర్ 112/4 భూమి నాది.", "NotoSansTelugu-Regular.ttf", ["రెడ్డి", "112/4"]),
        ("உறுதிமொழி பத்திரம்\nநான் முருகன், சென்னை வசிப்பவர்\nசர்வே எண் 77/1 நிலம் என்னுடையது.", "NotoSansTamil-Regular.ttf", ["முருகன்,", "77/1"]),
    ],
)
async def test_scanned_page_is_read_on_this_computer(text, font_file, must):
    """Short pages defeat script detection, so the reader tries each script and keeps the most confident reading."""
    assert local_ocr.available()
    out = await local_ocr.read_image(_page_png(text, font_file))
    for word in must:
        assert word in out, out
    assert "\u200c " not in out and not out.endswith("\u200c")
