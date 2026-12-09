"""Citation quality, with a scripted answer model (no network).

The answer model is replaced by a script, so the checks hold in Demo Mode and in the pipeline itself:
  - evidence ids never reach the advocate, however the model writes them: [E1], [E1, E2, E3], (E1), [Evidence E2 and E3]
  - the quote shown for a marker is verbatim in that record AND supports the sentence carrying the marker
  - confidence counts the records that are really cited
  - answers never talk about "the provided evidence", "the context" or "the passages"
"""

from __future__ import annotations

import re

import pytest

from services import grounding
from tests import helpers

pytestmark = pytest.mark.new_api

# The seed dates the Patil hearing "three weeks ago" with the next date "in two weeks" (seed.py), so the labels
# are computed the same way instead of being written down on the day the test was made.
from datetime import date, timedelta  # noqa: E402

PAST_HEARING = f"{(date.today() - timedelta(days=21)).day} {(date.today() - timedelta(days=21)):%B}"
NEXT_DATE = f"{(date.today() + timedelta(days=14)).day} {(date.today() + timedelta(days=14)):%B %Y}"


def _first(evidence: dict[str, str], *needles: str) -> str:
    for eid, label in evidence.items():
        if all(n.lower() in label.lower() for n in needles):
            return eid
    raise AssertionError(f"no evidence labelled {needles}: {list(evidence.values())}")


def _check(res: dict, sources, others) -> None:
    assert not helpers.raw_ref_problems(res), helpers.raw_ref_problems(res)
    assert not grounding.has_raw_refs(res["answer"]), res["answer"]
    rep = helpers.check_citations(res, sources, others)
    assert rep.ok, rep.problems
    assert not helpers.claim_overlap_problems(res), helpers.claim_overlap_problems(res)
    markers = sorted({int(m) for m in re.findall(r"\[(\d{1,2})\]", res["answer"])})
    assert markers == [c["marker"] for c in res["citations"]], (markers, [c["marker"] for c in res["citations"]])


async def test_grouped_references_and_a_quote_for_the_other_sentence(ctx, scripted):
    """Reported from the browser: '[E1, E2, E3]' leaked, and the quote beside [1] supported the second sentence only."""

    def script(ev):
        hearing, case = _first(ev, "Hearing", PAST_HEARING), _first(ev, "Case details")
        other = next(e for e in ev if e not in (hearing, case))
        return {
            "found": True,
            "answer": f'The court passed an interim order directing that "Status quo to be maintained on the disputed property until further orders" [{hearing}]. '
                      f"The next hearing date is scheduled for {NEXT_DATE} [{hearing}, {case}, {other}].",
            "quotes": [{"ref": hearing, "quote": NEXT_DATE}],
            "follow_ups": [],
        }

    model = scripted(script)
    res, _ = await ctx.ask("patil", "What interim order did the court pass and when is the next date?")
    assert model.prompts, "the scripted answer model was never called"
    assert res["found_in_records"]
    _check(res, ctx.sources["patil"], [ctx.sources[k] for k in ctx.sources if k != "patil"])
    assert len(res["citations"]) >= 3, res["citations"]
    first = res["citations"][0]
    assert "status quo" in (first["quote"] or "").lower(), first["quote"]
    assert NEXT_DATE.lower() in (first["quote"] or "").lower() or len(res["citations"]) >= 3
    assert res["confidence"]["note"] and "One record supports this" not in res["confidence"]["note"], res["confidence"]


@pytest.mark.parametrize("style", ["(E{a})", "[Evidence E{a} and E{b}]", "[E{a}][E{b}]", "[E{a}, E{b}]", "[E{a}-E{b}]", "see E{a}"])
async def test_every_way_of_writing_references_becomes_numbered_markers(ctx, scripted, style):
    def script(ev):
        fact = _first(ev, "Verified fact")
        other = next(e for e in ev if e != fact)
        a, b = fact[1:], other[1:]
        return {"found": True, "answer": f"Deshmukh is the defendant {style.format(a=a, b=b)}.", "quotes": [], "follow_ups": []}

    scripted(script)
    res, _ = await ctx.ask("patil", "Who is the defendant in this matter?")
    assert res["found_in_records"] and "deshmukh" in res["answer"].lower()
    _check(res, ctx.sources["patil"], [ctx.sources[k] for k in ctx.sources if k != "patil"])


async def test_an_invented_reference_is_removed_not_shown(ctx, scripted):
    def script(ev):
        fact = _first(ev, "Verified fact")
        return {"found": True, "answer": f"Deshmukh is the defendant [{fact}] [E42].", "quotes": [], "follow_ups": []}

    scripted(script)
    res, _ = await ctx.ask("patil", "Who is the defendant in this matter?")
    assert "E42" not in res["answer"] and not helpers.raw_ref_problems(res)
    assert [c["marker"] for c in res["citations"]] == [1]


async def test_each_quote_supports_the_sentence_it_is_attached_to(ctx, scripted):
    """Two sentences cite the same record with a model quote that fits only one of them."""

    def script(ev):
        hearing = _first(ev, "Hearing", PAST_HEARING)
        return {
            "found": True,
            "answer": f"The court directed that status quo be maintained [{hearing}]. The next hearing is on {NEXT_DATE} [{hearing}].",
            "quotes": [{"ref": hearing, "quote": "Hearing status: completed"}],
            "follow_ups": [],
        }

    scripted(script)
    res, _ = await ctx.ask("patil", "What interim order did the court pass and when is the next date?")
    assert res["found_in_records"]
    _check(res, ctx.sources["patil"], [ctx.sources[k] for k in ctx.sources if k != "patil"])
    quote = res["citations"][0]["quote"].lower()
    assert "status quo" in quote and NEXT_DATE.lower() in quote, quote


async def test_numbers_keep_the_records_digits_in_an_indian_language_answer(ctx, scripted):
    """Seen on device: "एफआयआर क्रमांक ११8/२०२३ आहे" — the writer switched script halfway through the FIR number."""

    def script(ev):
        ref = next(iter(ev))
        return {"found": True, "answer": f"एफआयआर क्रमांक २३4/२०२१ आहे [{ref}].", "quotes": [], "follow_ups": []}

    scripted(script)
    res, _ = await ctx.ask("patil", "एफआयआर क्रमांक काय आहे?")
    assert res["found_in_records"], res["answer"]
    assert "234/2021" in res["answer"] and "२" not in res["answer"], res["answer"]
