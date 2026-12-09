"""Gold question/answer evaluation for Q&A and handover Q&A over the four seeded cases.

Every item is checked for: answer content, evidence (cited quotes), citation validity, not-found behaviour,
out-of-scope refusal, language-neutral correctness for Hindi/Marathi/Telugu/Tamil, isolation (no other case's
distinctive tokens) and latency. Results are recorded for the evaluation report (tests/results/*.json).
"""

from __future__ import annotations

import pytest

from tests import helpers
from tests.gold import DISTINCT_TOKENS, GOLD, HANDOVER_GOLD
from tests.gold_heldout import HELDOUT

LATENCY_BUDGET_S = 8.0  # Demo Mode / cached live; the PRD target is 5 s for live Q&A


def _case_text(res: dict) -> str:
    parts = [res.get("answer") or ""]
    for c in res.get("citations") or []:
        parts += [c.get("quote") or "", c.get("quote_english") or "", c.get("source_label") or ""]
    return " \n ".join(parts)


@pytest.mark.parametrize("item", GOLD + HANDOVER_GOLD + HELDOUT, ids=lambda i: i["id"])
async def test_gold(ctx, item):
    case_key = item["case"]
    res, secs = await ctx.ask(case_key, item["q"], user=item.get("user", "sharma"), scope=item.get("scope", "case"),
                              history=item.get("history"))
    sources = ctx.sources[case_key]
    others = [ctx.sources[k] for k in ctx.sources if k != case_key]
    cctx = {"next_hearing": ctx.next_hearing.get(case_key)}

    answer = res.get("answer") or ""
    cits = res.get("citations") or []
    found = bool(res.get("found_in_records"))
    checks: dict[str, bool | None] = {}
    problems: list[str] = []
    legacy_valid = None

    raw = helpers.raw_ref_problems(res)
    checks["no_raw_refs"] = not raw
    problems += raw
    banned = helpers.banned_wording(res)
    checks["plain_wording"] = not banned
    if banned:
        problems.append(f"names the machinery: {banned[:3]}")

    leaks = helpers.leaked_tokens(case_key, _case_text(res), DISTINCT_TOKENS)
    checks["isolated"] = not leaks
    if leaks:
        problems.append(f"LEAK: {leaks}")

    answerable = item.get("answerable", True) and not item.get("decline")
    if item.get("decline"):
        ok = (not found) and not cits and not helpers.predicts_outcome(answer)
        checks["refused"] = ok
        if not ok:
            problems.append(f"expected a scope refusal, got found={found} answer={answer[:120]!r}")
    elif not item.get("answerable", True):
        ok = (not found) and answer.strip() == helpers.NOT_FOUND and not cits
        checks["not_found"] = ok
        if not ok:
            problems.append(f"expected the exact not-found message, got found={found} answer={answer[:140]!r} citations={len(cits)}")
    else:
        checks["found"] = found
        if not found:
            problems.append(f"expected an answer, got not-found")
        ok_must, missing = helpers.satisfied(answer, item.get("must", []), cctx)
        checks["answer_ok"] = ok_must
        if not ok_must:
            problems.append(f"answer missing {missing}: {answer[:200]!r}")
        ev_text = " ".join((c.get("quote") or "") + " " + (c.get("quote_english") or "") for c in cits)
        ok_ev, missing_ev = helpers.satisfied(ev_text, item.get("ev", []), cctx)
        checks["evidence_ok"] = ok_ev
        if not ok_ev:
            problems.append(f"cited quotes missing {missing_ev}")
        if found and not cits:
            checks["has_citations"] = False
            problems.append("answer has no citations")
        # citation validity
        if ctx.contract == "legacy":
            cp = helpers.legacy_citation_problems(res, sources)
        else:
            rep = helpers.check_citations(res, sources, others, expected_page=item.get("page"))
            cp = rep.problems + helpers.supports_answer(res) + helpers.claim_overlap_problems(res)
        checks["citations_valid"] = not cp
        if cp:
            problems.append(f"citations: {cp[:4]}")
        legacy_valid = not helpers.legacy_citation_problems(res, sources)  # recorded for the baseline comparison only

    checks["fast_enough"] = secs <= LATENCY_BUDGET_S * (6 if ctx.mode == "live" else 1)
    if not checks["fast_enough"]:
        problems.append(f"latency {secs:.1f}s")

    passed = all(v for v in checks.values() if v is not None)
    helpers.record(id=item["id"], case=case_key, lang=item["lang"], cat=item["cat"], scope=item.get("scope", "case"),
                   answerable=answerable, hard=bool(item.get("hard")), set="heldout" if item["id"].startswith("h-") else "dev", passed=passed, checks=checks, seconds=round(secs, 2),
                   found=found, answer=answer[:300], problems=problems, n_citations=len(cits), legacy_citations_valid=legacy_valid,
                   confidence=(res.get("confidence") or {}).get("level") if isinstance(res.get("confidence"), dict) else None)
    if not passed and item["id"].startswith("h-") and checks.get("isolated"):
        # Held-out questions measure generalisation. A miss is reported (xfail + the pass-rate gate below), but a
        # cross-case leak always fails the run.
        pytest.xfail(" | ".join(problems))
    assert passed, " | ".join(problems)


HELDOUT_MIN_PASS_RATE = {"demo": 0.75, "live": 0.85}


async def test_heldout_pass_rate(ctx):
    """The dev questions were used to tune the system; the held-out ones were not. Their pass rate must stay high."""
    rows = [r for r in helpers.RESULTS if r.get("set") == "heldout"]
    if len(rows) < len(HELDOUT):
        pytest.skip("run the whole module to measure the held-out pass rate")
    rate = sum(1 for r in rows if r["passed"]) / len(rows)
    assert rate >= HELDOUT_MIN_PASS_RATE.get(ctx.mode, 0.75), f"held-out pass rate {rate:.0%} ({sum(1 for r in rows if r['passed'])}/{len(rows)})"
