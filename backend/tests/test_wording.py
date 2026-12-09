"""The advocate reads "the case records", never the machinery behind them.

No "the provided evidence", "the context", "the passages", "the documents provided" ... in English, Hindi, Marathi, Telugu
or Tamil answers: the answer prompt says so, and a deterministic filter enforces it on whatever the model wrote.
"""

from __future__ import annotations

import re

import pytest

from services import grounding

pytestmark = pytest.mark.new_api

BANNED = [
    "The provided evidence does not contain information regarding the identity of the judge.",
    "Based on the provided context, the next hearing is in December.",
    "The documents provided do not mention the amount.",
    "The passages do not say who the judge is.",
    "The evidence does not mention a passport number.",
    "According to the given information the lease started in 2020.",
    "These excerpts show nothing about rent.",
    "प्रदान किए गए साक्ष्य में न्यायाधीश का उल्लेख नहीं है।",
    "दिए गए संदर्भ में किराये की जानकारी नहीं है।",
    "उपलब्ध कराए गए दस्तावेज़ों में कुछ नहीं मिला।",
    "दिलेल्या पुराव्यात न्यायाधीशाचा उल्लेख नाही.",
    "पुरवलेल्या कागदपत्रांमध्ये भाड्याची माहिती नाही.",
    "అందించిన సాక్ష్యంలో న్యాయమూర్తి ప్రస్తావన లేదు.",
    "ఇచ్చిన పత్రాలలో అద్దె వివరాలు లేవు.",
    "வழங்கப்பட்ட ஆதாரங்களில் நீதிபதி பற்றிய தகவல் இல்லை.",
]

LEGIT = [
    "The documents provided by the client include a sale deed.",
    "In the context of the dispute, the survey number matters.",
    "The evidence filed by the defendant was a rent receipt.",
]


@pytest.mark.parametrize("text", BANNED)
def test_the_filter_removes_every_banned_phrase(text):
    assert grounding.find_banned_wording(text), "the sample should be recognised as banned"
    cleaned = grounding.clean_wording(text)
    assert not grounding.find_banned_wording(cleaned), cleaned
    assert any(w in cleaned for w in ("case records", "केस रिकॉर्ड", "केस नोंदी", "కేసు రికార్డుల", "வழக்குப் பதிவுகள்", "வழக்குப் பதிவுகளில்")), cleaned


def test_the_verb_agrees_with_the_replacement():
    assert grounding.clean_wording("The provided evidence does not contain the judge.") == "The case records do not contain the judge."
    assert grounding.clean_wording("The evidence is silent on rent.") == "The case records are silent on rent."


@pytest.mark.parametrize("text", LEGIT)
def test_ordinary_legal_wording_is_left_alone(text):
    assert grounding.clean_wording(text) == text


@pytest.mark.parametrize("question,answer,expect", [
    ("When is the next date?", "According to the provided evidence, the next hearing date is on record [{c}]. The evidence does not mention the surveyor [{c}].", "case records"),
    ("अगली तारीख कब है?", "प्रदान किए गए साक्ष्य के अनुसार अगली सुनवाई की तारीख दर्ज है [{c}]।", "केस रिकॉर्ड"),
    ("सुनावणीची पुढील तारीख कोणती?", "दिलेल्या पुराव्यात पुढील सुनावणीची तारीख नोंदलेली आहे [{c}].", "केस नोंदी"),
    ("తదుపరి విచారణ ఎప్పుడు?", "అందించిన సాక్ష్యంలో తదుపరి విచారణ తేదీ నమోదు చేయబడింది [{c}].", "కేసు రికార్డుల"),
])
async def test_answers_never_say_the_provided_evidence(ctx, scripted, question, answer, expect):
    def script(ev):
        case = next(e for e, label in ev.items() if label.startswith("Case details"))
        return {"found": True, "answer": answer.format(c=case), "quotes": [], "follow_ups": ["What does the provided context say about the judge?"]}

    scripted(script)
    res, _ = await ctx.ask("patil", question)
    assert res["found_in_records"], res["answer"]
    assert not grounding.find_banned_wording(res["answer"]), res["answer"]
    assert not any(grounding.find_banned_wording(f) for f in res["follow_ups"]), res["follow_ups"]
    assert expect in res["answer"], res["answer"]


async def test_a_partly_answered_question_answers_the_found_part_and_says_what_is_missing(ctx, scripted):
    def script(ev):
        case = next(e for e, label in ev.items() if label.startswith("Case details"))
        return {"found": True, "answer": f"The judge is Hon'ble Judge S.M. Kulkarni [{case}]. The provided evidence does not mention a surveyor.", "quotes": [], "follow_ups": []}

    scripted(script)
    res, _ = await ctx.ask("patil", "Who is the judge and who is the surveyor?")
    assert res["found_in_records"] and "Kulkarni" in res["answer"] and res["citations"]
    assert "case records do not mention a surveyor" in res["answer"], res["answer"]
