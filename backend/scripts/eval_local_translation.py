"""
Measure translation quality of the configured engines against the stored references (data/translation_fixtures.json).

    docker compose exec -T -e AI_MODE=local backend python scripts/eval_local_translation.py --n 40
    docker compose exec -T -e AI_MODE=local -e LOCAL_TRANSLATE_MODEL= backend python scripts/eval_local_translation.py --n 40

The references were produced by the cloud engines (Sarvam, Gemini) when the fixtures were built, so this is a proxy:
chrF against them, plus hard checks that matter in legal text (every number kept, output in the target script) and
the share of outputs the translation verifier flagged for review. Pairs cover any-to-any (Indian language to Indian
language) as well as to/from English.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import random
import re
import statistics
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from services import languages as L  # noqa: E402
from services import translation as T  # noqa: E402

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "data" / "translation_fixtures.json"
PAIRS = [("mr", "te"), ("hi", "ta"), ("te", "hi"), ("en", "hi"), ("en", "mr"), ("en", "te"), ("hi", "en"), ("mr", "en"), ("te", "en"), ("ta", "mr")]


def chrf(hyp: str, ref: str, n: int = 6, beta: float = 2.0) -> float:
    """chrF (Popović 2015): character n-gram F-beta, n = 1..6, whitespace removed. 0-100."""
    h, r = re.sub(r"\s+", "", hyp), re.sub(r"\s+", "", ref)
    precs, recs = [], []
    for k in range(1, n + 1):
        hc = Counter(h[i : i + k] for i in range(len(h) - k + 1))
        rc = Counter(r[i : i + k] for i in range(len(r) - k + 1))
        if not hc or not rc:
            continue
        match = sum((hc & rc).values())
        precs.append(match / sum(hc.values()))
        recs.append(match / sum(rc.values()))
    if not precs:
        return 0.0
    p, rr = statistics.mean(precs), statistics.mean(recs)
    if p + rr == 0:
        return 0.0
    return 100 * (1 + beta**2) * p * rr / (beta**2 * p + rr)


def numbers(text: str) -> Counter:
    return T.number_tokens(text)


def in_script(text: str, lang: str) -> bool:
    want = (L.get_language(lang).script_code if L.get_language(lang) else "Latn") if lang != "en" else "Latn"
    script, _ = L.dominant_script(text)
    return script == want


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="sentences to translate (spread over the language pairs)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    entries = json.loads(FIXTURES.read_text(encoding="utf-8"))["entries"]
    by_src: dict[str, list[dict]] = defaultdict(list)
    for e in entries.values():
        if len(e.get("text", "")) > 20 and "\n" not in e["text"]:
            by_src[e["src"]].append(e)
    rng = random.Random(args.seed)
    jobs: list[tuple[str, str, str, str]] = []
    per_pair = max(1, args.n // len(PAIRS))
    for src, tgt in PAIRS:
        # Native-script sources only for Indian languages (romanised input is a separate, harder case).
        pool = [e for e in by_src.get(src, []) if tgt in e.get("t", {}) and (src == "en" or L.dominant_script(e["text"])[0] != "Latn")]
        for e in rng.sample(pool, min(per_pair, len(pool))):
            jobs.append((src, tgt, e["text"], e["t"][tgt]))

    rows = []
    for src, tgt, text, ref in jobs:
        started = time.monotonic()
        try:
            out = await T.translate_text(text, tgt, source_language=src, use_cache=False)
            hyp, engine, review = out.text, out.engine, out.needs_review
        except Exception as exc:
            hyp, engine, review = "", f"failed: {type(exc).__name__}", True
        secs = time.monotonic() - started
        rows.append(
            {
                "pair": f"{src}>{tgt}",
                "chrf": round(chrf(hyp, ref), 1) if hyp else 0.0,
                "numbers_kept": numbers(text) == numbers(hyp) if hyp else False,
                "script_ok": in_script(hyp, tgt) if hyp else False,
                "review": review,
                "engine": engine,
                "seconds": round(secs, 1),
                "src": text,
                "hyp": hyp,
                "ref": ref,
            }
        )
        print(f"{src}>{tgt} chrF={rows[-1]['chrf']:5.1f} nums={'ok' if rows[-1]['numbers_kept'] else 'XX'} script={'ok' if rows[-1]['script_ok'] else 'XX'} {secs:4.1f}s {engine}", flush=True)

    ok = [r for r in rows if r["hyp"]]
    summary = {
        "sentences": len(rows),
        "failed": len(rows) - len(ok),
        "chrf_mean": round(statistics.mean(r["chrf"] for r in rows), 1) if rows else 0,
        "numbers_kept": f"{sum(r['numbers_kept'] for r in rows)}/{len(rows)}",
        "script_ok": f"{sum(r['script_ok'] for r in rows)}/{len(rows)}",
        "flagged_for_review": f"{sum(r['review'] for r in rows)}/{len(rows)}",
        "seconds_median": round(statistics.median(r["seconds"] for r in rows), 1) if rows else 0,
        "engines": dict(Counter(r["engine"] for r in rows)),
        "by_pair": {p: round(statistics.mean(r["chrf"] for r in rows if r["pair"] == p), 1) for p in sorted({r["pair"] for r in rows})},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.out:
        pathlib.Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
