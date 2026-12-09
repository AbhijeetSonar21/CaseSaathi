"""
Selection editing (POST /api/ai/rewrite), voice forms (POST /api/voice/fill) and the extended voice command.
In-process, throwaway database. The Demo Mode engines are deterministic; the live tests check the same promises
against the real service.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from services import dates as D
from tests import helpers
from tests.gold import DISTINCT_TOKENS

pytestmark = pytest.mark.usefixtures("leave_the_seed_as_found")


async def _post(ctx, path, user="sharma", **kw):
    return await ctx.client.post(path, headers=ctx.headers(user), timeout=180, **kw)


async def _rewrite(ctx, text, action="rephrase", **kw):
    return await _post(ctx, "/api/ai/rewrite", json={"text": text, "action": action, **kw})


# ───────────────────────────── rewrite ─────────────────────────────


async def test_every_quick_change_returns_the_same_shape(ctx):
    text = "The tenant hasn't paid rent since 2024 and we will file the suit very soon, in order to recover 9,00,000 rupees."
    for action in ("rephrase", "formal", "simpler", "shorter", "longer", "fix_grammar"):
        r = await _rewrite(ctx, text, action)
        assert r.status_code == 200, (action, r.text)
        body = r.json()
        assert body["replacement"].strip() and body["language"] == "en" and body["ai_label"]
        assert set(body) <= {"replacement", "language", "notes", "warnings", "preview", "ai_label"}
        assert "9,00,000" in body["replacement"] or "900000" in body["replacement"], (action, body)  # the figure is kept


async def test_a_change_to_a_date_or_number_is_flagged(ctx):
    r = await _rewrite(ctx, "The next hearing is on 14 May 2027 and the fee is 50,000 rupees.", "custom", instruction="change 14 May 2027 to 15 May 2027")
    body = r.json()
    assert "15 May 2027" in body["replacement"] and "50,000" in body["replacement"]
    assert any("date" in w.lower() and "14 May" in w and "15 May" in w for w in body["warnings"]), body

    r = await _rewrite(ctx, "The fee is 50,000 rupees.", "custom", instruction="change 50,000 to 60,000")
    assert any("number" in w.lower() and "50,000" in w and "60,000" in w for w in r.json()["warnings"])

    r = await _rewrite(ctx, "Case RCS/2026/412 is listed tomorrow.", "custom", instruction="change RCS/2026/412 to RCS/2026/999")
    assert any("case number" in w.lower() for w in r.json()["warnings"])


async def test_a_plain_rewrite_has_no_warnings_when_the_facts_are_unchanged(ctx):
    r = await _rewrite(ctx, "Kindly note that FIR 234/2021 was filed on 3 March 2022.", "shorter")
    body = r.json()
    assert "234/2021" in body["replacement"] and "3 March 2022" in body["replacement"]
    assert not body.get("warnings")


async def test_spoken_replacement_text_is_used_as_written(ctx):
    r = await _rewrite(ctx, "Old wording of this paragraph.", "custom", instruction="replace with: The client will attend in person on Monday.")
    body = r.json()
    assert body["replacement"] == "The client will attend in person on Monday."
    assert any("your words" in n.lower() for n in body["notes"])


@pytest.mark.demo_only
async def test_translating_your_own_text_in_demo_mode_never_offers_a_preview_as_a_replacement(ctx):
    text = "A sentence nobody prepared a translation for in advance."
    r = await _rewrite(ctx, text, "translate", target_language="hi")
    body = r.json()
    assert body["preview"] is True and body["replacement"] == text  # unchanged: Accept would change nothing
    assert "translation preview" not in body["replacement"].lower()
    assert any("live service" in n for n in body["notes"])


@pytest.mark.demo_only
async def test_a_prepared_text_translates_in_demo_mode(ctx):
    from services import translation as T
    import json

    entries = json.loads(T.FIXTURE_PATH.read_text(encoding="utf-8"))["entries"]
    e = next(x for x in entries.values() if x.get("src") == "en" and "te" in x["t"] and 30 < len(x["text"]) < 250)
    r = await _rewrite(ctx, e["text"], "translate", target_language="te")
    body = r.json()
    assert body["replacement"] == e["t"]["te"] and body["language"] == "te" and not body.get("preview")


async def test_rewrite_errors_are_plain_language(ctx):
    r = await _post(ctx, "/api/ai/rewrite", json={"text": "x", "action": "explode"})
    assert r.status_code == 400 and r.json()["detail"] == "Choose one of the quick changes, or type what you want changed."
    r = await _post(ctx, "/api/ai/rewrite", json={"text": "   ", "action": "rephrase"})
    assert r.status_code == 400 and r.json()["detail"] == "Select some text first."
    r = await _post(ctx, "/api/ai/rewrite", json={"text": "Some text.", "action": "custom"})
    assert r.status_code == 400 and r.json()["detail"] == "Type or say what you want changed."
    r = await _post(ctx, "/api/ai/rewrite", json={"text": "x" * 13000, "action": "rephrase"})
    assert r.status_code == 413 and "too long" in r.json()["detail"]
    r = await _post(ctx, "/api/ai/rewrite", json={"text": "Some text.", "action": "translate", "target_language": "klingon"})
    assert r.status_code == 400 and r.json()["detail"] == "That language isn't supported yet."


async def test_rewrite_sees_only_the_selection_so_it_cannot_bring_in_another_case(ctx):
    text = "The tenant has not paid the rent."
    for key in ("patil", "reddy", "joshi", "mehta"):
        r = await _rewrite(ctx, text, "formal", case_id=str(ctx.case_ids[key]))
        assert r.status_code == 200
        blob = helpers.norm(r.json()["replacement"])
        assert not [t for toks in DISTINCT_TOKENS.values() for t in toks if t in blob]


async def test_rewrite_checks_access_to_the_case(ctx):
    import uuid

    r = await _rewrite(ctx, "Some text.", "formal", case_id=str(uuid.uuid4()))
    assert r.status_code == 404


# ───────────────── the suggestion is a drop-in for exactly the selected span ─────────────────

_BEFORE = "The court directed that the tenant "
_AFTER = " the rent for three months, as agreed in the lease."


@pytest.mark.parametrize(
    "action,text,before,after,expected",
    [
        ("fix_grammar", "has not paid teh rent", _BEFORE, " for three months.", "has not paid the rent"),
        ("formal", "hasn't paid", _BEFORE, _AFTER, "has not paid"),
        ("shorter", "has really not paid", _BEFORE, _AFTER, "has not paid"),
        ("simpler", "prior to the hearing", "He must pay ", " starts, or the stay will be lifted.", "before the hearing"),
        ("rephrase", "directed him to", "On 3 March the court ", " pay the rent by 15 May.", "ordered him to"),
    ],
)
@pytest.mark.demo_only
async def test_a_mid_sentence_selection_comes_back_as_a_fragment(ctx, action, text, before, after, expected):
    r = await _rewrite(ctx, text, action, before=before, after=after)
    assert r.status_code == 200, r.text
    rep = r.json()["replacement"]
    assert rep == expected, (action, rep)  # lowercase start, no added full stop, nothing from around it
    assert not r.json().get("warnings")


@pytest.mark.demo_only
async def test_a_selection_that_starts_a_sentence_keeps_its_capital_and_its_full_stop_when_it_ends_one(ctx):
    # starts a sentence, stops mid-sentence: capital stays, no full stop is added
    r = await _rewrite(ctx, "The tenant hasn't paid", "formal", before="Facts. ", after=" for three months.")
    assert r.json()["replacement"] == "The tenant has not paid"
    # a whole sentence at the end of the document: full stop kept
    r = await _rewrite(ctx, "The tenant hasn't paid.", "formal", before="Facts. ", after="")
    assert r.json()["replacement"] == "The tenant has not paid."
    # a whole sentence followed by a new paragraph: full stop kept
    r = await _rewrite(ctx, "The tenant hasn't paid.", "formal", before="Facts. ", after="\nNext paragraph begins here.")
    assert r.json()["replacement"] == "The tenant has not paid."
    # no context at all (old callers): unchanged behaviour, a sentence gets its full stop
    r = await _rewrite(ctx, "the tenant hasn't paid", "fix_grammar")
    assert r.json()["replacement"].endswith(".")


@pytest.mark.demo_only
async def test_the_suggestion_keeps_the_spaces_and_line_breaks_of_the_selection(ctx):
    r = await _rewrite(ctx, " hasn't paid ", "formal", before="The tenant", after="the rent.")
    assert r.json()["replacement"] == " has not paid "
    r = await _rewrite(ctx, "The tenant hasn't paid.\n", "formal", before="", after="Next line.")
    rep = r.json()["replacement"]
    assert rep == "The tenant has not paid.\n"


def test_a_name_keeps_its_capital_but_a_plain_word_does_not():
    from services.rewrite import _fit_to_span

    ctx_before = "The notice was served on Mr. Deshmukh, the tenant, and "
    assert _fit_to_span("Deshmukh", "the tenant", ctx_before, " in person.") == "Deshmukh"
    assert _fit_to_span("The tenant", "the tenant", "He said that ", " in person.") == "the tenant"
    assert _fit_to_span("I am", "i am", "Then ", " sure.") == "I am"
    assert _fit_to_span("RCS/2026/412", "case no", "See ", " for more.") == "RCS/2026/412"
    # a lowercase reply at the start of a sentence gets its capital
    assert _fit_to_span("the tenant has paid.", "The tenant paid.", "Facts. ", "") == "The tenant has paid."
    # an abbreviation keeps its dot
    assert _fit_to_span("sec. 12 of the act, etc.", "section 12", "see ", " and the rules") == "sec. 12 of the act, etc."


def test_words_repeated_from_around_the_selection_are_cut_off():
    from services.rewrite import _echoed_chunks, _trim_echo

    before, text, after = _BEFORE, "has not paid", _AFTER
    whole = "The court directed that the tenant has not paid the rent for three months"
    cut, changed = _trim_echo(whole, text, before, after)
    assert changed and cut == "has not paid"
    # only one side repeated
    assert _trim_echo("the tenant has not paid", text, before, after) == ("has not paid", True)
    assert _trim_echo("has not paid the rent for three months", text, before, after) == ("has not paid", True)
    # a single repeated word at the seam is cut too (it would print twice)
    assert _trim_echo("tenant has not paid", text, before, after) == ("has not paid", True)
    # nothing repeated: untouched
    assert _trim_echo("has failed to pay", text, before, after) == ("has failed to pay", False)
    # what the selection itself already repeated is not cut
    assert _trim_echo("the tenant has", "the tenant has", "He said the tenant ", " paid") == ("the tenant has", False)
    # a reply made only of repeated words keeps one word rather than becoming empty
    out, _ = _trim_echo("the tenant", "x", "the court said that the tenant", "")
    assert out.strip()
    # a chunk in the middle is reported, not silently cut
    assert _echoed_chunks("has not paid, so the court directed that the tenant", text, before, after)
    assert not _echoed_chunks("has failed to pay", text, before, after)


def test_cutting_repeated_words_works_in_indian_scripts():
    from services.rewrite import _echoed_chunks, _trim_echo

    before, text, after = "न्यायालयाने आदेश दिला की ", "भाडेकरूने भाडे दिले नाही", " तीन महिन्यांचे भाडे."
    whole = "न्यायालयाने आदेश दिला की भाडेकरूने भाडे दिले नाही तीन महिन्यांचे भाडे."
    assert _trim_echo(whole, text, before, after)[0] == "भाडेकरूने भाडे दिले नाही"
    assert not _echoed_chunks("కిరాయిదారు కిరాయి చెల్లించలేదు", "కిరాయి చెల్లించలేదు", "కోర్టు ఆదేశించింది ", " మూడు నెలల కిరాయి")
    assert _echoed_chunks("కోర్టు ఆదేశించింది కిరాయిదారు కిరాయి చెల్లించలేదు", "చెల్లించలేదు", "కోర్టు ఆదేశించింది కిరాయిదారు కిరాయి ", " మూడు నెలల కిరాయి")


# A stand-in writer, so the live path and its checks run with no key and no cost.


class _Writer:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def __call__(self, purpose, *, prompt, schema, **kw):
        from services.ai_gateway import LLMResult
        from services.rewrite import _RewriteOut

        self.prompts.append(prompt)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]  # the last reply repeats
        if reply is None:
            return LLMResult(ok=False, error="boom")
        return LLMResult(ok=True, data=_RewriteOut(replacement=reply), model="stub")


@pytest.fixture
def writer(monkeypatch):
    from services import rewrite as R

    def install(*replies):
        w = _Writer(*replies)
        monkeypatch.setattr(R, "ai_live", lambda: True)
        monkeypatch.setattr(R, "generate_json", w)
        return w

    return install


async def test_a_whole_sentence_from_the_writer_is_cut_down_to_the_selected_words(ctx, writer):
    w = writer("The court directed that the tenant has not paid the rent for three months.")
    r = await _rewrite(ctx, "has not paid", "formal", before=_BEFORE, after=_AFTER)
    body = r.json()
    assert r.status_code == 200 and body["replacement"] == "has not paid", body
    assert not body.get("warnings")
    assert len(w.prompts) == 1  # cutting the echo is enough; no second call


async def test_the_prompt_tells_the_writer_it_is_a_drop_in_for_exactly_the_selection(ctx, writer):
    w = writer("has not paid")
    await _rewrite(ctx, "hasn't paid", "formal", before=_BEFORE, after=_AFTER)
    p = w.prompts[0]
    assert "starts in the middle of a sentence" in p and "do not add a full stop" in p
    assert "do not repeat it" in p and "your reply replaces exactly" in p
    from services.rewrite import _SYSTEM

    assert "drop-in" in _SYSTEM and "NEVER repeat" in _SYSTEM and "lowercase" in _SYSTEM
    # a selection that starts a sentence is not told to start in lowercase
    w2 = writer("The tenant has not paid")
    await _rewrite(ctx, "The tenant hasn't paid", "formal", before="Facts. ", after=" for three months.")
    assert "starts in the middle of a sentence" not in w2.prompts[0] and "do not add a full stop" in w2.prompts[0]


async def test_a_chunk_of_the_surrounding_text_inside_the_reply_gets_one_stricter_retry(ctx, writer):
    w = writer("has not paid, so the court directed that the tenant", "has not paid")
    r = await _rewrite(ctx, "hasn't paid", "formal", before=_BEFORE, after=_AFTER)
    body = r.json()
    assert body["replacement"] == "has not paid" and not body.get("warnings"), body
    assert len(w.prompts) == 2 and "CORRECTION" in w.prompts[1] and "CORRECTION" not in w.prompts[0]


async def test_a_reply_that_still_repeats_the_surroundings_is_kept_with_a_warning(ctx, writer):
    bad = "has not paid, so the court directed that the tenant"
    w = writer(bad, bad)
    r = await _rewrite(ctx, "hasn't paid", "formal", before=_BEFORE, after=_AFTER)
    body = r.json()
    assert r.status_code == 200 and len(w.prompts) == 2  # never a third call
    assert any("repeats some words" in x for x in body["warnings"]), body


async def test_if_the_retry_fails_the_first_answer_is_kept_with_a_warning(ctx, writer):
    w = writer("has not paid, so the court directed that the tenant", None)
    r = await _rewrite(ctx, "hasn't paid", "formal", before=_BEFORE, after=_AFTER)
    body = r.json()
    assert r.status_code == 200 and "has not paid" in body["replacement"], body
    assert any("repeats some words" in x for x in body["warnings"])


async def test_a_reply_far_longer_than_the_selection_is_retried(ctx, writer):
    long = "has not paid the monthly amount that was due, and the landlord has therefore asked the court for relief in full"
    w = writer(long, "has not paid")
    r = await _rewrite(ctx, "hasn't paid", "rephrase", before=_BEFORE, after=_AFTER)
    assert r.json()["replacement"] == "has not paid" and len(w.prompts) == 2
    # asking for longer text is not "far longer than asked"
    w = writer(long)
    r = await _rewrite(ctx, "hasn't paid", "longer", before=_BEFORE, after=_AFTER)
    assert len(w.prompts) == 1 and not r.json().get("warnings")


async def test_a_live_reply_is_fitted_to_the_selection_edges(ctx, writer):
    writer("Has not paid.")
    r = await _rewrite(ctx, "hasn't paid", "formal", before=_BEFORE, after=_AFTER)
    assert r.json()["replacement"] == "has not paid"
    writer("The tenant has not paid.")
    r = await _rewrite(ctx, " The tenant hasn't paid. ", "formal", before="", after="")
    assert r.json()["replacement"] == " The tenant has not paid. "


async def test_spoken_replacement_text_is_never_trimmed_or_refitted(ctx, writer):
    w = writer("never used")
    r = await _rewrite(ctx, "has not paid", "custom", instruction="replace with: The tenant", before="The court said that ", after=" the rent.")
    assert r.json()["replacement"] == "The tenant" and not w.prompts


@pytest.mark.live
async def test_live_a_selection_in_the_middle_of_a_sentence_gets_only_the_replacement_words(ctx):
    from services.rewrite import _echoed_chunks, _trim_echo

    before = "The court has noted that the tenant "
    after = " the monthly rent of Rs. 25,000 since January 2026, and the landlord now wants him to vacate the shop."
    text = "hasn't paid"
    for action, kw in (("formal", {}), ("rephrase", {}), ("fix_grammar", {}), ("custom", {"instruction": "make it stronger"}), ("shorter", {})):
        body = (await _rewrite(ctx, text, action, before=before, after=after, **kw)).json()
        rep = body["replacement"]
        assert rep.strip() and len(rep.split()) <= 12, (action, body)
        assert _trim_echo(rep, text, before, after)[1] is False, (action, rep)  # nothing repeated at the seams
        assert not _echoed_chunks(rep, text, before, after), (action, rep)
        assert rep[0].islower() or rep[0] == "I", (action, rep)  # mid-sentence start
        assert not rep.rstrip().endswith((".", "।")), (action, rep)  # the sentence goes on after it
        assert not any("repeats" in w for w in body.get("warnings", [])), (action, body)


@pytest.mark.live
async def test_live_rewrite_keeps_facts_and_does_what_was_asked(ctx):
    text = "Mr. Patil's lawyer says that the next hearing in RCS/2026/412 is on 14 May 2027, and he wants 4,80,000 rupees back from Deshmukh because he broke the wall."
    short = (await _rewrite(ctx, text, "shorter")).json()
    assert len(short["replacement"]) < len(text)
    for needle in ("RCS/2026/412", "14 May 2027", "4,80,000"):
        assert needle in short["replacement"] or needle.replace(",", "") in short["replacement"]
    hi = (await _rewrite(ctx, text, "translate", target_language="hi")).json()
    assert hi["language"] == "hi" and "RCS/2026/412" in hi["replacement"]
    spoken = (await _rewrite(ctx, text, "custom", instruction="बदलो: सुनवाई 15 मई 2027 को है")).json()
    assert "15" in helpers.ascii_digits(spoken["replacement"]) and any("14" in w or "date" in w.lower() for w in spoken.get("warnings", []))


# ───────────────────────────── voice fill ─────────────────────────────


async def _fill(ctx, form, transcript, **kw):
    r = await _post(ctx, "/api/voice/fill", json={"form": form, "transcript": transcript, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _in_transcript(transcript: str, evidence: str) -> bool:
    n = lambda s: re.sub(r"\s+", " ", helpers.ascii_digits(s)).strip().lower()  # noqa: E731
    return n(evidence) in n(transcript)


async def test_new_case_by_voice_fills_what_was_said_and_asks_for_the_rest(ctx):
    said = "New case for Ramesh Patil, case number RCS/2026/412 in Pune Civil Court, his mobile is 98220 12345 and email ramesh.patil at gmail dot com. The next hearing is on 14 May 2027."
    out = await _fill(ctx, "case", said, language="en")
    f = out["fields"]
    assert f["client_name"]["value"] == "Ramesh Patil"
    assert f["case_number"]["value"] == "RCS/2026/412"
    assert f["court"]["value"].lower().startswith("pune civil court")
    assert f["client_phone"]["value"].endswith("9822012345") and re.fullmatch(r"(\+91)?9822012345", f["client_phone"]["value"])
    assert f["client_email"]["value"] == "ramesh.patil@gmail.com"
    assert f["next_hearing_date"]["value"] == "2027-05-14"
    assert "title" in out["missing_required"] and out["follow_up_question"]
    assert out["values"]["case_number"] == "RCS/2026/412" and out["ai_label"]


async def test_every_returned_field_is_backed_by_words_actually_said(ctx):
    transcripts = [
        ("case", "New case for Sunita Rao, RCS/2026/777 at Hyderabad Civil Court, her number is 9876543210."),
        ("task", "Remind me to collect the 7/12 extract from the tehsildar office by next Friday, high priority"),
        ("hearing", "The hearing was on 2 November 2026, the court issued notice, next date is 14 December 2026"),
        ("team_member", "Add Meera Iyer as junior advocate, her email is meera.iyer at lawfirm dot in and mobile 9123456780"),
        ("client", "Client name is Arjun Kulkarni, mobile 9988776655, he prefers Marathi"),
        ("draft_request", "Prepare a legal notice in Hindi"),
        ("handover", "Please take over the Patil case, file the written statement before the next hearing and call the client"),
    ]
    for form, said in transcripts:
        out = await _fill(ctx, form, said)
        assert out["fields"], (form, out)
        for name, f in out["fields"].items():
            assert f["confidence"] in ("clear", "check")
            assert f["evidence"] and _in_transcript(said, f["evidence"]), (form, name, f)


async def test_voice_fill_in_hindi_marathi_and_telugu(ctx):
    hi = await _fill(ctx, "task", "मुझे याद दिलाओ कि कल तक 7/12 उतारा लेना है", language="hi")
    assert hi["fields"]["title"]["value"] and hi["fields"]["due_date"]["value"] == (D.today_ist() + __import__("datetime").timedelta(days=1)).isoformat()
    mr = await _fill(ctx, "client", "क्लायंटचे नाव सुनिता राव, मोबाईल ९८७६५४३२१०", language="mr")
    assert re.fullmatch(r"(\+91)?9876543210", mr["fields"]["phone"]["value"])
    te = await _fill(ctx, "task", "రేపటికల్లా 7/12 ఉతారా తీసుకోవాలని గుర్తు చేయండి", language="te")
    assert te["fields"]["due_date"]["value"] == (D.today_ist() + __import__("datetime").timedelta(days=1)).isoformat()


async def test_dates_are_worked_out_by_code_in_indian_time(ctx):
    out = await _fill(ctx, "task", "Remind me to file the reply tomorrow")
    assert out["fields"]["due_date"]["value"] == (D.today_ist() + __import__("datetime").timedelta(days=1)).isoformat()
    assert out["fields"]["due_date"]["confidence"] in ("clear", "check")


async def test_nothing_is_invented(ctx):
    out = await _fill(ctx, "client", "The client is Mohan")
    assert set(out["fields"]) == {"name"} and out["fields"]["name"]["value"] == "Mohan"
    out = await _fill(ctx, "team_member", "Add a new paralegal")
    assert "email" not in out["fields"] and "phone" not in out["fields"] and set(out["missing_required"]) >= {"full_name", "email", "phone"}


async def test_voice_fill_errors(ctx):
    r = await _post(ctx, "/api/voice/fill", json={"form": "spaceship", "transcript": "x"})
    assert r.status_code == 400 and r.json()["detail"] == "That form can't be filled by voice."
    r = await _post(ctx, "/api/voice/fill", json={"form": "case", "transcript": "   "})
    assert r.status_code == 400 and r.json()["detail"] == "I didn't catch anything. Please say it again."
    r = await _post(ctx, "/api/voice/fill", json={"form": "case", "transcript": "x" * 20001})
    assert r.status_code == 422


@pytest.mark.live
async def test_live_voice_fill_matches_demo_shape_and_keeps_the_evidence_rule(ctx):
    said = "Naya case hai Ramesh Patil ka, case number RCS/2026/412, Pune Civil Court mein, unka number 98220 12345 hai aur agli sunwai 14 May ko hai"
    out = await _fill(ctx, "case", said, language="hi")
    for name, f in out["fields"].items():
        assert _in_transcript(said, f["evidence"]), (name, f)
    assert out["fields"]["case_number"]["value"] == "RCS/2026/412"
    assert out["fields"]["client_phone"]["value"] == "9822012345"


# ───────────────────────────── voice command ─────────────────────────────


async def _command(ctx, text, user="sharma"):
    r = await _post(ctx, "/api/cases/voice-command", user=user, json={"command_text": text})
    assert r.status_code == 200, r.text
    return r.json()


async def test_old_fields_are_all_still_there(ctx):
    out = await _command(ctx, "Remind me to file the written statement in the Patil case by Friday")
    for key in ("ai_label", "provider", "intent", "case_query", "matched_case_id", "matched_case_title", "matched_case_number", "task_title", "due_date", "ist_reference_date", "available_cases"):
        assert key in out, key
    assert out["intent"] in ("create_task", "set_reminder")
    assert out["matched_case_id"] == str(ctx.case_ids["patil"]) and out["task_title"]
    assert out["due_date"] and date.fromisoformat(out["due_date"]) >= D.today_ist()
    assert out["candidates"] == [] and out["language"] == "en"
    for key in ("priority", "hearing_date", "hearing_purpose", "question", "target_language", "entity_type", "case_fields", "message", "original_text"):
        assert key in out, key


@pytest.mark.parametrize(
    "phrase, case_key",
    [
        ("पाटिल केस के लिए कल तक सेल डीड की कॉपी निकालनी है", "patil"),
        ("रेड्डी केस में अगली सुनवाई के लिए किराया रजिस्टर तैयार करना है", "reddy"),
        ("जोशी केस उघडा", "joshi"),
        ("Mehta divorce case mein maintenance affidavit banana hai kal tak", "mehta"),
        ("రెడ్డి కేసులో లీజు ఒప్పందం కాపీ తీసుకోవాలి", "reddy"),
    ],
)
async def test_the_case_is_found_by_name_in_any_script(ctx, phrase, case_key):
    out = await _command(ctx, phrase)
    assert out["matched_case_id"] == str(ctx.case_ids[case_key]), out
    assert out["candidates"] == []


async def test_a_vague_command_offers_candidates_instead_of_guessing(ctx):
    out = await _command(ctx, "Remind me to prepare for the encroachment hearing by Monday")
    assert out["matched_case_id"] is None
    assert len(out["candidates"]) >= 2
    for c in out["candidates"]:
        assert {"id", "case_number", "title", "client_name", "reason"} <= set(c) and c["reason"]
    assert out["message"] == "More than one case could match. Pick the right one."


async def test_a_command_that_names_no_case_asks_which_one(ctx):
    out = await _command(ctx, "Remind me to renew the library card on Friday")
    assert out["matched_case_id"] is None and out["intent"] in ("create_task", "set_reminder")
    assert out["message"] == "Which case is this for? Pick one." and out["available_cases"]


async def test_other_intents_fill_their_own_fields(ctx):
    out = await _command(ctx, "Schedule a hearing in the Mehta case on 14 December 2026 for mediation")
    assert out["intent"] == "schedule_hearing" and out["matched_case_id"] == str(ctx.case_ids["mehta"])
    assert out["hearing_date"] == "2026-12-14" and out["hearing_purpose"]

    out = await _command(ctx, "Open the Joshi case")
    assert out["intent"] == "open_case" and out["matched_case_id"] == str(ctx.case_ids["joshi"])

    out = await _command(ctx, "What is the FIR number in the Patil case?")
    assert out["intent"] == "ask_question" and out["question"] and out["matched_case_id"] == str(ctx.case_ids["patil"])

    out = await _command(ctx, "Translate the Reddy case summary into Telugu")
    assert out["intent"] == "translate" and out["target_language"] == "te" and out["matched_case_id"] == str(ctx.case_ids["reddy"])
    assert out["entity_type"] == "consultation_summary"

    out = await _command(ctx, "New case for Sunita Rao, RCS/2026/777 at Hyderabad Civil Court")
    assert out["intent"] == "create_case" and out["matched_case_id"] is None
    assert out["case_fields"]["case_number"]["value"] == "RCS/2026/777" and out["missing_required"]

    out = await _command(ctx, "hmm okay")
    assert out["intent"] == "unknown" and out["message"].startswith("I couldn't tell what to do")


async def test_commands_only_see_the_users_own_cases(ctx):
    out = await _command(ctx, "Open the Patil case", user="nair")
    assert "available_cases" in out
    ids = {c["id"] for c in out["available_cases"]}
    assert ids <= {str(v) for v in ctx.case_ids.values()}


async def test_empty_command_is_a_plain_error(ctx):
    r = await _post(ctx, "/api/cases/voice-command", json={"command_text": "   "})
    assert r.status_code == 400 and r.json()["detail"] == "I didn't catch anything. Please say it again."
