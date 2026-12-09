"""
Calibrate the cosine band of the current search-vector engine (services/retrieval.VECTOR_BANDS).

    docker compose exec -T backend python scripts/calibrate_vector_band.py

For every answerable gold question (tests/gold.py + tests/gold_heldout.py), the question is embedded with the engine
in use and compared with every passage of its case. A passage is "relevant" when it contains the evidence the gold
item requires (`ev`). The band's floor should sit above most unrelated passages and its ceiling near the typical
best relevant passage; the script prints both distributions and a suggested band. Run it against a database that
holds the seeded cases (it indexes them with the current engine first).
"""

from __future__ import annotations

import asyncio
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from database import async_session_factory  # noqa: E402
from models import CasePassage  # noqa: E402
from services import ai_gateway as gw  # noqa: E402
from services import retrieval  # noqa: E402
from tests.gold import GOLD  # noqa: E402
from tests.gold_heldout import HELDOUT  # noqa: E402
from tests.helpers import satisfied  # noqa: E402

CASES = {
    "patil": "c0000000-0000-0000-0000-000000000001",
    "reddy": "c0000000-0000-0000-0000-000000000002",
    "joshi": "c0000000-0000-0000-0000-000000000003",
    "mehta": "c0000000-0000-0000-0000-000000000004",
}


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(p / 100 * (len(s) - 1)))))]


async def main() -> None:
    import uuid

    model = gw.current_embedding_model()
    print(f"engine: {gw.embedding_backend()}  vectors: {model}")
    async with async_session_factory() as s:
        for cid in CASES.values():
            stats = await retrieval.sync_case(s, uuid.UUID(cid), embed=True, embed_budget=None, max_wait_s=30)
            print(f"  indexed {cid[-1]}: embedded={stats.embedded} pending={stats.pending_embeddings}")

    best_rel: list[float] = []
    unrelated: list[float] = []
    rank_of_best: list[int] = []
    items = [i for i in [*GOLD, *HELDOUT] if i.get("answerable", True) and i.get("ev") and not i.get("history") and i["case"] in CASES]
    async with async_session_factory() as s:
        for item in items:
            qvec, live = await gw.embed_query(item["q"])
            if not live:
                print("query embedding failed; is the engine running?")
                return
            dist = CasePassage.embedding.cosine_distance(qvec)
            rows = (
                await s.execute(
                    select(CasePassage.text, CasePassage.text_en, (1 - dist).label("sim")).where(
                        CasePassage.case_id == uuid.UUID(CASES[item["case"]]), CasePassage.embedding_model == model
                    ).order_by(dist)
                )
            ).all()
            rel = [r.sim for r in rows if satisfied(f"{r.text}\n{r.text_en or ''}", item["ev"], {})[0]]
            if not rel:
                continue
            best_rel.append(max(rel))
            rank_of_best.append(next(i for i, r in enumerate(rows) if r.sim == max(rel)) + 1)
            unrelated.extend(r.sim for r in rows[:8] if r.sim not in rel)

    print(f"questions with evidence found: {len(best_rel)} / {len(items)}")
    print("best relevant passage  p10 %.3f  p25 %.3f  median %.3f  p75 %.3f" % (pct(best_rel, 10), pct(best_rel, 25), pct(best_rel, 50), pct(best_rel, 75)))
    print("top unrelated passages p50 %.3f  p75 %.3f  p90 %.3f  p95 %.3f" % (pct(unrelated, 50), pct(unrelated, 75), pct(unrelated, 90), pct(unrelated, 95)))
    print("rank of best relevant: top1 %d%%  top3 %d%%  top8 %d%%" % tuple(100 * sum(r <= k for r in rank_of_best) // len(rank_of_best) for k in (1, 3, 8)))
    print(f"suggested band: ({pct(unrelated, 75):.2f}, {pct(best_rel, 75):.2f})  current: {retrieval.VECTOR_BANDS.get(gw.embedding_backend())}")


if __name__ == "__main__":
    asyncio.run(main())
