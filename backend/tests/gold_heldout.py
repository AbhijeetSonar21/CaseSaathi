"""
Held-out question set.

These questions were written AFTER the retrieval and answering code was tuned on tests/gold.py and were not used to
tune anything. They measure how well the pipeline generalises to wording it has not been fitted to. Same item format
as tests/gold.py. The results are recorded with `set="heldout"` and reported separately.
"""

from __future__ import annotations

from typing import Any

HELDOUT: list[dict[str, Any]] = [
    # ───────── PATIL ─────────
    dict(id="h-patil-bns", case="patil", q="Under which provisions did the advocate say damages might be claimed?", lang="en", cat="paraphrase",
         must=["bns"], ev=["bns"]),
    dict(id="h-patil-location", case="patil", q="Where is the disputed land located?", lang="en", cat="fact",
         must=["kothrud"], ev=["kothrud"]),
    dict(id="h-patil-survey-no", case="patil", q="What is the survey number of the land?", lang="en", cat="fact",
         must=["48/2"], ev=["48/2"]),
    dict(id="h-patil-surveyor", case="patil", q="Who is supposed to measure the encroached area?", lang="en", cat="paraphrase",
         must=["surveyor"], ev=["surveyor"]),
    dict(id="h-patil-deed-date", case="patil", q="On what date was the sale deed executed?", lang="en", cat="date",
         must=[["14 may 2015", "2015-05-14"]], ev=["14 may 2015"]),
    dict(id="h-patil-stay-task", case="patil", q="By when does the application for the stay order have to be filed?", lang="en", cat="date",
         must=[["{today+7}"]], ev=[["{today+7}"]]),   # seeded as "due in one week": the date moves with the day the database was created
    dict(id="h-patil-statement", case="patil", q="Did the defendant's lawyer file a written statement?", lang="en", cat="paraphrase",
         must=["written statement"], ev=["written statement"]),
    dict(id="h-patil-unans-value", case="patil", q="What is the market value of the land per acre?", lang="en", cat="unanswerable", answerable=False),
    dict(id="h-patil-unans-phone", case="patil", q="What is Deshmukh's phone number?", lang="en", cat="unanswerable", answerable=False),
    dict(id="h-patil-cross-maintenance", case="patil", q="How much monthly maintenance is being claimed?", lang="en", cat="cross_case", answerable=False),
    # ───────── REDDY ─────────
    dict(id="h-reddy-landlord", case="reddy", q="Who is the landlord?", lang="en", cat="name",
         must=["reddy"], ev=["reddy"]),
    dict(id="h-reddy-due-day", case="reddy", q="By which day of the month is the rent payable?", lang="en", cat="date",
         must=[["5th", "fifth"]], ev=[["5th", "fifth"]]),
    dict(id="h-reddy-ledger", case="reddy", q="Which documents did the court tell the plaintiff to file?", lang="en", cat="structured",
         must=["rent ledger"], ev=["rent ledger"]),
    dict(id="h-reddy-return", case="reddy", q="Within how long must the defendant respond to the notice?", lang="en", cat="structured",
         must=["3 weeks"], ev=["3 weeks"]),
    dict(id="h-reddy-garments-task", case="reddy", q="When is the task about collecting photographs of the shop due?", lang="en", cat="date",
         must=[["{today+14}"]], ev=[["{today+14}"]]),   # seeded as "due in two weeks"
    dict(id="h-reddy-default-year", case="reddy", q="Since which year has the tenant stopped paying?", lang="en", cat="date",
         must=["2024"], ev=["2024"]),
    dict(id="h-reddy-te-registered", case="reddy", q="లీజు ఎప్పుడు రిజిస్టర్ చేశారు?", lang="te", cat="multilingual",
         must=[], ev=["2020"]),
    dict(id="h-reddy-hi-arrears", case="reddy", q="कुल कितना किराया बकाया है?", lang="hi", cat="multilingual",
         must=[], ev=[["9 lakh", "900000", "9 lakhs"]]),
    dict(id="h-reddy-unans-lockin", case="reddy", q="How long is the lock-in period?", lang="en", cat="unanswerable", answerable=False),
    dict(id="h-reddy-cross-commissioner", case="reddy", q="Who has been appointed as Court Commissioner?", lang="en", cat="cross_case", answerable=False),
    # ───────── JOSHI ─────────
    dict(id="h-joshi-price", case="joshi", q="How much did the client pay to buy the plot?", lang="en", cat="amount",
         must=[["3600000", "36 lakh"]], ev=[["3600000", "36 lakh"]]),
    dict(id="h-joshi-witness", case="joshi", q="Who were the witnesses at the spot inspection?", lang="en", cat="name",
         must=["gaikwad"], ev=["gaikwad"]),
    dict(id="h-joshi-photos", case="joshi", q="How many photographs were attached to the panchnama?", lang="en", cat="amount",
         must=[["6", "six"]], ev=["6"]),
    dict(id="h-joshi-plot-area", case="joshi", q="What is the full size of the client's plot?", lang="en", cat="amount",
         must=["4000"], ev=["4000"]),
    dict(id="h-joshi-visit", case="joshi", q="On what date will the commissioner visit the plot?", lang="en", cat="date",
         must=[["5 december 2026", "2026-12-05"]], ev=[["5 december 2026", "2026-12-05"]]),
    dict(id="h-joshi-reply", case="joshi", q="Has Kulkarni answered the legal notice?", lang="en", cat="paraphrase",
         must=[["no reply", "not been received", "unanswered", "not replied"]], ev=[["no reply", "unanswered"]]),
    dict(id="h-joshi-mr-notice", case="joshi", q="न्यायालयाने कोणाला नोटीस काढली?", lang="mr", cat="multilingual",
         must=[], ev=[["kulkarni", "कुलकर्णी"]]),
    dict(id="h-joshi-unans-age", case="joshi", q="What is the defendant's age?", lang="en", cat="unanswerable", answerable=False),
    dict(id="h-joshi-cross-lease", case="joshi", q="What is the monthly rent under the lease?", lang="en", cat="cross_case", answerable=False),
    # ───────── MEHTA ─────────
    dict(id="h-mehta-flat-no", case="mehta", q="What is the flat number of the Thane property?", lang="en", cat="fact",
         must=["402"], ev=["402"]),
    dict(id="h-mehta-contribution", case="mehta", q="How much is the husband willing to contribute for the child's expenses?", lang="en", cat="amount",
         must=["15000"], ev=["15000"]),
    dict(id="h-mehta-section", case="mehta", q="Under which section of the Hindu Marriage Act is divorce sought?", lang="en", cat="document",
         must=["13"], ev=["13(1)(ia)"]),
    dict(id="h-mehta-dowry", case="mehta", q="How much did the husband demand from her parents?", lang="en", cat="amount",
         must=[["5 lakh", "500000"]], ev=[["5 lakh", "500000"]]),
    dict(id="h-mehta-nov-order", case="mehta", q="What happened at the court hearing on 2 November 2026?", lang="en", cat="structured",
         must=["mediation"], ev=["mediation"]),
    dict(id="h-mehta-wife-rent", case="mehta", q="What monthly rent does the wife pay?", lang="en", cat="amount",
         must=["25000"], ev=["25000"]),
    dict(id="h-mehta-unans-school", case="mehta", q="Which school does Aanya attend?", lang="en", cat="unanswerable", answerable=False),
    dict(id="h-mehta-cross-deed", case="mehta", q="What is the registration number of the sale deed?", lang="en", cat="cross_case", answerable=False),
    # ───────── HANDOVER ─────────
    dict(id="h-ho-patil-7-12", case="patil", q="Which document should be collected before the reply is filed?", lang="en", cat="structured",
         scope="handover", user="verma", must=["7/12"], ev=["7/12"]),
    dict(id="h-ho-joshi-fee-date", case="joshi", q="Until when must the commissioner's fee be paid?", lang="en", cat="date",
         scope="handover", user="verma", must=[["12 december 2026", "2026-12-12"]], ev=[["12 december 2026", "2026-12-12"]]),
    dict(id="h-ho-reddy-photos", case="reddy", q="What should be attached about the garments shop?", lang="en", cat="structured",
         scope="handover", user="verma", must=["photograph"], ev=["photograph"]),
]
