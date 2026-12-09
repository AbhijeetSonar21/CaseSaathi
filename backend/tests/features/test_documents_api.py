"""
Documents: HTTP tests against the running API (inside the container: http://localhost:8000).

Upload limits and the type allow-list, file-name sanitising, no orphan files, text reading and language,
delete (role gates, version record, audit row, index and file removal), and the safer download.
Skipped when the API is not reachable. Every test works in its own throwaway case, removed afterwards.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest

BASE = os.environ.get("CS_API_BASE", "http://localhost:8000")
SENIOR = "adv.sharma@casesaathi.in"
JUNIOR = "jr.verma@casesaathi.in"
PARALEGAL = "clerk.nair@casesaathi.in"


def _api_up() -> bool:
    try:
        return httpx.get(f"{BASE}/api/health", timeout=3).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="API is not reachable")

_TOKENS: dict[str, str] = {}
_IDS: dict[str, str] = {}


def H(email: str) -> dict:
    if email not in _TOKENS:
        r = httpx.post(f"{BASE}/api/auth/demo-login", json={"email": email}, timeout=15)
        assert r.status_code == 200, r.text
        _TOKENS[email] = r.json()["access_token"]
        _IDS[email] = r.json()["user"]["id"]
    return {"Authorization": f"Bearer {_TOKENS[email]}"}


def uid(email: str) -> str:
    H(email)
    return _IDS[email]


def call(method: str, path: str, who: str = SENIOR, **kw) -> httpx.Response:
    kw.setdefault("timeout", 60)
    return httpx.request(method, f"{BASE}{path}", headers=H(who), **kw)


def upload(case_id: str, name: str, data: bytes, ctype: str = "application/octet-stream", who: str = SENIOR) -> httpx.Response:
    return call("POST", f"/api/cases/{case_id}/documents", who=who, files={"file": (name, data, ctype)}, timeout=120)


def db_fetch(sql: str, *args):
    """Direct read of the app database. None when it can't connect."""
    import asyncpg

    url = os.environ.get("CS_APP_DATABASE_URL") or os.environ.get("DATABASE_URL", "")
    dsn = re.sub(r"^postgresql\+asyncpg", "postgresql", url)
    dsn = re.sub(r"/[^/?]+$", "/casesaathi", dsn)

    async def _run():
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetch(sql, *args)
        finally:
            await conn.close()

    try:
        return asyncio.run(_run())
    except Exception:
        return None


def need(rows):
    if rows is None:
        pytest.skip("application database not reachable from the test process")
    return rows


def case_files(case_id: str) -> list[str]:
    from config import settings

    folder = Path(settings.STORAGE_PATH) / "documents" / case_id
    return sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []


def make_pdf(text: str) -> bytes:
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 50 750 Td ({esc}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream\nendobj\n",
    ]
    pdf, offs = bytearray(b"%PDF-1.4\n"), []
    for o in objs:
        offs.append(len(pdf))
        pdf.extend(o)
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offs:
        pdf.extend(f"{off:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


def make_docx(paragraphs: list[str]) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def blank_png() -> bytes:
    pytest.importorskip("PIL")
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (240, 80), "white").save(buf, "PNG")
    return buf.getvalue()


def _new_case(participants: list[str], paralegal: bool = False) -> dict:
    number = f"TEST/DOCS/{uuid.uuid4().hex[:8].upper()}"
    r = call(
        "POST",
        "/api/cases",
        json={
            "case_number": number,
            "title": "Documents Test Matter",
            "court": "Pune Civil Court",
            "case_type": "Civil",
            "language": "mr",
            "client_name": "Test Client",
            "client_phone": "9000000001",
            "participant_ids": [uid(p) for p in participants],
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    if paralegal:
        r = call("POST", f"/api/cases/{cid}/participants", json={"user_id": uid(PARALEGAL), "role": "paralegal"})
        assert r.status_code == 200, r.text
    return {"id": cid, "number": number}


def _drop(cid: str) -> None:
    call("POST", f"/api/cases/{cid}/trash")
    call("DELETE", f"/api/cases/{cid}/permanent")


@pytest.fixture(scope="module", autouse=True)
def _purge_leftover_test_cases():
    def purge():
        for bucket in ("all", "trash"):
            r = call("GET", f"/api/cases?bucket={bucket}")
            if r.status_code != 200:
                continue
            for c in r.json():
                if c["case_number"].startswith("TEST/DOCS/"):
                    _drop(c["id"])

    purge()
    yield
    purge()


@pytest.fixture
def case():
    """Senior leads; junior and paralegal are on the team."""
    c = _new_case([JUNIOR], paralegal=True)
    yield c
    _drop(c["id"])


@pytest.fixture
def solo_case():
    """Only the senior advocate is on this case."""
    c = _new_case([])
    yield c
    _drop(c["id"])


# ─────────────────────────── upload: what is accepted ───────────────────────────


def test_text_upload_is_read_indexed_and_listed(case):
    body = "Sale deed dated 12 March 2015 for the Kothrud plot. Area two and a half acre. " * 8
    r = upload(case["id"], "sale-deed.txt", body.encode(), "text/plain")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["filename"] == "sale-deed.txt"
    assert doc["file_type"] == "text/plain"
    assert doc["ocr_status"] == "text"
    assert doc["text_language"] == "en"
    assert doc["chunks_count"] >= 1
    assert doc["notice"] is None
    assert doc["uploaded_by_name"]
    assert doc["extracted_text_preview"].startswith("Sale deed dated 12 March 2015")

    listed = call("GET", f"/api/cases/{case['id']}/documents").json()
    assert [d["id"] for d in listed] == [doc["id"]]
    row = listed[0]
    for key in ("filename", "file_type", "file_size", "chunks_count", "created_at", "ocr_status", "text_language", "uploaded_by_name", "notice"):
        assert key in row
    assert row["file_size"] == len(body.encode())
    assert row["chunks_count"] == doc["chunks_count"]


def test_hindi_text_is_detected_as_hindi(case):
    r = upload(case["id"], "बयान.txt", "किराया हर महीने की पहली तारीख को देना होगा। किरायेदार ने जनवरी से भुगतान नहीं किया है।".encode(), "text/plain")
    assert r.status_code == 201, r.text
    assert r.json()["text_language"] == "hi"
    assert r.json()["filename"] == "बयान.txt"


@pytest.mark.parametrize(
    "name, data, ctype, expected_type",
    [
        ("parties.csv", b"name,role\nRamesh Patil,Plaintiff\nSuresh Deshmukh,Defendant\n", "text/csv", "text/csv"),
        ("notes.md", b"# Hearing notes\n- Reply due 14 February\n", "text/markdown", "text/markdown"),
        ("order.docx", make_docx(["Interim order dated 3 March 2026", "Status quo to be maintained"]), "application/octet-stream", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("fir.pdf", make_pdf("FIR 234/2021 registered at Kothrud police station on 14 March 2021 under Section 447 and Section 427."), "application/pdf", "application/pdf"),
    ],
)
def test_other_supported_types_are_read(case, name, data, ctype, expected_type):
    r = upload(case["id"], name, data, ctype)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["file_type"] == expected_type
    assert doc["ocr_status"] == "text" and doc["chunks_count"] >= 1
    if name.endswith(".pdf"):
        assert doc["extracted_text_preview"].startswith("[Page 1]")
    if name.endswith(".docx"):
        assert "Interim order" in doc["extracted_text_preview"]


def test_file_without_extension_uses_the_declared_type(case):
    r = upload(case["id"], "statement", b"Statement of the client about the boundary wall.", "text/plain")
    assert r.status_code == 201, r.text
    assert r.json()["filename"] == "statement.txt"


# ─────────────────────────── upload: what is refused ───────────────────────────


@pytest.mark.parametrize(
    "name, ctype",
    [
        ("virus.exe", "application/pdf"),  # a spoofed type must not rescue a bad extension
        ("page.html", "text/html"),
        ("run.sh", "text/plain"),
        ("archive.zip", "application/zip"),
        ("macro.docm", "application/vnd.ms-word.document.macroEnabled.12"),
        ("noext", "application/x-msdownload"),
    ],
)
def test_unsupported_types_are_415_and_leave_nothing_behind(case, name, ctype):
    before = case_files(case["id"])
    r = upload(case["id"], name, b"MZ\x90\x00 not allowed", ctype)
    assert r.status_code == 415, r.text
    assert "supported" in r.json()["detail"].lower()
    assert call("GET", f"/api/cases/{case['id']}/documents").json() == []
    assert case_files(case["id"]) == before


@pytest.mark.parametrize(
    "name, data",
    [
        ("fake.pdf", b"<html>this is not a pdf</html>"),
        ("fake.png", b"just some text"),
        ("fake.docx", b"just some text"),
        ("fake.txt", b"binary\x00\x01\x02 data"),
    ],
)
def test_content_must_match_the_extension(case, name, data):
    before = case_files(case["id"])
    r = upload(case["id"], name, data)
    assert r.status_code == 415, r.text
    assert case_files(case["id"]) == before


def test_empty_file_is_400(case):
    r = upload(case["id"], "empty.txt", b"", "text/plain")
    assert r.status_code == 400
    assert call("GET", f"/api/cases/{case['id']}/documents").json() == []


def test_oversize_file_is_413_and_nothing_is_stored(case):
    from config import settings

    limit = int(settings.MAX_DOCUMENT_UPLOAD_MB) * 1024 * 1024
    before = case_files(case["id"])
    r = upload(case["id"], "huge.txt", b"a" * (limit + 4096), "text/plain")
    assert r.status_code == 413, r.text
    assert str(settings.MAX_DOCUMENT_UPLOAD_MB) in r.json()["detail"]
    assert call("GET", f"/api/cases/{case['id']}/documents").json() == []
    assert case_files(case["id"]) == before


def test_upload_requires_membership_of_the_case(solo_case):
    r = upload(solo_case["id"], "note.txt", b"hello there", "text/plain", who=JUNIOR)
    assert r.status_code in (403, 404)
    assert call("GET", f"/api/cases/{solo_case['id']}/documents").json() == []


def test_upload_to_missing_case_is_404():
    assert upload(str(uuid.uuid4()), "note.txt", b"hello", "text/plain").status_code == 404


# ─────────────────────────── file names ───────────────────────────


def test_hostile_file_names_are_reduced_to_a_safe_name(case):
    r = upload(case["id"], "../../etc/passwd.txt", b"root:x:0:0 not really", "text/plain")
    assert r.status_code == 201, r.text
    assert r.json()["filename"] == "passwd.txt"
    files = case_files(case["id"])
    assert len(files) == 1 and files[0].endswith("passwd.txt") and "/" not in files[0]

    r = upload(case["id"], "line\nbreak\x07.txt", b"some text here", "text/plain")
    assert r.status_code == 201, r.text
    assert "\n" not in r.json()["filename"] and "\x07" not in r.json()["filename"]


def test_two_uploads_with_the_same_name_do_not_overwrite_each_other(case):
    a = upload(case["id"], "note.txt", b"first version of the note", "text/plain").json()
    b = upload(case["id"], "note.txt", b"second version of the note", "text/plain").json()
    assert a["id"] != b["id"]
    assert len(case_files(case["id"])) == 2
    assert b"first version" in call("GET", f"/api/documents/{a['id']}/download").content
    assert b"second version" in call("GET", f"/api/documents/{b['id']}/download").content


# ─────────────────────────── images and scans ───────────────────────────


def test_image_upload_is_read_or_clearly_labelled_never_silent(case):
    """Live mode reads the text; Demo Mode (or a failed read) saves the original with a plain notice,
    zero chunks and a labelled placeholder. Either way no made-up text is indexed."""
    r = upload(case["id"], "scan.png", blank_png(), "image/png")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["file_type"] == "image/png"
    assert doc["ocr_status"] in ("ocr", "placeholder")
    if doc["ocr_status"] == "placeholder":
        assert doc["chunks_count"] == 0
        assert doc["notice"]
        assert doc["extracted_text_preview"].startswith("[Text could not be read")
        assert doc["text_language"] is None
    else:
        assert doc["chunks_count"] >= 1
    # the original is always kept and downloadable
    dl = call("GET", f"/api/documents/{doc['id']}/download")
    assert dl.status_code == 200 and dl.content[:8] == b"\x89PNG\r\n\x1a\n"


def _server_in_demo_mode() -> bool:
    try:
        return bool(httpx.get(f"{BASE}/api/health", timeout=5).json().get("demo_mode"))
    except Exception:
        return False


def _png_with_text() -> bytes:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (480, 120), "white")
    ImageDraw.Draw(im).text((20, 40), "Rent Rs. 45,000 due 14 February 2027", fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_demo_mode_image_gets_a_labelled_placeholder_and_no_chunks(case):
    """Needs a server running without keys: CS_API_BASE=http://localhost:<port> of a keyless instance."""
    if not _server_in_demo_mode():
        pytest.skip("the server under test has keys (Demo Mode checks run against a keyless instance)")
    doc = upload(case["id"], "scan.png", _png_with_text(), "image/png").json()
    assert doc["ocr_status"] == "placeholder" and doc["chunks_count"] == 0
    assert doc["notice"] and doc["extracted_text_preview"].startswith("[Text could not be read")
    assert doc["text_language"] is None
    chunks = need(db_fetch("SELECT count(*) AS n FROM document_chunks WHERE document_id=$1", uuid.UUID(doc["id"])))
    assert chunks[0]["n"] == 0
    # text files still work fully without keys
    txt = upload(case["id"], "note.txt", b"The tenant has not paid rent since January 2026.", "text/plain").json()
    assert txt["ocr_status"] == "text" and txt["chunks_count"] >= 1


# ─────────────────────────── version record and audit on upload ───────────────────────────


def test_upload_writes_a_version_record_and_an_audit_row(case):
    doc = upload(case["id"], "note.txt", b"A short note for the file.", "text/plain").json()
    versions = need(
        db_fetch("SELECT action, version, data FROM record_versions WHERE entity_type='document' AND entity_id=$1 ORDER BY version", uuid.UUID(doc["id"]))
    )
    assert [v["action"] for v in versions] == ["created"]
    data = json.loads(versions[0]["data"]) if isinstance(versions[0]["data"], str) else versions[0]["data"]
    assert data["filename"] == "note.txt" and data["ocr_status"] == "text"
    audits = need(db_fetch("SELECT details FROM audit_logs WHERE case_id=$1 AND action='document_uploaded'", uuid.UUID(case["id"])))
    assert len(audits) == 1


# ─────────────────────────── delete ───────────────────────────


def test_senior_deletes_a_document_everything_goes_but_history_stays(case):
    doc = upload(case["id"], "to-remove.txt", b"This document will be removed from the case file.", "text/plain").json()
    did = doc["id"]
    path_rows = need(db_fetch("SELECT file_path FROM documents WHERE id=$1", uuid.UUID(did)))
    stored = Path(__import__("config").settings.STORAGE_PATH) / path_rows[0]["file_path"]
    assert stored.exists()

    r = call("DELETE", f"/api/documents/{did}")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "deleted" and r.json()["id"] == did

    assert call("GET", f"/api/cases/{case['id']}/documents").json() == []
    assert call("GET", f"/api/documents/{did}/download").status_code == 404
    assert call("DELETE", f"/api/documents/{did}").status_code == 404
    assert not stored.exists()
    chunks = need(db_fetch("SELECT count(*) AS n FROM document_chunks WHERE document_id=$1", uuid.UUID(did)))
    assert chunks[0]["n"] == 0

    versions = need(
        db_fetch("SELECT action FROM record_versions WHERE entity_type='document' AND entity_id=$1 ORDER BY version", uuid.UUID(did))
    )
    assert [v["action"] for v in versions] == ["created", "deleted"]
    audits = need(db_fetch("SELECT details FROM audit_logs WHERE case_id=$1 AND action='document_deleted'", uuid.UUID(case["id"])))
    assert len(audits) == 1


def test_deleting_one_case_document_never_touches_another_case(case, solo_case):
    a = upload(case["id"], "same-name.txt", b"content that belongs to case A", "text/plain").json()
    b = upload(solo_case["id"], "same-name.txt", b"content that belongs to case B", "text/plain").json()
    assert call("DELETE", f"/api/documents/{a['id']}").status_code == 200
    still = call("GET", f"/api/cases/{solo_case['id']}/documents").json()
    assert [d["id"] for d in still] == [b["id"]] and still[0]["chunks_count"] >= 1
    assert b"case B" in call("GET", f"/api/documents/{b['id']}/download").content


def test_junior_advocate_can_delete_any_document_on_the_case(case):
    doc = upload(case["id"], "x.txt", b"uploaded by the senior advocate", "text/plain").json()
    assert call("DELETE", f"/api/documents/{doc['id']}", who=JUNIOR).status_code == 200


def test_paralegal_cannot_delete_somebody_elses_document(case):
    doc = upload(case["id"], "x.txt", b"uploaded by the senior advocate", "text/plain").json()
    r = call("DELETE", f"/api/documents/{doc['id']}", who=PARALEGAL)
    assert r.status_code == 403
    assert "advocate" in r.json()["detail"].lower()
    assert call("GET", f"/api/documents/{doc['id']}/download").status_code == 200  # still there


def test_paralegal_can_remove_their_own_fresh_upload(case):
    doc = upload(case["id"], "mine.txt", b"uploaded by the clerk just now", "text/plain", who=PARALEGAL).json()
    assert doc["uploaded_by_name"]
    assert call("DELETE", f"/api/documents/{doc['id']}", who=PARALEGAL).status_code == 200
    assert call("GET", f"/api/cases/{case['id']}/documents").json() == []


def test_non_member_cannot_delete_or_download(solo_case):
    doc = upload(solo_case["id"], "private.txt", b"privileged client note", "text/plain").json()
    assert call("DELETE", f"/api/documents/{doc['id']}", who=JUNIOR).status_code in (403, 404)
    assert call("GET", f"/api/documents/{doc['id']}/download", who=JUNIOR).status_code in (403, 404)
    assert call("GET", f"/api/documents/{doc['id']}/download").status_code == 200  # the owner still can


def test_deleting_an_unknown_document_is_404():
    assert call("DELETE", f"/api/documents/{uuid.uuid4()}").status_code == 404


# ─────────────────────────── download ───────────────────────────


def test_download_is_a_safe_attachment_with_the_exact_bytes(case):
    payload = "यह एक परीक्षण दस्तावेज़ है। Rs. 45,000".encode()
    doc = upload(case["id"], "पंचनामा.txt", payload, "text/plain").json()
    r = call("GET", f"/api/documents/{doc['id']}/download")
    assert r.status_code == 200
    assert r.content == payload
    disp = r.headers["content-disposition"]
    assert disp.startswith("attachment;") and "filename*=UTF-8''" in disp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-type"].startswith("text/plain")


def test_download_is_logged_once_per_person_per_hour(case):
    doc = upload(case["id"], "log-me.txt", b"downloads are recorded in the history", "text/plain").json()
    for _ in range(3):
        assert call("GET", f"/api/documents/{doc['id']}/download").status_code == 200
    rows = need(db_fetch("SELECT details FROM audit_logs WHERE case_id=$1 AND action='document_downloaded'", uuid.UUID(case["id"])))
    assert len(rows) == 1
    assert call("GET", f"/api/documents/{doc['id']}/download", who=JUNIOR).status_code == 200
    rows = need(db_fetch("SELECT details FROM audit_logs WHERE case_id=$1 AND action='document_downloaded'", uuid.UUID(case["id"])))
    assert len(rows) == 2  # a different person is a different entry


def test_download_of_an_unknown_document_is_404():
    assert call("GET", f"/api/documents/{uuid.uuid4()}/download").status_code == 404
