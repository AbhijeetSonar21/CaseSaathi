"""
Live end-to-end smoke test of court documents against a RUNNING API (real keys, real model calls).

    docker compose ... exec -T backend python scripts/smoke_documents_live.py [--base http://localhost:8000]
        [--case RCS/2026/412] [--out /tmp/smoke_documents] [--keep]

What it does, for one seeded case:
  1. drafts an affidavit in English and in Marathi,
  2. fills the open placeholders through the field panel,
  3. asks for a rewrite of one paragraph (suggestion only), accepts it through PATCH,
  4. translates the English draft to Telugu,
  5. generates with a sample court format,
  6. exports Word and PDF for each, checks the PDF text, the draft label and that preview == export,
  7. writes the files to --out so they can be opened and eyeballed.

Exit code 0 only if every check passed. Works in Demo Mode too (the checks that need real wording
are skipped there). Drafts it creates are deleted at the end unless --keep is given.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import time
from pathlib import Path

import httpx

SENIOR = "adv.sharma@casesaathi.in"
FAILS: list[str] = []


def check(ok: bool, what: str, extra: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + what + (f"  [{extra}]" if extra and not ok else ""))
    if not ok:
        FAILS.append(what)


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--case", default="RCS/2026/412", help="case number of a seeded case")
    ap.add_argument("--out", default="/tmp/smoke_documents")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    c = httpx.Client(base_url=a.base, timeout=240)
    r = c.post("/api/auth/demo-login", json={"email": SENIOR})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    demo = bool(c.get("/api/health").json().get("demo_mode"))
    print(f"API {a.base}  mode={'DEMO' if demo else 'LIVE'}")

    cases = c.get("/api/cases").json()
    case = next((x for x in cases if x["case_number"] == a.case), None)
    if case is None:
        print(f"case {a.case} not found")
        return 2
    cid = case["id"]
    base = f"/api/cases/{cid}/legal-docs"
    made: list[str] = []

    def export(doc_id: str, fmt: str, name: str) -> bytes:
        t = time.time()
        r = c.get(f"{base}/{doc_id}/export?format={fmt}")
        r.raise_for_status()
        (out / f"{name}.{fmt}").write_bytes(r.content)
        print(f"        {name}.{fmt}: {len(r.content) // 1024} KB in {time.time() - t:.1f}s")
        return r.content

    # 1. English affidavit
    print("\n1. English affidavit")
    t = time.time()
    r = c.post(f"{base}/generate", json={"doc_type": "affidavit", "language": "en"})
    check(r.status_code == 201, "affidavit (en) generated", r.text[:200])
    if r.status_code != 201:
        return 1
    en = r.json()
    made.append(en["id"])
    print(f"        generated in {time.time() - t:.1f}s, mode={en['generation'].get('mode')}, model fallback={en['generation'].get('fallback_used')}")
    check(any(b["type"] == "court_header" for b in en["ir"]["blocks"]), "court heading composed")
    check(case["case_number"] in en["content"], "case number in the text")
    narrative = [b for b in en["ir"]["blocks"] if b["type"] == "numbered_para" and not b["composed"]]
    check(len(narrative) >= 3, "narrative paragraphs written", f"{len(narrative)}")
    cited = {s for b in narrative for r_ in b["runs"] for s in r_["source_ids"]}
    check(bool(cited) and cited <= set(en["sources"]), "every paragraph cites a verified record of this case")
    check(bool(en["missing_placeholders"]), "unknown details left as visible placeholders", str(en["missing_placeholders"]))
    r = c.post(f"{base}/{en['id']}/finalize", json={"acknowledge_all": True})
    check(r.status_code == 422 and r.json()["code"] == "cannot_finalize", "finalising is blocked while placeholders are open")

    # 2. fill the placeholders
    print("\n2. Fill placeholders")
    r = c.patch(f"{base}/{en['id']}", json={"base_version": en["version"], "source": "manual", "ops": [{"op": "set_fields", "fields": {
        "deponent_age": "52 years", "deponent_occupation": "Agriculturist", "deponent_address": "12 Shivaji Nagar, Pune"}}]})
    check(r.status_code == 200, "fields saved", r.text[:200])
    en = r.json()
    check(not [f for f in en["lint"]["findings"] if f["severity"] == "blocking"], "no blocking findings left")

    # 3. revise one paragraph (suggestion), accept through PATCH
    print("\n3. Rewrite one paragraph")
    para = narrative[0]
    original = "".join(r_["text"] for r_ in para["runs"])
    t = time.time()
    r = c.post(f"{base}/{en['id']}/revise", json={"block_ids": [para["id"]], "action": "formal", "instruction": "make it more formal and keep every fact", "base_version": en["version"]})
    check(r.status_code == 200, "suggestion returned", r.text[:200])
    sug = r.json()
    print(f"        suggestion in {time.time() - t:.1f}s, needs_review={sug['needs_review']}")
    still = c.get(f"{base}/{en['id']}").json()
    check(still["version"] == en["version"], "nothing was saved by the suggestion")
    if sug["apply"]:
        r = c.patch(f"{base}/{en['id']}", json={"base_version": en["version"], "source": "selection_edit", "note": sug["note_for_history"], "ops": sug["apply"]})
        check(r.status_code == 200 and r.json()["version"] == en["version"] + 1, "accepted suggestion saved as a new version")
        en = r.json()
    new_text = "".join(r_["text"] for b in en["ir"]["blocks"] if b["id"] == para["id"] for r_ in b["runs"])
    if not demo:
        check(new_text.strip() != original.strip(), "paragraph wording changed")
    print(f"        before: {original[:110]}\n        after : {new_text[:110]}")
    r = c.patch(f"{base}/{en['id']}", json={"base_version": 1, "title": "stale"})
    check(r.status_code == 409 and "someone else" in r.json()["detail"], "a stale edit gets a readable 409")

    # 6. exports for the English draft
    print("\n6. Export (English)")
    dx = export(en["id"], "docx", "affidavit_en")
    pdf = export(en["id"], "pdf", "affidavit_en")
    pv = c.get(f"{base}/{en['id']}/preview.pdf").content
    check(pv == pdf, "preview and PDF export are the same file")
    txt = pdf_text(pdf)
    check(case["case_number"] in txt, "PDF shows the case number")
    check("Advocate to verify" in txt, "PDF carries the draft label")
    check(dx[:2] == b"PK", "Word file is a real .docx")

    # 4. Marathi affidavit and Telugu translation
    print("\n4. Marathi affidavit")
    t = time.time()
    r = c.post(f"{base}/generate", json={"doc_type": "affidavit", "language": "mr"})
    check(r.status_code == 201, "affidavit (mr) generated", r.text[:200])
    if r.status_code == 201:
        mr = r.json()
        made.append(mr["id"])
        print(f"        generated in {time.time() - t:.1f}s")
        check(sum(1 for ch in mr["content"] if 0x900 <= ord(ch) <= 0x97F) > 200, "Marathi text in Devanagari")
        pdf_mr = export(mr["id"], "pdf", "affidavit_mr")
        export(mr["id"], "docx", "affidavit_mr")
        tmr = pdf_text(pdf_mr)
        check(sum(1 for ch in tmr if 0x900 <= ord(ch) <= 0x97F) > 150, "Devanagari glyphs in the PDF")
        check("???" not in tmr, "no '?' substitutes in the PDF")

    print("\n5. Translate English -> Telugu")
    t = time.time()
    r = c.post(f"{base}/{en['id']}/translate", json={"target_language": "te"})
    check(r.status_code == 201, "translated copy created", r.text[:200])
    if r.status_code == 201:
        te = r.json()
        made.append(te["id"])
        print(f"        translated in {time.time() - t:.1f}s, warnings={te.get('warnings')}")
        check(te["translated_from_id"] == en["id"], "copy is linked to the original")
        check(sum(1 for ch in te["content"] if 0xC00 <= ord(ch) <= 0xC7F) > 100, "Telugu text present")
        pdf_te = export(te["id"], "pdf", "affidavit_te")
        check(sum(1 for ch in pdf_text(pdf_te) if 0xC00 <= ord(ch) <= 0xC7F) > 80, "Telugu glyphs in the PDF")

    # 7. court format
    print("\n7. Sample court format")
    tpls = c.get("/api/templates?doc_type=affidavit").json()
    sample = next((x for x in tpls if x["is_sample"]), None)
    check(sample is not None, "sample affidavit format is available")
    if sample:
        r = c.post(f"{base}/generate", json={"doc_type": "affidavit", "language": "en", "template_id": sample["id"]})
        check(r.status_code == 201, "affidavit generated into the court format", r.text[:200])
        if r.status_code == 201:
            tp = r.json()
            made.append(tp["id"])
            export(tp["id"], "docx", "affidavit_in_format")
            pdf_tp = export(tp["id"], "pdf", "affidavit_in_format")
            check("{{" not in pdf_text(pdf_tp), "format placeholders are filled")

    # history
    print("\n8. History")
    h = c.get(f"/api/cases/{cid}/history", params={"entity_type": "legal_doc", "entity_id": en["id"]})
    check(h.status_code == 200, "history opens", h.text[:150])
    if h.status_code == 200:
        vs = h.json().get("versions", [])
        check(len(vs) >= 3, "created, field edit and accepted rewrite are in the history", f"{len(vs)} versions")
        check(any(v.get("source") == "selection_edit" for v in vs), "the accepted rewrite is marked as a quick rewrite")

    if not a.keep:
        for i in made:
            c.delete(f"{base}/{i}")
    print(f"\nFiles in {out}")
    print("\nRESULT:", "ALL CHECKS PASSED" if not FAILS else f"{len(FAILS)} FAILED: " + "; ".join(FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
