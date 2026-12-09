"""Date parsing for dictated and typed text (B-09, B-14, B-22). Base date: Wednesday 9 December 2026 (India)."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from services import dates as D

BASE = date(2026, 12, 9)  # a Wednesday


@pytest.mark.parametrize(
    "text,iso,precision",
    [
        ("14 May 2015", "2015-05-14", "day"),
        ("5th Jan 2023", "2023-01-05", "day"),
        ("May 14, 2023", "2023-05-14", "day"),
        ("12/03/2021", "2021-03-12", "day"),  # day first, as written in India
        ("12-03-2021", "2021-03-12", "day"),
        ("१४/०५/२०१५", "2015-05-14", "day"),  # Devanagari digits
        ("14 मई 2015", "2015-05-14", "day"),
        ("5 जनवरी 2023", "2023-01-05", "day"),
        ("March 2022", "2022-03-01", "month"),
        ("in 2021", "2021-01-01", "year"),
        ("Sale deed from 2015 registered", "2015-01-01", "year"),
    ],
)
def test_explicit_dates(text, iso, precision):
    found = D.extract_dates(text)
    assert found, text
    assert found[0].iso == iso and found[0].precision == precision


@pytest.mark.parametrize("text", ["FIR 234/2021 filed", "RCS/2026/412", "Section 138 of the Act", "vakalatnama to be filed", "Kalyan court"])
def test_identifiers_and_lookalikes_are_not_dates(text):
    assert D.extract_dates(text) == [] or all(p.precision != "day" for p in D.extract_dates(text))
    assert D.resolve_relative_ist_date(text, BASE) is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("today", "2026-12-09"),
        ("aaj", "2026-12-09"),
        ("tomorrow", "2026-12-10"),
        ("kal", "2026-12-10"),  # "kal" is tomorrow unless the sentence is in the past tense
        ("kal tha", "2026-12-08"),
        ("udya", "2026-12-10"),
        ("repu", "2026-12-10"),
        ("naalai", "2026-12-10"),
        ("parso", "2026-12-11"),
        ("परसों", "2026-12-11"),
        ("day after tomorrow", "2026-12-11"),
        ("by Friday", "2026-12-11"),
        ("Friday", "2026-12-11"),
        ("this Friday", "2026-12-11"),
        ("next Friday", "2026-12-18"),  # the Friday of next week, not this week's
        ("next Monday", "2026-12-14"),
        ("agle shukravar", "2026-12-18"),
        ("अगले शुक्रवार तक", "2026-12-18"),
        ("அடுத்த வெள்ளி", "2026-12-18"),
        ("శుక్రవారానికి", "2026-12-11"),
        ("in 5 days", "2026-12-14"),
        ("in 2 weeks", "2026-12-23"),
        ("next week", "2026-12-16"),
        ("agle hafte", "2026-12-16"),
        ("next month", "2027-01-09"),
        ("15 December", "2026-12-15"),
        ("2026-12-20", "2026-12-20"),
    ],
)
def test_relative_phrases(text, expected):
    assert D.resolve_relative_ist_date(text, BASE) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("two weeks ago", "2026-11-25"),
        ("3 days ago", "2026-12-06"),
        ("a week ago", "2026-12-02"),
        ("teen din pehle", "2026-12-06"),
        ("last Tuesday", "2026-12-08"),
        ("last Wednesday", "2026-12-02"),  # today is Wednesday: "last Wednesday" is a week back
        ("pichhle mangalvar", "2026-12-08"),
        ("पिछले मंगलवार", "2026-12-08"),
    ],
)
def test_past_phrases_never_point_into_the_future(text, expected):
    got = D.resolve_relative_ist_date(text, BASE)
    assert got == expected
    assert got < BASE.isoformat()


def test_kal_in_marathi_means_yesterday():
    assert D.resolve_relative_ist_date("kal", BASE, lang="mr") == "2026-12-08"


def test_same_weekday_means_next_week():
    wednesday = D.resolve_relative_ist_date("Wednesday", BASE)
    assert wednesday == "2026-12-16"  # today is Wednesday: "Wednesday" means the coming one


def test_explicit_date_beats_relative_words():
    sentence = "Today the judge fixed the hearing on 15 December, next Friday we file the reply."
    assert D.resolve_relative_ist_date(sentence, BASE) == "2026-12-15"


def test_resolve_near_picks_the_phrase_closest_to_the_task():
    text = "Today we heard it. Next hearing next Friday."
    assert D.resolve_date_near(text, base_date=BASE) == "2026-12-18"


def test_approximate_dates():
    assert D.parse_approximate_date("2021") == date(2021, 1, 1)
    assert D.parse_approximate_date("March 2022") == date(2022, 3, 1)
    assert D.parse_approximate_date("no date here") is None


def test_india_day_boundaries():
    # 19:00 UTC on 8 Dec is 00:30 on 9 Dec in India
    late = datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc)
    assert D.to_ist(late).date() == date(2026, 12, 9)
    start, end = D.ist_day_bounds_utc(date(2026, 12, 9))
    assert start == datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc)
    assert end - start == (datetime(2026, 12, 9, 18, 30, tzinfo=timezone.utc) - start)


def test_the_gateway_helper_agrees_with_this_module():
    """The Q&A / summaries code must resolve phrases the same way (one parser for the whole product)."""
    from providers import llm

    helper = getattr(llm, "resolve_relative_ist_date", None)
    if helper is None:
        pytest.skip("providers.llm has no date helper")
    assert helper("next Friday", BASE) == D.resolve_relative_ist_date("next Friday", BASE)
