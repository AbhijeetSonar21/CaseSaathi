"""
CaseSaathi AI Pipeline Schemas — Pydantic v2 models for Gemini Structured Outputs.

These exact schemas are used as `response_schema` with Gemini's Structured Outputs
(response_mime_type="application/json") AND as validation for MockLLMProvider output.
Versioned: v1.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ═══════════════════════════════════════════════════════
#  CASE BRIEF EXTRACTION  (from consultation transcript)
# ═══════════════════════════════════════════════════════

class ExtractedFact(BaseModel):
    """A single fact extracted from a consultation transcript."""

    category: Literal["party", "fact", "claim", "opposing_claim", "evidence"] = Field(
        description="Category of the extracted fact"
    )
    statement: str = Field(
        description="Clear, concise statement of the fact"
    )
    source_segment_id: str = Field(
        description="ID of the transcript segment this fact was extracted from (e.g., 'seg_01')"
    )
    start_time: float = Field(
        description="Start timestamp (seconds) in the consultation audio"
    )
    end_time: float = Field(
        description="End timestamp (seconds) in the consultation audio"
    )
    confidence: Literal["high", "medium", "low"] = Field(
        description="Confidence level of the extraction"
    )
    needs_verification: bool = Field(
        description="Must be True for any name, date, amount, or statutory section"
    )


class ExtractedDate(BaseModel):
    """An important date extracted from a consultation transcript."""

    date_text: str = Field(
        description="Date as mentioned in the transcript (e.g., '2021', 'March 2022', 'last Friday')"
    )
    description: str = Field(
        description="What happened on this date"
    )
    is_approximate: bool = Field(
        description="True if the date is approximate or ambiguous"
    )
    source_segment_id: str = Field(
        description="ID of the transcript segment this date was mentioned in"
    )


class CaseBriefExtraction(BaseModel):
    """
    Complete structured extraction from a consultation transcript.
    Used as Gemini response_schema for case brief generation.
    """

    summary: str = Field(
        description="Concise 2-4 sentence summary of the consultation"
    )
    parties: list[str] = Field(
        description="List of parties involved (e.g., 'Ramesh Patil (Plaintiff)', 'Deshmukh (Defendant)')"
    )
    facts: list[ExtractedFact] = Field(
        description="All facts, claims, evidence, and party details extracted from the transcript"
    )
    important_dates: list[ExtractedDate] = Field(
        description="Important dates mentioned during the consultation"
    )
    missing_documents: list[str] = Field(
        description="Documents the advocate identified as missing or needed"
    )
    missing_information: list[str] = Field(
        description="Information gaps that need to be filled"
    )
    follow_up_questions: list[str] = Field(
        description="Questions the advocate should follow up on"
    )
    suggested_tasks: list[str] = Field(
        description="Actionable tasks suggested based on the consultation"
    )


# ═══════════════════════════════════════════════════════
#  HEARING UPDATE EXTRACTION  (from post-hearing dictation)
# ═══════════════════════════════════════════════════════

class HearingUpdateExtraction(BaseModel):
    """
    Structured extraction from a post-hearing dictation or update entry.
    """

    court_directions: list[str] = Field(
        description="Directions given by the court during the hearing"
    )
    next_hearing_date: Optional[str] = Field(
        default=None,
        description="Next hearing date in ISO YYYY-MM-DD format, resolved in Asia/Kolkata timezone",
    )
    orders_passed: Optional[str] = Field(
        default=None,
        description="Orders passed by the court, if any",
    )
    arguments_made: list[str] = Field(
        description="Key arguments presented during the hearing"
    )
    pending_tasks: list[str] = Field(
        description="Tasks arising from the hearing that need to be completed"
    )


# ═══════════════════════════════════════════════════════
#  VOICE COMMAND EXTRACTION  (from global voice bar)
# ═══════════════════════════════════════════════════════

class VoiceCommandExtraction(BaseModel):
    """
    Parsed intent from a natural-language voice command.
    E.g., 'Remind me to collect the 7/12 extract for the Patil case by Friday'
    """

    intent: Literal["create_task", "set_reminder", "unknown"] = Field(
        description="Detected intent of the voice command"
    )
    case_query: Optional[str] = Field(
        default=None,
        description="Case reference mentioned, for fuzzy-matching against user's assigned cases",
    )
    task_title: str = Field(
        description="Title for the task or reminder"
    )
    due_date: Optional[str] = Field(
        default=None,
        description="Due date in ISO YYYY-MM-DD format, resolved relative to current IST date",
    )


# ═══════════════════════════════════════════════════════
#  GROUNDED CASE Q&A  (scoped to a single case)
# ═══════════════════════════════════════════════════════

class Citation(BaseModel):
    """A citation linking an answer to its source material."""

    source_type: Literal["transcript", "document"] = Field(
        description="Whether the source is a transcript segment or an uploaded document"
    )
    source_label: str = Field(
        description="Human-readable label (e.g., 'Session #1', 'Sale_Deed.pdf')"
    )
    location: str = Field(
        description="Specific location (e.g., '00:19', 'p.1')"
    )
    quote: str = Field(
        description="Exact quote from the source that supports the answer"
    )


class GroundedQAResponse(BaseModel):
    """
    Answer to a case-specific question, strictly grounded in case records.
    If no matching record is found, answer MUST be:
    'Not found in the records. Confirm with the client.'
    """

    found_in_records: bool = Field(
        description="Whether the answer was found in the case records"
    )
    answer: str = Field(
        description=(
            "The answer. If found_in_records is False, this MUST be exactly: "
            "'Not found in the records. Confirm with the client.'"
        )
    )
    citations: list[Citation] = Field(
        description="Citations linking the answer to source material (empty if not found)"
    )


# ═══════════════════════════════════════════════════════
#  CLIENT UPDATE SCHEMA  (for regional-language updates)
# ═══════════════════════════════════════════════════════

class ClientUpdateGeneration(BaseModel):
    """
    Plain-language case update for the client in their preferred language.
    Uses ONLY advocate-verified facts.
    """

    update_text: str = Field(
        description="Plain-language, jargon-free update in the client's language"
    )
    language: str = Field(
        description="Language code of the generated update (en, hi, te)"
    )
    facts_used: list[str] = Field(
        description="List of verified fact IDs used to generate this update"
    )


# ═══════════════════════════════════════════════════════
#  HANDOVER COMPILATION SCHEMA
# ═══════════════════════════════════════════════════════

class HandoverCompilation(BaseModel):
    """Compiled handover package for case transfer between advocates."""

    case_background: str = Field(
        description="Comprehensive case background summary"
    )
    key_parties: list[str] = Field(
        description="All parties involved with their roles"
    )
    verified_facts_summary: str = Field(
        description="Summary of all advocate-verified facts"
    )
    timeline_summary: str = Field(
        description="Chronological summary of key events"
    )
    pending_items: list[str] = Field(
        description="All pending tasks, missing documents, and follow-ups"
    )
    critical_notes: list[str] = Field(
        description="Critical items the junior advocate must be aware of"
    )


# ═══════════════════════════════════════════════════════
#  STEP 2: COHERENT CASE SUMMARY  (Review & Approve First)
# ═══════════════════════════════════════════════════════

class CoherentCaseSummary(BaseModel):
    """
    Coherent narrative legal case summary generated immediately after voice input.
    The lawyer reviews, edits, and confirms this summary BEFORE structured extraction.
    """

    narrative_summary: str = Field(
        description=(
            "Coherent, well-organized legal narrative summarizing background, parties, "
            "what happened, sequence of events, nature of dispute, key allegations/claims, "
            "arguments, evidence mentioned, and current stage"
        )
    )
    background: str = Field(description="Brief background of the matter")
    parties_overview: list[str] = Field(
        description="Parties and key individuals involved with their roles"
    )
    nature_of_dispute: str = Field(
        description="Legal nature of the dispute (e.g., Civil - Property Possession & Injunction)"
    )
    sequence_of_events: list[str] = Field(
        description="Chronological narrative steps of what actually happened"
    )
    key_allegations_and_claims: list[str] = Field(
        description="Main allegations, claims, and relief sought"
    )
    arguments_and_defenses: list[str] = Field(
        description="Arguments or opposing positions mentioned by parties"
    )
    evidence_mentioned: list[str] = Field(
        description="Documents, notices, or evidence referenced in the conversation"
    )
    current_stage: str = Field(
        description="Current legal stage or procedural status, if mentioned"
    )


# ═══════════════════════════════════════════════════════
#  STEP 4: 12-PART STRUCTURED CASE SNAPSHOT
# ═══════════════════════════════════════════════════════

class SnapshotItem(BaseModel):
    """A single structured entry with explicit vs inferred vs missing provenance."""

    statement: str = Field(description="Concise legal statement")
    source_basis: Literal[
        "explicitly_mentioned", "ai_inferred", "missing_needs_confirmation"
    ] = Field(
        description=(
            "Whether this was explicitly stated by the lawyer/client, inferred by AI, "
            "or is missing information requiring confirmation"
        )
    )
    source_segment_id: str = Field(
        default="seg_01",
        description="Primary source segment ID where mentioned (if applicable)",
    )
    start_time: float = Field(default=0.0)
    end_time: float = Field(default=0.0)


class CaseSnapshotExtraction(BaseModel):
    """
    Complete 12-section legal case snapshot generated AFTER the lawyer approves the summary.
    """

    case_title: str = Field(description="1. Case Title / Case Name")
    case_type: str = Field(description="2. Case Type / Nature of Matter")
    parties_involved: list[str] = Field(
        description="3. Parties Involved (Plaintiff, Defendant, Petitioner, Respondent)"
    )
    important_people_and_roles: list[str] = Field(
        description="4. Important People and Their Roles (witnesses, brokers, officials)"
    )
    important_dates_and_timeline: list[ExtractedDate] = Field(
        description="5. Important Dates and Timeline of Events"
    )
    key_facts: list[SnapshotItem] = Field(
        description="6. Key Facts of the Case"
    )
    main_allegations_and_claims: list[SnapshotItem] = Field(
        description="7. Main Allegations / Claims and opposing positions"
    )
    important_evidence_and_documents: list[SnapshotItem] = Field(
        description="8. Important Evidence and Documents"
    )
    key_legal_issues: list[SnapshotItem] = Field(
        description="9. Key Legal Issues (issues to be determined)"
    )
    important_highlights: list[str] = Field(
        description="10. Important Highlights for quick courtroom reference"
    )
    current_case_status: str = Field(
        description="11. Current Case Status / Stage"
    )
    missing_information: list[str] = Field(
        description="12. Missing Information / Details Requiring Clarification"
    )
    follow_up_questions: list[str] = Field(
        description="Targeted follow-up questions for the advocate/client"
    )
    suggested_tasks: list[str] = Field(
        description="Actionable next tasks suggested by AI"
    )


# ═══════════════════════════════════════════════════════
#  STEP 5: LEGAL DOCUMENT GENERATION
# ═══════════════════════════════════════════════════════

LegalDocType = Literal[
    "case_brief",
    "case_summary",
    "consultation_notes",
    "legal_notice",
    "affidavit_draft",
    "petition_draft",
    "chronology_of_events",
    "preparation_notes",
]


class LegalDocumentDraft(BaseModel):
    """Properly formatted Indian legal document draft generated from approved case records."""

    doc_type: LegalDocType = Field(description="Type of legal document generated")
    title: str = Field(description="Formal legal title of the document")
    formatted_content: str = Field(
        description=(
            "Complete, properly formatted Indian legal document using standard headings, "
            "cause title/notice header where appropriate, numbered paragraphs, and "
            "[TO BE FILLED / CONFIRM] placeholders for any missing details"
        )
    )
    missing_placeholders: list[str] = Field(
        description="Details the lawyer should fill in or verify before finalizing"
    )
