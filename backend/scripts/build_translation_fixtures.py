"""
Build the Demo Mode translation fixtures (backend/data/translation_fixtures.json).

Demo Mode has no keys, so it cannot call a translation engine. Instead it looks translations up in a
fixture file holding REAL translations produced ahead of time by the live engines (Sarvam, Gemini) with
the full verification pipeline (numbers, case numbers, legal terms, script, line structure). Anything not
in the file comes back unchanged with a small "(translation preview)" marker.

What is covered
  1. Every readable field of the seeded cases, exactly as the translate endpoint sends it
     (summary, snapshot, handover, client updates, hearings, timeline, facts, transcripts, drafts).
  2. The extra sample texts in data/translation_samples.json (handover notes in Marathi/Hindi/Telugu/Tamil,
     client updates, consultation notes).
  3. The Demo Mode dictation snippets.
  Each is translated into every core language (English, Hindi, Marathi, Telugu, Tamil, Kannada, Malayalam,
  Gujarati, Bengali, Punjabi, Odia) except the language it is already in.

Re-running is cheap: entries that already exist are skipped, so the file only grows. Translations that
failed verification are NOT written (they are listed at the end) and are retried on the next run.

    docker compose ... exec -T backend python scripts/build_translation_fixtures.py             # everything missing
    docker compose ... exec -T backend python scripts/build_translation_fixtures.py --langs hi,te
    docker compose ... exec -T backend python scripts/build_translation_fixtures.py --collect-only
    docker compose ... exec -T backend python scripts/build_translation_fixtures.py --reset      # rebuild from scratch

Needs live keys (the engines are called) and the seeded database.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# The texts are read from a throw-away database that holds only the seed, so they are exactly the texts Demo Mode
# serves for the seeded cases (a working database may hold regenerated handovers, uploaded documents and so on).
# Pass --live-db to read the working database instead. This must be decided before the app's settings load.
FRESH_DB = "casesaathi_fixtures"
if "--live-db" not in sys.argv and os.environ.get("DATABASE_URL"):
    os.environ["DATABASE_URL"] = re.sub(r"/[^/?]+$", f"/{FRESH_DB}", os.environ["DATABASE_URL"])

from services import client_update_text as CT  # noqa: E402
from services import languages as L  # noqa: E402
from services import translation as T  # noqa: E402

SAMPLES_PATH = Path(__file__).resolve().parents[1] / "data" / "translation_samples.json"


async def prepare_fresh_db() -> None:
    """Create the throw-away database and seed it (the same seed the tests use)."""
    import asyncpg

    dsn = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(re.sub(r"/[^/?]+$", "/postgres", dsn))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{FRESH_DB}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{FRESH_DB}"')
    finally:
        await conn.close()
    import init_db
    import models  # noqa: F401
    from database import async_session_factory
    from seed import run_seed

    await init_db.create_tables()
    async with async_session_factory() as session:
        await run_seed(session)


async def collect_texts() -> dict[str, str | None]:
    """Every text Demo Mode may be asked to translate -> its source-language hint (or None)."""
    from sqlalchemy import select

    import database
    from models import Case, CaseParticipant, User
    from services import entity_translation as E

    found: dict[str, str | None] = {}

    async def recorder(texts, target_language, *, source_language=None, **_kw):
        out = []
        for t in texts:
            body = T.normalize_source(t)
            if body:
                found.setdefault(body, L.normalize_language(source_language))
            out.append(T.TranslationOutcome(t or "", source_language or target_language, target_language, "identity", changed=False))
        return out

    original = T.translate_texts
    T.translate_texts = recorder  # translate_structure and the transcript handler both go through this
    try:
        async with database.async_session_factory() as session:
            cases = (await session.execute(select(Case))).scalars().all()
            for case in cases:
                rows = (
                    await session.execute(
                        select(User).join(CaseParticipant, CaseParticipant.user_id == User.id).where(CaseParticipant.case_id == case.id)
                    )
                ).scalars().all()
                user = next((u for u in rows if u.role.value == "senior_advocate"), rows[0] if rows else None)
                if user is None:
                    continue
                full = await session.get(Case, case.id)
                for entity_type in E.ENTITY_TYPES:
                    ids = [None]
                    if entity_type == "legal_doc":
                        from models import GeneratedDocument

                        ids = [d for d in (await session.execute(select(GeneratedDocument.id).where(GeneratedDocument.case_id == case.id))).scalars().all()]
                    for eid in ids:
                        try:
                            await E.translate_entity(session, full, user, entity_type, eid, "en")
                        except Exception as exc:  # a case may simply have no such record
                            if "not found" not in str(getattr(exc, "detail", exc)).lower() and "not been prepared" not in str(getattr(exc, "detail", exc)).lower():
                                print(f"  (skipped {case.case_number} {entity_type}: {getattr(exc, 'detail', exc)})")
    finally:
        T.translate_texts = original

    # the English client update Demo Mode writes for each seeded case (translated when a client's language differs)
    try:
        from providers.llm import MockLLMProvider
        from routers.client_updates import case_info_of, verified_facts_of

        async with database.async_session_factory() as session:
            for case in (await session.execute(select(Case))).scalars().all():
                facts = verified_facts_of(case)
                if facts:
                    gen = await MockLLMProvider().generate_client_update(facts, case_info_of(case, "en"), "en")
                    # the sign-off is added afterwards by the app (the writing advocate's name), so only the body is translated
                    found.setdefault(T.normalize_source(CT.strip_signoff(gen.update_text)[0]), "en")
    except Exception as exc:
        print(f"  (client update samples skipped: {exc})")

    if SAMPLES_PATH.exists():
        for s in json.loads(SAMPLES_PATH.read_text(encoding="utf-8")).get("samples", []):
            body = T.normalize_source(s["text"])
            found.setdefault(body, L.normalize_language(s.get("lang")))
    try:
        from services import demo_dictation

        for s in demo_dictation.all_snippets():
            found.setdefault(T.normalize_source(s), "en")
    except Exception:
        pass
    return found


def load_existing(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"entries": {}}


def save(path: Path, data: dict, languages: list[str]) -> None:
    data["_meta"] = {
        "about": "Demo Mode translation fixtures. Built by scripts/build_translation_fixtures.py. Do not edit by hand.",
        "built": date.today().isoformat(),
        "languages": languages,
        "engine_version": T.ENGINE_VERSION,
        "count": len(data["entries"]),
    }
    data["entries"] = dict(sorted(data["entries"].items()))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


async def translate_group(group: list[str], tgt: str, hint, attempt: int = 0) -> dict:
    """Translate a group; if the engines are overloaded, wait and retry, then split the group in halves."""
    try:
        outcomes = await T.translate_texts(group, tgt, source_language=hint, use_cache=False, concurrency=3)
        return dict(zip(group, outcomes))
    except T.TranslationUnavailable:
        pass
    except Exception as exc:  # unexpected: do not lose the whole run
        print(f"  ! {type(exc).__name__}: {str(exc)[:100]}")
    if attempt < 2:
        await asyncio.sleep(6 * (attempt + 1))
        return await translate_group(group, tgt, hint, attempt + 1)
    if len(group) == 1:
        return {}
    mid = len(group) // 2
    left = await translate_group(group[:mid], tgt, hint, 1)
    right = await translate_group(group[mid:], tgt, hint, 1)
    return {**left, **right}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", help="comma-separated target languages (default: all core languages)")
    ap.add_argument("--collect-only", action="store_true", help="only list what would be translated")
    ap.add_argument("--reset", action="store_true", help="ignore the existing file and rebuild")
    ap.add_argument("--chunk", type=int, default=40, help="texts per save point")
    ap.add_argument("--missing", action="store_true", help="only count the translations still missing (no engine is called)")
    ap.add_argument("--live-db", action="store_true", help="read the texts from the working database instead of a freshly seeded copy")
    args = ap.parse_args()

    if not (args.collect_only or args.missing) and not T.translation_is_live():
        print("No translation engine is configured (no keys). Run this in the live stack.")
        return 2
    if not args.live_db:
        await prepare_fresh_db()

    targets = [L.normalize_language(x) for x in args.langs.split(",")] if args.langs else list(L.CORE_CODES)
    targets = [t for t in targets if t]
    path = T.FIXTURE_PATH
    data = {"entries": {}} if args.reset else load_existing(path)

    texts = await collect_texts()
    print(f"{len(texts)} distinct texts collected; targets: {', '.join(targets)}")
    if args.collect_only:
        for t in list(texts)[:10]:
            print("  -", t[:90].replace("\n", " / "))
        return 0

    # source language per text (offline heuristics, same as Demo Mode uses)
    sources: dict[str, str] = {}
    for body, hint in texts.items():
        sources[body] = hint or (await T.detect_language(body, allow_remote=False)).code

    if args.missing:
        total = 0
        for tgt in targets:
            gap = [b for b in texts if sources[b] != tgt and tgt not in (data["entries"].get(T.text_hash(b)) or {}).get("t", {})]
            total += len(gap)
            print(f"[{tgt}] {len(gap)} missing")
        print(f"{total} translations missing in total (run without --missing, with live keys, to build them)")
        return 0

    started = time.time()
    failures: list[tuple[str, str, list[str]]] = []
    written = 0
    for tgt in targets:
        todo = []
        for body in texts:
            if sources[body] == tgt:
                continue
            entry = data["entries"].get(T.text_hash(body))
            if entry and tgt in entry.get("t", {}):
                continue
            todo.append(body)
        print(f"[{tgt}] {len(todo)} to translate")
        for i in range(0, len(todo), args.chunk):
            chunk = todo[i : i + args.chunk]
            by_hint: dict[str | None, list[str]] = {}
            for b in chunk:
                by_hint.setdefault(texts[b], []).append(b)
            for hint, group in by_hint.items():
                outcomes_by_text = await translate_group(group, tgt, hint)
                for body in group:
                    o = outcomes_by_text.get(body)
                    if o is None:
                        failures.append((tgt, body[:60], ["engine unavailable"]))
                    elif o.preview or o.engine in ("identity", "demo:preview", "demo:fixture") or not o.text.strip():
                        failures.append((tgt, body[:60], ["not translated"]))
                    elif o.needs_review:
                        failures.append((tgt, body[:60], o.review_reasons))
                    else:
                        entry = data["entries"].setdefault(T.text_hash(body), {"src": sources[body], "text": body, "t": {}})
                        entry["t"][tgt] = o.text
                        written += 1
            save(path, data, targets)
            print(f"  [{tgt}] {min(i + args.chunk, len(todo))}/{len(todo)}  ({time.time() - started:.0f}s)")
    save(path, data, targets)
    print(f"\nwrote {written} translations; file has {len(data['entries'])} texts -> {path}")
    if failures:
        print(f"{len(failures)} not written (re-run to retry):")
        for tgt, snippet, why in failures[:25]:
            print(f"  [{tgt}] {snippet!r}: {'; '.join(why)[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
