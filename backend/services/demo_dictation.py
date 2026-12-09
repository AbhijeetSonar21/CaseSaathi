"""
Demo Mode dictation: what the "speak" buttons put in the text box when there is no speech service.

Without keys nothing can really be heard, so a voice button on a case drops in a believable sentence about
THAT case: a question for the Q&A box, a fact, a post-hearing note, a task. Every sentence here uses only
what the case's own records say (names, places, amounts, sections), the same rule the demo conversation
scripts follow, so a Demo Mode demo of one case never shows another case's people or documents.

  * `snippet_for(context, case_text, language)` picks the sentence for the case (found from its title,
    number and client name, all identifying words must match) and the language (a prepared translation when
    there is one, otherwise English).
  * No case, or a case that is not one of the sample cases, gets a neutral sentence that names no one.
"""

from __future__ import annotations

import re
from typing import Optional

from providers.speech import _load_demo_dialogues
from services import languages as L
from services import translation as T

CONTEXTS = ("qa", "fact", "hearing", "task")

# English sentences per sample case. Each is grounded in that case's own seed records.
SNIPPETS: dict[str, dict[str, str]] = {
    "patil": {
        "qa": "What is the FIR number and police station mentioned in this case?",
        "fact": "Ramesh Patil is the registered owner of the 2.5-acre property in Kothrud, Pune under the 2015 sale deed.",
        "hearing": "Today before Pune Civil Court, opposing counsel requested time to file reply. Judge directed submitting the 7/12 extract before the next hearing. Next hearing next Friday.",
        "task": "Collect certified 7/12 extract from Kothrud tehsildar office by next Friday",
    },
    "reddy": {
        "qa": "What is the monthly rent and for how many months has Mr. Rao not paid it?",
        "fact": "The lease for the Banjara Hills property was registered in 2020 and the monthly rent is 50,000 rupees.",
        "hearing": "Today before the court, Mr. Rao's counsel asked for time to file a reply. The judge directed the landlord to produce the lease agreement and the rent ledger. Next hearing next Friday.",
        "task": "Prepare the legal notice under Section 106 of the Transfer of Property Act for Mr. Rao by next Friday",
    },
    "joshi": {
        "qa": "What is the FIR number and which police station registered it for the Gangapur Road plot?",
        "fact": "Sunita Joshi owns a 4,000 square feet plot at Gangapur Road, Nashik, Survey No. 112/3, under the registered 2018 sale deed.",
        "hearing": "Today before the court, Kulkarni's counsel asked for time to file a reply. The judge directed us to produce the sale deed and the panchnama. Next hearing next Friday.",
        "task": "Collect the certified 7/12 extract for Survey No. 112/3 from the Nashik tehsildar office by next Friday",
    },
    "mehta": {
        "qa": "What monthly maintenance are we asking for, and what is the custody request for Aanya?",
        "fact": "The client married Rohan Mehta in Mumbai on 12 February 2018 and they have a daughter, Aanya.",
        "hearing": "Today before the court, Rohan Mehta's counsel asked for time to file a reply. The judge directed both sides to file income affidavits. Next hearing next Friday.",
        "task": "Prepare the maintenance affidavit with Rohan Mehta's salary details by next Friday",
    },
}

# For a case that is not one of the samples, and for audio with no case attached: nothing about any person or place.
NEUTRAL: dict[str, str] = {
    "qa": "What is the next hearing date in this case?",
    "fact": "The client confirmed the details we discussed in today's meeting.",
    "hearing": "Today before the court, the other side asked for time to file a reply. The judge directed both sides to file their documents. Next hearing next Friday.",
    "task": "Collect the pending documents from the client by next Friday",
}


def case_key(case_text: Optional[str]) -> Optional[str]:
    """The sample case whose identifying words ALL occur in the case's title / number / client, else None."""
    haystack = (case_text or "").lower()
    if not haystack.strip():
        return None
    for key, script in _load_demo_dialogues()["cases"].items():
        words = [w.lower() for w in script.get("match") or []]
        if words and all(re.search(rf"\b{re.escape(w)}\b", haystack) for w in words):
            return key
    return None


def english_snippet(context: Optional[str], case_text: Optional[str] = None) -> Optional[str]:
    """The English sentence for this button on this case, or None when `context` is not a dictation button."""
    if context not in CONTEXTS:
        return None
    key = case_key(case_text)
    return SNIPPETS[key][context] if key else NEUTRAL[context]


def snippet_for(context: Optional[str], case_text: Optional[str] = None, language: Optional[str] = None) -> Optional[tuple[str, str]]:
    """(text, language code): in the requested language when a prepared translation exists, otherwise English."""
    en = english_snippet(context, case_text)
    if en is None:
        return None
    code = L.normalize_language(language) if language else None
    if code and code != "en":
        hit = T.fixture_lookup(T.normalize_source(en), code)
        if hit:
            return hit, code
    return en, "en"


def all_snippets() -> list[str]:
    """Every sentence Demo Mode can return (the translation fixtures are built for all of them)."""
    out = [s for per_case in SNIPPETS.values() for s in per_case.values()]
    return out + list(NEUTRAL.values())
