"""
CaseSaathi Consultations Router — Consent-gated voice sessions, inline transcript editing,
audio playback permissions, Stage 2/3 processing, and real-time WebSocket streaming.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth import decode_access_token, get_current_user
from database import async_session_factory, get_session
from models import (
    Brief,
    Case,
    CaseParticipant,
    ConsentStatus,
    Consultation,
    ConsultationStatus,
    ConsultationType,
    TranscriptSegment,
    User,
)
from providers.llm import get_llm_provider
from providers.speech import (
    _wrap_pcm_as_wav,
    compute_quality_alert,
    get_speech_provider,
    is_non_speech_or_error_text,
)
from services.access import log_audit, verify_case_access
from services.categorizer import (
    AI_ASSISTED_LABEL,
    confirm_summary_and_extract_snapshot,
    generate_consultation_summary,
    process_consultation_pipeline,
)
from storage import storage

router = APIRouter(tags=["Consultations"])


LOCALIZED_CONSENT_COPY = {
    "en": {
        "title": "Client Recording & Transcription Consent",
        "body": (
            "With your permission, CaseSaathi will capture and structure today's legal consultation "
            "to keep accurate notes. Only the advocate handling this session can access stored audio. "
            "You may decline recording at any time with zero penalty or impact on your legal representation."
        ),
    },
    "hi": {
        "title": "ग्राहक रिकॉर्डिंग और ट्रांसक्रिप्शन सहमति",
        "body": (
            "आपकी अनुमति से, CaseSaathi सटीक कानूनी नोट्स बनाने के लिए आज की चर्चा को रिकॉर्ड या "
            "ट्रांसक्राइब करेगा। संग्रहीत ऑडियो केवल इस सत्र के अधिवक्ता के लिए ही उपलब्ध रहेगा। "
            "आप बिना किसी नुकसान के किसी भी समय रिकॉर्डिंग से मना कर सकते हैं।"
        ),
    },
    "te": {
        "title": "క్లయింట్ రికార్డింగ్ మరియు ట్రాన్స్క్రిప్షన్ సమ్మతి",
        "body": (
            "మీ అనుమతితో, ఖచ్చితమైన న్యాయపరమైన నోట్స్ కోసం CaseSaathi ఈ రోజు చర్చను రికార్డ్ "
            "లేదా ట్రాన్స్క్రైబ్ చేస్తుంది. సేవ్ చేసిన ఆడియో ఈ సెషన్ నిర్వహించే అడ్వకేట్‌కు మాత్రమే అందుబాటులో ఉంటుంది. "
            "మీరు ఎటువంటి అభ్యంతరం లేకుండా ఎప్పుడైనా తిరస్కరించవచ్చు."
        ),
    },
    "mr": {
        "title": "अशील रेकॉर्डिंग आणि ट्रान्सक्रिप्शन संमती",
        "body": (
            "तुमच्या परवानगीने, अचूक कायदेशीर नोंदी तयार करण्यासाठी CaseSaathi आजची चर्चा रेकॉर्ड किंवा "
            "लिप्यंतरित करेल. जतन केलेला ऑडिओ केवळ या सत्राचे काम पाहणाऱ्या वकिलांसाठीच उपलब्ध राहील. "
            "तुम्ही कोणत्याही नुकसानाशिवाय कधीही रेकॉर्डिंगला नकार देऊ शकता."
        ),
    },
    "ta": {
        "title": "கட்சிதாரர் பதிவு மற்றும் உரைமாற்ற ஒப்புதல்",
        "body": (
            "உங்கள் அனுமதியுடன், துல்லியமான சட்டக் குறிப்புகளைத் தயாரிக்க CaseSaathi இன்றைய ஆலோசனையைப் "
            "பதிவு செய்து உரையாக மாற்றும். சேமிக்கப்பட்ட ஒலிப்பதிவு இந்த அமர்வை நடத்தும் வழக்கறிஞருக்கு மட்டுமே கிடைக்கும். "
            "எந்த பாதிப்பும் இன்றி நீங்கள் எப்போது வேண்டுமானாலும் பதிவை மறுக்கலாம்."
        ),
    },
}


class CreateConsultationRequest(BaseModel):
    session_type: ConsultationType = ConsultationType.DICTATION
    consent_status: Optional[ConsentStatus] = None
    consent_language: str = "en"


class ConsentUpdateRequest(BaseModel):
    consent_status: ConsentStatus
    consent_language: str = "en"


class SegmentCreateRequest(BaseModel):
    speaker: str = "Advocate"
    language: str = "HI-EN"
    original_text: str
    translated_text: Optional[str] = None
    start_time: float = 0.0
    end_time: float = 5.0
    confidence: float = 0.95
    snr_db: Optional[float] = 30.0


class SegmentEditRequest(BaseModel):
    edited_text: str


class SummaryEditRequest(BaseModel):
    summary: str


class RegenerateSummaryRequest(BaseModel):
    guidance_notes: Optional[str] = None


class ConfirmSummaryRequest(BaseModel):
    summary: Optional[str] = None


def _serialize_segment(seg: TranscriptSegment) -> dict:
    return {
        "id": str(seg.id),
        "segment_index": seg.segment_index,
        "source_segment_id": seg.source_segment_id,
        "speaker": seg.speaker,
        "language": seg.language,
        "original_text": seg.original_text,
        "translated_text": seg.translated_text,
        "edited_text": seg.edited_text,
        "display_text": seg.edited_text or seg.translated_text or seg.original_text,
        "start_time": seg.start_time,
        "end_time": seg.end_time,
        "confidence": seg.confidence,
        "snr_db": seg.snr_db,
        "quality_alert": compute_quality_alert(seg.confidence, seg.snr_db, seg.start_time),
    }


def _serialize_consultation(c: Consultation, current_user_id: uuid.UUID) -> dict:
    can_play_audio = c.advocate_id == current_user_id and bool(c.audio_path)
    return {
        "id": str(c.id),
        "case_id": str(c.case_id),
        "advocate_id": str(c.advocate_id),
        "session_type": c.session_type.value,
        "consent_status": c.consent_status.value,
        "consent_language": c.consent_language,
        "consent_timestamp_utc": c.consent_timestamp_utc.isoformat() if c.consent_timestamp_utc else None,
        "status": c.status.value,
        "started_at": c.started_at.isoformat() if c.started_at else None,
        "ended_at": c.ended_at.isoformat() if c.ended_at else None,
        "has_audio": bool(c.audio_path),
        "can_play_audio": can_play_audio,
        "audio_permission_note": (
            "Audio playback authorized (session advocate)"
            if c.advocate_id == current_user_id
            else "Restricted: only the advocate who ran this session can play stored audio"
        ),
        "segments_count": len(c.segments),
    }


@router.get("/api/consultations/consent-copy")
async def get_consent_copy():
    """Return localized consent disclosures in EN, HI, TE, MR, and TA."""
    return LOCALIZED_CONSENT_COPY


_DEMO_DICTATION_SNIPPETS = {
    "qa": "What is the FIR number and police station mentioned in this case?",
    "fact": "Ramesh Patil is the registered owner of the 2.5-acre property in Kothrud, Pune under the 2015 sale deed.",
    "hearing": "Today before Pune Civil Court, opposing counsel requested time to file reply. Judge directed submitting 7/12 extract within 10 days. Next hearing next Friday.",
    "task": "Collect certified 7/12 extract from Kothrud tehsildar office by next Friday",
}


@router.post("/api/speech/transcribe")
async def transcribe_voice_dictation(
    file: UploadFile = File(...),
    language_hint: Optional[str] = Form(default=None),
    context_hint: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
):
    """
    Lightweight Speech-to-Text endpoint for voice-first dictation buttons
    (Fact Edit & Approve, Post-Hearing Dictation, Case Q&A, and Tasks).
    Uses Sarvam AI saaras:v4 (with timeout circuit-breaker) + Gemini Native Audio failover.
    """
    audio_bytes = await file.read()
    if not audio_bytes or len(audio_bytes) < 100:
        raise HTTPException(status_code=400, detail="Audio clip too short")

    speech = get_speech_provider()
    if speech.provider_name == "mock" and context_hint in _DEMO_DICTATION_SNIPPETS:
        snippet = _DEMO_DICTATION_SNIPPETS[context_hint]
        return {
            "text": snippet,
            "original_text": snippet,
            "translated_text": snippet,
            "language": (language_hint or "EN").upper(),
            "provider": "mock",
            "warning": None,
        }

    stt_res = await speech.transcribe_audio(
        audio_bytes,
        language_hint=language_hint,
        filename=file.filename or "dictation.wav",
    )
    valid = [
        s for s in stt_res.segments
        if not is_non_speech_or_error_text(s.original_text)
    ]
    if not valid:
        return {
            "text": "",
            "original_text": "",
            "translated_text": "",
            "language": (language_hint or "EN").upper(),
            "provider": stt_res.provider,
            "warning": (
                stt_res.warnings[0]
                if stt_res.warnings
                else "No clear speech detected — please try speaking again."
            ),
        }

    orig_merged = " ".join(s.original_text.strip() for s in valid if s.original_text.strip())
    trans_merged = " ".join(
        (s.translated_text or s.original_text).strip()
        for s in valid
        if (s.translated_text or s.original_text).strip()
    )
    return {
        "text": trans_merged or orig_merged,
        "original_text": orig_merged,
        "translated_text": trans_merged or orig_merged,
        "language": valid[0].language,
        "provider": stt_res.provider,
        "warning": stt_res.warnings[0] if stt_res.warnings else None,
    }


@router.get("/api/cases/{case_id}/consultations")
async def list_case_consultations(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List all consultations for a case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(Consultation)
        .options(selectinload(Consultation.segments))
        .where(Consultation.case_id == case_id)
        .order_by(Consultation.started_at.desc())
    )
    items = res.scalars().all()
    return [_serialize_consultation(c, current_user.id) for c in items]


@router.post("/api/cases/{case_id}/consultations", status_code=status.HTTP_201_CREATED)
async def create_consultation(
    case_id: uuid.UUID,
    payload: CreateConsultationRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create a consent-gated consultation session."""
    await verify_case_access(session, case_id, current_user)

    # Advocate dictation does not capture client audio; client sessions start pending until consented
    if payload.consent_status is not None:
        initial_consent = payload.consent_status
    elif payload.session_type == ConsultationType.DICTATION:
        initial_consent = ConsentStatus.GRANTED
    else:
        initial_consent = ConsentStatus.PENDING

    now_utc = datetime.now(timezone.utc)
    consult = Consultation(
        case_id=case_id,
        advocate_id=current_user.id,
        session_type=payload.session_type,
        consent_status=initial_consent,
        consent_language=payload.consent_language,
        consent_timestamp_utc=now_utc if initial_consent == ConsentStatus.GRANTED else None,
        status=ConsultationStatus.RECORDING,
    )
    session.add(consult)
    await session.flush()

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="consultation_started",
        details={
            "consultation_id": str(consult.id),
            "session_type": consult.session_type.value,
            "consent_status": consult.consent_status.value,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(consult)

    return _serialize_consultation(consult, current_user.id)


@router.post("/api/consultations/{consultation_id}/consent")
async def update_consultation_consent(
    consultation_id: uuid.UUID,
    payload: ConsentUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Persist localized client consent decision and UTC timestamp."""
    res = await session.execute(
        select(Consultation)
        .options(selectinload(Consultation.segments))
        .where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)

    consult.consent_status = payload.consent_status
    consult.consent_language = payload.consent_language
    consult.consent_timestamp_utc = datetime.now(timezone.utc)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="consent_recorded",
        details={
            "consultation_id": str(consult.id),
            "consent_status": payload.consent_status.value,
            "consent_language": payload.consent_language,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(consult)
    return _serialize_consultation(consult, current_user.id)


@router.get("/api/consultations/{consultation_id}")
async def get_consultation(
    consultation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get consultation metadata, ordered transcript segments, and generated briefs."""
    res = await session.execute(
        select(Consultation)
        .options(
            selectinload(Consultation.segments),
            selectinload(Consultation.briefs),
        )
        .where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)
    data = _serialize_consultation(consult, current_user.id)
    data["segments"] = [
        _serialize_segment(s)
        for s in sorted(consult.segments, key=lambda x: x.segment_index)
    ]
    data["briefs"] = [
        {
            "id": str(b.id),
            "case_id": str(b.case_id),
            "consultation_id": str(b.consultation_id),
            "summary": b.summary,
            "summary_status": b.summary_status,
            "structured_snapshot": b.structured_snapshot,
            "confirmed_at": b.confirmed_at.isoformat() if b.confirmed_at else None,
            "parties": b.parties or [],
            "missing_documents": b.missing_documents or [],
            "missing_information": b.missing_information or [],
            "follow_up_questions": b.follow_up_questions or [],
            "suggested_tasks": b.suggested_tasks or [],
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "ai_label": AI_ASSISTED_LABEL,
        }
        for b in consult.briefs
    ]
    return data


@router.post("/api/consultations/{consultation_id}/segments")
async def add_transcript_segment(
    consultation_id: uuid.UUID,
    payload: SegmentCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Append a transcript segment (enforces consent gate for client recording modes)."""
    res = await session.execute(
        select(Consultation)
        .options(selectinload(Consultation.segments))
        .where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)

    if (
        consult.session_type != ConsultationType.DICTATION
        and consult.consent_status != ConsentStatus.GRANTED
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Capture locked until client consent is granted",
        )

    idx = len(consult.segments)
    llm = get_llm_provider()
    text_for_embed = payload.translated_text or payload.original_text
    embedding = (
        await llm.embed_text(text_for_embed)
        if "[OFF THE RECORD" not in payload.original_text.upper()
        else None
    )

    seg = TranscriptSegment(
        consultation_id=consult.id,
        segment_index=idx,
        source_segment_id=f"seg_{idx + 1:02d}",
        speaker=payload.speaker,
        language=payload.language,
        original_text=payload.original_text,
        translated_text=payload.translated_text or payload.original_text,
        start_time=payload.start_time,
        end_time=payload.end_time,
        confidence=payload.confidence,
        snr_db=payload.snr_db,
        embedding=embedding,
    )
    session.add(seg)
    await session.commit()
    await session.refresh(seg)
    return _serialize_segment(seg)


@router.post("/api/consultations/{consultation_id}/audio-upload")
async def upload_consultation_audio(
    consultation_id: uuid.UUID,
    file: UploadFile = File(...),
    language_hint: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Upload an audio clip for Stage 1 transcription.
    Respects session_type: LIVE_NO_AUDIO discards raw audio bytes immediately after STT;
    FULL_RECORDING stores audio via StorageService only when consent is granted.
    """
    res = await session.execute(
        select(Consultation)
        .options(selectinload(Consultation.segments))
        .where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)
    if (
        consult.session_type != ConsultationType.DICTATION
        and consult.consent_status != ConsentStatus.GRANTED
    ):
        raise HTTPException(
            status_code=403,
            detail="Capture locked until client consent is granted",
        )

    audio_bytes = await file.read()
    speech = get_speech_provider()
    stt_result = await speech.transcribe_audio(
        audio_bytes,
        language_hint=language_hint,
        filename=file.filename or "recording.wav",
    )

    if consult.session_type == ConsultationType.FULL_RECORDING:
        saved_rel = await storage.save_audio(
            audio_bytes,
            consultation_id=str(consult.id),
            filename=file.filename or f"{consult.id}.wav",
        )
        consult.audio_path = saved_rel

    llm = get_llm_provider()
    base_idx = len(consult.segments)
    created: list[dict] = []
    for s_res in stt_result.segments:
        clean_orig = (s_res.original_text or "").strip()
        if is_non_speech_or_error_text(clean_orig):
            continue
        seg_idx = base_idx + len(created)
        emb = await llm.embed_text(s_res.translated_text or clean_orig)
        seg = TranscriptSegment(
            consultation_id=consult.id,
            segment_index=seg_idx,
            source_segment_id=f"seg_{seg_idx + 1:02d}",
            speaker=s_res.speaker,
            language=s_res.language,
            original_text=clean_orig,
            translated_text=s_res.translated_text or clean_orig,
            start_time=s_res.start_time,
            end_time=s_res.end_time,
            confidence=s_res.confidence,
            snr_db=s_res.snr_db,
            embedding=emb,
        )
        session.add(seg)
        await session.flush()
        created.append(_serialize_segment(seg))

    await session.commit()
    return {
        "provider": stt_result.provider,
        "audio_stored": bool(consult.audio_path),
        "warnings": stt_result.warnings,
        "segments": created,
    }


@router.patch("/api/consultations/{consultation_id}/segments/{segment_id}")
async def edit_transcript_segment(
    consultation_id: uuid.UUID,
    segment_id: uuid.UUID,
    payload: SegmentEditRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Inline edit a transcript segment.
    Preserves `original_text` and `translated_text` immutably; stores edit in `edited_text`.
    """
    res = await session.execute(
        select(TranscriptSegment)
        .join(Consultation, Consultation.id == TranscriptSegment.consultation_id)
        .where(
            TranscriptSegment.id == segment_id,
            TranscriptSegment.consultation_id == consultation_id,
        )
    )
    seg = res.scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=404, detail="Transcript segment not found")

    consult_res = await session.execute(
        select(Consultation).where(Consultation.id == consultation_id)
    )
    consult = consult_res.scalar_one()
    await verify_case_access(session, consult.case_id, current_user)

    seg.edited_text = payload.edited_text.strip()
    llm = get_llm_provider()
    seg.embedding = await llm.embed_text(seg.edited_text or seg.translated_text or seg.original_text)
    await session.commit()
    await session.refresh(seg)
    return _serialize_segment(seg)


@router.post("/api/consultations/{consultation_id}/stop")
async def stop_and_process_consultation(
    consultation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Stop consultation recording and execute Stage 2 & Stage 3 extraction pipeline."""
    res = await session.execute(
        select(Consultation).where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)
    consult.status = ConsultationStatus.PROCESSING
    consult.ended_at = datetime.now(timezone.utc)
    await session.commit()

    summary = await process_consultation_pipeline(
        session=session,
        consultation_id=consultation_id,
        actor_user_id=current_user.id,
    )
    return summary


def _serialize_brief_summary(b: Brief) -> dict:
    snap_data = b.structured_snapshot or {}
    return {
        "id": str(b.id),
        "brief_id": str(b.id),
        "case_id": str(b.case_id),
        "consultation_id": str(b.consultation_id),
        "summary": b.summary,
        "summary_status": b.summary_status,
        "structured_snapshot": b.structured_snapshot,
        "summary_sections": snap_data.get("summary_sections"),
        "snapshot": snap_data.get("snapshot"),
        "confirmed_at": b.confirmed_at.isoformat() if b.confirmed_at else None,
        "parties": b.parties or [],
        "ai_label": AI_ASSISTED_LABEL,
    }


@router.patch("/api/briefs/{brief_id}/summary")
async def update_brief_summary(
    brief_id: uuid.UUID,
    payload: SummaryEditRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3: Save lawyer edits to a coherent case summary before or after confirmation."""
    res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = res.scalar_one_or_none()
    if brief is None:
        raise HTTPException(status_code=404, detail="Case summary not found")

    await verify_case_access(session, brief.case_id, current_user)
    cleaned = payload.summary.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Summary cannot be empty")

    brief.summary = cleaned
    await log_audit(
        session,
        user_id=current_user.id,
        case_id=brief.case_id,
        action="summary_edited",
        details={"brief_id": str(brief.id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(brief)
    return _serialize_brief_summary(brief)


@router.post("/api/briefs/{brief_id}/regenerate-summary")
async def regenerate_brief_summary(
    brief_id: uuid.UUID,
    payload: Optional[RegenerateSummaryRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3: Regenerate the coherent case summary using optional lawyer guidance notes."""
    res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = res.scalar_one_or_none()
    if brief is None:
        raise HTTPException(status_code=404, detail="Case summary not found")

    await verify_case_access(session, brief.case_id, current_user)
    return await generate_consultation_summary(
        session=session,
        consultation_id=brief.consultation_id,
        actor_user_id=current_user.id,
        guidance_notes=payload.guidance_notes if payload else None,
    )


@router.post("/api/briefs/{brief_id}/confirm")
async def confirm_brief_summary(
    brief_id: uuid.UUID,
    payload: Optional[ConfirmSummaryRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3 -> Step 4 Gate: Lawyer confirms summary and triggers 12-part Snapshot extraction."""
    res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = res.scalar_one_or_none()
    if brief is None:
        raise HTTPException(status_code=404, detail="Case summary not found")

    await verify_case_access(session, brief.case_id, current_user)
    edited_summary = payload.summary if payload else None
    if edited_summary is not None and not edited_summary.strip():
        raise HTTPException(status_code=400, detail="Confirmed summary cannot be empty")

    try:
        return await confirm_summary_and_extract_snapshot(
            session=session,
            brief_id=brief.id,
            actor_user_id=current_user.id,
            edited_summary=edited_summary,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/consultations/{consultation_id}/audio")
async def stream_consultation_audio(
    consultation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Audio playback endpoint with separate permission check:
    default allows ONLY the advocate who ran the session.
    """
    res = await session.execute(
        select(Consultation).where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None:
        raise HTTPException(status_code=404, detail="Consultation not found")

    await verify_case_access(session, consult.case_id, current_user)

    if consult.advocate_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Audio playback denied: only the advocate who ran this session can play audio",
        )
    if not consult.audio_path or not await storage.file_exists(consult.audio_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No stored audio file for this session",
        )

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="audio_playback",
        details={"consultation_id": str(consult.id)},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()

    audio_bytes = await storage.read_file(consult.audio_path)
    return Response(content=audio_bytes, media_type="audio/wav")


# ═══════════════════════════════════════════════════════
#  WEBSOCKET LIVE CAPTION STREAM (/ws/consultations/{id})
# ═══════════════════════════════════════════════════════

@router.websocket("/ws/consultations/{consultation_id}")
async def consultation_websocket(
    websocket: WebSocket,
    consultation_id: uuid.UUID,
):
    """
    Real-time bidirectional WebSocket for voice consultations:
      - Auth via `?token=<jwt>`
      - Streams live captions with language badges (HI/TE/EN), speaker labels, and quality alerts
      - Supports binary 16kHz PCM audio frames AND JSON commands:
          {"action": "simulate_demo", "language": "hi"|"te"|"en"}
          {"action": "off_the_record", "enabled": true|false}
          {"action": "stop"}
    """
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4001, reason="Missing authentication token")
        return

    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(payload["sub"])
    except Exception:
        await websocket.close(code=4001, reason="Invalid authentication token")
        return

    async with async_session_factory() as session:
        c_res = await session.execute(
            select(Consultation)
            .options(selectinload(Consultation.segments))
            .where(Consultation.id == consultation_id)
        )
        consult = c_res.scalar_one_or_none()
        if consult is None:
            await websocket.close(code=4004, reason="Consultation not found")
            return

        part_res = await session.execute(
            select(CaseParticipant).where(
                CaseParticipant.case_id == consult.case_id,
                CaseParticipant.user_id == user_id,
            )
        )
        if part_res.scalar_one_or_none() is None:
            await websocket.close(code=4003, reason="Forbidden")
            return

        if (
            consult.session_type != ConsultationType.DICTATION
            and consult.consent_status != ConsentStatus.GRANTED
        ):
            await websocket.close(code=4003, reason="Client consent required")
            return

        case_res = await session.execute(select(Case).where(Case.id == consult.case_id))
        case = case_res.scalar_one()
        case_lang = case.language
        case_title = case.title
        seg_counter = len(consult.segments)
        elapsed_time = (
            max((s.end_time for s in consult.segments), default=0.0)
        )

    await websocket.accept()
    speech = get_speech_provider()
    llm = get_llm_provider()
    off_the_record = False
    pcm_buffer = bytearray()

    await websocket.send_json(
        {
            "type": "connected",
            "consultation_id": str(consultation_id),
            "provider": speech.provider_name,
        }
    )

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            if "bytes" in message and message["bytes"] is not None:
                if off_the_record:
                    continue
                chunk = message["bytes"]
                async with async_session_factory() as session:
                    c_res = await session.execute(
                        select(Consultation).where(Consultation.id == consultation_id)
                    )
                    consult = c_res.scalar_one()
                    if consult.session_type == ConsultationType.FULL_RECORDING:
                        pcm_buffer.extend(chunk)
                    # LIVE_NO_AUDIO discards chunk right after transcription

                stt_seg = await speech.transcribe_chunk(
                    chunk,
                    segment_index=seg_counter,
                    start_time=elapsed_time,
                    language_hint=case_lang,
                )
                clean_text = (stt_seg.original_text or "").strip()
                if is_non_speech_or_error_text(clean_text):
                    elapsed_time = stt_seg.end_time + 0.5
                    if stt_seg.quality_alert:
                        await websocket.send_json(
                            {
                                "type": "quality_alert",
                                "alert": stt_seg.quality_alert,
                            }
                        )
                    continue

                emb = await llm.embed_text(stt_seg.translated_text or clean_text)
                async with async_session_factory() as session:
                    seg = TranscriptSegment(
                        consultation_id=consultation_id,
                        segment_index=seg_counter,
                        source_segment_id=f"seg_{seg_counter + 1:02d}",
                        speaker=stt_seg.speaker,
                        language=stt_seg.language,
                        original_text=clean_text,
                        translated_text=stt_seg.translated_text or clean_text,
                        start_time=stt_seg.start_time,
                        end_time=stt_seg.end_time,
                        confidence=stt_seg.confidence,
                        snr_db=stt_seg.snr_db,
                        embedding=emb,
                    )
                    session.add(seg)
                    await session.commit()
                    await session.refresh(seg)
                    seg_payload = _serialize_segment(seg)

                seg_counter += 1
                elapsed_time = stt_seg.end_time + 0.5
                await websocket.send_json(
                    {
                        "type": "segment",
                        "segment": seg_payload,
                        "quality_alert": stt_seg.quality_alert,
                    }
                )

            elif "text" in message and message["text"] is not None:
                try:
                    data = json.loads(message["text"])
                except json.JSONDecodeError:
                    continue

                action = data.get("action")

                if action == "off_the_record":
                    enabled = bool(data.get("enabled", False))
                    off_the_record = enabled
                    if enabled:
                        async with async_session_factory() as session:
                            seg = TranscriptSegment(
                                consultation_id=consultation_id,
                                segment_index=seg_counter,
                                source_segment_id=f"seg_{seg_counter + 1:02d}",
                                speaker="System",
                                language="EN",
                                original_text="[OFF THE RECORD GAP]",
                                translated_text="[OFF THE RECORD GAP]",
                                start_time=round(elapsed_time, 1),
                                end_time=round(elapsed_time + 1.0, 1),
                                confidence=1.0,
                                snr_db=None,
                            )
                            session.add(seg)
                            await session.commit()
                            await session.refresh(seg)
                            seg_payload = _serialize_segment(seg)
                        seg_counter += 1
                        elapsed_time += 1.0
                        await websocket.send_json(
                            {
                                "type": "segment",
                                "segment": seg_payload,
                                "off_the_record": True,
                            }
                        )
                    else:
                        await websocket.send_json(
                            {"type": "status", "off_the_record": False}
                        )

                elif action == "simulate_demo":
                    lang_choice = data.get("language") or case_lang
                    demo_segs = speech.get_demo_stream_segments(
                        case_language=lang_choice,
                        case_context=case_title,
                    )
                    for d_seg in demo_segs:
                        if off_the_record:
                            break
                        await asyncio.sleep(0.85)
                        emb = await llm.embed_text(d_seg.translated_text or d_seg.original_text)
                        start_t = round(elapsed_time, 1)
                        dur = max(4.0, round(d_seg.end_time - d_seg.start_time, 1))
                        end_t = round(start_t + dur, 1)

                        async with async_session_factory() as session:
                            seg = TranscriptSegment(
                                consultation_id=consultation_id,
                                segment_index=seg_counter,
                                source_segment_id=f"seg_{seg_counter + 1:02d}",
                                speaker=d_seg.speaker,
                                language=d_seg.language,
                                original_text=d_seg.original_text,
                                translated_text=d_seg.translated_text,
                                start_time=start_t,
                                end_time=end_t,
                                confidence=d_seg.confidence,
                                snr_db=d_seg.snr_db,
                                embedding=emb,
                            )
                            session.add(seg)
                            await session.commit()
                            await session.refresh(seg)
                            seg_payload = _serialize_segment(seg)

                        seg_counter += 1
                        elapsed_time = end_t + 0.5
                        await websocket.send_json(
                            {
                                "type": "segment",
                                "segment": seg_payload,
                                "quality_alert": seg_payload["quality_alert"],
                            }
                        )

                    await websocket.send_json({"type": "simulation_complete"})

                elif action == "stop":
                    async with async_session_factory() as session:
                        if pcm_buffer:
                            wav_full = _wrap_pcm_as_wav(bytes(pcm_buffer))
                            c_res = await session.execute(
                                select(Consultation).where(Consultation.id == consultation_id)
                            )
                            consult = c_res.scalar_one()
                            if consult.session_type == ConsultationType.FULL_RECORDING:
                                rel_path = await storage.save_audio(
                                    wav_full,
                                    consultation_id=str(consultation_id),
                                )
                                consult.audio_path = rel_path
                                await session.commit()

                            # Recovery pass if live chunks yielded no segments yet
                            if seg_counter == 0:
                                full_stt = await speech.transcribe_audio(
                                    wav_full,
                                    language_hint=case_lang,
                                )
                                for s_res in full_stt.segments:
                                    c_text = (s_res.original_text or "").strip()
                                    if is_non_speech_or_error_text(c_text):
                                        continue
                                    emb = await llm.embed_text(s_res.translated_text or c_text)
                                    seg = TranscriptSegment(
                                        consultation_id=consultation_id,
                                        segment_index=seg_counter,
                                        source_segment_id=f"seg_{seg_counter + 1:02d}",
                                        speaker=s_res.speaker,
                                        language=s_res.language,
                                        original_text=c_text,
                                        translated_text=s_res.translated_text or c_text,
                                        start_time=s_res.start_time,
                                        end_time=s_res.end_time,
                                        confidence=s_res.confidence,
                                        snr_db=s_res.snr_db,
                                        embedding=emb,
                                    )
                                    session.add(seg)
                                    seg_counter += 1
                                await session.commit()

                        pipeline_summary = await process_consultation_pipeline(
                            session=session,
                            consultation_id=consultation_id,
                            actor_user_id=user_id,
                        )
                    await websocket.send_json(
                        {
                            "type": "processing_complete",
                            "summary": pipeline_summary,
                        }
                    )
                    break

    except WebSocketDisconnect:
        pass
