"""
Client-facing wording that must be right by construction: dates are written as the reader writes them,
never as 2026-12-22, and a message is signed by the advocate, not by "CaseSaathi Advocate Office".

Pure unit tests (no database, no network): the deterministic formatting that Demo Mode and live mode share.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

import pytest

from services import client_update_text as CT
from services import languages as L

ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
D = date(2026, 12, 22)


# ───────────────────────────── dates ─────────────────────────────


@pytest.mark.parametrize(
    "lang, month",
    [("en", "December"), ("hi", "दिसंबर"), ("mr", "डिसेंबर"), ("te", "డిసెంబర్"), ("ta", "டிசம்பர்"), ("kn", "ಡಿಸೆಂಬರ್"),
     ("ml", "ഡിസംബർ"), ("gu", "ડિસેમ્બર"), ("bn", "ডিসেম্বর"), ("pa", "ਦਸੰਬਰ"), ("od", "ଡିସେମ୍ବର")],
)
def test_a_date_is_written_in_the_readers_language(lang, month):
    assert CT.format_date(D, lang) == f"22 {month} 2026"


def test_every_core_language_has_twelve_months_in_its_own_script():
    for lang in L.CORE_CODES:
        months = CT.MONTHS.get(lang)
        assert months and len(months) == 12 and len(set(months)) >= 11, lang
        scripts = {unicodedata.name(c).split()[0] for m in months for c in m if c.isalpha()}
        expected = {"en": {"LATIN"}, "hi": {"DEVANAGARI"}, "mr": {"DEVANAGARI"}, "te": {"TELUGU"}, "ta": {"TAMIL"}, "kn": {"KANNADA"},
                    "ml": {"MALAYALAM"}, "gu": {"GUJARATI"}, "bn": {"BENGALI"}, "pa": {"GURMUKHI"}, "od": {"ORIYA"}}[lang]
        assert scripts == expected, (lang, scripts)


def test_a_language_without_a_month_table_falls_back_to_english_names_not_iso():
    assert CT.format_date(D, "sat") == "22 December 2026"  # Santali (Ol Chiki) has no month table here
    assert CT.format_date(D, "zz-unknown") == "22 December 2026"


def test_the_digits_stay_western_in_every_language():
    for lang in ("hi", "mr", "te", "ta"):
        text = CT.format_date(D, lang)
        assert re.search(r"\b22\b", text) and "2026" in text


def test_iso_dates_in_prose_become_written_dates():
    text = "अगली सुनवाई की तारीख: 2026-12-22। भुगतान की अंतिम तिथि 2027-01-05।"
    out = CT.humanize_iso_dates(text, "hi")
    assert out == "अगली सुनवाई की तारीख: 22 दिसंबर 2026। भुगतान की अंतिम तिथि 5 जनवरी 2027।"
    assert not ISO.search(out)


def test_iso_dates_inside_english_prose():
    assert CT.humanize_iso_dates("The next hearing is on 2026-12-22 (filed 2026-03-03).", "en") == \
        "The next hearing is on 22 December 2026 (filed 3 March 2026)."


def test_things_that_only_look_like_dates_are_left_alone():
    for text in ("Case RCS/2026-12-22/5", "ref 2026-02-30", "id 12026-12-221", "phone 1234-56-78", "v2026-12-22"):
        assert CT.humanize_iso_dates(text, "en") == text, text


def test_structures_are_humanised_value_by_value_and_keys_are_untouched():
    data = {"background": "Hearing on 2026-12-22.", "pending": ["File reply (due 2027-01-05)", "No date"], "2026-12-22": {"n": 3, "when": "2026-12-23"}}
    out = CT.humanize_structure(data, "en")
    assert out["background"] == "Hearing on 22 December 2026."
    assert out["pending"] == ["File reply (due 5 January 2027)", "No date"]
    assert out["2026-12-22"] == {"n": 3, "when": "23 December 2026"}


# ───────────────────────────── sign-off ─────────────────────────────


def test_signature_uses_the_advocates_name_and_does_not_double_the_title():
    assert CT.signature_line("Adv. Priya Sharma", "en") == "— Adv. Priya Sharma"
    assert CT.signature_line("Priya Sharma", "en") == "— Adv. Priya Sharma"
    assert CT.signature_line("Advocate Priya Sharma", "en") == "— Adv. Priya Sharma"
    assert CT.signature_line("", "en") == ""


@pytest.mark.parametrize(
    "name, lang, expected",
    [
        ("Adv. Priya Sharma", "hi", "— अधिवक्ता प्रिया शर्मा"),
        ("Adv. Priya Sharma", "mr", "— अ‍ॅड. प्रिया शर्मा"),
        ("Adv. Priya Sharma", "te", "— న్యాయవాది ప్రియ శర్మ"),
        ("Adv. Rahul Verma", "ta", "— வழக்கறிஞர் ராகுல் வர்மா"),
    ],
)
def test_the_signature_is_in_the_clients_script_when_the_name_is_known(name, lang, expected):
    assert CT.signature_line(name, lang) == expected


def test_an_unknown_name_keeps_its_latin_form_rather_than_a_half_translation():
    assert CT.signature_line("Adv. Meera Iyer", "hi") == "— Adv. Meera Iyer"
    # ...unless the live service supplied a native form
    assert CT.signature_line("Adv. Meera Iyer", "hi", native_name="मीरा अय्यर") == "— अधिवक्ता मीरा अय्यर"


@pytest.mark.parametrize(
    "ending",
    [
        "— CaseSaathi Advocate Office",
        "— केससाथी (Advocate Office)",
        "— కేస్‌సాథీ (Advocate Office)",
        "– Advocate Office",
        "Warm regards,\nAdvocate Office",
        "Regards,",
    ],
)
def test_a_generic_sign_off_is_replaced_by_the_advocates_signature(ending):
    text = f"Dear Mr. Patil,\n\nYour next hearing is on 22 December 2026.\n\n{ending}"
    out = CT.apply_signature(text, "— Adv. Priya Sharma")
    assert out.endswith("\n\n— Adv. Priya Sharma")
    assert out.count("— ") == 1
    low = out.lower()
    assert "casesaathi" not in low and "advocate office" not in low and "केससाथी" not in out and "regards" not in low
    assert "Your next hearing is on 22 December 2026." in out  # the message itself is untouched


def test_a_message_without_a_sign_off_gets_one_and_signing_twice_changes_only_the_name():
    base = "Dear Mr. Patil,\n\nThe hearing is on 22 December 2026."
    once = CT.apply_signature(base, "— Adv. Rahul Verma")
    twice = CT.apply_signature(once, "— Adv. Priya Sharma")
    assert once == base + "\n\n— Adv. Rahul Verma"
    assert twice == base + "\n\n— Adv. Priya Sharma"


def test_a_body_line_that_merely_starts_with_a_dash_is_not_taken_for_a_sign_off():
    text = "Dear Mr. Patil,\n\nPlease bring:\n- the sale deed\n- the 7/12 extract\n\nThank you for your trust in us."
    body, removed = CT.strip_signoff(text)
    assert body == text and not removed
