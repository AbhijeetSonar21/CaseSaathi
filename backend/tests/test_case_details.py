"""Case details (number, title, parties, court, judge, case type, client, status, next hearing) are a citable source.

Reported from the browser: "Who is the judge and what did the client say about the boundary wall?" came back with "the
evidence does not contain the judge", although the case record has it. The Case details record must be in the evidence of
every question that asks about the case itself, without relying on embeddings or word overlap.
"""

from __future__ import annotations

import re

import pytest

from services import case_details as cd
from tests import helpers

pytestmark = pytest.mark.new_api


@pytest.mark.parametrize("question,fields", [
    ("Who is the judge?", {"judge"}),
    ("Who is the presiding judge in this matter?", {"judge"}),
    ("What is the judge's name?", {"judge"}),
    ("Which court is this case in?", {"court"}),
    ("What is the name of the court?", {"court"}),
    ("What is the case number?", {"case_number"}),
    ("What is the suit number?", {"case_number"}),
    ("When is the next date?", {"next_hearing"}),
    ("What is the next hearing date?", {"next_hearing"}),
    ("When is the next hearing?", {"next_hearing"}),
    ("What is the purpose of the next hearing?", {"hearing_purpose"}),
    ("Who is the opposing party?", {"parties"}),
    ("Who is the defendant in this matter?", {"parties"}),
    ("What is the client's name?", {"client"}),
    ("Which language does the client speak?", {"client_language"}),
    ("What type of case is this?", {"case_type"}),
    ("What is the status of the case?", {"status"}),
    # not about the record itself
    ("What did the court direct at the last hearing?", set()),
    ("What did the judge say about the stay?", set()),
    ("What did the senior advocate instruct for the next date?", set()),
    ("What should be ready for the next hearing?", set()),
    ("What is the FIR number?", set()),
    ("What did the client say about the boundary wall?", set()),
    ("What court fee was paid?", set()),
])
def test_the_fields_a_question_asks_for(question, fields):
    assert cd.asked_fields(question) == fields


@pytest.mark.parametrize("question,field", [
    ("न्यायाधीश कौन हैं?", "judge"),
    ("अगली तारीख कब है?", "next_hearing"),
    ("विरोधी पक्ष कौन है?", "parties"),
    ("केस नंबर क्या है?", "case_number"),
    ("अगली सुनवाई का उद्देश्य क्या है?", "hearing_purpose"),
    ("न्यायाधीश कोण आहेत?", "judge"),
    ("తదుపరి విచారణ ఎప్పుడు?", "next_hearing"),
    ("ఏ కోర్టులో కేసు ఉంది?", "court"),
    ("ప్రతివాది ఎవరు?", "parties"),
])
def test_the_same_questions_in_hindi_marathi_and_telugu(question, field):
    from services import query_lexicon as lex

    assert field in cd.asked_fields(lex.to_english_keywords(question), question)


async def test_every_case_record_carries_its_details(ctx):
    from database import async_session_factory
    from services import retrieval

    async with async_session_factory() as session:
        for key, cid in ctx.case_ids.items():
            specs = await retrieval.build_passages(session, cid)
            body = next(sp.text for sp in specs if sp.source_type == "case")
            for label in ("Case number", "Case title", "Court", "Judge", "Case type", "Client", "Client language", "Case status", "Next hearing date"):
                assert re.search(rf"^{label}: \S", body, re.M), (key, label, body)
            assert re.search(r"^Parties: .+ vs\.? .+$", body, re.M), (key, body)


async def test_the_case_details_are_in_the_evidence_of_a_compound_question(ctx, scripted):
    """The reported question: the judge part must have the Case details record in front of the answer model."""

    def script(ev):
        case = next(e for e, label in ev.items() if label.startswith("Case details"))
        wall = next(e for e, label in ev.items() if "Session #1" in label or "Verified fact" in label)
        return {"found": True, "answer": f"The judge is Hon'ble Judge S.M. Kulkarni [{case}]. The client said Deshmukh broke the boundary wall [{wall}].",
                "quotes": [], "follow_ups": []}

    model = scripted(script)
    res, _ = await ctx.ask("patil", "Who is the judge and what did the client say about the boundary wall?")
    assert model.prompts, "the answer model was not called"
    assert "[E" in model.prompts[0] and re.search(r"^\[E\d+\] Case details", model.prompts[0], re.M), model.prompts[0][:600]
    assert "Judge: Hon'ble Judge S.M. Kulkarni" in model.prompts[0]
    assert res["found_in_records"]
    labels = {c["source_label"] for c in res["citations"]}
    assert "Case details" in labels and len(res["citations"]) >= 2, res["citations"]


@pytest.mark.parametrize("question", [
    "Who is the judge?", "Which court is this case in?", "What is the case number?", "Who is the opposing party?",
    "When is the next date?", "What is the purpose of the next hearing?",
])
@pytest.mark.parametrize("case_key", ["patil", "reddy", "joshi", "mehta"])
async def test_case_detail_questions_never_surface_another_cases_details(ctx, case_key, question):
    res, _ = await ctx.ask(case_key, question)
    assert res["found_in_records"], (case_key, question, res["answer"])
    text = res["answer"] + " " + " ".join((c.get("quote") or "") for c in res["citations"])
    leaks = helpers.leaked_tokens(case_key, text, __import__("tests.gold", fromlist=["DISTINCT_TOKENS"]).DISTINCT_TOKENS)
    assert not leaks, leaks
    assert all(c["source_label"] in ("Case details",) or c["source_type"] in ("fact", "hearing", "timeline", "task", "summary", "handover") for c in res["citations"])


async def test_a_detail_the_case_does_not_hold_stays_not_found(ctx):
    res, _ = await ctx.ask("patil", "What is the judge's date of birth?")
    assert res["found_in_records"] is False and res["answer"] == helpers.NOT_FOUND
