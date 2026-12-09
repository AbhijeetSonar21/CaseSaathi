"""
English words written in an Indian script ("बाउंड्री वॉल", "एग्रीमेंट", "క్లయింట్"): the deterministic path (Demo Mode,
and live mode when the rewrite call is unavailable) must still find them in the case's records, without matching
native words to unrelated English ones.
"""

from __future__ import annotations

import pytest

from services import query_lexicon as L
from services import retrieval

PAIRS = [
    ("बाउंड्री", "boundary"),
    ("क्लाइंट", "client"),
    ("एग्रीमेंट", "agreement"),
    ("हियरिंग", "hearing"),
    ("पेमेंट", "payment"),
    ("सर्वेयर", "surveyor"),
    ("रिपोर्ट", "report"),
    ("डॉक्यूमेंट", "document"),
    ("एफिडेविट", "affidavit"),
    ("రిపోర్ట్", "report"),
]


@pytest.mark.parametrize("native,english", PAIRS)
def test_same_sound_key_across_scripts(native, english):
    lat = L.indic_to_latin(native)
    assert L.phonetic_key(lat) == L.phonetic_key(english)
    assert L.loose_similarity(lat, english) >= 0.45


def test_romanisation_basics():
    assert L.indic_to_latin("बाउंड्री") == "baundri"
    assert L.indic_to_latin("वॉल") == "vola"
    assert L.indic_to_latin("फ़ीस")[0] == "f"  # nukta
    assert L.indic_to_latin("abc") == "abc"


def test_short_or_unlike_words_do_not_match():
    # neighbour (पड़ोसी, "parosi") shares a consonant skeleton with "price" but does not sound like it
    lat = L.indic_to_latin("पड़ोसी")
    assert L.phonetic_key(lat) == L.phonetic_key("price")
    assert L.loose_similarity(lat, "price") < 0.6


def test_only_unmapped_native_words_are_considered():
    assert L.is_unmapped_native("बाउंड्री")
    assert not L.is_unmapped_native("किराया")  # in the lexicon
    assert not L.is_unmapped_native("है")  # particle
    assert not L.is_unmapped_native("boundary")


def test_know_is_not_address():
    assert "address" not in L.to_english_keywords("सर्वेयर रिपोर्ट के बारे में क्या पता है?")
    assert "address" in L.to_english_keywords("क्लाइंट का पता क्या है?")


async def test_loanwords_come_only_from_this_case(ctx):
    from database import async_session_factory

    async with async_session_factory() as s:
        patil = await retrieval.loanword_terms(s, ctx.case_ids["patil"], "क्लाइंट ने बाउंड्री वॉल के बारे में क्या कहा?")
        assert "boundary wall" in patil
        # the Mehta matrimonial case never mentions a boundary wall: nothing is invented for it
        mehta = await retrieval.loanword_terms(s, ctx.case_ids["mehta"], "बाउंड्री वॉल के बारे में क्या कहा?")
        assert not any("boundary" in t for t in mehta)
        assert await retrieval.loanword_terms(s, ctx.case_ids["patil"], "पड़ोसी ने क्या कहा?") == []
