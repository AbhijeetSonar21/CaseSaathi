"""
Translation engine: unit tests with stubbed engines (no network, no database).

Covers the language registry, the protected legal glossary, deterministic verification (numbers, identifiers,
legal terms, script, structure), masking, chunking, the engine order and fallbacks, short-text batching, and
the Demo Mode fixtures. Live-quality checks are in test_translation_live.py.
"""

from __future__ import annotations

import pytest

from services import languages as L
from services import legal_glossary as G
from services import translation as T


# ───────────────────────────── language registry ─────────────────────────────


def test_registry_has_the_core_languages_and_more():
    codes = {x["code"] for x in L.list_languages()}
    assert {"en", "hi", "mr", "te", "ta", "kn", "ml", "gu", "bn", "pa", "od"} <= set(L.CORE_CODES)
    assert len(codes) >= 22
    for item in L.list_languages():
        assert item["native"] and item["script"] and item["bcp47"]


@pytest.mark.parametrize(
    "raw,expected",
    [("HI", "hi"), ("hi-IN", "hi"), ("hi_IN", "hi"), ("Hindi", "hi"), ("मराठी", "mr"), ("తెలుగు", "te"), ("or", "od"), ("Marathi", "mr"), ("EN-IN", "en")],
)
def test_normalize_language(raw, expected):
    assert L.normalize_language(raw) == expected


def test_normalize_language_rejects_unknown():
    assert L.normalize_language("Klingon") is None
    assert L.normalize_language("") is None
    assert L.normalize_language(None) is None


def test_script_guess_separates_marathi_from_hindi():
    assert L.guess_language_by_script("तुमच्या प्रकरणाची पुढील सुनावणी आहे आणि कागदपत्रे आणा") == "mr"
    assert L.guess_language_by_script("आपके मामले की अगली सुनवाई है और दस्तावेज़ लाएँ") == "hi"
    assert L.guess_language_by_script("తదుపరి విచారణ ఉంది") == "te"


# ───────────────────────────── protected glossary ─────────────────────────────


def _kinds(text):
    return [(s.kind, s.term.key if s.term else s.text) for s in G.find_protected_spans(text)]


def test_glossary_finds_legal_terms_in_several_scripts():
    keys = {k for _, k in _kinds("The vakalatnama, 7/12 utara and panchnama; FIR was filed under BNS and CrPC.")}
    assert {"vakalatnama", "satbara_utara", "panchnama", "fir", "bns", "crpc"} <= keys
    assert any(k == "stay_order" for _, k in _kinds("स्थगन आदेश दिया गया"))
    assert any(k == "bns" for _, k in _kinds("भारतीय न्याय संहिता की धारा 318"))
    assert any(k == "vakalatnama" for _, k in _kinds("वकालतनामा दाखल करा"))


def test_glossary_does_not_match_ordinary_words():
    assert not _kinds("The fir tree and the tehsil office were far apart")
    assert not any(k == "fir" for _, k in _kinds("a fir tree"))


def test_identifiers_and_contacts_are_protected():
    text = "Case RCS/2026/412, FIR 234/2021, call 98765 43210 or mail a.b@x.in or see https://x.in/a"
    spans = {s.text for s in G.find_protected_spans(text)}
    assert "RCS/2026/412" in spans and "a.b@x.in" in spans and "https://x.in/a" in spans


# ───────────────────────────── verification ─────────────────────────────


def test_verify_accepts_a_faithful_translation_across_digit_scripts():
    src = "Hearing on 15 January 2027 under Section 106; fee Rs. 1,50,000."
    out = "सुनवाई १५ जनवरी २०२७ को धारा १०६ के अंतर्गत; शुल्क रुपये १,५०,००० है।"
    assert T.verify_translation(src, out, "en", "hi") == []


def test_verify_flags_changed_missing_and_added_numbers():
    src = "Pay Rs. 45,000 within 30 days."
    assert any("number" in p.lower() for p in T.verify_translation(src, "भुगतान ₹54,000 तीस दिनों में करें।", "en", "hi"))
    assert any("number" in p.lower() for p in T.verify_translation(src, "भुगतान ₹45,000 करें।", "en", "hi"))
    assert any("number" in p.lower() for p in T.verify_translation(src, "भुगतान ₹45,000 को 30 दिनों में 7 बार करें।", "en", "hi"))


def test_verify_flags_altered_identifier():
    src = "Case RCS/2026/412 is listed."
    assert any("identifier" in p.lower() for p in T.verify_translation(src, "प्रकरण आरसीएस/2026/412 सूचीबद्ध है।", "en", "hi"))
    assert T.verify_translation(src, "प्रकरण RCS/2026/412 सूचीबद्ध है।", "en", "hi") == []


def test_verify_flags_lost_legal_term_and_wrong_script():
    src = "File the vakalatnama before the hearing."
    problems = T.verify_translation(src, "सुनवाई से पहले पावर ऑफ अटॉर्नी दाखिल करें।", "en", "hi")
    assert any("legal term" in p.lower() for p in problems)
    assert any("script" in p.lower() for p in T.verify_translation("Please come tomorrow morning to the office.", "కృपया 明日 朝 事務所 に 来て ください ありがとう", "en", "te"))


def test_verify_checks_line_structure_and_length():
    src = "1. First item\n2. Second item\n3. Third item"
    assert any("line" in p.lower() for p in T.verify_translation(src, "1. पहला 2. दूसरा 3. तीसरा आइटम", "en", "hi"))
    long_src = "This is a fairly long sentence that should not shrink to almost nothing in any faithful translation."
    assert any("length" in p.lower() for p in T.verify_translation(long_src, "ठीक", "en", "hi"))


# ───────────────────────────── masking and chunking ─────────────────────────────


def test_mask_round_trip_uses_fixed_renderings():
    body = "File the vakalatnama in RCS/2026/412 and call 9876543210."
    masked, masks = T._mask_body(body, "hi", [0])
    assert "⟦1⟧" in masked and "vakalatnama" not in masked and "RCS/2026/412" not in masked
    restored = T._unmask(masked, masks)
    assert "वकालतनामा" in restored and "RCS/2026/412" in restored and "9876543210" in restored
    assert T._tokens_intact(masked, masked)
    assert not T._tokens_intact(masked, masked.replace("⟦2⟧", ""))


def test_lines_keep_bullets_numbers_and_blank_lines():
    lines = T._split_lines("SENIOR INSTRUCTIONS\n\n1. File the reply\n- call the client\n  indented text")
    assert [l.prefix for l in lines][2] == "1. " and lines[1].blank
    chunks, split = T._build_chunks(lines, "hi", 2000)
    assert len(chunks) == 1 and chunks[0].plain.count("\n") + 1 == 4  # blank lines are not sent to the engine
    assert not split


def test_a_very_long_line_is_split_at_sentences_under_the_limit():
    sentence = "The plaintiff states that the defendant encroached upon the land. "
    pieces = T._split_long(sentence * 80, 500)
    assert all(len(p) <= 500 for p in pieces) and len(pieces) > 5
    assert "".join(pieces).replace(" ", "") == (sentence * 80).replace(" ", "").strip()


# ───────────────────────────── engine order, fallbacks, review flag ─────────────────────────────


class Engines:
    """Stub Sarvam and Gemini. `sarvam_fn` / `gemini_fn` map the text sent to the text returned (or raise)."""

    def __init__(self, monkeypatch, sarvam_fn=None, gemini_fn=None):
        self.sarvam_calls: list[str] = []
        self.gemini_calls: list[tuple[str, dict]] = []
        self.order: list[str] = []
        engines = self

        async def sarvam(text, source, target, model, mode="formal"):
            engines.sarvam_calls.append(text)
            engines.order.append("sarvam")
            if sarvam_fn is None:
                raise T.SarvamError("down", transient=True)
            return sarvam_fn(text)

        async def gemini(text, source, target, *, terms, masks=None, strict_reasons=None, context=None):
            engines.gemini_calls.append((text, {"strict": strict_reasons}))
            engines.order.append("gemini")
            if gemini_fn is None:
                raise T.TranslationUnavailable("down")
            return gemini_fn(text), "gemini:stub"

        monkeypatch.setattr(T, "_sarvam_translate_chunk", sarvam)
        monkeypatch.setattr(T, "_gemini_translate_chunk", gemini)
        monkeypatch.setattr(T, "sarvam_available", lambda: sarvam_fn is not None or True)
        monkeypatch.setattr(T, "ai_live", lambda: gemini_fn is not None)
        monkeypatch.setattr(T, "translation_is_live", lambda: True)


def hindi(text: str) -> str:
    """A pretend 'translation' that keeps every number, token and identifier but changes the words."""
    return text.replace("File the", "दाखिल करें").replace("hearing", "सुनवाई").replace("Hearing", "सुनवाई").replace("on", "को")


async def test_sarvam_result_is_used_when_it_verifies(monkeypatch):
    eng = Engines(monkeypatch, sarvam_fn=hindi, gemini_fn=lambda t: "unused")
    out = await T.translate_text("Hearing on 14 February 2027 in RCS/2026/412", "hi", source_language="en", use_cache=False)
    assert out.engine.startswith("sarvam") and not out.needs_review
    assert "RCS/2026/412" in out.text and "14" in out.text and "2027" in out.text
    assert eng.gemini_calls == []


async def test_dropped_token_with_a_legal_term_goes_straight_to_gemini(monkeypatch):
    eng = Engines(monkeypatch, sarvam_fn=lambda t: "फाइल करें", gemini_fn=lambda t: t.replace("File the", "दाखिल करें").replace("before", "से पहले"))
    out = await T.translate_text("File the vakalatnama before 14 February 2027", "hi", source_language="en", use_cache=False)
    assert out.engine.startswith("gemini") and not out.needs_review
    assert "वकालतनामा" in out.text
    assert len(eng.sarvam_calls) == 1, "no pointless unmasked retry when a legal term is present"


async def test_changed_number_is_caught_and_retried_with_stricter_instructions(monkeypatch):
    attempts = []

    def gemini(text):
        attempts.append(text)
        return "भुगतान ₹54,000 करें" if len(attempts) == 1 else "भुगतान ₹45,000 करें"

    eng = Engines(monkeypatch, sarvam_fn=None, gemini_fn=gemini)
    out = await T.translate_text("Pay Rs. 45,000 now", "hi", source_language="en", use_cache=False)
    assert "45,000" in out.text and not out.needs_review
    assert len(eng.gemini_calls) == 2 and eng.gemini_calls[1][1]["strict"], "second attempt carries the failure reasons"


async def test_unverifiable_result_is_returned_but_flagged_for_review(monkeypatch):
    Engines(monkeypatch, sarvam_fn=None, gemini_fn=lambda t: "भुगतान ₹99 करें")
    out = await T.translate_text("Pay Rs. 45,000 now", "hi", source_language="en", use_cache=False)
    assert out.needs_review and out.review_reasons


async def test_no_engine_means_unavailable_never_canned_text(monkeypatch):
    Engines(monkeypatch, sarvam_fn=None, gemini_fn=None)
    with pytest.raises(T.TranslationUnavailable) as exc:
        await T.translate_text("Pay now", "hi", source_language="en", use_cache=False)
    assert "Couldn't translate" in str(exc.value)


async def test_romanised_input_tries_gemini_before_sarvam(monkeypatch):
    eng = Engines(monkeypatch, sarvam_fn=hindi, gemini_fn=lambda t: "क्लायंटने सांगितले की 7/12 उतारा शुक्रवारपर्यंत पाहिजे")
    out = await T.translate_text("Client ne bataya ki 7/12 utara Friday tak chahiye", "mr", source_language=None, use_cache=False)
    assert eng.order[0] == "gemini"
    assert "7/12" in out.text


async def test_same_language_is_returned_unchanged(monkeypatch):
    eng = Engines(monkeypatch, sarvam_fn=hindi, gemini_fn=lambda t: "x")
    out = await T.translate_text("सुनवाई १५ जनवरी को है", "hi", source_language="hi", use_cache=False)
    assert out.text == "सुनवाई १५ जनवरी को है" and not out.changed and eng.order == []


async def test_multiline_text_keeps_numbering_and_blank_lines(monkeypatch):
    Engines(monkeypatch, sarvam_fn=lambda t: t.replace("File", "दाखिल करें").replace("Call", "फोन करें"), gemini_fn=None)
    src = "INSTRUCTIONS\n\n1. File the reply by 14 February 2027\n2. Call the client"
    out = await T.translate_text(src, "hi", source_language="en", use_cache=False)
    lines = out.text.split("\n")
    assert len(lines) == 4 and lines[1] == "" and lines[2].startswith("1. ") and lines[3].startswith("2. ")


async def test_short_texts_share_one_engine_call_and_each_is_verified(monkeypatch):
    good = {
        "Plaintiff is Ramesh Patil": "वादी रमेश पाटिल हैं",
        "Next hearing on 14 February": "अगली सुनवाई 14 फरवरी को है",
        "Defendant is Deshmukh": "प्रतिवादी देशमुख हैं",
        "Court is Pune Civil Court": "न्यायालय पुणे दीवानी न्यायालय है",
    }

    def sarvam(text):
        lines = [good.get(ln, ln) for ln in text.split("\n")]
        return "\n".join(ln.replace("14", "41") for ln in lines)  # corrupts the one line that has a number

    eng = Engines(monkeypatch, sarvam_fn=sarvam, gemini_fn=lambda t: "\n".join(good.get(ln, ln) for ln in t.split("\n")))
    texts = list(good)
    outs = await T.translate_texts(texts, "hi", source_language="en", use_cache=False)
    assert len(eng.sarvam_calls) == 1 and eng.sarvam_calls[0].count("\n") == 3, "four texts, one engine call to start with"
    # the batch had one corrupted number, so the backup engine redid it; every text ends up right and verified
    assert [o.text for o in outs] == [good[t] for t in texts]
    assert "41" not in outs[1].text and not any(o.needs_review for o in outs)
    assert len(eng.gemini_calls) == 1


async def test_a_batch_where_every_line_is_clean_needs_one_call_only(monkeypatch):
    good = {"Plaintiff is Ramesh Patil": "वादी रमेश पाटिल हैं", "Defendant is Deshmukh": "प्रतिवादी देशमुख हैं", "Court is Pune Civil Court": "न्यायालय पुणे दीवानी न्यायालय है"}
    eng = Engines(monkeypatch, sarvam_fn=lambda t: "\n".join(good.get(ln, ln) for ln in t.split("\n")), gemini_fn=None)
    outs = await T.translate_texts(list(good), "hi", source_language="en", use_cache=False)
    assert [o.text for o in outs] == list(good.values()) and len(eng.sarvam_calls) == 1


async def test_an_engine_that_hands_the_original_back_unchanged_is_caught(monkeypatch):
    src = "The defendant has encroached on the plaintiff's land near the boundary wall."
    assert T.verify_translation(src, src, "en", "hi") == ["The text was not translated into the requested language."]
    assert T.verify_translation(src, "प्रतिवादी ने वादी की भूमि पर सीमा की दीवार के पास अतिक्रमण किया है।", "en", "hi") == []
    # acronyms, names and identifiers kept in Latin are fine
    assert T.verify_translation("BNS 318 FIR 234/2021", "BNS 318 FIR 234/2021", "en", "hi") == []
    assert T.verify_translation("File the reply in RCS/2026/412 by 14 February 2027", "RCS/2026/412 में 14 February 2027 तक उत्तर दाखिल करें", "en", "hi") == []


async def test_structure_translation_leaves_ids_dates_and_enums_alone(monkeypatch):
    hindi = {"Client owns land.": "मुवक्किल के पास भूमि है।", "A second paragraph here.": "यहाँ दूसरा अनुच्छेद है।", "Fact one about the land": "भूमि के बारे में पहला तथ्य"}
    Engines(monkeypatch, sarvam_fn=lambda t: "\n".join(hindi.get(x, x) for x in t.split("\n")), gemini_fn=None)
    obj = {
        "id": "c0000000-0000-0000-0000-000000000001",
        "summary": "Client owns land.\n\nA second paragraph here.",
        "event_date": "2026-05-14",
        "source_basis": "explicitly_mentioned",
        "items": [{"statement": "Fact one about the land", "start_time": 3.5, "category": "fact"}],
    }
    out, meta = await T.translate_structure(obj, "hi", source_language="en", use_cache=False)
    assert out["id"] == obj["id"] and out["event_date"] == "2026-05-14" and out["source_basis"] == "explicitly_mentioned"
    assert out["items"][0]["category"] == "fact" and out["items"][0]["start_time"] == 3.5
    assert out["summary"] == "मुवक्किल के पास भूमि है।\n\nयहाँ दूसरा अनुच्छेद है।" and out["items"][0]["statement"] == "भूमि के बारे में पहला तथ्य"
    assert meta.count == 3 and not meta.needs_review


# ───────────────────────────── Demo Mode fixtures ─────────────────────────────


@pytest.fixture
def demo_fixtures(monkeypatch, tmp_path):
    import json

    body = "Hearing is on 14 February 2027."
    path = tmp_path / "fx.json"
    path.write_text(
        json.dumps({"entries": {T.text_hash(T.normalize_source(body)): {"src": "en", "text": body, "t": {"hi": "सुनवाई 14 फरवरी 2027 को है।", "te": "విచారణ 2027 ఫిబ్రవరి 14న."}}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(T, "FIXTURE_PATH", path)
    T.reload_fixtures()
    monkeypatch.setattr(T, "translation_is_live", lambda: False)
    yield body
    T.reload_fixtures()


async def test_demo_returns_the_exact_fixture_without_a_marker(demo_fixtures):
    out = await T.translate_text(demo_fixtures, "te", source_language="en", use_cache=False)
    assert out.text == "విచారణ 2027 ఫిబ్రవరి 14న." and out.engine == "demo:fixture" and not out.preview


async def test_demo_without_a_fixture_adds_a_clear_preview_marker(demo_fixtures):
    out = await T.translate_text("A sentence nobody translated ahead of time.", "te", source_language="en", use_cache=False)
    assert out.preview and out.text.endswith(T.PREVIEW_MARKER)


async def test_demo_same_language_needs_no_fixture(demo_fixtures):
    out = await T.translate_text(demo_fixtures, "en", source_language="en", use_cache=False)
    assert out.text == demo_fixtures and not out.preview
