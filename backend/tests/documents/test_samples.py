"""
Writes sample output files for people to open (skipped unless CS_SAMPLES_DIR is set):

    docker compose ... exec -T -e CS_SAMPLES_DIR=/tmp/doc_samples backend python -m pytest tests/documents/test_samples.py -q

Demo Mode content (deterministic). The live equivalents come from scripts/smoke_documents_live.py.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.documents.test_render_export import SAMPLES

pytestmark = [
    pytest.mark.asyncio(loop_scope="session"),
    pytest.mark.skipif(not os.environ.get("CS_SAMPLES_DIR"), reason="set CS_SAMPLES_DIR to write sample files"),
]


async def test_write_samples(api):
    out = Path(os.environ["CS_SAMPLES_DIR"])
    out.mkdir(parents=True, exist_ok=True)

    async def save(case_key: str, doc: dict, name: str, formats=("pdf", "docx")):
        for fmt in formats:
            r = await api.get(api.url(case_key, doc["id"], f"/export?format={fmt}"))
            assert r.status_code == 200, (name, fmt, r.text[:200])
            (out / f"{name}.{fmt}").write_bytes(r.content)

    plan = [
        ("patil", "affidavit", {}, "affidavit_en"),
        ("patil", "affidavit", {"language": "mr"}, "affidavit_mr"),
        ("reddy", "affidavit", {"language": "te"}, "affidavit_te"),
        ("patil", "plaint", {}, "plaint_en"),
        ("reddy", "written_statement", {}, "written_statement_en"),
        ("patil", "legal_notice", {}, "legal_notice_en"),
        ("joshi", "vakalatnama", {}, "vakalatnama_en"),
        ("mehta", "bail_application", {}, "bail_application_en"),
        ("patil", "chronology_of_events", {}, "chronology_en"),
    ]
    for case_key, dtype, kw, name in plan:
        doc = await api.generate(case_key, dtype, **kw)
        await save(case_key, doc, name)

    tpls = (await api.get("/api/templates")).json()
    for t in tpls:
        if not t["is_sample"]:
            continue
        case_key = "patil"
        doc = await api.generate(case_key, t["doc_type"], template_id=t["id"])
        await save(case_key, doc, f"{t['doc_type']}_in_sample_format")
        await api.get(f"/api/templates/{t['id']}/file")
        r = await api.get(f"/api/templates/{t['id']}/file")
        (out / f"sample_format_{t['doc_type']}.docx").write_bytes(r.content)

    doc = await api.generate("patil", "legal_notice")
    ir = doc["ir"]
    for script, (text, _lo, _hi) in SAMPLES.items():
        ir["blocks"].append({"type": "heading", "level": 2, "runs": [{"text": script}]})
        ir["blocks"].append({"type": "para", "runs": [{"text": text}]})
    r = await api.patch(api.url("patil", doc["id"]), json={"base_version": 1, "ir": ir})
    assert r.status_code == 200
    await save("patil", doc, "all_indic_scripts")
