"""
CaseSaathi Stage 2: LLMProvider — Gemini Structured Outputs & Deterministic MockLLMProvider.

Both providers strictly validate every output against the Pydantic v2 schemas
defined in `schemas/ai_schemas.py`.
"""

from __future__ import annotations

import abc
import asyncio
import hashlib
import logging
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional, Type, TypeVar
from zoneinfo import ZoneInfo

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
from pydantic import BaseModel, ValidationError

from config import settings
from schemas.ai_schemas import (
    CaseBriefExtraction,
    CaseSnapshotExtraction,
    Citation,
    ClientUpdateGeneration,
    CoherentCaseSummary,
    ExtractedDate,
    ExtractedFact,
    GroundedQAResponse,
    HandoverCompilation,
    HearingUpdateExtraction,
    LegalDocType,
    LegalDocumentDraft,
    SnapshotItem,
    VoiceCommandExtraction,
)

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
SchemaT = TypeVar("SchemaT", bound=BaseModel)

NOT_FOUND_QA_ANSWER = "Not found in the records. Confirm with the client."


# ═══════════════════════════════════════════════════════
#  SHARED UTILITIES (DATE RESOLUTION & DETERMINISTIC EMBEDDING)
# ═══════════════════════════════════════════════════════

def current_ist_date() -> date:
    """Return today's date in Asia/Kolkata."""
    return datetime.now(IST).date()


def resolve_relative_ist_date(text: str, base_date: Optional[date] = None) -> Optional[str]:
    """
    Resolve relative Indian calendar phrases ('today', 'tomorrow', 'by Friday',
    'next Monday', 'next week', 'in 5 days', 'YYYY-MM-DD', '15 December') in Asia/Kolkata.
    """
    ref = base_date or current_ist_date()
    low = text.lower()

    # Explicit ISO date
    iso_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", low)
    if iso_match:
        return iso_match.group(1)

    if "day after tomorrow" in low or "parso" in low:
        return (ref + timedelta(days=2)).isoformat()
    if "tomorrow" in low or "kal" in low:
        return (ref + timedelta(days=1)).isoformat()
    if "today" in low or "aaj" in low:
        return ref.isoformat()

    in_days = re.search(r"in\s+(\d+)\s+days?", low)
    if in_days:
        return (ref + timedelta(days=int(in_days.group(1)))).isoformat()

    in_weeks = re.search(r"in\s+(\d+)\s+weeks?", low)
    if in_weeks:
        return (ref + timedelta(weeks=int(in_weeks.group(1)))).isoformat()

    if "next week" in low or "agla hafta" in low:
        return (ref + timedelta(days=7)).isoformat()

    weekdays = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    for name, target_wd in weekdays.items():
        if name in low:
            delta = (target_wd - ref.weekday()) % 7
            if delta == 0 or f"next {name}" in low:
                delta += 7
            return (ref + timedelta(days=delta)).isoformat()

    # DD Month or Month DD
    months = {
        "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
        "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
        "august": 8, "aug": 8, "september": 9, "sep": 9, "october": 10, "oct": 10,
        "november": 11, "nov": 11, "december": 12, "dec": 12,
    }
    m1 = re.search(r"\b(\d{1,2})\s+(" + "|".join(months.keys()) + r")(?:\s+(20\d{2}))?\b", low)
    if m1:
        day_num = int(m1.group(1))
        month_num = months[m1.group(2)]
        year_num = int(m1.group(3)) if m1.group(3) else ref.year
        try:
            candidate = date(year_num, month_num, day_num)
            if candidate < ref and not m1.group(3):
                candidate = date(year_num + 1, month_num, day_num)
            return candidate.isoformat()
        except ValueError:
            pass

    return None


def deterministic_embedding(text: str, dim: int = settings.EMBEDDING_DIMENSION) -> list[float]:
    """
    Generate a deterministic, L2-normalized 768-d feature vector from text tokens
    and character trigrams so pgvector cosine similarity works meaningfully in Demo Mode.
    """
    vec = [0.0] * dim
    cleaned = re.sub(r"[^\w\s/]", " ", (text or "").lower())
    tokens = [t for t in cleaned.split() if len(t) > 1]
    features = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            features.extend(tok[i : i + 3] for i in range(len(tok) - 2))

    if not features:
        vec[0] = 1.0
        return vec

    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 2.0 if feat in tokens else 0.5
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def _needs_verification_check(statement: str) -> bool:
    """Enforce rule: True for any name, date, amount, or statutory section."""
    patterns = [
        r"\b(19|20)\d{2}\b",
        r"\b\d+\s*(sq\.?\s*ft|square\s*feet|acre|lakhs?|crores?|rupees?|rs\.?|months?|days?|years?)\b",
        r"₹|\bINR\b",
        r"\b(section|sec\.?|bns|bnss|crpc|ipc|cpc|fir|article|act)\b",
        r"\b\d+/\d+\b",
        r"\b(patil|deshmukh|reddy|rao|sharma|verma|kulkarni|kothrud|banjara|pune|hyderabad)\b",
    ]
    low = statement.lower()
    return any(re.search(p, low) for p in patterns) or bool(re.search(r"\b[A-Z][a-z]{2,}\b", statement))


# ═══════════════════════════════════════════════════════
#  PROVIDER INTERFACE
# ═══════════════════════════════════════════════════════

class LLMProvider(abc.ABC):
    """Abstract interface for Stage 2 Structured Output LLM operations."""

    provider_name: str = "base"

    @abc.abstractmethod
    async def extract_case_brief(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseBriefExtraction:
        """Extract structured case brief, facts, dates, missing docs & tasks."""

    @abc.abstractmethod
    async def extract_hearing_update(
        self,
        dictation_text: str,
        case_context: Optional[dict[str, Any]] = None,
    ) -> HearingUpdateExtraction:
        """Extract court directions, next date, orders & tasks from post-hearing dictation."""

    @abc.abstractmethod
    async def parse_voice_command(
        self,
        command_text: str,
        user_cases: list[dict[str, Any]],
        current_ist_date_str: Optional[str] = None,
    ) -> VoiceCommandExtraction:
        """Parse a natural-language voice command into structured intent."""

    @abc.abstractmethod
    async def answer_case_qa(
        self,
        question: str,
        context_chunks: list[dict[str, Any]],
        similarity_threshold: float = settings.QA_SIMILARITY_THRESHOLD,
    ) -> GroundedQAResponse:
        """Answer a case-specific question strictly grounded in retrieved chunks."""

    @abc.abstractmethod
    async def generate_client_update(
        self,
        verified_facts: list[dict[str, Any]],
        case_info: dict[str, Any],
        target_language: str,
    ) -> ClientUpdateGeneration:
        """Generate a plain-language client update in EN/HI/TE using ONLY verified facts."""

    @abc.abstractmethod
    async def compile_handover(
        self,
        case_data: dict[str, Any],
        senior_instructions: Optional[str] = None,
    ) -> HandoverCompilation:
        """Compile a senior-to-junior case handover package."""

    @abc.abstractmethod
    async def generate_case_summary(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
        guidance_notes: Optional[str] = None,
    ) -> CoherentCaseSummary:
        """Step 2: Generate a coherent narrative case summary BEFORE line-by-line extraction."""

    @abc.abstractmethod
    async def extract_case_snapshot(
        self,
        approved_summary: str,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseSnapshotExtraction:
        """Step 4: Extract the 12-section structured legal case snapshot after summary confirmation."""

    @abc.abstractmethod
    async def generate_legal_document(
        self,
        doc_type: LegalDocType,
        approved_summary: str,
        snapshot: Optional[dict[str, Any]],
        case_info: dict[str, Any],
        verified_facts: list[dict[str, Any]],
        custom_instructions: Optional[str] = None,
    ) -> LegalDocumentDraft:
        """Step 5: Generate a properly formatted Indian legal document draft."""

    @abc.abstractmethod
    async def embed_text(self, text: str) -> list[float]:
        """Return a 768-dimensional embedding vector."""


# ═══════════════════════════════════════════════════════
#  MOCK LLM PROVIDER (ZERO-KEY DEMO MODE)
# ═══════════════════════════════════════════════════════

class MockLLMProvider(LLMProvider):
    """
    Deterministic, rule-based + pre-authored structured JSON provider.
    Always produces objects validated by the exact Pydantic schemas used by Gemini.
    """

    provider_name = "mock"

    async def extract_case_brief(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseBriefExtraction:
        # Filter out off-the-record gaps and empty silence placeholders
        active_segs = [
            s for s in segments
            if "[OFF THE RECORD" not in (s.get("original_text") or "").upper()
            and "(NO SPEECH DETECTED)" not in (s.get("original_text") or "").upper()
            and (s.get("edited_text") or s.get("translated_text") or s.get("original_text") or "").strip()
        ]
        if not active_segs:
            active_segs = segments

        full_text = " ".join(
            (s.get("edited_text") or s.get("translated_text") or s.get("original_text") or "")
            for s in active_segs
        )
        low = full_text.lower()

        facts: list[ExtractedFact] = []
        dates: list[ExtractedDate] = []
        parties: list[str] = []
        missing_docs: list[str] = []
        missing_info: list[str] = []
        follow_ups: list[str] = []
        tasks: list[str] = []

        if case_context and case_context.get("client_name"):
            parties.append(f"{case_context['client_name']} (Client / Plaintiff)")

        # Stitch adjacent active segments into full sentences so 5s chunks never turn into 1-line spam
        stitched_parts: list[str] = []
        seg_spans: list[tuple[int, int, dict[str, Any]]] = []
        cursor = 0
        for seg in active_segs:
            raw_t = (
                seg.get("edited_text")
                or seg.get("translated_text")
                or seg.get("original_text")
                or ""
            ).strip()
            if not raw_t or raw_t.lower() == "(no speech detected)":
                continue
            if stitched_parts:
                cursor += 1  # space separator
            start_pos = cursor
            stitched_parts.append(raw_t)
            cursor += len(raw_t)
            seg_spans.append((start_pos, cursor, seg))

        stitched_text = " ".join(stitched_parts)
        raw_sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", stitched_text)
            if s.strip()
        ]

        _meta_chatter_re = re.compile(
            r"^(i want to record|please record|let'?s start|thank you|hello|hi|namaste|namaskaram|"
            r"good morning|okay|actually|so what do you think|how we should proceed|what am i)\b",
            re.IGNORECASE,
        )

        # Find which source segment owns a sentence by character offset
        search_from = 0
        for sent in raw_sentences:
            idx = stitched_text.find(sent, search_from)
            if idx == -1:
                idx = 0
            else:
                search_from = idx + len(sent)

            matched_seg = active_segs[0] if active_segs else {}
            for sp_start, sp_end, seg in seg_spans:
                if sp_start <= idx < sp_end:
                    matched_seg = seg
                    break

            s_low = sent.lower()
            words = sent.split()
            if _meta_chatter_re.search(s_low) and len(words) < 16 and not any(
                k in s_low for k in ["deshmukh", "patil", "reddy", "rao", "encroach", "lease", "notice", "fir"]
            ):
                continue
            if len(words) < 5 and not _needs_verification_check(sent):
                continue

            seg_id = matched_seg.get("source_segment_id", "seg_01")
            start_t = float(matched_seg.get("start_time", 0.0))
            end_t = float(matched_seg.get("end_time", start_t + 5.0))
            seg_conf = float(matched_seg.get("confidence", 0.92))
            conf_label = "high" if seg_conf >= 0.88 else ("medium" if seg_conf >= 0.72 else "low")

            if any(k in s_low for k in ["7/12", "sale deed", "panchnama", "fir", "lease agreement", "registered", "receipt", "legal notice", "notice", "document"]):
                cat = "evidence"
            elif any(k in s_low for k in ["stay order", "injunction", "eviction", "recovery", "damages", "claim", "seek", "relief"]):
                cat = "claim"
            elif any(k in s_low for k in ["counter", "not responded", "did not respond", "opposing", "defendant claims", "respondent", "refused", "denied"]):
                cat = "opposing_claim"
            elif any(k in s_low for k in ["client's name", "client name", "plaintiff", "defendant", "landlord", "tenant", "resident of", "from nashik", "from pune"]):
                cat = "party"
            else:
                cat = "fact"

            statement = sent if len(sent) <= 240 else sent[:237].rstrip() + "..."
            facts.append(
                ExtractedFact(
                    category=cat,
                    statement=statement,
                    source_segment_id=seg_id,
                    start_time=start_t,
                    end_time=end_t,
                    confidence=conf_label,
                    needs_verification=_needs_verification_check(statement) or conf_label != "high",
                )
            )

            for m in re.finditer(
                r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}|"
                r"\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)|"
                r"20\d{2})\b",
                sent,
                re.IGNORECASE,
            ):
                date_str = m.group(1)
                is_approx = len(date_str) == 4
                dates.append(
                    ExtractedDate(
                        date_text=date_str,
                        description=statement[:140],
                        is_approximate=is_approx,
                        source_segment_id=seg_id,
                    )
                )

            if len(facts) >= 8:
                break

        # Populate domain-specific parties, missing docs, follow-ups, tasks
        if "deshmukh" in low or "7/12" in low or "encroach" in low:
            if not any("deshmukh" in p.lower() for p in parties):
                parties.append("Deshmukh (Defendant / Alleged Encroacher)")
            missing_docs.extend([
                "Updated 7/12 Utara (land extract) from tehsildar's office",
                "Government-approved surveyor demarcation report",
            ])
            missing_info.extend([
                "Witness full name and contact details (unclear due to background noise)",
                "Current status of investigation on FIR 234/2021",
            ])
            follow_ups.extend([
                "Confirm witness name mentioned during noisy corridor segment",
                "Verify whether any prior legal notice was served on Deshmukh",
            ])
            tasks.extend([
                "Apply for certified 7/12 extract at Kothrud tehsildar office",
                "Draft and file urgent stay order & permanent injunction application",
            ])
        elif "lease" in low or "rent" in low or "sublease" in low or "rao" in low:
            if not any("rao" in p.lower() for p in parties):
                parties.append("Rao (Defendant / Tenant)")
            missing_docs.extend([
                "Registered 2020 commercial lease agreement copy",
                "Bank statements / rent ledger for last 18 months",
                "Photographic proof of unauthorized garments shop sublease",
            ])
            missing_info.extend([
                "Sub-Registrar registration number of the 2020 lease deed",
                "Exact Clause 7 wording and lock-in period terms",
            ])
            follow_ups.extend([
                "Confirm exact date of last rent payment received from Rao",
                "Obtain name and proprietor details of the sublessee garments shop",
            ])
            tasks.extend([
                "Issue statutory eviction & arrears notice under Section 106, Transfer of Property Act",
                "Compile rent arrears schedule totaling ₹9,00,000 for plaint annexure",
            ])
        else:
            missing_docs.append("Supporting documentary evidence referenced in consultation")
            missing_info.append("Verify exact dates, party full names, and statutory citations")
            follow_ups.append("Confirm all dates and document reference numbers with client")
            tasks.append("Review extracted facts and verify client-provided document copies")

        case_title = (case_context or {}).get("title", "Consultation Summary")
        summary = (
            f"AI-structured summary for {case_title}: Captured {len(active_segs)} dialogue segments "
            f"covering {len(facts)} extracted items and {len(dates)} key date references. "
            f"Immediate priorities include {', '.join(tasks[:2])}."
        )

        return CaseBriefExtraction(
            summary=summary,
            parties=parties or ["Client (Plaintiff)", "Opposing Party (Defendant)"],
            facts=facts,
            important_dates=dates,
            missing_documents=missing_docs,
            missing_information=missing_info,
            follow_up_questions=follow_ups,
            suggested_tasks=tasks,
        )

    async def extract_hearing_update(
        self,
        dictation_text: str,
        case_context: Optional[dict[str, Any]] = None,
    ) -> HearingUpdateExtraction:
        text = dictation_text.strip()
        low = text.lower()
        next_date = resolve_relative_ist_date(text)
        if not next_date:
            next_date = (current_ist_date() + timedelta(days=14)).isoformat()

        directions: list[str] = []
        arguments: list[str] = []
        tasks: list[str] = []
        orders: Optional[str] = None

        sentences = [s.strip() for s in re.split(r"[.\n]+", text) if s.strip()]
        for sent in sentences:
            s_low = sent.lower()
            if any(k in s_low for k in ["order", "status quo", "stay", "injunction", "directed interim", "granted", "adjourned"]):
                if not orders and any(k in s_low for k in ["order", "status quo", "interim", "injunction", "adjourned"]):
                    orders = sent
                else:
                    directions.append(sent)
            elif any(k in s_low for k in ["direct", "court asked", "judge", "submit", "produce", "file within"]):
                directions.append(sent)
            elif any(k in s_low for k in ["argu", "submitted", "counsel", "contended", "pleaded"]):
                arguments.append(sent)
            elif any(k in s_low for k in ["task", "need to", "must", "collect", "obtain", "prepare", "serve", "draft"]):
                tasks.append(sent)

        if not directions:
            directions = [
                "Parties directed to file supporting documents and affidavits before the next date",
                "Matter listed for arguments on pending application",
            ]
        if not arguments:
            arguments = [
                "Advocate pressed for urgent protective relief citing documentary record",
            ]
        if not orders:
            orders = "Interim status quo to continue until next date of hearing" if "status quo" in low else "Matter adjourned for filing of documents and further arguments"
        if not tasks:
            tasks = [
                "File compliance affidavit and certified document copies before next hearing",
                "Notify client of updated hearing date and required documents",
            ]

        return HearingUpdateExtraction(
            court_directions=directions,
            next_hearing_date=next_date,
            orders_passed=orders,
            arguments_made=arguments,
            pending_tasks=tasks,
        )

    async def parse_voice_command(
        self,
        command_text: str,
        user_cases: list[dict[str, Any]],
        current_ist_date_str: Optional[str] = None,
    ) -> VoiceCommandExtraction:
        base_d = (
            date.fromisoformat(current_ist_date_str)
            if current_ist_date_str
            else current_ist_date()
        )
        text = command_text.strip()
        low = text.lower()

        if any(k in low for k in ["remind", "reminder", "alert"]):
            intent = "set_reminder"
        elif any(k in low for k in ["task", "todo", "collect", "file", "draft", "call", "obtain", "send", "prepare", "submit", "check"]):
            intent = "create_task"
        else:
            intent = "create_task" if len(text.split()) >= 3 else "unknown"

        # Match case reference from user's cases
        matched_query: Optional[str] = None
        for c in user_cases:
            title_words = [w.lower() for w in re.findall(r"[A-Za-z0-9/]+", c.get("title", "")) if len(w) > 3]
            c_num = c.get("case_number", "").lower()
            client_name = (c.get("client_name") or "").lower()
            if c_num and c_num in low:
                matched_query = c.get("case_number")
                break
            for w in title_words + client_name.split():
                if len(w) > 3 and w in low:
                    matched_query = w
                    break
            if matched_query:
                break

        due = resolve_relative_ist_date(text, base_date=base_d)

        # Clean task title
        cleaned_title = re.sub(
            r"^(please\s+)?(remind\s+me\s+(?:to|about|of|for)|create\s+(?:a\s+)?task\s+(?:to|for)|add\s+(?:a\s+)?task\s+(?:to|for)|set\s+(?:a\s+)?reminder\s+(?:to|about|for))\s+",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        cleaned_title = re.sub(
            r"\s+(for\s+the\s+\w+\s+case|in\s+the\s+\w+\s+case)?\s*(this\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|by\s+\w+|tomorrow|today|next\s+\w+|on\s+\d+.*)$",
            "",
            cleaned_title,
            flags=re.IGNORECASE,
        ).strip()
        if not cleaned_title:
            cleaned_title = text

        return VoiceCommandExtraction(
            intent=intent,
            case_query=matched_query,
            task_title=cleaned_title[:1].upper() + cleaned_title[1:],
            due_date=due,
        )

    async def answer_case_qa(
        self,
        question: str,
        context_chunks: list[dict[str, Any]],
        similarity_threshold: float = settings.QA_SIMILARITY_THRESHOLD,
    ) -> GroundedQAResponse:
        if not context_chunks:
            return GroundedQAResponse(
                found_in_records=False,
                answer=NOT_FOUND_QA_ANSWER,
                citations=[],
            )

        # Filter chunks meeting threshold
        qualified = [
            c for c in context_chunks
            if float(c.get("score", 0.0)) >= similarity_threshold
        ]
        if not qualified:
            return GroundedQAResponse(
                found_in_records=False,
                answer=NOT_FOUND_QA_ANSWER,
                citations=[],
            )

        top = qualified[:3]
        citations: list[Citation] = []
        snippets: list[str] = []
        for ch in top:
            src_type = ch.get("source_type", "transcript")
            src_label = ch.get("source_label", "Session #1")
            location = ch.get("location", "00:00")
            quote = (ch.get("text") or "").strip()
            citations.append(
                Citation(
                    source_type=src_type,
                    source_label=src_label,
                    location=location,
                    quote=quote[:280],
                )
            )
            snippets.append(f"{quote} [{src_label}, {location}]")

        answer = "Based on the case records: " + " ".join(snippets)
        return GroundedQAResponse(
            found_in_records=True,
            answer=answer,
            citations=citations,
        )

    async def generate_client_update(
        self,
        verified_facts: list[dict[str, Any]],
        case_info: dict[str, Any],
        target_language: str,
    ) -> ClientUpdateGeneration:
        lang = (target_language or "en").lower()[:2]
        client_name = case_info.get("client_name", "Client")
        case_number = case_info.get("case_number", "")
        court = case_info.get("court", "")
        next_hearing = case_info.get("next_hearing_date") or "To be scheduled"
        fact_ids = [str(f["id"]) for f in verified_facts]
        bullet_lines = [f"• {f['statement']}" for f in verified_facts[:5]]
        facts_block = "\n".join(bullet_lines)

        if lang == "hi":
            text = (
                f"नमस्ते {client_name} जी,\n\n"
                f"आपके मामले ({case_number}, {court}) की सत्यापित स्थिति की जानकारी नीचे दी जा रही है:\n\n"
                f"मुख्य सत्यापित बिंदु:\n{facts_block}\n\n"
                f"अगली सुनवाई की संभावित तारीख: {next_hearing}।\n"
                f"कृपया किसी भी प्रश्न या दस्तावेज़ के लिए हमारे कार्यालय से संपर्क करें।\n\n"
                f"— केससाथी (Advocate Office)"
            )
        elif lang == "te":
            text = (
                f"నమస్కారం {client_name} గారు,\n\n"
                f"మీ కేసు ({case_number}, {court}) యొక్క ధృవీకరించబడిన వివరాల సమాచారం:\n\n"
                f"ముఖ్యమైన ధృవీకరించబడిన అంశాలు:\n{facts_block}\n\n"
                f"తదుపరి విచారణ తేదీ: {next_hearing}.\n"
                f"ఏవైనా సందేహాలు లేదా పత్రాల కోసం దయచేసి మా కార్యాలయాన్ని సంప్రదించండి.\n\n"
                f"— కేస్‌సాథీ (Advocate Office)"
            )
        elif lang == "mr":
            text = (
                f"नमस्कार {client_name} जी,\n\n"
                f"तुमच्या प्रकरणाची ({case_number}, {court}) वकील-सत्यापित सद्यस्थिती खालीलप्रमाणे आहे:\n\n"
                f"महत्त्वाचे सत्यापित मुद्दे:\n{facts_block}\n\n"
                f"पुढील सुनावणीची तारीख: {next_hearing}.\n"
                f"काही प्रश्न किंवा कागदपत्रे असल्यास कृपया आमच्या कार्यालयाशी संपर्क साधा.\n\n"
                f"— के साथी (Advocate Office)"
            )
        elif lang == "ta":
            text = (
                f"வணக்கம் {client_name} அவர்களே,\n\n"
                f"உங்கள் வழக்கு ({case_number}, {court}) தொடர்பான வழக்கறிஞரால் சரிபார்க்கப்பட்ட தகவல்:\n\n"
                f"முக்கிய சரிபார்க்கப்பட்ட விவரங்கள்:\n{facts_block}\n\n"
                f"அடுத்த விசாரணை தேதி: {next_hearing}.\n"
                f"ஏதேனும் கேள்விகள் அல்லது ஆவணங்கள் இருந்தால் எங்கள் அலுவலகத்தைத் தொடர்பு கொள்ளவும்.\n\n"
                f"— கே சாதி (Advocate Office)"
            )
        else:
            lang = "en"
            text = (
                f"Dear {client_name},\n\n"
                f"Here is an advocate-verified status update on your matter ({case_number} at {court}):\n\n"
                f"Verified Case Points:\n{facts_block}\n\n"
                f"Next Hearing Date: {next_hearing}.\n"
                f"Please contact our office if you have any questions or documents to share.\n\n"
                f"— CaseSaathi Advocate Office"
            )

        return ClientUpdateGeneration(
            update_text=text,
            language=lang,
            facts_used=fact_ids,
        )

    async def compile_handover(
        self,
        case_data: dict[str, Any],
        senior_instructions: Optional[str] = None,
    ) -> HandoverCompilation:
        title = case_data.get("title", "Legal Matter")
        case_num = case_data.get("case_number", "")
        court = case_data.get("court", "")
        verified_facts = case_data.get("verified_facts", [])
        unverified_count = case_data.get("unverified_count", 0)
        timeline = case_data.get("timeline_events", [])
        missing_docs = case_data.get("missing_documents", [])
        pending_tasks = case_data.get("pending_tasks", [])
        parties = case_data.get("parties", []) or [
            f"{case_data.get('client_name', 'Client')} (Client)"
        ]

        background = (
            f"Case {case_num} ({title}) pending before {court}. "
            f"Currently {len(verified_facts)} facts are advocate-verified and "
            f"{unverified_count} extracted facts still require verification."
        )
        facts_summary = (
            " | ".join(f["statement"] for f in verified_facts[:6])
            if verified_facts
            else "No facts have been verified yet — review consultation transcript carefully."
        )
        timeline_summary = (
            " → ".join(f"{t['date_text']}: {t['description'][:80]}" for t in timeline[:6])
            if timeline
            else "No verified timeline events recorded yet."
        )
        pending_items = list(missing_docs) + [
            f"Task: {t['title']} (Due: {t.get('due_date') or 'TBD'})" for t in pending_tasks
        ]
        critical_notes = []
        if senior_instructions:
            critical_notes.append(f"Senior Instructions: {senior_instructions}")
        if unverified_count > 0:
            critical_notes.append(
                f"{unverified_count} AI-extracted facts remain unverified — verify against source audio/transcript before relying in court."
            )
        if missing_docs:
            critical_notes.append(
                f"Critical missing documents ({len(missing_docs)}): {', '.join(missing_docs[:2])}"
            )

        return HandoverCompilation(
            case_background=background,
            key_parties=parties,
            verified_facts_summary=facts_summary,
            timeline_summary=timeline_summary,
            pending_items=pending_items or ["Review case folder and prepare for upcoming date"],
            critical_notes=critical_notes or ["Confirm hearing readiness 48 hours prior to court date"],
        )

    async def generate_case_summary(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
        guidance_notes: Optional[str] = None,
    ) -> CoherentCaseSummary:
        brief = await self.extract_case_brief(segments, case_context=case_context)
        case_title = (case_context or {}).get("title", "Legal Matter")
        client_name = (case_context or {}).get("client_name") or "the client"
        court = (case_context or {}).get("court") or "appropriate court"
        case_type = (case_context or {}).get("case_type") or "Civil Dispute"

        fact_lines = [f.statement for f in brief.facts if f.category in ("fact", "party")]
        claim_lines = [f.statement for f in brief.facts if f.category == "claim"]
        opposing_lines = [f.statement for f in brief.facts if f.category == "opposing_claim"]
        ev_lines = [f.statement for f in brief.facts if f.category == "evidence"]

        events_text = " ".join(fact_lines[:5]) or brief.summary
        claims_text = " ".join(claim_lines[:3]) or "Relief and protective remedies based on the facts narrated."
        ev_text = ", ".join(ev_lines[:4]) if ev_lines else "Documentary records discussed during consultation."

        narrative = (
            f"Matter Overview ({case_title} — {case_type} before {court}):\n\n"
            f"Background & Parties: Consultation with {client_name} involving {', '.join(brief.parties)}. "
            f"{events_text}\n\n"
            f"Claims & Legal Position: {claims_text} "
            f"{('Opposing Position / Issues: ' + ' '.join(opposing_lines[:2])) if opposing_lines else ''}\n\n"
            f"Evidence & Next Steps: Key evidence referenced includes {ev_text} "
            f"Immediate gaps to verify: {', '.join(brief.missing_documents[:2] or ['Supporting records'])}."
        ).strip()
        if guidance_notes:
            narrative += f"\n\nAdvocate Review Note Applied: {guidance_notes.strip()}"

        return CoherentCaseSummary(
            narrative_summary=narrative,
            background=f"Consultation concerning {case_title} ({case_type}) before {court}.",
            parties_overview=brief.parties,
            nature_of_dispute=case_type,
            sequence_of_events=fact_lines[:6] or [brief.summary],
            key_allegations_and_claims=claim_lines[:4] or ["Seeking appropriate legal relief based on narrated facts."],
            arguments_and_defenses=opposing_lines[:4] or ["To be verified upon receipt of reply/written statement."],
            evidence_mentioned=ev_lines[:5] or ["Consultation statements; supporting documents to be collected."],
            current_stage="Initial consultation & preparation stage (pending document verification).",
        )

    async def extract_case_snapshot(
        self,
        approved_summary: str,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseSnapshotExtraction:
        # Combine approved summary as an authoritative high-signal segment with transcript context
        synthetic_seg = {
            "source_segment_id": segments[0].get("source_segment_id", "seg_01") if segments else "seg_01",
            "speaker": "Advocate",
            "language": "EN",
            "original_text": approved_summary,
            "translated_text": approved_summary,
            "start_time": 0.0,
            "end_time": float(segments[-1].get("end_time", 30.0)) if segments else 30.0,
            "confidence": 0.96,
        }
        brief = await self.extract_case_brief(
            segments if segments else [synthetic_seg],
            case_context=case_context,
        )
        # Also parse sentences from approved summary if transcript had sparse segments
        summary_sents = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", approved_summary)
            if len(s.strip().split()) >= 5
        ]
        key_facts = [
            SnapshotItem(
                statement=f.statement,
                source_basis="explicitly_mentioned",
                source_segment_id=f.source_segment_id,
                start_time=f.start_time,
                end_time=f.end_time,
            )
            for f in brief.facts
            if f.category in ("fact", "party")
        ]
        if not key_facts:
            key_facts = [
                SnapshotItem(statement=s, source_basis="explicitly_mentioned")
                for s in summary_sents[:4]
            ]

        claims = [
            SnapshotItem(
                statement=f.statement,
                source_basis="explicitly_mentioned",
                source_segment_id=f.source_segment_id,
                start_time=f.start_time,
                end_time=f.end_time,
            )
            for f in brief.facts
            if f.category in ("claim", "opposing_claim")
        ]
        if not claims:
            claims = [
                SnapshotItem(
                    statement="Appropriate civil/protective relief based on verified consultation narrative.",
                    source_basis="ai_inferred",
                )
            ]

        evidence = [
            SnapshotItem(
                statement=f.statement,
                source_basis="explicitly_mentioned",
                source_segment_id=f.source_segment_id,
                start_time=f.start_time,
                end_time=f.end_time,
            )
            for f in brief.facts
            if f.category == "evidence"
        ]
        for md in brief.missing_documents[:2]:
            evidence.append(
                SnapshotItem(
                    statement=f"Needed / Missing: {md}",
                    source_basis="missing_needs_confirmation",
                )
            )

        case_title = (case_context or {}).get("title", "Legal Matter")
        case_type = (case_context or {}).get("case_type", "Civil / Legal Dispute")
        issues = [
            SnapshotItem(
                statement=f"Determination of legal rights, liability, and relief regarding {case_title}.",
                source_basis="ai_inferred",
            ),
            SnapshotItem(
                statement="Admissibility and verification of documentary title/notice records.",
                source_basis="ai_inferred",
            ),
        ]

        return CaseSnapshotExtraction(
            case_title=case_title,
            case_type=case_type,
            parties_involved=brief.parties,
            important_people_and_roles=brief.parties + ["Advocate-on-Record (Counsel)"],
            important_dates_and_timeline=brief.important_dates,
            key_facts=key_facts,
            main_allegations_and_claims=claims,
            important_evidence_and_documents=evidence,
            key_legal_issues=issues,
            important_highlights=[
                f"Summary confirmed: {approved_summary[:180].rstrip()}...",
                f"Next hearing / milestone: {(case_context or {}).get('next_hearing_date') or 'To be scheduled'}",
            ],
            current_case_status="Active — Summary Confirmed & Snapshot Extracted",
            missing_information=brief.missing_information or brief.missing_documents,
            follow_up_questions=brief.follow_up_questions,
            suggested_tasks=brief.suggested_tasks,
        )

    async def generate_legal_document(
        self,
        doc_type: LegalDocType,
        approved_summary: str,
        snapshot: Optional[dict[str, Any]],
        case_info: dict[str, Any],
        verified_facts: list[dict[str, Any]],
        custom_instructions: Optional[str] = None,
    ) -> LegalDocumentDraft:
        case_num = case_info.get("case_number") or "[CASE NO. TO BE FILLED]"
        title = case_info.get("title") or "Legal Matter"
        court = case_info.get("court") or "[COURT NAME]"
        client_name = case_info.get("client_name") or "[CLIENT NAME]"
        today_str = current_ist_date().strftime("%d %B %Y")
        parties = (snapshot or {}).get("parties_involved") or [f"{client_name} (Plaintiff / Client)"]
        facts_lines = [f"{i + 1}. {f['statement']}" for i, f in enumerate(verified_facts)] or [
            f"1. {approved_summary}"
        ]
        missing = (snapshot or {}).get("missing_information") or [
            "Confirm exact dates, addresses, and document exhibit numbers before filing"
        ]
        instr_note = f"\nCounsel Note: {custom_instructions}\n" if custom_instructions else ""

        doc_titles: dict[str, str] = {
            "case_brief": f"CASE BRIEF — {case_num} ({title})",
            "case_summary": f"LEGAL CASE SUMMARY — {case_num}",
            "consultation_notes": f"CLIENT CONSULTATION NOTES — {client_name}",
            "legal_notice": f"LEGAL NOTICE DRAFT — Re: {title}",
            "affidavit_draft": f"AFFIDAVIT DRAFT — IN THE {court.upper()}",
            "petition_draft": f"PLAINT / APPLICATION DRAFT — {case_num}",
            "chronology_of_events": f"CHRONOLOGY OF EVENTS — {case_num}",
            "preparation_notes": f"CASE PREPARATION & HEARING NOTES — {case_num}",
        }
        doc_title = doc_titles.get(doc_type, f"LEGAL DOCUMENT — {case_num}")
        facts_block = "\n".join(facts_lines)

        if doc_type == "legal_notice":
            content = (
                f"LEGAL NOTICE\n"
                f"Date: {today_str} | Ref: {case_num}\n"
                f"============================================================\n"
                f"THROUGH REGISTERED A.D. / SPEED POST / EMAIL\n\n"
                f"To,\n[OPPOSING PARTY NAME & FULL POSTAL ADDRESS TO BE FILLED]\n\n"
                f"Subject: Legal Notice on behalf of my client {client_name} regarding {title}\n\n"
                f"Sir / Madam,\n\n"
                f"Under instructions from and on behalf of my client {client_name}, I hereby serve upon you the following legal notice:\n\n"
                f"{facts_block}\n\n"
                f"Confirmed Case Narrative:\n{approved_summary}\n"
                f"{instr_note}\n"
                f"DEMAND:\n"
                f"You are hereby called upon within 15 (fifteen) days of receipt of this notice to remedy the breach/grievance "
                f"and comply with my client's lawful demands, failing which my client shall be constrained to initiate appropriate "
                f"civil/criminal proceedings before {court} at your entire risk as to costs and consequences.\n\n"
                f"Copy retained in office for record.\n\n"
                f"Yours faithfully,\n[ADVOCATE SIGNATURE & ENROLMENT NO.]"
            )
        elif doc_type == "affidavit_draft":
            content = (
                f"IN THE COURT OF {court.upper()}\n"
                f"Case No.: {case_num}\n"
                f"Matter: {title}\n"
                f"============================================================\n\n"
                f"AFFIDAVIT OF {client_name.upper()}\n\n"
                f"I, {client_name}, aged about [AGE] years, residing at [ADDRESS TO BE CONFIRMED], do hereby solemnly affirm and state on oath as under:\n\n"
                f"1. That I am the Plaintiff/Applicant in the above matter and am well conversant with the facts of the case.\n\n"
                f"Facts Stated on Oath:\n{facts_block}\n\n"
                f"Summary Context:\n{approved_summary}\n"
                f"{instr_note}\n"
                f"VERIFICATION:\n"
                f"Verified at [CITY] on this {today_str} that the contents of the above affidavit are true and correct to my personal knowledge and belief.\n\n"
                f"DEPONENT ({client_name})"
            )
        elif doc_type == "petition_draft":
            content = (
                f"IN THE COURT OF {court.upper()}\n"
                f"Suit / Application No.: {case_num}\n"
                f"============================================================\n"
                f"BETWEEN:\n{parties[0]}\n... Plaintiff / Applicant\n\n"
                f"AND\n{parties[1] if len(parties) > 1 else '[OPPOSING PARTY TO BE FILLED]'}\n... Defendant / Respondent\n\n"
                f"APPLICATION / PETITION ON BEHALF OF THE PLAINTIFF/APPLICANT\n\n"
                f"MOST RESPECTFULLY SHOWETH:\n\n"
                f"1. Brief Narrative:\n{approved_summary}\n\n"
                f"2. Grounded Facts:\n{facts_block}\n\n"
                f"3. Cause of Action & Jurisdiction:\n"
                f"The cause of action arose within the territorial and pecuniary jurisdiction of this Hon'ble Court ({court}).\n"
                f"{instr_note}\n"
                f"PRAYER:\n"
                f"It is therefore most respectfully prayed that this Hon'ble Court may graciously be pleased to grant the relief sought "
                f"along with interim protection and costs, in the interest of justice.\n\n"
                f"Date: {today_str} | Through Counsel: [ADVOCATE NAME]"
            )
        elif doc_type == "chronology_of_events":
            dates_list = (snapshot or {}).get("important_dates_and_timeline") or []
            tl_rows = "\n".join(
                f"- {d.get('date_text', 'TBD')}: {d.get('description', '')}" for d in dates_list
            ) or "- [DATES TO BE CONFIRMED FROM DOCUMENTS]"
            content = (
                f"CHRONOLOGY OF EVENTS\n"
                f"Case: {case_num} — {title} | Court: {court}\n"
                f"Prepared on: {today_str}\n"
                f"============================================================\n\n"
                f"Date-Wise Sequence:\n{tl_rows}\n\n"
                f"Verified Case Facts:\n{facts_block}\n"
                f"{instr_note}"
            )
        else:
            content = (
                f"{doc_title}\n"
                f"Court: {court} | Client: {client_name} | Date: {today_str}\n"
                f"============================================================\n\n"
                f"1. PARTIES INVOLVED:\n" + "\n".join(f"- {p}" for p in parties) + "\n\n"
                f"2. APPROVED CASE SUMMARY:\n{approved_summary}\n\n"
                f"3. VERIFIED / GROUNDED FACTS:\n{facts_block}\n\n"
                f"4. MISSING DETAILS / TO CONFIRM:\n" + "\n".join(f"- {m}" for m in missing) + "\n"
                f"{instr_note}"
            )

        return LegalDocumentDraft(
            doc_type=doc_type,
            title=doc_title,
            formatted_content=content,
            missing_placeholders=list(missing),
        )

    async def embed_text(self, text: str) -> list[float]:
        return deterministic_embedding(text)


# ═══════════════════════════════════════════════════════
#  GEMINI LLM PROVIDER (LIVE STRUCTURED OUTPUTS)
# ═══════════════════════════════════════════════════════

class GeminiLLMProvider(LLMProvider):
    """
    Live Stage 2 provider using google-genai SDK (`gemini-2.5-flash`) with
    Strict Structured Outputs (`response_schema=<PydanticModel>`) and 1 automatic retry.
    """

    provider_name = "gemini"

    def __init__(self, api_key: str):
        if genai is None:
            raise RuntimeError("google-genai package is required for GeminiLLMProvider")
        self._api_key = api_key
        self.client = genai.Client(api_key=api_key)
        self.model = settings.GEMINI_MODEL
        self.embed_model = settings.GEMINI_EMBEDDING_MODEL
        self._fallback = MockLLMProvider()

    async def _generate_structured(
        self,
        prompt: str,
        schema: Type[SchemaT],
    ) -> SchemaT:
        last_error: Optional[str] = None
        last_was_schema_err = False
        for attempt in range(3):  # up to 3 attempts (handles transient SSL/TLS blips + 1 schema retry)
            full_prompt = prompt
            if last_error and last_was_schema_err:
                full_prompt += (
                    f"\n\nPREVIOUS OUTPUT FAILED SCHEMA VALIDATION ({last_error}). "
                    "Return ONLY strictly valid JSON matching the exact schema."
                )
            client = self.client if attempt == 0 else genai.Client(api_key=self._api_key)
            try:
                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=full_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=0.1,
                    ),
                )
                if getattr(response, "parsed", None) is not None and isinstance(response.parsed, schema):
                    return response.parsed
                raw_text = (response.text or "").strip()
                return schema.model_validate_json(raw_text)
            except (ValidationError, ValueError) as exc:
                last_was_schema_err = True
                last_error = str(exc)
                logger.warning("Gemini schema validation attempt %d failed: %s", attempt + 1, exc)
            except Exception as exc:
                last_was_schema_err = False
                last_error = repr(exc)
                logger.warning("Gemini request attempt %d failed: %r", attempt + 1, exc)
                await asyncio.sleep(0.35)

        raise RuntimeError(f"Gemini structured output failed after retries: {last_error}")

    async def extract_case_brief(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseBriefExtraction:
        lines = []
        for s in segments:
            text = (s.get("edited_text") or s.get("translated_text") or s.get("original_text") or "").strip()
            if (
                not text
                or "[OFF THE RECORD" in text.upper()
                or text.lower() == "(no speech detected)"
            ):
                continue
            lines.append(
                f"[{s.get('source_segment_id', 'seg_01')} | {s.get('start_time', 0):.1f}-{s.get('end_time', 0):.1f}s | "
                f"{s.get('speaker', 'Speaker')} | {s.get('language', 'EN')}]: {text}"
            )
        transcript_block = "\n".join(lines)
        prompt = (
            "You are an Indian legal AI assistant synthesizing a structured case brief for an advocate.\n"
            f"Case context: {case_context or {}}\n"
            "CRITICAL RULES:\n"
            "- DO NOT copy transcript lines one-by-one as separate facts! Merge fragmented 5-second audio chunks into 3 to 7 crisp, complete, self-contained legal bullet facts.\n"
            "- Combine related details (e.g., combine client name + location into one Party fact; combine transaction + possession issue into one Key Fact; combine notice sent + lack of response into one Evidence/Opposing Claim).\n"
            "- IGNORE recording meta-instructions and small talk ('I want to record our new case', 'Please record this properly', 'Let's start the next preparation', 'Thank you', 'Hello', filler words).\n"
            "- Extract ONLY facts grounded in the transcript; never invent facts.\n"
            "- Link every ExtractedFact to the primary source_segment_id, start_time, and end_time where that fact appears.\n"
            "- Set needs_verification=True for ANY name, date, monetary/land amount, or statutory section.\n"
            "- Ignore [OFF THE RECORD GAP] markers.\n\n"
            f"Transcript:\n{transcript_block}"
        )
        try:
            res = await self._generate_structured(prompt, CaseBriefExtraction)
            for fact in res.facts:
                if _needs_verification_check(fact.statement):
                    fact.needs_verification = True
            return res
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for case brief: %s", exc)
            return await self._fallback.extract_case_brief(segments, case_context)

    async def extract_hearing_update(
        self,
        dictation_text: str,
        case_context: Optional[dict[str, Any]] = None,
    ) -> HearingUpdateExtraction:
        today_ist = current_ist_date().isoformat()
        prompt = (
            "Extract post-hearing court updates from the advocate's dictation.\n"
            f"Current date in Asia/Kolkata (IST): {today_ist}.\n"
            f"Case context: {case_context or {}}\n"
            "Resolve any relative next hearing date into ISO YYYY-MM-DD in Asia/Kolkata.\n\n"
            f"Dictation:\n{dictation_text}"
        )
        try:
            return await self._generate_structured(prompt, HearingUpdateExtraction)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for hearing update: %s", exc)
            return await self._fallback.extract_hearing_update(dictation_text, case_context)

    async def parse_voice_command(
        self,
        command_text: str,
        user_cases: list[dict[str, Any]],
        current_ist_date_str: Optional[str] = None,
    ) -> VoiceCommandExtraction:
        today_ist = current_ist_date_str or current_ist_date().isoformat()
        prompt = (
            "Parse the advocate's natural-language voice command.\n"
            f"Current IST date (Asia/Kolkata): {today_ist}.\n"
            f"User's assigned cases: {user_cases}\n"
            "Resolve relative dates (like 'by Friday', 'tomorrow', 'next week') to YYYY-MM-DD in IST.\n"
            f"Command: {command_text}"
        )
        try:
            return await self._generate_structured(prompt, VoiceCommandExtraction)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for voice command: %s", exc)
            return await self._fallback.parse_voice_command(command_text, user_cases, today_ist)

    async def answer_case_qa(
        self,
        question: str,
        context_chunks: list[dict[str, Any]],
        similarity_threshold: float = settings.QA_SIMILARITY_THRESHOLD,
    ) -> GroundedQAResponse:
        qualified = [
            c for c in context_chunks
            if float(c.get("score", 0.0)) >= similarity_threshold
        ]
        if not qualified:
            return GroundedQAResponse(
                found_in_records=False,
                answer=NOT_FOUND_QA_ANSWER,
                citations=[],
            )

        context_str = "\n\n".join(
            f"[{c['source_type']} | {c['source_label']} | {c['location']} | score={c['score']:.2f}]\n{c['text']}"
            for c in qualified[:6]
        )
        prompt = (
            "Answer the advocate's question STRICTLY using ONLY the provided case records.\n"
            "CRITICAL RULE: If the answer is not explicitly supported by the records below, "
            "set found_in_records=false, citations=[], and answer MUST be EXACTLY:\n"
            f'"{NOT_FOUND_QA_ANSWER}"\n'
            "Otherwise cite exact source_type, source_label, location, and verbatim quote.\n\n"
            f"Records:\n{context_str}\n\nQuestion: {question}"
        )
        try:
            res = await self._generate_structured(prompt, GroundedQAResponse)
            if not res.found_in_records:
                res.answer = NOT_FOUND_QA_ANSWER
                res.citations = []
            return res
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for Q&A: %s", exc)
            return await self._fallback.answer_case_qa(question, context_chunks, similarity_threshold)

    async def generate_client_update(
        self,
        verified_facts: list[dict[str, Any]],
        case_info: dict[str, Any],
        target_language: str,
    ) -> ClientUpdateGeneration:
        facts_str = "\n".join(f"- (id={f['id']}) {f['statement']}" for f in verified_facts)
        lang_names = {
            "en": "English",
            "hi": "Hindi (Devanagari script)",
            "te": "Telugu (Telugu script)",
            "mr": "Marathi (Devanagari script)",
            "ta": "Tamil (Tamil script)",
        }
        prompt = (
            f"Write a warm, plain-language, jargon-free client update in {lang_names.get(target_language, 'English')}.\n"
            "STRICT RULE: Use ONLY the advocate-verified facts listed below and the case info. Do not add unverified claims.\n"
            f"Case info: {case_info}\n"
            f"Verified facts:\n{facts_str}"
        )
        try:
            res = await self._generate_structured(prompt, ClientUpdateGeneration)
            res.language = target_language
            if not res.facts_used:
                res.facts_used = [str(f["id"]) for f in verified_facts]
            return res
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for client update: %s", exc)
            return await self._fallback.generate_client_update(verified_facts, case_info, target_language)

    async def compile_handover(
        self,
        case_data: dict[str, Any],
        senior_instructions: Optional[str] = None,
    ) -> HandoverCompilation:
        prompt = (
            "Compile a structured Senior-to-Junior Advocate handover brief.\n"
            f"Senior Instructions: {senior_instructions or 'None'}\n"
            f"Case Data: {case_data}"
        )
        try:
            return await self._generate_structured(prompt, HandoverCompilation)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for handover: %s", exc)
            return await self._fallback.compile_handover(case_data, senior_instructions)

    async def generate_case_summary(
        self,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
        guidance_notes: Optional[str] = None,
    ) -> CoherentCaseSummary:
        lines = []
        for s in segments:
            text = (s.get("edited_text") or s.get("translated_text") or s.get("original_text") or "").strip()
            if (
                not text
                or "[OFF THE RECORD" in text.upper()
                or text.lower() == "(no speech detected)"
            ):
                continue
            lines.append(
                f"[{s.get('source_segment_id', 'seg_01')} | {s.get('start_time', 0):.1f}-{s.get('end_time', 0):.1f}s | "
                f"{s.get('speaker', 'Speaker')} | {s.get('language', 'EN')}]: {text}"
            )
        transcript_block = "\n".join(lines)
        prompt = (
            "You are K Saathi, a senior Indian legal documentation assistant.\n"
            f"Case context: {case_context or {}}\n"
            f"Advocate Guidance Notes (if any): {guidance_notes or 'None'}\n\n"
            "TASK: Understand the ENTIRE consultation holistically and produce ONE coherent, "
            "well-organized legal case summary.\n"
            "CRITICAL RULES:\n"
            "- DO NOT produce disconnected line-by-line transcription fragments.\n"
            "- Preserve full legal context: background, parties involved, what actually happened, "
            "sequence of events, nature of dispute, key allegations & claims, opposing arguments, "
            "evidence mentioned, and current procedural stage.\n"
            "- Ignore recording meta-chatter ('let us record', 'hello', 'thank you').\n"
            "- NEVER invent facts, names, dates, or sections not stated in the transcript.\n\n"
            f"Consultation Transcript:\n{transcript_block}"
        )
        try:
            return await self._generate_structured(prompt, CoherentCaseSummary)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for coherent summary: %s", exc)
            return await self._fallback.generate_case_summary(
                segments, case_context=case_context, guidance_notes=guidance_notes
            )

    async def extract_case_snapshot(
        self,
        approved_summary: str,
        segments: list[dict[str, Any]],
        case_context: Optional[dict[str, Any]] = None,
    ) -> CaseSnapshotExtraction:
        lines = []
        for s in segments:
            text = (s.get("edited_text") or s.get("translated_text") or s.get("original_text") or "").strip()
            if text and "[OFF THE RECORD" not in text.upper() and text.lower() != "(no speech detected)":
                lines.append(
                    f"[{s.get('source_segment_id', 'seg_01')} | {s.get('start_time', 0):.1f}-{s.get('end_time', 0):.1f}s]: {text}"
                )
        transcript_block = "\n".join(lines)
        prompt = (
            "You are K Saathi extracting a 12-part Structured Legal Case Snapshot AFTER the advocate reviewed and confirmed the summary.\n"
            f"Case context: {case_context or {}}\n\n"
            f"ADVOCATE-APPROVED CASE SUMMARY (Primary Source of Truth):\n{approved_summary}\n\n"
            f"Reference Transcript (for exact timestamps/segment IDs):\n{transcript_block}\n\n"
            "RULES:\n"
            "- Populate all 12 legal snapshot sections cleanly without disconnected sentence fragments.\n"
            "- Set source_basis strictly on every item:\n"
            "  * 'explicitly_mentioned' if directly stated in the approved summary or transcript.\n"
            "  * 'ai_inferred' for legal issues or procedural inferences derived from the narrative.\n"
            "  * 'missing_needs_confirmation' for gaps or unconfirmed details.\n"
            "- NEVER invent names, dates, amounts, or statutory sections.\n"
        )
        try:
            return await self._generate_structured(prompt, CaseSnapshotExtraction)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for 12-part snapshot: %s", exc)
            return await self._fallback.extract_case_snapshot(
                approved_summary, segments, case_context=case_context
            )

    async def generate_legal_document(
        self,
        doc_type: LegalDocType,
        approved_summary: str,
        snapshot: Optional[dict[str, Any]],
        case_info: dict[str, Any],
        verified_facts: list[dict[str, Any]],
        custom_instructions: Optional[str] = None,
    ) -> LegalDocumentDraft:
        facts_str = "\n".join(f"- {f['statement']}" for f in verified_facts)
        prompt = (
            "You are an Indian legal drafting assistant generating a formal legal document.\n"
            f"Document Type: {doc_type}\n"
            f"Case Info: {case_info}\n"
            f"Advocate-Approved Summary:\n{approved_summary}\n\n"
            f"Structured Snapshot:\n{snapshot or {}}\n\n"
            f"Verified Facts:\n{facts_str or 'Use approved summary'}\n\n"
            f"Custom Counsel Instructions: {custom_instructions or 'None'}\n\n"
            "RULES:\n"
            "- Follow authentic Indian legal formatting (cause title / notice header / numbered paragraphs / verification / prayer as appropriate for doc_type).\n"
            "- Use ONLY facts present in the approved summary, snapshot, and verified facts.\n"
            "- Insert clear [TO BE CONFIRMED: ...] placeholders wherever addresses, dates, or exhibit numbers are missing — NEVER invent facts.\n"
        )
        try:
            res = await self._generate_structured(prompt, LegalDocumentDraft)
            res.doc_type = doc_type
            return res
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider for legal document: %s", exc)
            return await self._fallback.generate_legal_document(
                doc_type,
                approved_summary,
                snapshot,
                case_info,
                verified_facts,
                custom_instructions,
            )

    async def embed_text(self, text: str) -> list[float]:
        last_exc: Optional[Exception] = None
        for _ in range(2):
            try:
                res = await self.client.aio.models.embed_content(
                    model=self.embed_model,
                    contents=text,
                    config=types.EmbedContentConfig(
                        output_dimensionality=settings.EMBEDDING_DIMENSION
                    ),
                )
                if res.embeddings and res.embeddings[0].values:
                    return list(res.embeddings[0].values)
            except Exception as exc:
                last_exc = exc
        logger.warning(
            "Gemini embed_content failed (%s); using deterministic embedding",
            last_exc,
        )
        return deterministic_embedding(text)


# ═══════════════════════════════════════════════════════
#  FACTORY
# ═══════════════════════════════════════════════════════

def get_llm_provider() -> LLMProvider:
    """Select active Stage 2 LLMProvider based on configured GEMINI_API_KEY."""
    if settings.has_gemini:
        return GeminiLLMProvider(api_key=settings.GEMINI_API_KEY.strip())
    return MockLLMProvider()
