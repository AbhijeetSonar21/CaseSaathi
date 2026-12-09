"""
Benchmark the translation engines on legal sentences (live keys required).

    docker compose ... exec -T backend python scripts/benchmark_translation.py [--json out.json]

For each case it runs the raw engines (sarvam-translate:v1, mayura:v1, Gemini) and the full pipeline
(masking + verification + fallback), and reports latency, deterministic checks (numbers, identifiers,
target script, legal-glossary terms) and the output text so a reader of that language can judge fluency.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import translation as T  # noqa: E402
from services.legal_glossary import terms_present  # noqa: E402

CASES = [
    ("mr->te", "mr", "te", "सुनावणी १५ जानेवारी २०२७ रोजी होणार आहे. दाव्यातील 7/12 उतारा आणि वकालतनामा न्यायालयात सादर करण्यात यावा, असे न्यायाधीशांनी निर्देश दिले."),
    ("hi->ta", "hi", "ta", "प्रकरण क्रमांक RCS/2026/412 में प्रतिवादी ने ₹9,00,000 की किराया बकाया राशि जमा नहीं की है। अगली सुनवाई 28 जनवरी 2027 को होगी।"),
    ("te->en", "te", "en", "ఈ కేసులో ప్రతివాది రావు గారు 2024 మార్చి నుండి నెలవారీ అద్దె ₹45,000 చెల్లించలేదు. సెక్షన్ 106 ప్రకారం నోటీసు పంపబడింది."),
    ("en->mr", "en", "mr", "The court has directed the defendant to file a written statement within 30 days under Order 8 Rule 1 CPC. The next hearing is on 14 February 2027."),
    ("hi->bn", "hi", "bn", "अभियुक्त के विरुद्ध भारतीय न्याय संहिता की धारा 318 के अंतर्गत FIR संख्या 234/2021 दर्ज की गई है।"),
    ("ta->hi", "ta", "hi", "வாதியின் சார்பாக விற்பனை பத்திரம் 14 மே 2015 அன்று பதிவு செய்யப்பட்டது. சர்வே எண் 7/12 ஆகும்."),
    ("hinglish->mr", "hi", "mr", "Client ne bataya ki Deshmukh ne 2.5 acre jameen par encroachment kiya hai, aur 7/12 utara Friday tak chahiye."),
    (
        "long en->hi",
        "en",
        "hi",
        "SENIOR INSTRUCTIONS\n\n"
        "1. File the written statement in RCS/2026/412 before 14 February 2027 and annex the sale deed dated 14 May 2015.\n"
        "2. Collect the certified 7/12 utara from the tehsildar office in Kothrud; the fee is Rs. 150.\n"
        "3. The client, Ramesh Patil, has paid Rs. 50,000 towards professional fees. Do not accept any further cash payment.\n\n"
        "BACKGROUND\n\nThe plaintiff alleges that the defendant encroached upon 2.5 acres of agricultural land at Kothrud, Pune, "
        "and constructed a boundary wall on 12 March 2024. A panchnama was drawn on 20 March 2024 and FIR 234/2021 was registered "
        "under BNS 318 for cheating. The plaintiff seeks a permanent injunction and a stay order restraining any further construction. "
        "The defendant relies on a vakalatnama executed in 2022 and denies the allegations. The court has listed the matter for "
        "arguments on 28 January 2027 and directed both parties to file a list of witnesses at least 7 days before that date. "
        "Please confirm the next steps with me before you speak to opposing counsel, and keep every original document in the safe.",
    ),
]


def checks(src: str, out: str, s: str, t: str, glossary_terms) -> dict:
    problems = T.verify_translation(src, out, s, t)
    gloss_ok = True
    for term in glossary_terms:
        # the term must appear in a protected form (rendering or canonical)
        forms = {term.canonical, *term.renderings.values()}
        gloss_ok = gloss_ok and any(f in out for f in forms)
    return {"problems": problems, "pass": not problems, "glossary_ok": gloss_ok}


async def raw_sarvam(src, s, t, model):
    t0 = time.perf_counter()
    try:
        lines = T._split_lines(src)
        # translate line by line for mayura (it drops newlines), as one chunk for sarvam-translate
        if model == "mayura:v1" and "\n" in src:
            outs = []
            for ln in lines:
                outs.append("" if ln.blank else ln.prefix + await T._sarvam_translate_chunk(ln.body, s, t, model))
            out = "\n".join(outs)
        else:
            parts = T._split_long(src, T.SARVAM_TRANSLATE_LIMIT[model]) if len(src) > T.SARVAM_TRANSLATE_LIMIT[model] and "\n" not in src else [src]
            if len(src) > T.SARVAM_TRANSLATE_LIMIT[model] and "\n" in src:
                # paragraph-wise for long multi-line input
                paras = src.split("\n\n")
                parts = paras
                outs = [await T._sarvam_translate_chunk(p, s, t, model) for p in parts]
                out = "\n\n".join(outs)
            else:
                out = " ".join([await T._sarvam_translate_chunk(p, s, t, model) for p in parts])
        return out, time.perf_counter() - t0, None
    except Exception as exc:
        return "", time.perf_counter() - t0, str(exc)[:120]


async def raw_gemini(src, s, t):
    t0 = time.perf_counter()
    try:
        terms = terms_present(src)
        out, engine = await T._gemini_translate_chunk(src, s, t, terms=terms)
        return out, time.perf_counter() - t0, None, engine
    except Exception as exc:
        return "", time.perf_counter() - t0, str(exc)[:120], None


async def pipeline(src, s, t):
    t0 = time.perf_counter()
    try:
        r = await T.translate_text(src, t, source_language=s if s != "hi" or "Client ne" not in src else None, use_cache=False)
        return r.text, time.perf_counter() - t0, None, r
    except Exception as exc:
        return "", time.perf_counter() - t0, str(exc)[:120], None


async def main(json_out: str | None) -> None:
    results = []
    for name, s, t, src in CASES:
        terms = terms_present(src)
        row = {"case": name, "source": src[:90] + ("…" if len(src) > 90 else ""), "engines": {}}
        for label, model in (("sarvam-translate", "sarvam-translate:v1"), ("mayura", "mayura:v1")):
            if name == "hinglish->mr":
                s_eff = "hi"
            else:
                s_eff = s
            out, dt, err = await raw_sarvam(src, s_eff, t, model)
            row["engines"][label] = {"seconds": round(dt, 2), "error": err, "text": out, **(checks(src, out, s, t, terms) if out else {})}
        out, dt, err, eng = await raw_gemini(src, s, t)
        row["engines"]["gemini"] = {"seconds": round(dt, 2), "error": err, "model": eng, "text": out, **(checks(src, out, s, t, terms) if out else {})}
        out, dt, err, r = await pipeline(src, s, t)
        row["engines"]["pipeline"] = {
            "seconds": round(dt, 2), "error": err, "engine": r.engine if r else None, "needs_review": r.needs_review if r else None,
            "text": out, **(checks(src, out, s, t, terms) if out else {}),
        }
        results.append(row)
        print(f"\n=== {name}  ({len(src)} chars)")
        for k, v in row["engines"].items():
            flag = "OK " if v.get("pass") else "FAIL"
            print(f"  [{k:16}] {v['seconds']:>5}s {flag if v.get('text') else 'ERR '} gloss={v.get('glossary_ok')} {v.get('problems') or ''} {v.get('error') or ''}")
            if "--show" in sys.argv or len(src) < 300:
                print("      ", (v.get("text") or "")[:400].replace("\n", " ⏎ "))
    if json_out:
        Path(json_out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\nwrote", json_out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--show", action="store_true")
    a, _ = ap.parse_known_args()
    asyncio.run(main(a.json))
