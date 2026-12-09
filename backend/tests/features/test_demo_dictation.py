"""
Demo Mode dictation (POST /api/speech/transcribe with a context): the sentence a voice button drops in must be
about the case it is on, in its language when a prepared translation exists, and never another case's people,
places or documents. With no case attached it names no one.
"""

from __future__ import annotations

import re

import pytest

from services import demo_dictation as DD
from tests import helpers
from tests.gold import DISTINCT_TOKENS, WORD_TOKENS

pytestmark = [pytest.mark.demo_only, pytest.mark.usefixtures("leave_the_seed_as_found")]

CASES = ("patil", "reddy", "joshi", "mehta")
AUDIO = b"RIFF" + b"\x00" * 400


def _foreign(text: str, own: str) -> list[str]:
    """Identifying words of the OTHER sample cases that appear in `text`."""
    blob = helpers.norm(text)
    found = []
    for key, toks in DISTINCT_TOKENS.items():
        if key == own:
            continue
        for t in toks:
            hit = re.search(rf"\b{re.escape(t)}\b", blob) if t in WORD_TOKENS else t in blob
            if hit:
                found.append(f"{key}:{t}")
    return found


async def _dictate(ctx, context, case_key=None, language=None, user="sharma", **extra):
    data = {"context_hint": context, **extra}
    if case_key:
        data["case_id"] = str(ctx.case_ids[case_key])
    if language:
        data["language_hint"] = language
    r = await ctx.client.post("/api/speech/transcribe", headers=ctx.headers(user), files={"file": ("a.wav", AUDIO, "audio/wav")}, data=data, timeout=60)
    return r


@pytest.mark.parametrize("case_key", CASES)
@pytest.mark.parametrize("context", DD.CONTEXTS)
async def test_the_sentence_is_about_this_case_and_no_other(ctx, case_key, context):
    r = await _dictate(ctx, context, case_key)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["text"].strip() and body["provider"] == "mock" and body["reason"] is None and body["warning"] is None
    assert body["text"] == DD.SNIPPETS[case_key][context] and body["language"] == "EN"
    assert _foreign(body["text"], case_key) == [], (case_key, context, body["text"])


@pytest.mark.parametrize("case_key", CASES)
async def test_each_case_gets_its_own_words(ctx, case_key):
    seen = {c: (await _dictate(ctx, c, case_key)).json()["text"] for c in DD.CONTEXTS}
    blob = helpers.norm(" ".join(seen.values()))
    own = [t for t in DISTINCT_TOKENS[case_key] if re.search(rf"\b{re.escape(t)}\b", blob)]
    assert own, (case_key, seen)  # names a place or a party of this case
    assert len(set(seen.values())) == 4  # the four buttons give four different sentences


async def test_without_a_case_the_sentence_names_no_one(ctx):
    for context in DD.CONTEXTS:
        body = (await _dictate(ctx, context)).json()
        assert body["text"] == DD.NEUTRAL[context]
        everyone = [f"{k}:{t}" for k, toks in DISTINCT_TOKENS.items() for t in toks if (re.search(rf"\b{re.escape(t)}\b", helpers.norm(body["text"])) if t in WORD_TOKENS else t in helpers.norm(body["text"]))]
        assert everyone == [], (context, body["text"])


async def test_a_case_that_is_not_a_sample_gets_the_neutral_sentence(ctx):
    r = await ctx.client.post(
        "/api/cases", headers=ctx.headers("sharma"),
        json={"case_number": "DICT/2026/001", "title": "Sharma vs. Gupta, Shop Dispute", "court": "Delhi District Court", "case_type": "Civil", "language": "en", "client_name": "Asha Sharma"},
    )
    assert r.status_code == 201, r.text
    cid = r.json().get("id") or r.json()["case"]["id"]
    try:
        r = await ctx.client.post("/api/speech/transcribe", headers=ctx.headers("sharma"), files={"file": ("a.wav", AUDIO, "audio/wav")}, data={"context_hint": "fact", "case_id": cid}, timeout=60)
        assert r.json()["text"] == DD.NEUTRAL["fact"]
    finally:
        await ctx.client.post(f"/api/cases/{cid}/trash", headers=ctx.headers("sharma"))
        await ctx.client.delete(f"/api/cases/{cid}/permanent", headers=ctx.headers("sharma"))


async def test_a_case_the_user_cannot_open_is_refused(ctx):
    import uuid

    r = await _dictate(ctx, "qa", None, case_id=str(uuid.uuid4()))
    assert r.status_code == 404


async def test_the_language_reported_is_the_language_of_the_text(ctx):
    """A prepared translation is returned in its own language; with none, the English sentence says it is English."""
    for case_key in CASES:
        for context in DD.CONTEXTS:
            body = (await _dictate(ctx, context, case_key, language="hi")).json()
            devanagari = sum(0x0900 <= ord(c) <= 0x097F for c in body["text"]) > 3
            assert body["language"] == ("HI" if devanagari else "EN"), (case_key, context, body["language"], body["text"][:40])
            assert body["translated_text"] == DD.SNIPPETS[case_key][context]  # the English reading is always there
            if devanagari:
                assert _foreign(body["text"], case_key) == []


def test_every_sentence_uses_only_facts_of_its_own_case():
    """Numbers and names in a sentence come from that case's own records (title, number and the seeded conversation)."""
    from providers.speech import _load_demo_dialogues

    data = _load_demo_dialogues()["cases"]
    titles = {
        "patil": "Patil vs. Deshmukh Land Encroachment Dispute RCS/2026/412 Pune Civil Court Kothrud",
        "reddy": "Reddy vs. Rao Commercial Lease Eviction Banjara Hills Hyderabad",
        "joshi": "Joshi vs. Kulkarni Plot Encroachment Nashik Gangapur Road",
        "mehta": "Mehta Divorce Case Mumbai",
    }
    generic = {"today", "next", "friday", "judge", "section", "transfer", "property", "act", "mr", "court", "civil", "collect", "prepare", "what", "the", "and"}
    for key, per_context in DD.SNIPPETS.items():
        corpus = helpers.norm(" ".join(s["en"] for s in data[key]["segments"]) + " " + titles[key])
        for context, sentence in per_context.items():
            for num in re.findall(r"\d[\d,./]*\d|\d", helpers.ascii_digits(sentence)):
                assert helpers.norm(num) in corpus, (key, context, num, sentence)
            for name in re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{3,}\b", sentence):
                if name.lower() in generic:
                    continue
                assert helpers.norm(name) in corpus, (key, context, name, sentence)


def test_the_translation_builder_covers_every_sentence():
    texts = DD.all_snippets()
    assert len(texts) == len(set(texts)) == 4 * (len(DD.SNIPPETS) + 1)
    # the Demo Mode translation fixtures are built from these (scripts/build_translation_fixtures.py imports all_snippets)
    src = open("scripts/build_translation_fixtures.py", encoding="utf-8").read()
    assert "demo_dictation.all_snippets()" in src
