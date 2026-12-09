"""
Build the Demo Mode conversation scripts (backend/data/demo_dialogues.json).

In Demo Mode ("Simulate conversation" and the sample audio) the speech provider replays a scripted
consultation. The script must be about the case the advocate is looking at, in the language they chose:

  * a seeded case (Patil, Reddy, Joshi, Mehta) replays that case's own seeded consultation, so what is
    "heard" matches the case record and nothing from another case can show up;
  * any other case (and audio with no case attached) gets a neutral consultation that names no person,
    place or case number;
  * the language picks the wording: the seed language keeps the original code-switched text, English is
    plain English, and the other core languages use verified translations produced here, ahead of time,
    by the live engines. Advocate lines spoken in English stay in English.

Run in the live stack (the engines are called) with the seeded database:

    docker compose ... exec -T backend python scripts/build_demo_dialogues.py
    docker compose ... exec -T backend python scripts/build_demo_dialogues.py --langs hi,te
    docker compose ... exec -T backend python scripts/build_demo_dialogues.py --reset

Re-running is cheap: languages already present for a script are skipped. A language is written for a
script only when every one of its lines passed verification.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from providers.speech import DEMO_NEUTRAL_EN, DEMO_NEUTRAL_TIMES, DEMO_NOISY_CONFIDENCE, DEMO_NOISY_INDEX, DEMO_NOISY_SNR  # noqa: E402
from services import languages as L  # noqa: E402
from services import translation as T  # noqa: E402

OUT_PATH = Path(__file__).resolve().parents[1] / "data" / "demo_dialogues.json"

# Words that must ALL occur in a case title to select a seeded script (a new case that merely shares a
# surname, or is also a divorce, must not replay a seeded case's story).
CASE_MATCH = {
    "patil": ["patil", "deshmukh"],
    "reddy": ["reddy", "rao"],
    "joshi": ["joshi", "kulkarni"],
    "mehta": ["mehta", "divorce"],
}
# Seeded case -> title fragment used to find it in the database.
CASE_TITLE_FRAGMENT = {"patil": "Patil", "reddy": "Reddy", "joshi": "Joshi", "mehta": "Mehta"}
# One client turn per script is replayed as "hard to hear" so the audio-quality alert can be demonstrated.
NOISY = {"patil": 4, "reddy": 4, "joshi": 4, "mehta": 6, "neutral": DEMO_NOISY_INDEX}
NOISY_CONFIDENCE = DEMO_NOISY_CONFIDENCE
NOISY_SNR = DEMO_NOISY_SNR

TARGETS = ["hi", "mr", "te", "ta", "kn", "ml", "gu", "bn", "pa", "or"]


async def seeded_scripts() -> dict[str, dict]:
    """The first consultation(s) of each seeded case, exactly as seeded."""
    from sqlalchemy import select

    import database
    from models import Case, Consultation, TranscriptSegment

    out: dict[str, dict] = {}
    async with database.async_session_factory() as s:
        for key, frag in CASE_TITLE_FRAGMENT.items():
            case = (await s.execute(select(Case).where(Case.title.ilike(f"%{frag}%")).order_by(Case.created_at))).scalars().first()
            if case is None:
                print(f"  ! seeded case for '{key}' not found; skipped")
                continue
            consultations = (await s.execute(select(Consultation).where(Consultation.case_id == case.id).order_by(Consultation.created_at))).scalars().all()
            segments, offset = [], 0.0
            for c in consultations:
                rows = (await s.execute(select(TranscriptSegment).where(TranscriptSegment.consultation_id == c.id)
                                        .order_by(TranscriptSegment.segment_index))).scalars().all()
                for r in rows:
                    segments.append({
                        "speaker": r.speaker,
                        "language": r.language,
                        "original": r.original_text,
                        "en": r.translated_text or r.original_text,
                        "t": {},
                        "start": round(r.start_time + offset, 1),
                        "end": round(r.end_time + offset, 1),
                        "confidence": float(r.confidence if r.confidence is not None else 0.94),
                        "snr": float(r.snr_db if r.snr_db is not None else 28.0),
                    })
                if rows:
                    offset = round(max(r.end_time for r in rows) + offset + 4.0, 1)
            out[key] = {"match": CASE_MATCH[key], "seed_language": L.normalize_language(case.language) or "hi", "segments": segments}
    return out


def neutral_script() -> dict:
    segments = []
    for (speaker, en), (start, end) in zip(DEMO_NEUTRAL_EN, DEMO_NEUTRAL_TIMES):
        segments.append({"speaker": speaker, "language": "EN", "original": en, "en": en, "t": {}, "start": start, "end": end,
                         "confidence": 0.96, "snr": 30.0})
    return {"seed_language": "en", "segments": segments}


def _is_english_line(seg: dict) -> bool:
    return (seg["language"] or "").strip().upper() == "EN"


async def translate_group(texts: list[str], target: str, attempt: int = 0) -> list[T.TranslationOutcome] | None:
    """Translate a group; wait and retry when the engines are overloaded. None when it keeps failing."""
    try:
        return await T.translate_texts(texts, target, source_language="en", use_cache=False, concurrency=3)
    except T.TranslationUnavailable:
        pass
    except Exception as exc:  # unexpected: do not lose the whole run
        print(f"  ! {type(exc).__name__}: {str(exc)[:100]}")
    if attempt < 3:
        await asyncio.sleep(6 * (attempt + 1))
        return await translate_group(texts, target, attempt + 1)
    return None


async def fill_language(script: dict, lang: str) -> tuple[bool, list[str]]:
    """Add script['segments'][i]['t'][lang] for every line spoken in an Indian language. All or nothing."""
    segs = script["segments"]
    if lang == script.get("seed_language"):
        return True, []
    idx = [i for i, s in enumerate(segs) if not _is_english_line(s)] or list(range(len(segs)))
    if all(lang in segs[i]["t"] for i in idx):
        return True, []
    outcomes = await translate_group([segs[i]["en"] for i in idx], lang)
    if outcomes is None:
        return False, ["engines unavailable"]
    problems = []
    for i, o in zip(idx, outcomes):
        if o.preview or o.needs_review or not o.text.strip():
            problems.append(f"line {i}: {', '.join(o.review_reasons) or 'not verified'}")
    if problems:
        return False, problems
    for i, o in zip(idx, outcomes):
        segs[i]["t"][lang] = o.text.strip()
    return True, []


def save(data: dict) -> None:
    """Write atomically, so a reader never sees a half-written file."""
    tmp = OUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_PATH)


def apply_noise(key: str, script: dict) -> None:
    n = NOISY.get(key)
    segs = script["segments"]
    if n is None or n >= len(segs):
        return
    segs[n]["confidence"] = NOISY_CONFIDENCE
    segs[n]["snr"] = NOISY_SNR


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", help="comma-separated target languages (default: all core languages)")
    ap.add_argument("--reset", action="store_true", help="ignore the existing file and rebuild")
    args = ap.parse_args()

    if not T.translation_is_live():
        print("No translation engine is configured (no keys). Run this in the live stack.")
        return 2
    targets = [L.normalize_language(x) for x in args.langs.split(",")] if args.langs else list(TARGETS)
    targets = [t for t in targets if t and t != "en"]

    existing: dict = {}
    if OUT_PATH.exists() and not args.reset:
        existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    cases = await seeded_scripts()
    neutral = neutral_script()
    # keep earlier translations when the English source line has not changed
    for key, script in {**cases, "neutral": neutral}.items():
        old = (existing.get("neutral") if key == "neutral" else (existing.get("cases") or {}).get(key)) or {}
        old_segs = old.get("segments") or []
        if len(old_segs) == len(script["segments"]):
            for new, prev in zip(script["segments"], old_segs):
                if prev.get("en") == new["en"] and prev.get("original") == new["original"]:
                    new["t"] = dict(prev.get("t") or {})
        apply_noise(key, script)

    failures: list[str] = []
    for key, script in {**cases, "neutral": neutral}.items():
        for lang in targets:
            ok, problems = await fill_language(script, lang)
            status = "ok" if ok else "FAILED"
            print(f"  [{key}/{lang}] {status}")
            if not ok:
                failures.append(f"{key}/{lang}: {'; '.join(problems)[:200]}")
            # save after every language so an interrupted run keeps its progress
            save({"version": 1, "cases": cases, "neutral": neutral})

    save({"version": 1, "cases": cases, "neutral": neutral})
    print(f"written {OUT_PATH}")
    if failures:
        print(f"{len(failures)} language(s) incomplete (re-run to retry):")
        for f in failures:
            print("  -", f)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
