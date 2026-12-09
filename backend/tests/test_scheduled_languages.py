"""
Every language of the Eighth Schedule works across the platform: the registry, consent, the case assistant's fixed
replies and instructions, client-update dates, document fonts and labels, page reading and script detection.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from services import client_update_text as CT
from services import grounded_qa as G
from services import languages as L
from services import local_ocr
from services.documents import fonts, labels

SCHEDULED = {
    "Assamese": "as", "Bengali": "bn", "Bodo": "brx", "Dogri": "doi", "Gujarati": "gu", "Hindi": "hi", "Kannada": "kn",
    "Kashmiri": "ks", "Konkani": "kok", "Maithili": "mai", "Malayalam": "ml", "Manipuri": "mni", "Marathi": "mr",
    "Nepali": "ne", "Odia": "od", "Punjabi": "pa", "Sanskrit": "sa", "Santhali": "sat", "Sindhi": "sd", "Tamil": "ta",
    "Telugu": "te", "Urdu": "ur",
}
CODES = sorted(SCHEDULED.values())


def test_registry_lists_all_22_scheduled_languages_and_english():
    assert len(SCHEDULED) == 22
    assert set(L.ALL_CODES) == set(CODES) | {"en"}
    for name, code in SCHEDULED.items():
        assert L.normalize_language(name) == code, name
        assert L.normalize_language(f"{code}-IN") == code
        lang = L.get_language(code)
        assert lang.supports_speech and lang.supports_translation, code
    assert L.normalize_language("Manipuri (Meitei)") == "mni"
    assert L.normalize_language("Santali") == "sat"


@pytest.mark.parametrize("code", CODES)
def test_consent_is_accepted_in_every_scheduled_language(code):
    from routers.consultations import LOCALIZED_CONSENT_COPY, _consent_language

    assert _consent_language(code) == code
    assert _consent_language(L.english_name(code)) == code
    copy = LOCALIZED_CONSENT_COPY.get(code)
    if copy:  # where written wording exists it names the app and is in the language's own script
        assert "CaseSaathi" in copy["body"] and copy["title"]
        assert L.dominant_script(copy["body"])[0] == L.get_language(code).script_code


def test_consent_rejects_an_unknown_language():
    from routers.consultations import _consent_language

    with pytest.raises(HTTPException):
        _consent_language("klingon")


@pytest.mark.parametrize("code", CODES)
def test_assistant_keeps_the_language_code_and_names_it(code):
    plan = type("Plan", (), {"language": code})()
    assert G._lang(plan, None) == code  # three-letter codes are not cut to two ("sat" is not Sanskrit)
    instruction = G._lang_instruction(code, romanised=False)
    assert L.get_language(code).name in instruction and L.get_language(code).script in instruction
    assert G.OUT_OF_SCOPE.get(code, G.OUT_OF_SCOPE["en"])
    assert "{}" in G.PART_MISSING.get(code, G.PART_MISSING["en"])


def test_odia_is_named_odia_not_by_its_code():
    assert "Odia" in G._lang_instruction("od", romanised=False)
    assert "Odia" in G._lang_instruction("or", romanised=False)


@pytest.mark.parametrize("code", CODES)
def test_client_update_dates_are_written_never_iso(code):
    text = CT.humanize_iso_dates("Next hearing 2026-12-22.", code)
    assert "2026-12-22" not in text and "22" in text and "2026" in text
    assert CT.signature_line("Priya Sharma", code)


@pytest.mark.parametrize("code", CODES)
def test_every_script_has_a_document_font(code):
    script = fonts.LANG_SCRIPT[code]
    assert fonts.cs_font_for(script) != "Noto Sans", code  # a generic font would drop the glyphs in a PDF
    assert labels.L(code, "affidavit")


def test_meitei_and_ol_chiki_text_get_their_fonts():
    assert fonts.font_for_text("ᱥᱟᱱᱛᱟᱲᱤ") == "Noto Sans Ol Chiki"
    assert fonts.font_for_text("ꯃꯅꯤꯄꯨꯔꯤ") == "Noto Sans Meetei Mayek"
    from services import transcript

    assert transcript.script_font("ᱥ") == "Noto Sans Ol Chiki"
    assert transcript.script_font("ا") == "Noto Naskh Arabic"


def test_page_reading_uses_the_case_language_within_its_script(monkeypatch):
    monkeypatch.setattr(local_ocr, "installed_languages", lambda: set())
    assert local_ocr._langs("Devanagari", "ne").startswith("nep")
    assert local_ocr._langs("Devanagari", "sa").startswith("san")
    assert local_ocr._langs("Bengali", "as").startswith("asm")
    assert local_ocr._langs("Arabic", "sd").startswith("snd")
    assert local_ocr._langs("Devanagari", "Nepali").startswith("nep")
    # a page in another script than the case language is read by its own script
    assert local_ocr._langs("Tamil", "ne").startswith("tam")
    for code in CODES:
        if code not in ("sat",):
            assert local_ocr.LANG_HINTS.get(code), code


@pytest.mark.parametrize(
    "text,code",
    [
        ("আমাৰ গোচৰৰ শুনানি", "as"),
        ("আমাদের মামলার শুনানি", "bn"),
        ("مقدمے کی سماعت", "ur"),
        ("ڪيس جي ٻڌڻي", "sd"),
        ("ᱥᱟᱱᱛᱟᱲᱤ ᱯᱟᱹᱨᱥᱤ", "sat"),
        ("ꯃꯅꯤꯄꯨꯔꯤ ꯂꯣꯟ", "mni"),
    ],
)
def test_script_detection_tells_shared_scripts_apart(text, code):
    assert L.guess_language_by_script(text) == code
