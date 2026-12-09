"""
Quality report for the gold question sets: reads the results files that tests/test_gold_qa.py writes
(backend/tests/results/<mode>-<label>.json, named with CS_EVAL_LABEL) and prints one markdown section per run.

    python scripts/quality_report.py                      # every results file, oldest first
    python scripts/quality_report.py tests/results/local-aiq1.json
    python scripts/quality_report.py --latest 2           # the two most recent runs
    python scripts/quality_report.py --compare a.json b.json   # a side-by-side summary of runs

Per run it shows:
  accuracy             questions answered correctly, ignoring speed, and strictly (speed budget included)
  by category / language   the same, per question category and per question language
  refusals             questions the records cannot answer that were refused, and answerable ones that were not
  citations            citations that point to a real passage of the same case that supports the answer
  latency              p50 / p90 seconds per answer, leaving out answers that came back in under a second (remembered ones)

A row passes "ignoring speed" when every check except the speed budget holds.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from collections import defaultdict
from typing import Any, Iterable

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "results")
CACHED_BELOW_S = 1.0


def load(path: str) -> dict[str, Any]:
    with open(path) as fh:
        data = json.load(fh)
    data["path"] = path
    return data


def ok_ignoring_speed(row: dict[str, Any]) -> bool:
    return all(v for k, v in (row.get("checks") or {}).items() if k != "fast_enough" and v is not None)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return float("nan")
    vals = sorted(values)
    k = (len(vals) - 1) * pct / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return vals[lo] if lo == hi else vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def frac(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def group(rows: Iterable[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r.get(key))].append(r)
    return dict(sorted(out.items(), key=lambda kv: (-len(kv[1]), kv[0])))


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    loose = sum(1 for r in rows if ok_ignoring_speed(r))
    strict = sum(1 for r in rows if r.get("passed"))
    unans = [r for r in rows if not r.get("answerable", True)]
    ans = [r for r in rows if r.get("answerable", True)]
    refused_ok = sum(1 for r in unans if not r.get("found"))
    answered_ok = sum(1 for r in ans if r.get("found"))
    cited = [r for r in rows if (r.get("checks") or {}).get("citations_valid") is not None]
    cites_ok = sum(1 for r in cited if r["checks"]["citations_valid"])
    evid = [r for r in rows if (r.get("checks") or {}).get("evidence_ok") is not None]
    evid_ok = sum(1 for r in evid if r["checks"]["evidence_ok"])
    isolated = sum(1 for r in rows if (r.get("checks") or {}).get("isolated", True))
    secs = [float(r["seconds"]) for r in rows if r.get("seconds") is not None and float(r["seconds"]) >= CACHED_BELOW_S]
    return {
        "n": len(rows), "loose": loose, "strict": strict, "unans": len(unans), "refused_ok": refused_ok, "ans": len(ans), "answered_ok": answered_ok,
        "cited": len(cited), "cites_ok": cites_ok, "evid": len(evid), "evid_ok": evid_ok, "isolated": isolated,
        "p50": percentile(secs, 50), "p90": percentile(secs, 90), "n_timed": len(secs), "cached": len(rows) - len(secs),
    }


def table(title: str, groups: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines = [f"**{title}**", "", f"| {title.split(' ')[-1].capitalize()} | Questions | Correct (ignoring speed) | Strict |", "|---|---:|---:|---:|"]
    for name, rows in groups.items():
        lines.append(f"| {name} | {len(rows)} | {frac(sum(1 for r in rows if ok_ignoring_speed(r)), len(rows))} | {frac(sum(1 for r in rows if r.get('passed')), len(rows))} |")
    return lines + [""]


def report(data: dict[str, Any]) -> str:
    rows: list[dict[str, Any]] = data.get("results") or []
    meta = data.get("meta") or {}
    s = summarise(rows)
    out = [f"## {meta.get('mode', '?')} / {meta.get('label', '?')}  ({os.path.basename(data['path'])}, finished {meta.get('finished', '?')})", ""]
    out += [
        "| Measure | Result |", "|---|---:|",
        f"| Correct, ignoring speed | {frac(s['loose'], s['n'])} |",
        f"| Correct, strict (speed budget included) | {frac(s['strict'], s['n'])} |",
        f"| Unanswerable questions refused | {frac(s['refused_ok'], s['unans'])} |",
        f"| Answerable questions not refused | {frac(s['answered_ok'], s['ans'])} |",
        f"| Citations valid (real passage, same case, supports the answer) | {frac(s['cites_ok'], s['cited'])} |",
        f"| Cited quotes carry the required evidence | {frac(s['evid_ok'], s['evid'])} |",
        f"| Answers free of another case's content | {frac(s['isolated'], s['n'])} |",
        f"| Latency p50 / p90 (s), {s['n_timed']} answers over {CACHED_BELOW_S:.0f} s ({s['cached']} faster left out) | {s['p50']:.1f} / {s['p90']:.1f} |",
        "",
    ]
    out += table("Accuracy by category", group(rows, "cat"))
    out += table("Accuracy by language", group(rows, "lang"))
    sets = group(rows, "set")
    if len(sets) > 1:
        out += table("Accuracy by question set", sets)
    misses = [r for r in rows if not ok_ignoring_speed(r)]
    if misses:
        out += ["**Misses (ignoring speed)**", ""]
        for r in misses:
            why = "; ".join(r.get("problems") or [])[:170]
            out.append(f"- `{r['id']}` ({r.get('lang')}, {r.get('cat')}): {why}")
        out.append("")
    slow = [r for r in rows if ok_ignoring_speed(r) and not r.get("passed")]
    if slow:
        out += [f"Correct but over the speed budget: {', '.join('`' + r['id'] + '`' for r in slow)}", ""]
    return "\n".join(out)


def compare(runs: list[dict[str, Any]]) -> str:
    head = ["| Run | Questions | Correct (ignoring speed) | Strict | Refusals ok | Not refused ok | Citations valid | p50 s | p90 s |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for d in runs:
        s = summarise(d.get("results") or [])
        m = d.get("meta") or {}
        head.append(f"| {m.get('mode', '?')}/{m.get('label', '?')} | {s['n']} | {frac(s['loose'], s['n'])} | {frac(s['strict'], s['n'])} | {frac(s['refused_ok'], s['unans'])} | "
                    f"{frac(s['answered_ok'], s['ans'])} | {frac(s['cites_ok'], s['cited'])} | {s['p50']:.1f} | {s['p90']:.1f} |")
    return "\n".join(head)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="results files (default: every file in tests/results)")
    ap.add_argument("--latest", type=int, default=0, help="only the N most recently written files")
    ap.add_argument("--compare", action="store_true", help="one summary row per run instead of the full reports")
    args = ap.parse_args(argv)
    paths = args.files or sorted(glob.glob(os.path.join(RESULTS_DIR, "*.json")), key=os.path.getmtime)
    if args.latest:
        paths = paths[-args.latest:]
    if not paths:
        print(f"No results files found in {RESULTS_DIR}. Run tests/test_gold_qa.py with CS_EVAL_LABEL=<label>.", file=sys.stderr)
        return 1
    runs = [load(p) for p in paths]
    print(compare(runs) if args.compare else "\n\n".join(report(r) for r in runs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
