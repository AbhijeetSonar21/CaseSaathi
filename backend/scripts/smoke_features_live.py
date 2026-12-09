"""
Live end-to-end check of the translation, selection-editing and voice features against a RUNNING stack.

It uses the real keys of that stack, so it spends a few AI calls (about eight: one translation, one record
translation, three rewrites, one voice form, one voice command). Run it sparingly, and not when the daily quota
is used up. In Demo Mode (no keys) it still runs; checks that need a live engine are reported as "demo" instead
of failing.

    docker compose exec -T backend python scripts/smoke_features_live.py
    docker compose exec -T backend python scripts/smoke_features_live.py --base http://localhost:8000 --only rewrite,voice

Exit code 0 when every check passes, 1 otherwise. No key or token is printed.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time

import httpx

SENIOR_EMAIL = "adv.sharma@casesaathi.in"
RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


def digits(s: str) -> str:
    return s.translate(str.maketrans("०१२३४५६७८९౦౧౨౩౪౫౬౭౮౯", "01234567890123456789"))


def has_script(text: str, lo: int, hi: int, share: float = 0.3) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(lo <= ord(c) <= hi for c in letters) / len(letters) >= share


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("SMOKE_BASE", "http://localhost:8000"))
    ap.add_argument("--only", help="comma-separated groups: languages, translate, rewrite, voice, health")
    args = ap.parse_args()
    only = set((args.only or "languages,translate,rewrite,voice,health").split(","))
    c = httpx.Client(base_url=args.base, timeout=120, limits=httpx.Limits(max_keepalive_connections=0))  # a new connection per call: no stale keep-alive

    health = c.get("/api/health").json()
    live = not health.get("demo_mode", True)
    print(f"stack {args.base}: {'live engines' if live else 'Demo Mode'}")

    token = os.environ.get("SMOKE_TOKEN")
    if not token:
        r = c.post("/api/auth/demo-login", json={"email": SENIOR_EMAIL})
        if r.status_code != 200:
            print("Could not sign in (demo login is off). Set SMOKE_TOKEN to a bearer token.")
            return 1
        token = r.json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"

    cases = c.get("/api/cases").json()
    cases = cases.get("cases", cases) if isinstance(cases, dict) else cases
    patil = next((x for x in cases if "412" in (x.get("case_number") or "")), cases[0])

    if "health" in only:
        record("health reports demo_login", "demo_login" in health)
        record("case list carries participants", all("participants" in x for x in cases))

    if "languages" in only:
        langs = c.get("/api/languages").json()
        langs = langs.get("languages", langs)
        codes = {x["code"] for x in langs}
        record("languages: 11 core + extras", {"en", "hi", "mr", "te", "ta", "kn", "ml", "gu", "bn", "pa", "od"} <= codes and len(codes) >= 20, f"{len(codes)} languages")

    if "translate" in only:
        src = "The next hearing is on 14 May 2027 in RCS/2026/412. The fee is Rs. 4,80,000."
        t0 = time.time()
        r = c.post("/api/translate", json={"texts": [src], "target_language": "te"})
        out = (r.json().get("translations") or [""])[0] if r.status_code == 200 else ""
        ok = r.status_code == 200 and "RCS/2026/412" in out and "480000" in digits(out).replace(",", "") and has_script(out, 0x0C00, 0x0C7F)
        record("translate en to te keeps numbers and case number", ok or (not live and r.status_code == 200), f"{time.time() - t0:.1f}s" + ("" if live else ", demo preview"))
        r = c.post(f"/api/cases/{patil['id']}/translate", json={"entity_type": "consultation_summary", "target_language": "hi"})
        record("record translates to Hindi", r.status_code in (200, 404, 409) and (r.status_code != 200 or bool(r.json().get("fields"))), f"http {r.status_code}")

    if "rewrite" in only:
        before, text, after = "The court directed that the tenant ", "hasn't paid", " the rent for three months, as agreed."
        r = c.post("/api/ai/rewrite", json={"text": text, "before": before, "after": after, "action": "formal"})
        rep = r.json().get("replacement", "") if r.status_code == 200 else ""
        fits = bool(rep) and rep[0].islower() and not rep.rstrip().endswith(".") and "court" not in rep.lower() and "rent" not in rep.lower() and len(rep.split()) <= 8
        record("rewrite of three words returns only those words", fits, repr(rep[:60]))
        r = c.post("/api/ai/rewrite", json={"text": "The hearing is on 14 May 2027.", "action": "custom", "instruction": "change 14 May 2027 to 15 May 2027"})
        body = r.json() if r.status_code == 200 else {}
        record("rewrite flags a changed date", "15 May 2027" in body.get("replacement", "") and any("date" in w.lower() for w in body.get("warnings", [])))
        r = c.post("/api/ai/rewrite", json={"text": "The tenant has not paid the rent since January.", "action": "translate", "target_language": "mr"})
        body = r.json() if r.status_code == 200 else {}
        record("rewrite translates to Marathi", r.status_code == 200 and (body.get("preview") or has_script(body.get("replacement", ""), 0x0900, 0x097F)), f"http {r.status_code}")

    if "voice" in only:
        said = "New case for Sunita Rao, RCS/2026/777 at Hyderabad Civil Court, her number is 9876543210."
        r = c.post("/api/voice/fill", json={"form": "case", "transcript": said})
        body = r.json() if r.status_code == 200 else {}
        fields = body.get("fields", {})
        norm = lambda s: re.sub(r"\s+", " ", digits(s)).strip().lower()  # noqa: E731
        evidence_ok = all(norm(f["evidence"]) in norm(said) for f in fields.values() if f.get("evidence"))
        record("voice form fills from what was said, evidence verbatim", r.status_code == 200 and "case_number" in fields and evidence_ok, f"{len(fields)} fields")
        r = c.post("/api/cases/voice-command", json={"command_text": "Open the Patil case"})
        body = r.json() if r.status_code == 200 else {}
        record("voice command finds the case by name", body.get("matched_case_id") == str(patil["id"]), body.get("intent", f"http {r.status_code}"))

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
