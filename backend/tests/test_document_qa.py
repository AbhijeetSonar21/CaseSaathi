"""Document-scoped Q&A ("ask this document"): POST /api/cases/{id}/qa with a document_id.

The search then runs over that one document's passages only. The answer cites only that document, a document of
another case (or a missing one) is a 404, and a question the document cannot answer reads "Not found in this document."
even when another record of the same case could answer it.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from tests import helpers

NOT_FOUND_DOC = "Not found in this document."


async def _doc_id(ctx, case: str, filename: str) -> str:
    from database import async_session_factory
    from models import Document

    async with async_session_factory() as s:
        row = (await s.execute(select(Document.id).where(Document.case_id == ctx.case_ids[case], Document.filename == filename))).scalar_one()
    return str(row)


async def ask_doc(ctx, case: str, doc_id: str, question: str, *, user: str = "sharma", history: list | None = None, language: str | None = None):
    body: dict = {"question": question, "document_id": doc_id}
    if history:
        body["history"] = history
    if language:
        body["language"] = language
    r = await ctx.client.post(f"/api/cases/{ctx.case_ids[case]}/qa", json=body, headers=ctx.headers(user), timeout=180)
    return r


def _assert_only_this_document(ctx, res: dict, case: str, doc_id: str) -> None:
    assert res["citations"], res["answer"]
    for c in res["citations"]:
        assert c["source_type"] == "document" and c["source_id"] == doc_id, f"cited another record: {c['source_type']} {c['source_label']}"
    rep = helpers.check_citations(res, ctx.sources[case], [v for k, v in ctx.sources.items() if k != case])
    assert rep.ok, rep.problems


ANSWERABLE = [
    ("patil", "Sale_Deed_2015.pdf", "What is the registration number of the sale deed?", ["HVL4/2015/8842"]),
    ("patil", "Sale_Deed_2015.pdf", "How much consideration was paid?", ["48,00,000"]),
    ("patil", "Kothrud_FIR_234_2021.pdf", "Which police station registered the FIR?", ["Kothrud"]),
    ("reddy", "Registered_Lease_Agreement_2020.pdf", "What is the monthly rent?", ["50,000"]),
    ("reddy", "Registered_Lease_Agreement_2020.pdf", "Does the lease prohibit subletting?", ["sublease"]),
    ("joshi", "Revenue_Panchnama_Jan2023.pdf", "Who were the witnesses?", ["Gaikwad"]),
    ("joshi", "Sale_Deed_2018_Nashik.pdf", "What is the registration number?", ["NSK2/2018/3321"]),
    ("mehta", "Reply_to_Notice_28Oct2026.pdf", "What is the gross monthly salary?", ["85,000"]),
    ("mehta", "Marriage_Certificate_2018.pdf", "What is the certificate number?", ["MUM/MC/2018/04471"]),
]


@pytest.mark.parametrize("case,filename,question,needles", ANSWERABLE)
async def test_answer_cites_only_the_chosen_document(ctx, case, filename, question, needles):
    doc_id = await _doc_id(ctx, case, filename)
    r = await ask_doc(ctx, case, doc_id, question)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["found_in_records"] is True, res["answer"]
    ok, missing = helpers.satisfied(res["answer"] + " " + " ".join(c["quote"] for c in res["citations"]), needles, {})
    assert ok, f"missing {missing}: {res['answer']}"
    _assert_only_this_document(ctx, res, case, doc_id)
    assert res["scope"] == {"type": "document", "document_id": doc_id, "label": filename}


async def test_case_wide_answers_say_so_in_the_scope(ctx):
    res, _ = await ctx.ask("reddy", "What is the monthly rent?")
    assert res["scope"] == {"type": "case", "document_id": None, "label": None}


async def test_follow_up_suggestions_stay_inside_the_document(ctx):
    doc_id = await _doc_id(ctx, "joshi", "Revenue_Panchnama_Jan2023.pdf")
    res = (await ask_doc(ctx, "joshi", doc_id, "Who prepared the panchnama?")).json()
    assert res["found_in_records"], res["answer"]
    for f in res["follow_ups"]:
        assert "hearing" not in f.lower() and "judge" not in f.lower() and "task" not in f.lower(), f


# ───────────────────────── not found inside a document ─────────────────────────

# (case, document asked, question the OTHER document of the same case answers)
OTHER_DOCUMENT_ONLY = [
    ("patil", "Sale_Deed_2015.pdf", "What is the FIR number and which police station registered it?"),
    ("patil", "Kothrud_FIR_234_2021.pdf", "What is the sale deed registration number?"),
    ("joshi", "Sale_Deed_2018_Nashik.pdf", "Who were the witnesses to the panchnama?"),
    ("joshi", "Revenue_Panchnama_Jan2023.pdf", "What is the sale deed registration number?"),
    ("mehta", "Marriage_Certificate_2018.pdf", "What is the husband's gross monthly salary?"),
    ("mehta", "Reply_to_Notice_28Oct2026.pdf", "What is the marriage certificate number?"),
]


@pytest.mark.parametrize("case,filename,question", OTHER_DOCUMENT_ONLY)
async def test_question_answered_only_by_another_document_is_not_found(ctx, case, filename, question):
    if ctx.mode == "demo":  # sanity: the case as a whole CAN answer it (deterministic here; on device some phrasings are held-out misses)
        whole, _ = await ctx.ask(case, question)
        assert whole["found_in_records"], f"the case-wide search should answer this: {whole['answer']}"
    doc_id = await _doc_id(ctx, case, filename)
    res = (await ask_doc(ctx, case, doc_id, question)).json()
    assert res["found_in_records"] is False, res["answer"]
    assert res["answer"] == NOT_FOUND_DOC
    assert res["citations"] == [] and res["outcome"] == "not_found"
    assert res["scope"]["document_id"] == doc_id


@pytest.mark.parametrize("case,filename,question", [
    ("patil", "Sale_Deed_2015.pdf", "When is the next hearing?"),
    ("reddy", "Registered_Lease_Agreement_2020.pdf", "Who is the judge?"),
    ("mehta", "Reply_to_Notice_28Oct2026.pdf", "What did the client say in the first consultation?"),
])
async def test_case_records_other_than_documents_are_out_of_scope(ctx, case, filename, question):
    """Hearings, the Case details record, transcripts and tasks are not part of a document."""
    doc_id = await _doc_id(ctx, case, filename)
    res = (await ask_doc(ctx, case, doc_id, question)).json()
    assert res["found_in_records"] is False and res["answer"] == NOT_FOUND_DOC and res["citations"] == []


@pytest.mark.parametrize("lang,expected", [
    ("hi", "इस दस्तावेज़ में नहीं मिला।"), ("mr", "या दस्तऐवजात आढळले नाही."), ("te", "ఈ పత్రంలో కనుగొనబడలేదు."), ("ta", "இந்த ஆவணத்தில் கிடைக்கவில்லை."),
])
async def test_not_found_in_document_is_localised(ctx, lang, expected):
    doc_id = await _doc_id(ctx, "patil", "Sale_Deed_2015.pdf")
    res = (await ask_doc(ctx, "patil", doc_id, "What is the FIR number?", language=lang)).json()
    assert res["found_in_records"] is False and res["answer"] == expected and res["answer_language"] == lang


async def test_not_found_in_the_language_of_the_question(ctx):
    doc_id = await _doc_id(ctx, "patil", "Sale_Deed_2015.pdf")
    res = (await ask_doc(ctx, "patil", doc_id, "एफआईआर नंबर क्या है?")).json()
    assert res["found_in_records"] is False and res["answer"] == "इस दस्तावेज़ में नहीं मिला।"


async def test_unrelated_question_is_not_found_in_document(ctx):
    doc_id = await _doc_id(ctx, "reddy", "Registered_Lease_Agreement_2020.pdf")
    res = (await ask_doc(ctx, "reddy", doc_id, "What is the husband's PAN number?")).json()
    assert res["found_in_records"] is False and res["answer"] == NOT_FOUND_DOC


# ───────────────────────── access ─────────────────────────

CASE_PAIRS = [("patil", "reddy", "Registered_Lease_Agreement_2020.pdf"), ("reddy", "joshi", "Sale_Deed_2018_Nashik.pdf"),
              ("joshi", "mehta", "Reply_to_Notice_28Oct2026.pdf"), ("mehta", "patil", "Sale_Deed_2015.pdf")]


@pytest.mark.parametrize("case,other,filename", CASE_PAIRS)
async def test_another_cases_document_is_404_and_never_searched(ctx, case, other, filename):
    foreign = await _doc_id(ctx, other, filename)
    r = await ask_doc(ctx, case, foreign, "What is the registration number?")
    assert r.status_code == 404, r.text
    assert filename not in r.text and "answer" not in r.json()


async def test_missing_document_is_404(ctx):
    r = await ask_doc(ctx, "patil", str(uuid.uuid4()), "What is the registration number?")
    assert r.status_code == 404


async def test_malformed_document_id_is_rejected(ctx):
    r = await ask_doc(ctx, "patil", "not-a-uuid", "What is the registration number?")
    assert r.status_code == 422


async def test_document_of_a_case_the_user_is_not_on_is_refused(ctx):
    """The case check comes first: no case access, no answer (and no hint whether the document exists)."""
    r = await ctx.client.post(f"/api/cases/{uuid.uuid4()}/qa", json={"question": "rent?", "document_id": str(uuid.uuid4())}, headers=ctx.headers())
    assert r.status_code == 404


@pytest.mark.parametrize("user", ["verma", "nair"])
async def test_junior_and_clerk_can_ask_a_document(ctx, user):
    doc_id = await _doc_id(ctx, "patil", "Kothrud_FIR_234_2021.pdf")
    r = await ask_doc(ctx, "patil", doc_id, "Which police station registered the FIR?", user=user)
    assert r.status_code in (200, 403), r.text
    if r.status_code == 200:
        _assert_only_this_document(ctx, r.json(), "patil", doc_id)


async def test_document_question_without_document_id_is_unchanged(ctx):
    r = await ctx.client.post(f"/api/cases/{ctx.case_ids['patil']}/qa", json={"question": "Which police station registered the FIR?"}, headers=ctx.headers())
    assert r.status_code == 200
    assert r.json()["found_in_records"] and r.json()["scope"]["document_id"] is None


# ───────────────────────── the search itself ─────────────────────────

async def test_search_with_a_document_only_returns_its_passages(ctx):
    from database import async_session_factory
    from services import retrieval

    sale = uuid.UUID(await _doc_id(ctx, "patil", "Sale_Deed_2015.pdf"))
    async with async_session_factory() as s:
        # the words of the question are all in the FIR and the transcripts, none in the sale deed
        res = await retrieval.search(s, ctx.case_ids["patil"], "FIR 234/2021 Kothrud police station encroachment boundary wall", document_id=sale)
        assert all(c.source_id == sale and c.source_type == "document" for c in res.candidates), [(c.source_type, c.source_label) for c in res.candidates]
        whole = await retrieval.search(s, ctx.case_ids["patil"], "FIR 234/2021 Kothrud police station encroachment boundary wall")
        assert any(c.source_id != sale for c in whole.candidates)


async def test_vector_lane_is_filtered_by_document(ctx):
    from database import async_session_factory
    from services import ai_gateway as gateway
    from services import retrieval

    sale = uuid.UUID(await _doc_id(ctx, "patil", "Sale_Deed_2015.pdf"))
    async with async_session_factory() as s:
        await retrieval.sync_case(s, ctx.case_ids["patil"], embed=True)
        qvec, _ = await gateway.embed_query("boundary wall demolished")
        scoped = await retrieval._vector_lane(s, ctx.case_ids["patil"], "senior_advocate", qvec, document_id=sale)
        whole = await retrieval._vector_lane(s, ctx.case_ids["patil"], "senior_advocate", qvec)
        if not whole:
            pytest.skip("no vectors stored for this engine")
        corpus = await retrieval._load_corpus(s, ctx.case_ids["patil"], "senior_advocate", sale)
        assert set(scoped) <= {p.id for p in corpus.passages}
        assert len(whole) > len(scoped)


async def test_scoped_corpus_is_refreshed_when_the_document_changes(ctx):
    """A re-uploaded or corrected document is searched with its new text, not a cached copy of the old one."""
    from database import async_session_factory
    from models import Document
    from services import retrieval

    doc_id = uuid.UUID(await _doc_id(ctx, "reddy", "Registered_Lease_Agreement_2020.pdf"))
    case_id = ctx.case_ids["reddy"]
    async with async_session_factory() as s:
        before = await retrieval._load_corpus(s, case_id, "senior_advocate", doc_id)
        doc = (await s.execute(select(Document).where(Document.id == doc_id))).scalar_one()
        original = doc.extracted_text
        try:
            doc.extracted_text = original + "\nSecurity deposit: INR 3,00,000 refundable on vacating."
            await s.commit()
            await retrieval.sync_case(s, case_id, embed=False)
            after = await retrieval._load_corpus(s, case_id, "senior_advocate", doc_id)
            assert any("3,00,000" in p.text for p in after.passages) and not any("3,00,000" in p.text for p in before.passages)
        finally:
            doc.extracted_text = original
            await s.commit()
            await retrieval.sync_case(s, case_id, embed=False)


# ───────────────────────── on this computer ─────────────────────────

@pytest.mark.local_only
async def test_on_device_document_answers_and_refusals(ctx):
    doc_id = await _doc_id(ctx, "joshi", "Revenue_Panchnama_Jan2023.pdf")
    res = (await ask_doc(ctx, "joshi", doc_id, "How big is the tin shed and who built it?")).json()
    assert res["found_in_records"], res["answer"]
    _assert_only_this_document(ctx, res, "joshi", doc_id)
    assert "300" in res["answer"] or any("300" in c["quote"] for c in res["citations"])
    res = (await ask_doc(ctx, "joshi", doc_id, "What is the sale deed registration number?")).json()
    assert res["found_in_records"] is False and res["answer"] == NOT_FOUND_DOC
