"""Recorded-session transcript: one readable document (speaker turns) with Text / Word / PDF downloads."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _line(api, cid, speaker, text, start, end, **kw):
    return await api.ok("POST", f"/api/consultations/{cid}/segments", json={
        "speaker": speaker, "original_text": text, "translated_text": kw.get("translated"), "language": kw.get("language", "EN"),
        "start_time": start, "end_time": end})


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def session_with_gap(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    cid = c["id"]
    await _line(api, cid, "Client", "Namaste madam, the neighbour broke my wall.", 0, 5)
    await _line(api, cid, "Client", "He started building on my land in 2021.", 5, 11)
    await _line(api, cid, "Advocate", "Did you file a police complaint?", 11, 15)
    await _line(api, cid, "Client", "Yes, FIR 234/2021 at Kothrud.", 15, 20)
    await _line(api, cid, "System", "[OFF THE RECORD GAP]", 20, 21)
    await _line(api, cid, "Client", "This part is after the break.", 41, 45)
    return cid


async def test_turns_merge_same_speaker_lines_and_mark_the_gap(api, case_a, session_with_gap):
    body = await api.ok("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript")
    turns = body["turns"]
    assert [t["speaker"] for t in turns] == ["Client", "Advocate", "Client", "Client"]
    first = turns[0]
    assert first["text"] == "Namaste madam, the neighbour broke my wall. He started building on my land in 2021."
    assert first["segment_ids"] == ["seg_01", "seg_02"] and first["start"] == 0 and first["end"] == 11
    assert first["start_label"] == "00:00"
    # the gap is reported as a gap, and its marker text is never shown as speech
    assert len(body["off_record_gaps"]) == 1
    gap = body["off_record_gaps"][0]
    assert gap["start"] == 20 and gap["end"] == 41 and gap["label"] == "Off the record (00:20–00:41)"
    assert not any("OFF THE RECORD" in t["text"].upper() for t in turns)
    assert turns[2]["segment_ids"] == ["seg_04"] and turns[3]["segment_ids"] == ["seg_06"], "speech either side of a gap is not merged"
    assert body["participants"] == ["Adv. Priya Sharma (advocate)", f"Client A (client)"]
    assert body["ai_label"] == "AI-assisted transcript · Advocate to verify"
    assert set(body["downloads"]) == {"txt", "docx", "pdf"}


async def test_corrections_replace_the_spoken_text_but_keep_it_on_record(api, case_a, session_with_gap):
    detail = await api.ok("GET", f"/api/consultations/{session_with_gap}")
    seg = detail["segments"][3]
    await api.ok("PATCH", f"/api/consultations/{session_with_gap}/segments/{seg['id']}", json={"edited_text": "Yes, FIR 243/2021 at Kothrud police station."})
    body = await api.ok("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript")
    turn = [t for t in body["turns"] if "seg_04" in t["segment_ids"]][0]
    assert turn["text"] == "Yes, FIR 243/2021 at Kothrud police station." and turn["edited"] is True
    assert turn["original_text"] == "Yes, FIR 234/2021 at Kothrud."
    await api.ok("PATCH", f"/api/consultations/{session_with_gap}/segments/{seg['id']}", json={"edited_text": ""})


async def test_text_download(api, case_a, session_with_gap):
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript/export", params={"format": "txt"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    disp = r.headers["content-disposition"]
    assert disp.startswith("attachment;") and ".txt" in disp and "HIST-A" in disp
    text = r.content.decode("utf-8")
    assert text.startswith("CONSULTATION TRANSCRIPT")
    assert "Case: " in text and "Participants: Adv. Priya Sharma (advocate)" in text
    assert "[00:00] Client\nNamaste madam" in text
    assert "— Off the record (00:20–00:41) —" in text
    assert "OFF THE RECORD GAP" not in text
    assert text.rstrip().endswith("AI-assisted transcript · Advocate to verify")


async def test_word_download(api, case_a, session_with_gap):
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript/export", params={"format": "docx"})
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert "wordprocessingml" in r.headers["content-type"]
    from docx import Document

    doc = Document(io.BytesIO(r.content))
    body = "\n".join(p.text for p in doc.paragraphs)
    assert "Consultation transcript" in body and "Namaste madam" in body and "Off the record (00:20–00:41)" in body
    assert "AI-assisted transcript · Advocate to verify" in "\n".join(p.text for p in doc.sections[0].footer.paragraphs)


async def test_pdf_download(api, case_a, session_with_gap):
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript/export", params={"format": "pdf"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 1500
    assert ".pdf" in r.headers["content-disposition"]


async def test_pdf_not_available_is_explained(api, case_a, session_with_gap, monkeypatch):
    monkeypatch.setattr("services.transcript.shutil.which", lambda *_a, **_k: None)
    body = await api.fail("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript/export", status=501, params={"format": "pdf"})
    assert "PDF" in body["detail"] and "not available" in body["detail"]


async def test_indian_scripts_use_matching_fonts(api, case_a):
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    await _line(api, c["id"], "Client", "నా భూమిలో పక్కింటి వాళ్ళు గోడ కూల్చారు", 0, 5, language="TE")
    await _line(api, c["id"], "Advocate", "मैं कल नोटिस भेजूंगा", 5, 9, language="HI")
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript/export", params={"format": "docx"})
    xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode("utf-8")
    assert "Noto Sans Telugu" in xml and "Noto Sans Devanagari" in xml
    assert "నా భూమిలో" in xml and "नोटिस" in xml
    txt = (await api.call("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript/export", params={"format": "txt"})).content.decode()
    assert "నా భూమిలో పక్కింటి వాళ్ళు గోడ కూల్చారు" in txt


async def test_reading_language_is_validated_and_honest(api, case_a, session_with_gap):
    await api.fail("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript", status=400, params={"lang": "klingon"})
    body = await api.ok("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript", params={"lang": "te"})
    assert body["reading_language"] == "te"
    assert isinstance(body["translated"], bool)
    if not body["translated"]:
        assert body["translation_note"] and "as recorded" in body["translation_note"]
    # the recorded wording is always still available
    assert body["turns"][0]["original_text"].startswith("Namaste madam")


async def test_download_rules(api, case_a, case_b, session_with_gap):
    base = f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript"
    await api.fail("GET", base + "/export", status=400, params={"format": "rtf"})
    # the whole case team can read and download it
    for user in ("verma", "nair"):
        r = await api.call("GET", base + "/export", user, params={"format": "txt"})
        assert r.status_code == 200
    # another case's address never opens it
    await api.fail("GET", f"/api/cases/{case_b.id}/consultations/{session_with_gap}/transcript", status=404)
    await api.fail("GET", f"/api/cases/{case_b.id}/consultations/{session_with_gap}/transcript/export", status=404)
    # nothing to download from an empty session
    c = await api.ok("POST", f"/api/cases/{case_a.id}/consultations", status=201, json={"session_type": "dictation"})
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript/export", params={"format": "txt"})
    assert r.status_code == 409 and "nothing" in r.json()["detail"].lower()
    empty = await api.ok("GET", f"/api/cases/{case_a.id}/consultations/{c['id']}/transcript")
    assert empty["turns"] == [] and empty["off_record_gaps"] == []


async def test_filename_is_safe(api, case_a, session_with_gap):
    r = await api.call("GET", f"/api/cases/{case_a.id}/consultations/{session_with_gap}/transcript/export", params={"format": "txt"})
    name = re.search(r'filename="([^"]+)"', r.headers["content-disposition"]).group(1)
    assert re.fullmatch(r"[A-Za-z0-9._-]+", name), name
