"""Summarise evaluation results written by the test suite (tests/results/<mode>-<label>.json).

  python tests/report.py demo-final                 # one run: pass rates by category, language, case + failures
  python tests/report.py demo-baseline demo-final   # side by side (baseline vs final)
  python tests/report.py demo-final --failures      # also list every failing item with the first problem
  python tests/report.py demo-final --heldout       # the held-out question set instead of the gold (dev) set
"""

from __future__ import annotations

import collections
import json
import pathlib
import sys

RESULTS = pathlib.Path(__file__).resolve().parent / "results"


def load(name: str) -> dict:
    return json.loads((RESULTS / f"{name}.json").read_text())


def rate(items: list[dict]) -> str:
    return f"{sum(1 for i in items if i['passed'])}/{len(items)}"


def group(items: list[dict], key: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for i in items:
        out[i[key]].append(i)
    return dict(sorted(out.items()))


def gold(items: list[dict], which: str = "dev") -> list[dict]:
    return [i for i in items if i.get("scope") in ("case", "handover") and i.get("set", "dev") == which]


def table(title: str, runs: list[tuple[str, list[dict]]], key: str) -> None:
    keys = sorted({k for _, items in runs for k in group(items, key)})
    print(f"\n{title}")
    print(f"  {'':18}" + "".join(f"{name:>16}" for name, _ in runs))
    for k in keys:
        cells = []
        for _, items in runs:
            g = group(items, key).get(k, [])
            cells.append(f"{rate(g):>16}" if g else f"{'-':>16}")
        print(f"  {k:18}" + "".join(cells))


def main(argv: list[str]) -> None:
    names = [a for a in argv if not a.startswith("--")]
    which = "heldout" if "--heldout" in argv else "dev"
    runs = [(n, gold(load(n)["results"], which)) for n in names]
    print(f"{'Held-out' if which == 'heldout' else 'Gold'} question set (answer, evidence, citations, isolation, latency; handover included)")
    print(f"  {'':18}" + "".join(f"{n:>16}" for n, _ in runs))
    print(f"  {'ALL':18}" + "".join(f"{rate(items):>16}" for _, items in runs))
    table("By category", runs, "cat")
    table("By language", runs, "lang")
    table("By case", runs, "case")
    for n, items in runs:
        leaks = [i["id"] for i in items if i["checks"].get("isolated") is False]
        slow = [i["id"] for i in items if i["checks"].get("fast_enough") is False]
        print(f"\n{n}: isolation leaks={len(leaks)} {leaks[:8]}  too slow={len(slow)}")
    if "--failures" in argv:
        for n, items in runs[-1:]:
            print(f"\nFailures in {n}:")
            for i in items:
                if not i["passed"]:
                    print(f"  {i['id']:32} {(i['problems'] or [''])[0][:200]}")


if __name__ == "__main__":
    main(sys.argv[1:])
