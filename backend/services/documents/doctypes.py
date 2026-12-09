"""
Registry of document types and their recipes.

A recipe says which blocks CODE composes (court header, cause title, verification,
signature, annexures) and which narrative sections the model may write. Adding a document
type is adding an entry here; nothing else changes.

Legacy keys the old endpoint accepted (`affidavit_draft`, `petition_draft`, ...) remain
valid and resolve to the same recipes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Section:
    key: str
    title: str  # English heading (internal documents); "" for court documents
    instruction: str  # what to write (given to the model)
    style: str  # "numbered" | "prose" | "prayer"
    max_items: int = 12
    required: bool = True


@dataclass(frozen=True)
class DocTypeSpec:
    key: str
    label: str
    description: str
    family: str  # filing | notice | authority | internal
    kind: str  # affidavit | plaint | petition | written_statement | notice | vakalatnama | bail | internal | chronology
    sections: tuple[Section, ...] = ()
    citation_required: bool = False
    allowed_refs: frozenset = field(default_factory=frozenset)
    court_formatted: bool = True
    uses_model: bool = True
    aliases: tuple[str, ...] = ()
    # Which labels key supplies the heading.
    heading_key: str = ""
    legacy: bool = False  # still accepted, hidden from the picker


_FACTS_FIRST_PERSON = Section(
    "facts",
    "",
    "State the facts of the case in the FIRST PERSON ('I') as separate paragraphs, one verified fact or a closely related "
    "group of facts per paragraph. Each paragraph begins with 'That'. Use only the verified facts.",
    "numbered",
    max_items=14,
)
_FACTS_THIRD_PERSON = Section(
    "facts",
    "",
    "State the facts of the case in the THIRD PERSON ('the Plaintiff', 'the Defendant') as separate paragraphs, in the order they "
    "happened, one verified fact or a closely related group of facts per paragraph. Each paragraph begins with 'That'.",
    "numbered",
    max_items=14,
)

DOC_TYPES: dict[str, DocTypeSpec] = {}


def _reg(spec: DocTypeSpec) -> DocTypeSpec:
    DOC_TYPES[spec.key] = spec
    for a in spec.aliases:
        DOC_TYPES[a] = spec
    return spec


AFFIDAVIT = _reg(DocTypeSpec(
    key="affidavit",
    label="Affidavit",
    description="Sworn statement of the deponent with verification clause and signature block.",
    family="filing",
    kind="affidavit",
    sections=(_FACTS_FIRST_PERSON,),
    citation_required=True,
    allowed_refs=frozenset({"order:XIX", "order:XIX/rule:3"}),
    heading_key="affidavit",
    aliases=("affidavit_draft",),
))

PLAINT = _reg(DocTypeSpec(
    key="plaint",
    label="Plaint",
    description="Suit pleading: parties, facts, cause of action, jurisdiction, valuation, prayer, verification.",
    family="filing",
    kind="plaint",
    sections=(
        _FACTS_THIRD_PERSON,
        Section(
            "cause_of_action",
            "",
            "One or two paragraphs stating when and where the cause of action arose, using only the verified facts. "
            "If the date is not in the record write a placeholder such as [Date on which the cause of action arose].",
            "numbered",
            max_items=3,
        ),
        Section(
            "prayer",
            "",
            "The reliefs the plaintiff seeks, as short items beginning with a verb ('Grant a decree of ...'). Derive them only from the "
            "claims in the verified facts and the advocate's note. Do not add costs or 'such other relief' items; the system adds them.",
            "prayer",
            max_items=8,
        ),
    ),
    citation_required=True,
    allowed_refs=frozenset({"order:VII", "order:VII/rule:1", "order:VI", "order:VI/rule:15", "s:26", "s:9", "s:19", "s:20"}),
    heading_key="plaint",
))

PETITION = _reg(DocTypeSpec(
    key="petition_draft",
    label="Petition",
    description="Petition pleading with facts, grounds and prayer. Kept for compatibility with earlier drafts.",
    family="filing",
    kind="petition",
    sections=PLAINT.sections,
    citation_required=True,
    allowed_refs=PLAINT.allowed_refs,
    heading_key="petition",
    legacy=True,
    aliases=("petition",),
))

WRITTEN_STATEMENT = _reg(DocTypeSpec(
    key="written_statement",
    label="Written statement",
    description="Defendant's reply to a plaint: preliminary objections, reply on merits, prayer.",
    family="filing",
    kind="written_statement",
    sections=(
        Section(
            "preliminary",
            "",
            "At most two short paragraphs of preliminary submissions that follow from the verified facts only (for example that the "
            "defendant denies the allegations unless specifically admitted). Do not invent legal objections.",
            "numbered",
            max_items=2,
            required=False,
        ),
        Section(
            "merits",
            "",
            "The defendant's version of events on the merits, in the third person ('the Defendant'), one verified fact or related group "
            "per paragraph, each beginning with 'That'.",
            "numbered",
            max_items=14,
        ),
        Section(
            "prayer",
            "",
            "Prayer items beginning with a verb (for example 'Dismiss the suit with costs'). Derive them only from the verified facts and "
            "the advocate's note.",
            "prayer",
            max_items=5,
        ),
    ),
    citation_required=True,
    allowed_refs=frozenset({"order:VIII", "order:VIII/rule:1", "order:VI", "order:VI/rule:15"}),
    heading_key="written_statement",
    aliases=("ws",),
))

LEGAL_NOTICE = _reg(DocTypeSpec(
    key="legal_notice",
    label="Legal notice",
    description="Notice from the advocate on the client's instructions, with facts and demand.",
    family="notice",
    kind="notice",
    sections=(
        Section(
            "facts",
            "",
            "State the facts on which the notice is based in the THIRD PERSON ('my client', 'you'), one verified fact or related group per "
            "paragraph, each beginning with 'That'.",
            "numbered",
            max_items=12,
        ),
        Section(
            "demand",
            "",
            "One or two paragraphs stating exactly what the noticee is called upon to do (pay, vacate, stop, remove, etc.), using only the "
            "verified facts and the advocate's note. Amounts and time limits must come from those; otherwise use a placeholder.",
            "numbered",
            max_items=3,
        ),
    ),
    citation_required=True,
    court_formatted=False,
    heading_key="legal_notice",
))

VAKALATNAMA = _reg(DocTypeSpec(
    key="vakalatnama",
    label="Vakalatnama",
    description="Authority to the advocate to appear and act. Fully composed from the case record.",
    family="authority",
    kind="vakalatnama",
    sections=(),
    uses_model=False,
    heading_key="vakalatnama",
))

BAIL = _reg(DocTypeSpec(
    key="bail_application",
    label="Bail application",
    description="Application for regular bail: facts, grounds, prayer, verification.",
    family="filing",
    kind="bail",
    sections=(
        Section(
            "facts",
            "",
            "State the facts of the case in the THIRD PERSON ('the Applicant'), one verified fact or related group per paragraph, each "
            "beginning with 'That'. Do not state the offence, FIR details or custody dates unless they are in the verified facts; use a "
            "placeholder such as [FIR number and date] instead.",
            "numbered",
            max_items=12,
        ),
        Section(
            "grounds",
            "",
            "Grounds for bail as short numbered paragraphs, derived only from the verified facts (for example cooperation, roots in the "
            "community, no prior record IF stated). If the record gives no grounds write a placeholder [Ground for bail].",
            "numbered",
            max_items=6,
        ),
        Section(
            "prayer",
            "",
            "Prayer items beginning with a verb, for example 'Release the Applicant on bail on such terms as this Hon'ble Court deems fit'.",
            "prayer",
            max_items=3,
        ),
    ),
    citation_required=True,
    heading_key="bail_application",
    aliases=("bail",),
))

# ── internal documents (no court header / cause title) ──

CASE_BRIEF = _reg(DocTypeSpec(
    key="case_brief",
    label="Case brief",
    description="One-page internal brief: background, key facts, position and next steps.",
    family="internal",
    kind="internal",
    sections=(
        Section("background", "Background", "Two to four sentences on who the parties are and what the dispute is.", "prose", 3),
        Section("key_facts", "Key facts", "The verified facts that matter most, as short separate paragraphs.", "prose", 10),
        Section("next_steps", "Position and next steps", "What has been decided and what remains to be done, from the record only.", "prose", 6),
    ),
    court_formatted=False,
    heading_key="case_brief",
))
CASE_SUMMARY = _reg(DocTypeSpec(
    key="case_summary",
    label="Case summary",
    description="Plain summary of the matter for quick reading.",
    family="internal",
    kind="internal",
    sections=(
        Section("summary", "Summary", "A short plain summary of the matter.", "prose", 3),
        Section("key_facts", "Key facts", "The verified facts as short separate paragraphs.", "prose", 10),
        Section("open_points", "Open points", "What is still missing or unconfirmed, from the record only.", "prose", 6, required=False),
    ),
    court_formatted=False,
    heading_key="case_summary",
))
CONSULTATION_NOTES = _reg(DocTypeSpec(
    key="consultation_notes",
    label="Consultation notes",
    description="Notes of what the client said and what was advised.",
    family="internal",
    kind="internal",
    sections=(
        Section("instructions", "Client's instructions", "What the client wants, from the record only.", "prose", 4),
        Section("key_facts", "Key facts", "The verified facts as short separate paragraphs.", "prose", 10),
        Section("advice", "Advice and actions", "What the advocate said will be done, from the record only.", "prose", 6, required=False),
    ),
    court_formatted=False,
    heading_key="consultation_notes",
))
PREPARATION_NOTES = _reg(DocTypeSpec(
    key="preparation_notes",
    label="Hearing preparation notes",
    description="What to argue, carry and expect at the next hearing.",
    family="internal",
    kind="internal",
    sections=(
        Section("points", "Points to argue", "The points to press at the next hearing, from the verified facts only.", "prose", 8),
        Section("documents", "Documents to carry", "Documents relied on or still to be obtained, from the record only.", "prose", 8, required=False),
        Section("anticipate", "Questions to expect", "Likely questions from the bench, from the record only.", "prose", 5, required=False),
    ),
    court_formatted=False,
    heading_key="preparation_notes",
))
CHRONOLOGY = _reg(DocTypeSpec(
    key="chronology_of_events",
    label="Chronology of events",
    description="Dated table of events and hearings, composed from the case record.",
    family="internal",
    kind="chronology",
    sections=(),
    uses_model=False,
    court_formatted=False,
    heading_key="chronology",
))


def get_spec(doc_type: str) -> Optional[DocTypeSpec]:
    return DOC_TYPES.get((doc_type or "").strip().lower())


def picker() -> list[dict]:
    """Document types for the 'new draft' picker (legacy aliases hidden)."""
    seen: set[str] = set()
    out: list[dict] = []
    for key, spec in DOC_TYPES.items():
        if key != spec.key or spec.key in seen or spec.legacy:
            continue
        seen.add(spec.key)
        out.append({
            "key": spec.key,
            "label": spec.label,
            "description": spec.description,
            "family": spec.family,
            "court_formatted": spec.court_formatted,
            "supports_template": spec.court_formatted or spec.kind in ("notice",),
            "needs_summary_or_facts": True,
        })
    order = ["affidavit", "plaint", "written_statement", "legal_notice", "vakalatnama", "bail_application", "case_brief",
             "case_summary", "consultation_notes", "preparation_notes", "chronology_of_events"]
    out.sort(key=lambda d: order.index(d["key"]) if d["key"] in order else 99)
    return out


def all_keys() -> list[str]:
    return sorted(DOC_TYPES.keys())
