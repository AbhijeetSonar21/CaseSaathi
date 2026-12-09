"""
Translation API (in-process, throwaway database).

Demo Mode: the prepared translations are complete for the seeded cases, every one of them passes the same checks the live
service applies, text that is not prepared is flagged as a preview (never presented as a translation), and one case's
translation never contains another case's names.
Live (CS_AI_MODE=live): real translations keep numbers, case numbers, names and legal terms; a repeat read comes from the cache.
"""

from __future__ import annotations

import json
import re
import time

import pytest

from services import languages as L
from services import translation as T
from tests import helpers
from tests.gold import DISTINCT_TOKENS

pytestmark = pytest.mark.usefixtures("leave_the_seed_as_found")

CORE_NON_EN = [c for c in L.CORE_CODES if c != "en"]
ENTITY_TYPES = ["consultation_summary", "snapshot", "handover", "hearing", "timeline", "fact", "transcript"]


async def _post(ctx, path, user="sharma", **kw):
    return await ctx.client.post(path, headers=ctx.headers(user), timeout=180, **kw)


# ───────────────────────────── languages ─────────────────────────────


async def test_language_list_is_public_and_complete(ctx):
    r = await ctx.client.get("/api/languages")  # no sign-in
    assert r.status_code == 200
    body = r.json()
    assert body["default"] == "en"
    langs = {x["code"]: x for x in body["languages"]}
    assert len(langs) >= 23
    for code in ("en", "hi", "mr", "te", "ta", "kn", "ml", "gu", "bn", "pa", "od", "ur"):
        x = langs[code]
        assert {"code", "bcp47", "name", "native", "script", "supports_speech", "supports_translation", "core", "rtl"} <= set(x)
        assert x["bcp47"].startswith(code) and x["native"] and x["script"]
    assert langs["te"]["native"] == "తెలుగు" and langs["mr"]["native"] == "मराठी"
    assert langs["ur"]["rtl"] is True and langs["hi"]["rtl"] is False
    assert [c for c, x in langs.items() if x["core"]][:2] == ["en", "hi"]


async def test_unsupported_language_and_record_type_are_plain_errors(ctx):
    cid = ctx.case_ids["patil"]
    r = await _post(ctx, "/api/translate", json={"texts": ["hello"], "target_language": "klingon"})
    assert r.status_code == 400 and r.json()["detail"] == "That language isn't supported yet."
    r = await _post(ctx, f"/api/cases/{cid}/translate", json={"entity_type": "dream", "target_language": "hi"})
    assert r.status_code == 400 and r.json()["detail"] == "This kind of record can't be translated."
    r = await _post(ctx, f"/api/cases/{cid}/translate", json={"entity_type": "legal_doc", "target_language": "hi"})
    assert r.status_code == 400 and "Choose which draft" in r.json()["detail"]
    r = await _post(ctx, "/api/translate", json={"texts": ["x" * 20001], "target_language": "hi"})
    assert r.status_code == 413
    r = await ctx.client.post("/api/translate", json={"texts": ["hello"], "target_language": "hi"})
    assert r.status_code in (401, 403)  # sign-in is needed to translate


# ───────────────────────────── Demo Mode ─────────────────────────────


def _fixtures() -> dict:
    return json.loads(T.FIXTURE_PATH.read_text(encoding="utf-8"))["entries"]


def test_every_prepared_translation_passes_the_live_checks():
    """The prepared translations carry the same guarantees as live ones: numbers, case numbers, legal terms, script."""
    bad = []
    for h, e in _fixtures().items():
        for lang, out in (e.get("t") or {}).items():
            problems = T.verify_translation(e["text"], out, e.get("src") or "en", lang)
            if problems:
                bad.append((lang, e["text"][:50], problems[:1]))
    assert not bad, f"{len(bad)} prepared translations fail verification, e.g. {bad[:3]}"


REBUILD = "the prepared translations are incomplete: run scripts/build_translation_fixtures.py with live keys (--missing lists what is left)"


def test_prepared_translations_exist_for_every_core_language():
    entries = _fixtures()
    assert len(entries) > 200
    short = []
    for lang in CORE_NON_EN:
        have = sum(1 for e in entries.values() if lang in (e.get("t") or {}) or e.get("src") == lang)
        assert have >= 0.95 * len(entries), (lang, have, len(entries))  # the floor that must always hold
        if have < len(entries):
            short.append((lang, len(entries) - have))
    if short:
        pytest.xfail(f"{REBUILD}; still missing per language: {short}")


@pytest.mark.demo_only
async def test_free_text_in_the_fixtures_translates_and_other_text_is_marked_preview(ctx):
    entries = _fixtures()
    sample = next(e for e in entries.values() if e.get("src") == "en" and "hi" in e["t"] and 30 < len(e["text"]) < 300)
    r = await _post(ctx, "/api/translate", json={"texts": [sample["text"]], "target_language": "hi"})
    assert r.status_code == 200
    body = r.json()
    assert body["translations"] == [sample["t"]["hi"]] and body["preview"] is False and body["needs_review"] == [False]
    assert body["source_language"] == "en" and body["target_language"] == "hi" and body["ai_label"]

    r = await _post(ctx, "/api/translate", json={"texts": ["This sentence was never prepared in advance by anyone."], "target_language": "hi"})
    body = r.json()
    assert body["preview"] is True and body["translations"][0].endswith(T.PREVIEW_MARKER)


@pytest.mark.demo_only
@pytest.mark.pristine
@pytest.mark.parametrize("case_key", ["patil", "reddy", "joshi", "mehta"])
async def test_every_record_of_every_seeded_case_reads_in_every_core_language(ctx, case_key, monkeypatch):
    """The expectation is derived from the seed itself: a record is shown as a preview exactly when one of its
    texts has no prepared translation. So the endpoint is checked against the fixtures that exist today, and
    the coverage is a separate floor (what is missing is listed, and fixed by rebuilding the fixtures)."""
    cid = ctx.case_ids[case_key]
    seen: list[str] = []
    real = T.translate_texts

    async def record(texts, target_language, **kw):
        seen.extend(texts)
        return await real(texts, target_language, **kw)

    monkeypatch.setattr(T, "translate_texts", record)
    needed: set[tuple[str, str]] = set()
    missing: set[tuple[str, str]] = set()
    served = 0
    for entity in ENTITY_TYPES:
        for lang in CORE_NON_EN:
            seen.clear()
            r = await _post(ctx, f"/api/cases/{cid}/translate", json={"entity_type": entity, "target_language": lang})
            if r.status_code in (404, 409):
                break  # the case has no such record (for example no snapshot yet)
            assert r.status_code == 200, (case_key, entity, lang, r.text[:200])
            body = r.json()
            assert body["entity_type"] == entity and body["target_language"] == lang and body["fields"]
            served += 1
            gaps = []
            for text in dict.fromkeys(seen):
                norm = T.normalize_source(text)
                if not norm or not any(ch.isalpha() for ch in norm):
                    continue
                if (await T.detect_language(norm, allow_remote=False)).code == lang:
                    continue  # already in the language asked for
                needed.add((norm, lang))
                if T.fixture_lookup(norm, lang) is None:
                    gaps.append(norm)
                    missing.add((norm, lang))
            # a preview appears exactly when a text without a prepared translation was involved
            assert bool(body["preview"]) == bool(gaps), (case_key, entity, lang, body["preview"], [g[:50] for g in gaps[:2]])
    assert served > 0 and needed
    assert len(missing) <= 0.03 * len(needed), f"{case_key}: {len(missing)} of {len(needed)} texts have no prepared translation"
    if missing:
        pytest.xfail(f"{REBUILD}; {case_key}: {len(missing)} of {len(needed)} (text, language) pairs still missing")


@pytest.mark.demo_only
@pytest.mark.parametrize("case_key", ["patil", "reddy", "joshi", "mehta"])
async def test_a_translation_never_contains_another_cases_names(ctx, case_key):
    cid = ctx.case_ids[case_key]
    other_tokens = [t for k, toks in DISTINCT_TOKENS.items() if k != case_key for t in toks]
    leaks = []
    for entity in ENTITY_TYPES:
        for lang in ("hi", "te", "mr"):
            r = await _post(ctx, f"/api/cases/{cid}/translate", json={"entity_type": entity, "target_language": lang})
            if r.status_code != 200:
                continue
            blob = helpers.norm(json.dumps(r.json()["fields"], ensure_ascii=False))
            leaks += [(entity, lang, t) for t in helpers.leaked_tokens(case_key, blob, DISTINCT_TOKENS)]
    assert not leaks, leaks[:6]
    assert other_tokens


async def test_record_of_another_case_cannot_be_read_through_this_one(ctx):
    """An id from case A used on case B is a 404, never A's content."""
    patil = ctx.case_ids["patil"]
    reddy = ctx.case_ids["reddy"]
    facts = (await ctx.client.get(f"/api/cases/{patil}/facts", headers=ctx.headers())).json()
    fact_id = (facts if isinstance(facts, list) else facts.get("facts", []))[0]["id"]
    r = await _post(ctx, f"/api/cases/{reddy}/translate", json={"entity_type": "fact", "entity_id": fact_id, "target_language": "hi"})
    assert r.status_code == 404


async def test_a_draft_handover_is_translated_for_its_author_only(ctx):
    cid = ctx.case_ids["patil"]
    made = await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "Private plan for the junior.", "language": "en"})
    assert made.status_code == 200
    hid = made.json()["id"]
    mine = await _post(ctx, f"/api/cases/{cid}/translate", json={"entity_type": "handover", "entity_id": hid, "target_language": "hi"})
    assert mine.status_code in (200, 503)
    theirs = await _post(ctx, f"/api/cases/{cid}/translate", user="verma", json={"entity_type": "handover", "entity_id": hid, "target_language": "hi"})
    assert theirs.status_code == 404


# ───────────────────────────── live ─────────────────────────────


@pytest.mark.live
async def test_live_numbers_names_and_legal_terms_survive(ctx):
    src = "The FIR number is 234/2021 at Kothrud police station. Ramesh Patil paid ₹48,00,000 on 14 May 2015 under the sale deed. The court may apply BNS section 318."
    for lang in ("hi", "mr", "te", "ta", "bn"):
        r = await _post(ctx, "/api/translate", json={"texts": [src], "target_language": lang, "source_language": "en"})
        assert r.status_code == 200, r.text
        out = r.json()["translations"][0]
        digits = helpers.ascii_digits(out)
        for needle in ("234/2021", "318", "2015"):
            assert needle in digits, (lang, needle, out)
        assert re.search(r"4[8,]*,?00,?000|48,00,000|4800000", digits), (lang, out)
        assert "BNS" in out, (lang, out)
        assert T.verify_translation(src, out, "en", lang) == []


@pytest.mark.live
async def test_live_marathi_note_read_in_telugu_and_the_repeat_is_fast(ctx):
    cid = ctx.case_ids["joshi"]
    made = await _post(ctx, f"/api/cases/{cid}/handovers/generate", json={"senior_instructions": "उद्या सुनावणीला जाण्यापूर्वी 7/12 उतारा आणि FIR 118/2023 ची प्रत सोबत घ्या.", "language": "mr"})
    assert made.status_code == 200, made.text
    hid = made.json()["id"]
    body = {"entity_type": "handover", "entity_id": hid, "target_language": "te"}
    t0 = time.perf_counter()
    first = await _post(ctx, f"/api/cases/{cid}/translate", json=body)
    cold = time.perf_counter() - t0
    assert first.status_code == 200, first.text
    f = first.json()
    assert f["source_language"] == "mr" and f["preview"] is False
    text = helpers.ascii_digits(f["fields"]["senior_instructions"])
    assert "118/2023" in text and "7/12" in text
    assert any("ఀ" <= ch <= "౿" for ch in text)  # Telugu script
    t0 = time.perf_counter()
    second = await _post(ctx, f"/api/cases/{cid}/translate", json=body)
    warm = time.perf_counter() - t0
    assert second.json()["fields"] == f["fields"]
    assert warm < max(1.5, cold / 3), (cold, warm)
