"""Voice commands must attach a task to the RIGHT case or to none, never to a guess.

The command bar fuzzy-matches the spoken case name against the user's cases. A wrong match files a task
(and its client's details) under another client, so ambiguity must come back unmatched.
"""

from __future__ import annotations

import pytest

# (command, expected case key or None for "must not match any case")
CASES = [
    ("Remind me to collect the certified 7/12 extract for the Patil case by Friday", "patil"),
    ("Create a task to draft the reply in the Reddy case tomorrow", "reddy"),
    ("Add a task for the Joshi matter to book the court commissioner visit next week", "joshi"),
    ("Remind me to send the mediation brief for the Mehta divorce case on 10 December", "mehta"),
    ("Task for case number FC/2026/771 call the bank for statements", "mehta"),
    ("Remind me to call Rao about the rent in the Hyderabad lease case", "reddy"),
    ("Draft the affidavit for Aanya's custody matter by Monday", "mehta"),
    # ambiguous or unnamed: must stay unmatched
    ("Remind me to call the client tomorrow", None),
    ("Collect the certified copy by Friday", None),
    ("Task for the Mehta case and the Joshi case to update the hearing diary", None),
    ("Remind me to file the vakalatnama", None),
]


@pytest.mark.parametrize("command,expected", CASES, ids=[c[0][:48] for c in CASES])
async def test_voice_command_matches_the_right_case_or_none(ctx, command, expected):
    r = await ctx.client.post("/api/cases/voice-command", json={"command_text": command}, headers=ctx.headers("sharma"))
    assert r.status_code == 200, r.text
    body = r.json()
    got = body.get("matched_case_id")
    if expected is None:
        assert got is None, f"'{command}' wrongly matched {body.get('matched_case_title')}"
    else:
        assert got == str(ctx.case_ids[expected]), f"'{command}' -> {body.get('matched_case_title')} (wanted {expected})"


async def test_voice_command_task_title_keeps_the_instruction(ctx):
    r = await ctx.client.post("/api/cases/voice-command", json={"command_text": "Remind me to collect the 7/12 extract for the Patil case by Friday"},
                              headers=ctx.headers("sharma"))
    body = r.json()
    assert "7/12" in body["task_title"]
    assert body["due_date"] is not None
    assert body["intent"] in ("set_reminder", "create_task")
