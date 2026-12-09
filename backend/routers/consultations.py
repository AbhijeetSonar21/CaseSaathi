"""
CaseSaathi Consultations Router — Consent-gated voice sessions, inline transcript editing,
audio playback permissions, Stage 2/3 processing, and real-time WebSocket streaming.
"""

from __future__ import annotations

import asyncio
import json
import time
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
    Document,
    ConsentStatus,
    Consultation,
    ConsultationStatus,
    ConsultationType,
    TranscriptSegment,
    User,
)
from providers.llm import get_llm_provider
from providers.speech import (
    MSG_UNAVAILABLE,
    MSG_UNAVAILABLE_SAVED,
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
from storage import StoragePathError, storage

import logging
from datetime import timedelta
from typing import Literal
from urllib.parse import quote

from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import and_, func, or_, text, update

from config import settings
from models import AuditLog
from services import dates as dates_svc
from services import demo_dictation
from services import languages as langs
from services import quality as audio_quality
from services import transcript as transcript_doc
from services import translation as translation_svc
from services.audit_trail import log_event, log_view_once
from services.categorizer import EmptyTranscriptError, has_usable_transcript
from services.missing_documents import COLLECTED_KEY, EVIDENCE_KEY, find_open_item, normalise, still_missing
from services.permissions import can, check, require
from services.versioning import (
    SEGMENT_FIELDS,
    SUMMARY_FIELDS,
    history_badges,
    record_version,
    snapshot,
)

logger = logging.getLogger("casesaathi.consultations")


def _summary_deadline() -> float:
    """Ceiling for preparing a summary. On-device engines write more slowly, so the ceiling grows with them."""
    from services import ai_gateway

    return float(settings.SUMMARY_DEADLINE_SECONDS) * ai_gateway.pace("summary")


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
    "kn": {
        "title": "ಕಕ್ಷಿದಾರರ ರೆಕಾರ್ಡಿಂಗ್ ಮತ್ತು ಲಿಪ್ಯಂತರ ಒಪ್ಪಿಗೆ",
        "body": (
            "ನಿಮ್ಮ ಅನುಮತಿಯೊಂದಿಗೆ, ನಿಖರವಾದ ಕಾನೂನು ಟಿಪ್ಪಣಿಗಳನ್ನು ಇಡಲು CaseSaathi ಇಂದಿನ ಕಾನೂನು ಸಮಾಲೋಚನೆಯನ್ನು ರೆಕಾರ್ಡ್ ಮಾಡಿ "
            "ಬರಹರೂಪಕ್ಕೆ ತರುತ್ತದೆ. ಸಂಗ್ರಹಿಸಿದ ಆಡಿಯೋವನ್ನು ಈ ಅಧಿವೇಶನವನ್ನು ನಡೆಸುತ್ತಿರುವ ವಕೀಲರು ಮಾತ್ರ ಕೇಳಬಹುದು. "
            "ನಿಮ್ಮ ಕಾನೂನು ಪ್ರಾತಿನಿಧ್ಯದ ಮೇಲೆ ಯಾವುದೇ ಪರಿಣಾಮವಿಲ್ಲದೆ ನೀವು ಯಾವಾಗ ಬೇಕಾದರೂ ರೆಕಾರ್ಡಿಂಗ್ ಅನ್ನು ನಿರಾಕರಿಸಬಹುದು."
        ),
    },
    "ml": {
        "title": "കക്ഷിയുടെ റെക്കോർഡിംഗിനും പകർത്തെഴുത്തിനുമുള്ള സമ്മതം",
        "body": (
            "നിങ്ങളുടെ അനുമതിയോടെ, കൃത്യമായ നിയമ കുറിപ്പുകൾ സൂക്ഷിക്കുന്നതിനായി CaseSaathi ഇന്നത്തെ നിയമ കൂടിയാലോചന റെക്കോർഡ് ചെയ്ത് "
            "എഴുതിയെടുക്കും. സൂക്ഷിച്ചിരിക്കുന്ന ശബ്ദരേഖ ഈ സെഷൻ നടത്തുന്ന അഭിഭാഷകന് മാത്രമേ കേൾക്കാനാകൂ. "
            "നിങ്ങളുടെ നിയമ പ്രാതിനിധ്യത്തെ ഒരു തരത്തിലും ബാധിക്കാതെ, എപ്പോൾ വേണമെങ്കിലും നിങ്ങൾക്ക് റെക്കോർഡിംഗ് നിരസിക്കാം."
        ),
    },
    "gu": {
        "title": "અસીલ રેકોર્ડિંગ અને લિપ્યંતરણ સંમતિ",
        "body": (
            "આપની પરવાનગીથી, ચોક્કસ કાનૂની નોંધો રાખવા માટે CaseSaathi આજની કાનૂની સલાહ-મસલતને રેકોર્ડ કરીને લખાણમાં ફેરવશે. "
            "સાચવેલો ઓડિયો ફક્ત આ સત્ર સંભાળનાર વકીલ જ સાંભળી શકશે. "
            "આપના કાનૂની પ્રતિનિધિત્વ પર કોઈ અસર વિના, આપ કોઈપણ સમયે રેકોર્ડિંગનો ઇનકાર કરી શકો છો."
        ),
    },
    "bn": {
        "title": "মক্কেলের রেকর্ডিং ও প্রতিলিপি সম্মতি",
        "body": (
            "আপনার অনুমতি নিয়ে, সঠিক আইনি নোট রাখার জন্য CaseSaathi আজকের আইনি পরামর্শ রেকর্ড করে লিখিত আকারে রাখবে। "
            "সংরক্ষিত অডিও শুধুমাত্র এই সেশন পরিচালনাকারী আইনজীবীই শুনতে পারবেন। "
            "আপনার আইনি প্রতিনিধিত্বে কোনো প্রভাব ছাড়াই আপনি যেকোনো সময় রেকর্ডিং প্রত্যাখ্যান করতে পারেন।"
        ),
    },
    "pa": {
        "title": "ਮੁਵੱਕਿਲ ਰਿਕਾਰਡਿੰਗ ਅਤੇ ਲਿਪੀਅੰਤਰਨ ਸਹਿਮਤੀ",
        "body": (
            "ਤੁਹਾਡੀ ਇਜਾਜ਼ਤ ਨਾਲ, ਸਹੀ ਕਾਨੂੰਨੀ ਨੋਟ ਰੱਖਣ ਲਈ CaseSaathi ਅੱਜ ਦੇ ਕਾਨੂੰਨੀ ਸਲਾਹ-ਮਸ਼ਵਰੇ ਨੂੰ ਰਿਕਾਰਡ ਕਰਕੇ ਲਿਖਤੀ ਰੂਪ ਵਿੱਚ ਰੱਖੇਗਾ। "
            "ਸਾਂਭਿਆ ਗਿਆ ਆਡੀਓ ਸਿਰਫ਼ ਇਸ ਸੈਸ਼ਨ ਨੂੰ ਸੰਭਾਲਣ ਵਾਲੇ ਵਕੀਲ ਹੀ ਸੁਣ ਸਕਦੇ ਹਨ। "
            "ਤੁਸੀਂ ਆਪਣੀ ਕਾਨੂੰਨੀ ਨੁਮਾਇੰਦਗੀ 'ਤੇ ਕਿਸੇ ਵੀ ਅਸਰ ਤੋਂ ਬਿਨਾਂ ਕਿਸੇ ਵੀ ਸਮੇਂ ਰਿਕਾਰਡਿੰਗ ਤੋਂ ਇਨਕਾਰ ਕਰ ਸਕਦੇ ਹੋ।"
        ),
    },
    "od": {
        "title": "ମକ୍କେଲଙ୍କ ରେକର୍ଡିଂ ଓ ଲିପ୍ୟନ୍ତରଣ ସମ୍ମତି",
        "body": (
            "ଆପଣଙ୍କ ଅନୁମତି ସହିତ, ସଠିକ୍ ଆଇନଗତ ଟିପ୍ପଣୀ ରଖିବା ପାଇଁ CaseSaathi ଆଜିର ଆଇନଗତ ପରାମର୍ଶକୁ ରେକର୍ଡ କରି ଲିଖିତ ରୂପରେ ରଖିବ। "
            "ସଂରକ୍ଷିତ ଅଡିଓ କେବଳ ଏହି ଅଧିବେଶନ ପରିଚାଳନା କରୁଥିବା ଓକିଲ ହିଁ ଶୁଣିପାରିବେ। "
            "ଆପଣଙ୍କ ଆଇନଗତ ପ୍ରତିନିଧିତ୍ୱ ଉପରେ କୌଣସି ପ୍ରଭାବ ନପକାଇ ଆପଣ ଯେକୌଣସି ସମୟରେ ରେକର୍ଡିଂକୁ ମନା କରିପାରିବେ।"
        ),
    },
    "ur": {
        "title": "مؤکل کی ریکارڈنگ اور تحریر کی رضامندی",
        "body": (
            "آپ کی اجازت سے، درست قانونی نوٹس رکھنے کے لیے CaseSaathi آج کی قانونی مشاورت کو ریکارڈ کر کے تحریری شکل میں محفوظ کرے گا۔ "
            "محفوظ شدہ آڈیو صرف اس نشست کو سنبھالنے والے وکیل ہی سن سکتے ہیں۔ "
            "آپ اپنی قانونی نمائندگی پر کسی اثر کے بغیر کسی بھی وقت ریکارڈنگ سے انکار کر سکتے ہیں۔"
        ),
    },
    "as": {
        "title": "মক্কেলৰ ৰেকৰ্ডিং আৰু প্ৰতিলিপিৰ সন্মতি",
        "body": (
            "আপোনাৰ অনুমতি সাপেক্ষে, সঠিক আইনী টোকা ৰাখিবলৈ CaseSaathi-এ আজিৰ আইনী পৰামৰ্শ ৰেকৰ্ড কৰি লিখিত ৰূপত ৰাখিব। "
            "সংৰক্ষিত অডিঅ' কেৱল এই অধিৱেশন পৰিচালনা কৰা অধিবক্তাইহে শুনিব পাৰিব। "
            "আপোনাৰ আইনী প্ৰতিনিধিত্বত কোনো প্ৰভাৱ নপৰাকৈ আপুনি যিকোনো সময়ত ৰেকৰ্ডিং অস্বীকাৰ কৰিব পাৰে।"
        ),
    },
    "ne": {
        "title": "सेवाग्राहीको रेकर्डिङ तथा प्रतिलिपि सहमति",
        "body": (
            "तपाईंको अनुमतिमा, सही कानुनी टिपोट राख्न CaseSaathi ले आजको कानुनी परामर्श रेकर्ड गरी लिखित रूपमा राख्नेछ। "
            "सुरक्षित गरिएको अडियो यो सत्र सञ्चालन गर्ने अधिवक्ताले मात्र सुन्न सक्नुहुन्छ। "
            "तपाईंको कानुनी प्रतिनिधित्वमा कुनै असर नपर्ने गरी तपाईं जुनसुकै बेला रेकर्डिङ अस्वीकार गर्न सक्नुहुन्छ।"
        ),
    },
    "kok": {
        "title": "अशिलाचें रेकॉर्डिंग आनी लिप्यंतरण संमती",
        "body": (
            "तुमच्या परवानगेन, अचूक कायदेशीर नोंदी दवरपाक CaseSaathi आयच्या कायदेशीर सल्लो-मसलतीचें रेकॉर्डिंग करून ती बरपावळींत दवरतलें. "
            "सांबाळून दवरिल्लो ऑडियो फकत ह्या सत्राचें काम पळोवपी वकीलूच आयकूंक शकता. "
            "तुमच्या कायदेशीर प्रतिनिधित्वाचेर कसलोच परिणाम जायनासतना तुमी खंयच्याय वेळार रेकॉर्डिंगाक नकार दिवंक शकतात."
        ),
    },
    "mai": {
        "title": "मुवक्किलक रिकॉर्डिंग आ प्रतिलिपि सहमति",
        "body": (
            "अहाँक अनुमतिसँ, सही कानूनी टिप्पणी रखबाक लेल CaseSaathi आजुक कानूनी परामर्शकेँ रिकॉर्ड कए लिखित रूपमे राखत। "
            "सुरक्षित ऑडियो केवल एहि सत्रक संचालन करएबला अधिवक्ता टा सुनि सकैत छथि। "
            "अहाँ अपन कानूनी प्रतिनिधित्व पर कोनो प्रभाव बिना कोनो समय रिकॉर्डिंगसँ मना कए सकैत छी।"
        ),
    },
    "sa": {
        "title": "पक्षकारस्य ध्वनिमुद्रणस्य लिप्यन्तरणस्य च सम्मतिः",
        "body": (
            "भवतः अनुमत्या, समीचीनानि विधिसम्बद्धानि टिप्पणानि रक्षितुं CaseSaathi अद्यतनं विधिपरामर्शं ध्वनिमुद्रय्य लिखितरूपेण रक्षिष्यति। "
            "रक्षितं ध्वनिमुद्रणम् अस्य सत्रस्य सञ्चालकः अधिवक्ता एव श्रोतुं शक्नोति। "
            "भवतः विधिप्रतिनिधित्वे कमपि प्रभावं विना भवान् कदापि ध्वनिमुद्रणं निराकर्तुं शक्नोति।"
        ),
    },
    "sd": {
        "title": "موڪل جي رڪارڊنگ ۽ لکت جي رضامندي",
        "body": (
            "اوهان جي اجازت سان، درست قانوني نوٽس رکڻ لاءِ CaseSaathi اڄوڪي قانوني صلاح مشوري کي رڪارڊ ڪري لکت ۾ محفوظ ڪندو. "
            "محفوظ ٿيل آڊيو صرف هن سيشن کي سنڀاليندڙ وڪيل ئي ٻڌي سگهي ٿو. "
            "اوهان پنهنجي قانوني نمائندگي تي ڪنهن به اثر کان سواءِ ڪنهن به وقت رڪارڊنگ کان انڪار ڪري سگهو ٿا."
        ),
    },
}
# Dogri, Bodo, Kashmiri, Manipuri (Meitei) and Santali have no written wording yet: the English notice is shown and
# read out in the client's language (the consultation is still recorded with the client's language).


def _consent_language(value: Optional[str]) -> str:
    """Any of the 22 scheduled languages or English, in any spelling ("bn", "bn-IN", "Bengali"); 400 otherwise."""
    code = langs.normalize_language(value or "en")
    if not code:
        raise HTTPException(status_code=400, detail="Choose a language for the consent notice.")
    return code


ChangeSource = Literal["manual", "voice", "selection_edit", "ai"]
MAX_SEGMENT_CHARS = 8000
MAX_SUMMARY_CHARS = 60000
MAX_WS_CHUNK_BYTES = 2 * 1024 * 1024
OFF_RECORD_MARK = "[OFF THE RECORD"

# Plain-language messages shown to the advocate (no technical wording).
MSG_EMPTY = "Nothing was captured in this session, so there is nothing to summarise. The session has been closed."
MSG_TIMEOUT = "Preparing the summary took longer than expected. Your transcript is safe. Please try again."
MSG_FAILED = "The summary could not be prepared right now. Your transcript is safe. Please try again."
MSG_INTERRUPTED = "Preparing the summary was interrupted. Your transcript is safe. Please try again."
MSG_PROCESSING = "Your summary is being prepared. It will appear here shortly."
MSG_DECLINED = "The client declined recording. You can continue by dictating your own notes instead."
MSG_NEVER_STARTED = "This session was never started."


class CreateConsultationRequest(BaseModel):
    session_type: ConsultationType = ConsultationType.DICTATION
    consent_status: Optional[ConsentStatus] = None
    consent_language: str = Field(default="en", max_length=10)


class ConsentUpdateRequest(BaseModel):
    consent_status: ConsentStatus
    consent_language: str = Field(default="en", max_length=10)


class SegmentCreateRequest(BaseModel):
    speaker: str = Field(default="Advocate", max_length=100)
    language: str = Field(default="HI-EN", max_length=10)
    original_text: str = Field(max_length=MAX_SEGMENT_CHARS)
    translated_text: Optional[str] = Field(default=None, max_length=MAX_SEGMENT_CHARS)
    start_time: float = Field(default=0.0, ge=0)
    end_time: float = Field(default=5.0, ge=0)
    confidence: float = Field(default=0.95, ge=0, le=1)
    snr_db: Optional[float] = 30.0


class SegmentEditRequest(BaseModel):
    # An empty string removes the correction (the transcript shows what was recorded again).
    edited_text: str = Field(max_length=MAX_SEGMENT_CHARS)
    source: ChangeSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class SummaryEditRequest(BaseModel):
    summary: str = Field(max_length=MAX_SUMMARY_CHARS)
    source: ChangeSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class RegenerateSummaryRequest(BaseModel):
    guidance_notes: Optional[str] = Field(default=None, max_length=2000)


class ConfirmSummaryRequest(BaseModel):
    summary: Optional[str] = Field(default=None, max_length=MAX_SUMMARY_CHARS)
    source: ChangeSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class SnapshotEditRequest(BaseModel):
    # Only the sections you send are replaced; they must already exist in the snapshot.
    snapshot: dict
    source: ChangeSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


class AbandonRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=300)


class SimulateRequest(BaseModel):
    language: Optional[str] = Field(default=None, max_length=10)


def _is_off_record_text(text_value: Optional[str]) -> bool:
    return OFF_RECORD_MARK in (text_value or "").upper()


def _serialize_segment(seg: TranscriptSegment, badge: Optional[dict] = None) -> dict:
    off_record = _is_off_record_text(seg.original_text)
    alerts = (
        []
        if off_record
        else audio_quality.quality_alerts(
            confidence=seg.confidence, snr_db=seg.snr_db, start_time=seg.start_time
        )
    )
    out = {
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
        "quality_alert": alerts[0].message if alerts else None,
        "quality_alerts": [a.as_dict() for a in alerts],
        "is_off_record_gap": off_record,
        "edited": bool(seg.edited_text),
    }
    if badge is not None:
        out["version_count"] = badge.get("version_count", 1)
        out["last_changed_by"] = badge.get("last_changed_by")
        out["last_changed_at"] = badge.get("last_changed_at")
        out["last_change_source"] = badge.get("last_change_source")
    return out


def _capture_started(c: Consultation) -> bool:
    return bool(c.audio_path) or any(
        not _is_off_record_text(s.original_text) for s in c.segments
    )


def _serialize_consultation(c: Consultation, current_user_id: uuid.UUID) -> dict:
    can_play_audio = c.advocate_id == current_user_id and bool(c.audio_path)
    client_mode = c.session_type != ConsultationType.DICTATION
    declined = c.consent_status == ConsentStatus.DECLINED
    brief_ids = sorted(c.briefs, key=lambda b: b.created_at or datetime.min.replace(tzinfo=timezone.utc))
    return {
        "id": str(c.id),
        "case_id": str(c.case_id),
        "advocate_id": str(c.advocate_id),
        "session_type": c.session_type.value,
        "consent_status": c.consent_status.value,
        "consent_language": c.consent_language,
        "consent_timestamp_utc": c.consent_timestamp_utc.isoformat() if c.consent_timestamp_utc else None,
        # Consent can be recorded once. It is locked after a decision, and after capture has started.
        "consent_locked": (not client_mode)
        or c.consent_status != ConsentStatus.PENDING
        or _capture_started(c),
        "offer_dictation": declined,
        "status": c.status.value,
        "processing_error": c.processing_error,
        "can_retry": c.status == ConsultationStatus.FAILED,
        "off_the_record": bool(c.off_the_record),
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
        "brief_id": str(brief_ids[0].id) if brief_ids else None,
    }


@router.get("/api/consultations/consent-copy")
async def get_consent_copy():
    """Consent notices by language. A language missing here still works: the English notice is read out in it."""
    return LOCALIZED_CONSENT_COPY


# Demo Mode dictation sentences live in services/demo_dictation.py: per case and language, grounded in that case's own records.
_DEMO_DICTATION_SNIPPETS = {c: demo_dictation.NEUTRAL[c] for c in demo_dictation.CONTEXTS}  # kept for older imports (neutral only)


async def _text_in_target(text: str, source_hint: Optional[str], target_language: Optional[str]) -> dict:
    """Optional translation of what was said into another language (the interface's "Read in")."""
    target = langs.normalize_language(target_language) if target_language else None
    if not target or not text.strip():
        return {}
    try:
        out = await translation_svc.translate_text(text, target, source_language=langs.normalize_language(source_hint) or None)
    except Exception:  # transcription itself worked; the translation is a bonus and must never fail the request
        return {"target_language": target, "text_in_target": None, "text_in_target_needs_review": False}
    if out.preview:
        return {"target_language": target, "text_in_target": None, "text_in_target_needs_review": False}
    return {"target_language": target, "text_in_target": out.text, "text_in_target_needs_review": bool(out.needs_review)}


@router.post("/api/speech/transcribe")
async def transcribe_voice_dictation(
    file: UploadFile = File(...),
    language_hint: Optional[str] = Form(default=None),
    context_hint: Optional[str] = Form(default=None),
    target_language: Optional[str] = Form(default=None),
    case_id: Optional[uuid.UUID] = Form(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Lightweight Speech-to-Text endpoint for voice-first dictation buttons
    (Fact Edit & Approve, Post-Hearing Dictation, Case Q&A, and Tasks).
    Uses Sarvam AI saaras:v4 (with timeout circuit-breaker) + Gemini Native Audio failover.

    `reason` is null when the audio was read; otherwise "request" (the audio could not be read),
    "busy" (try again in a moment) or "unavailable" (no credit or quota left, or an outage: type instead).
    With `target_language`, `text_in_target` holds the transcript translated into it.
    `case_id` (optional) names the case the button is on. Live mode ignores it. In Demo Mode, where nothing can
    really be heard, it picks a sentence about that case; without it the sentence names no one.
    """
    limit = int(settings.MAX_AUDIO_UPLOAD_MB) * 1024 * 1024
    audio_bytes = await file.read(limit + 1)
    if len(audio_bytes) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"That audio file is too large. The limit is {settings.MAX_AUDIO_UPLOAD_MB} MB.",
        )
    if not audio_bytes or len(audio_bytes) < 100:
        raise HTTPException(status_code=400, detail="Audio clip too short")

    speech = get_speech_provider()
    if speech.provider_name == "mock" and context_hint in demo_dictation.CONTEXTS:
        case_text = None
        if case_id is not None:
            case = await verify_case_access(session, case_id, current_user)
            case_text = f"{case.title} {case.case_number}"
        text_found, code = demo_dictation.snippet_for(context_hint, case_text, language_hint)
        english = demo_dictation.english_snippet(context_hint, case_text) or text_found
        return {
            "text": text_found,
            "original_text": text_found,
            "translated_text": english,
            "language": code.upper(),
            "provider": "mock",
            "warning": None,
            "reason": None,
            **await _text_in_target(text_found, code, target_language),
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
            "reason": stt_res.error_kind,
        }

    orig_merged = " ".join(s.original_text.strip() for s in valid if s.original_text.strip())
    trans_merged = " ".join(
        (s.translated_text or s.original_text).strip()
        for s in valid
        if (s.translated_text or s.original_text).strip()
    )
    extra = await _text_in_target(orig_merged, valid[0].language_code or language_hint, target_language)
    return {
        "text": trans_merged or orig_merged,
        "original_text": orig_merged,
        "translated_text": trans_merged or orig_merged,
        "language": valid[0].language,
        "provider": stt_res.provider,
        "warning": stt_res.warnings[0] if stt_res.warnings else None,
        "reason": None,
        **extra,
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
        .options(selectinload(Consultation.segments), selectinload(Consultation.briefs))
        .where(Consultation.case_id == case_id)
        .order_by(Consultation.started_at.desc())
    )
    items = list(res.scalars().all())
    await _reconcile(session, items)
    return [_serialize_consultation(c, current_user.id) for c in items]


@router.post("/api/cases/{case_id}/consultations", status_code=status.HTTP_201_CREATED)
async def create_consultation(
    case_id: uuid.UUID,
    payload: CreateConsultationRequest,
    request: Request,
    current_user: User = Depends(require("record_consultations")),
    session: AsyncSession = Depends(get_session),
):
    """Create a consultation session.

    Advocate dictation captures no client audio, so it starts ready. Sessions that capture the client
    (live or full recording) always start with consent pending: consent can only be recorded after the
    client has been shown the notice (POST /consent), never at creation.
    """
    await verify_case_access(session, case_id, current_user)

    language = _consent_language(payload.consent_language)

    now_utc = datetime.now(timezone.utc)
    if payload.session_type == ConsultationType.DICTATION:
        initial_consent = ConsentStatus.GRANTED
    else:
        if payload.consent_status not in (None, ConsentStatus.PENDING):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Consent can only be recorded after the client has been shown the notice. "
                    "Start the session first, then record their decision."
                ),
            )
        initial_consent = ConsentStatus.PENDING

    consult = Consultation(
        case_id=case_id,
        advocate_id=current_user.id,
        session_type=payload.session_type,
        consent_status=initial_consent,
        consent_language=language,
        consent_timestamp_utc=now_utc if initial_consent == ConsentStatus.GRANTED else None,
        status=ConsultationStatus.RECORDING,
    )
    session.add(consult)
    await session.flush()

    await log_event(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="consultation_started",
        details={
            "consultation_id": str(consult.id),
            "entity_id": str(consult.id),
            "session_type": consult.session_type.value,
            "consent_status": consult.consent_status.value,
        },
        request=request,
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
    """Record the client's consent decision (once).

    * pending -> granted | declined is the only normal path;
    * the same decision again is accepted and changes nothing;
    * a decision cannot be changed once capture has started, and "declined" is final: the session is
      closed and the response offers advocate dictation instead.
    """
    consult = await _load_consultation(session, consultation_id, current_user)
    language = _consent_language(payload.consent_language)
    wanted = payload.consent_status
    if wanted == ConsentStatus.PENDING:
        raise HTTPException(status_code=400, detail="Choose whether the client agrees or declines.")

    # Dictation never captures the client: nothing to record.
    if consult.session_type == ConsultationType.DICTATION:
        return _serialize_consultation(consult, current_user.id)

    if consult.consent_status == wanted:
        data = _serialize_consultation(consult, current_user.id)
        if wanted == ConsentStatus.DECLINED:
            data["message"] = MSG_DECLINED
        return data

    if consult.consent_status == ConsentStatus.DECLINED:
        raise HTTPException(
            status_code=409,
            detail=(
                "The client declined recording, and that decision cannot be changed. "
                "Start a new session if they have changed their mind."
            ),
        )
    if consult.consent_status == ConsentStatus.GRANTED and _capture_started(consult):
        raise HTTPException(
            status_code=409,
            detail=(
                "Consent was already given and recording has started, so it cannot be changed here. "
                "End the session if the client wants to stop."
            ),
        )
    if consult.status != ConsultationStatus.RECORDING:
        raise HTTPException(status_code=409, detail="This session has ended. Start a new session.")

    consult.consent_status = wanted
    consult.consent_language = language
    consult.consent_timestamp_utc = datetime.now(timezone.utc)
    if wanted == ConsentStatus.DECLINED:
        consult.status = ConsultationStatus.ABANDONED
        consult.ended_at = datetime.now(timezone.utc)
        consult.processing_error = "The client declined recording."

    await log_event(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="consent_recorded",
        details={
            "consultation_id": str(consult.id),
            "entity_id": str(consult.id),
            "consent_status": wanted.value,
            "consent_language": language,
        },
        request=request,
    )
    await session.commit()
    await session.refresh(consult)
    data = _serialize_consultation(consult, current_user.id)
    if wanted == ConsentStatus.DECLINED:
        data["message"] = MSG_DECLINED
    return data


@router.get("/api/consultations/{consultation_id}")
async def get_consultation(
    consultation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get consultation metadata, ordered transcript segments, and generated briefs."""
    consult = await _load_consultation(session, consultation_id, current_user)
    await _reconcile(session, [consult])

    ordered = sorted(consult.segments, key=lambda x: x.segment_index)
    badges = await history_badges(session, "transcript_segment", [s.id for s in ordered])
    data = _serialize_consultation(consult, current_user.id)
    data["segments"] = [_serialize_segment(s, badges.get(str(s.id))) for s in ordered]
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
    if await log_view_once(
        session,
        user_id=current_user.id,
        action="transcript_viewed",
        case_id=consult.case_id,
        entity_id=consult.id,
        details={"consultation_id": str(consult.id)},
        request=request,
    ):
        await session.commit()
    return data


@router.get("/api/consultations/{consultation_id}/status")
async def get_consultation_status(
    consultation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Light status check for polling while a summary is being prepared."""
    consult = await _load_consultation(session, consultation_id, current_user)
    await _reconcile(session, [consult])
    brief = _first_brief(consult)
    return {
        "consultation_id": str(consult.id),
        "status": consult.status.value,
        "processing": consult.status == ConsultationStatus.PROCESSING,
        "ready": consult.status == ConsultationStatus.COMPLETED and brief is not None,
        "can_retry": consult.status == ConsultationStatus.FAILED,
        "processing_error": consult.processing_error,
        "brief_id": str(brief.id) if brief else None,
        "segments_count": len(consult.segments),
    }


@router.post("/api/consultations/{consultation_id}/segments")
async def add_transcript_segment(
    consultation_id: uuid.UUID,
    payload: SegmentCreateRequest,
    current_user: User = Depends(require("record_consultations")),
    session: AsyncSession = Depends(get_session),
):
    """Append a transcript segment (enforces the consent gate for client recording modes)."""
    consult = await _load_consultation(session, consultation_id, current_user)
    _require_capture_open(consult)

    original = payload.original_text.strip()
    if not original:
        raise HTTPException(status_code=400, detail="The line is empty.")
    if payload.end_time < payload.start_time:
        raise HTTPException(status_code=400, detail="The end time cannot be before the start time.")

    translated = (payload.translated_text or "").strip() or original
    embedding = None if _is_off_record_text(original) else await _embed(translated)
    seg = (
        await _append_segments(
            session,
            consult.id,
            [
                {
                    "speaker": payload.speaker.strip() or "Speaker",
                    "language": payload.language.strip() or "EN",
                    "original_text": original,
                    "translated_text": translated,
                    "start_time": payload.start_time,
                    "end_time": payload.end_time,
                    "confidence": payload.confidence,
                    "snr_db": payload.snr_db,
                    "embedding": embedding,
                }
            ],
        )
    )[0]
    await session.commit()
    await session.refresh(seg)
    return _serialize_segment(seg)


@router.post("/api/consultations/{consultation_id}/audio-upload")
async def upload_consultation_audio(
    consultation_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    language_hint: Optional[str] = Form(default=None),
    offset_seconds: float = Form(default=0.0),
    current_user: User = Depends(require("record_consultations")),
    session: AsyncSession = Depends(get_session),
):
    """
    Upload an audio clip for Stage 1 transcription.
    Respects session_type: LIVE_NO_AUDIO discards raw audio bytes immediately after STT;
    FULL_RECORDING stores audio via StorageService only when consent is granted.

    `offset_seconds` is where this clip starts in the session: an uploaded part that starts at 03:20 has its
    lines timed 03:20 onwards. In an advocate dictation session every line is the Advocate's.
    """
    consult = await _load_consultation(session, consultation_id, current_user)
    _require_capture_open(consult)

    limit = int(settings.MAX_AUDIO_UPLOAD_MB) * 1024 * 1024
    audio_bytes = await file.read(limit + 1)
    if len(audio_bytes) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"That audio file is too large. The limit is {settings.MAX_AUDIO_UPLOAD_MB} MB.",
        )
    if len(audio_bytes) < 100:
        raise HTTPException(status_code=400, detail="That audio clip is empty or too short.")

    speech = get_speech_provider()
    try:
        stt_result = await asyncio.wait_for(
            speech.transcribe_audio(
                audio_bytes,
                language_hint=language_hint,
                filename=file.filename or "recording.wav",
            ),
            timeout=STT_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=503,
            detail="Transcribing the audio took too long. Please try a shorter clip.",
        )

    if consult.session_type == ConsultationType.FULL_RECORDING:
        saved_rel = await storage.save_audio(
            audio_bytes,
            consultation_id=str(consult.id),
            filename=file.filename or f"{consult.id}.wav",
        )
        consult.audio_path = saved_rel

    offset = max(0.0, min(float(offset_seconds or 0.0), 24 * 3600.0))
    dictation = consult.session_type == ConsultationType.DICTATION
    items: list[dict] = []
    for s_res in stt_result.segments:
        clean_orig = (s_res.original_text or "").strip()
        if is_non_speech_or_error_text(clean_orig):
            continue
        translated = (s_res.translated_text or clean_orig).strip()
        items.append(
            {
                "speaker": "Advocate" if dictation else s_res.speaker,
                "language": s_res.language,
                "original_text": clean_orig[:MAX_SEGMENT_CHARS],
                "translated_text": translated[:MAX_SEGMENT_CHARS],
                "start_time": round(s_res.start_time + offset, 1),
                "end_time": round(s_res.end_time + offset, 1),
                "confidence": s_res.confidence,
                "snr_db": s_res.snr_db,
                "embedding": await _embed(translated),
            }
        )
    created = await _append_segments(session, consult.id, items) if items else []

    await log_event(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="audio_uploaded",
        details={
            "consultation_id": str(consult.id),
            "entity_id": str(consult.id),
            "segments_added": len(created),
            "audio_stored": bool(consult.audio_path),
        },
        request=request,
    )
    await session.commit()
    warnings = list(stt_result.warnings)
    if stt_result.error_kind == "unavailable" and consult.audio_path:
        # The recording really was kept, so say so.
        warnings = [MSG_UNAVAILABLE_SAVED if w == MSG_UNAVAILABLE else w for w in warnings]
    return {
        "provider": stt_result.provider,
        "audio_stored": bool(consult.audio_path),
        "reason": stt_result.error_kind,
        "warnings": warnings,
        "segments": [_serialize_segment(s) for s in created],
    }


@router.patch("/api/consultations/{consultation_id}/segments/{segment_id}")
async def edit_transcript_segment(
    consultation_id: uuid.UUID,
    segment_id: uuid.UUID,
    payload: SegmentEditRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Inline edit a transcript segment.
    Preserves `original_text` and `translated_text` immutably; stores the correction in `edited_text`.
    Every correction is versioned (who, when, what it said before, how) and can be restored.
    """
    consult = await _load_consultation(session, consultation_id, current_user)
    res = await session.execute(
        select(TranscriptSegment).where(
            TranscriptSegment.id == segment_id,
            TranscriptSegment.consultation_id == consultation_id,
        )
    )
    seg = res.scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=404, detail="Transcript segment not found")
    if _is_off_record_text(seg.original_text):
        raise HTTPException(status_code=400, detail="This marks time that was off the record. It cannot be edited.")
    if consult.status == ConsultationStatus.PROCESSING:
        raise HTTPException(
            status_code=409,
            detail="The summary is being prepared right now. Try again in a moment.",
        )

    new_text = payload.edited_text.strip() or None
    before = snapshot(seg, SEGMENT_FIELDS)
    if (seg.edited_text or None) == new_text:
        return _serialize_segment(seg)

    seg.edited_text = new_text
    seg.embedding = await _embed(seg.edited_text or seg.translated_text or seg.original_text)
    row = await record_version(
        session,
        case_id=consult.case_id,
        entity_type="transcript_segment",
        entity_id=seg.id,
        data=snapshot(seg, SEGMENT_FIELDS),
        previous=before,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=payload.note,
        meta={
            "consultation_id": str(consult.id),
            "source_segment_id": seg.source_segment_id,
            "at": transcript_doc.mm_ss(seg.start_time),
        },
    )
    if row is not None:
        await log_event(
            session,
            user_id=current_user.id,
            case_id=consult.case_id,
            action="segment_edited",
            details={
                "consultation_id": str(consult.id),
                "segment_id": str(seg.id),
                "entity_id": str(seg.id),
                "source_segment_id": seg.source_segment_id,
                "source": payload.source,
            },
            request=request,
        )
    await session.commit()
    await session.refresh(seg)
    badge = (await history_badges(session, "transcript_segment", [seg.id])).get(str(seg.id))
    return _serialize_segment(seg, badge)


# ═══════════════════════════════════════════════════════
#  SESSION LIFECYCLE: stop, retry, cancel (B-16, B-34)
# ═══════════════════════════════════════════════════════

STT_TIMEOUT_SECONDS = 90.0
CHUNK_STT_TIMEOUT_SECONDS = 45.0
STALE_PROCESSING_GRACE_SECONDS = 30.0
EMPTY_SESSION_EXPIRY_HOURS = 12

# Summary runs in this process. A run is never tied to the request that started it, so a closed
# tab or a dropped connection cannot leave a session half-way.
_JOBS: dict[uuid.UUID, asyncio.Task] = {}


class SummaryJobError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _first_brief(c: Consultation) -> Optional[Brief]:
    briefs = sorted(c.briefs, key=lambda b: b.created_at or datetime.min.replace(tzinfo=timezone.utc))
    return briefs[0] if briefs else None


def _summary_payload(brief: Brief, provider: str = "saved") -> dict:
    sections = (brief.structured_snapshot or {}).get("summary_sections")
    return {
        "ai_label": AI_ASSISTED_LABEL,
        "provider": provider,
        "brief_id": str(brief.id),
        "consultation_id": str(brief.consultation_id),
        "summary_status": brief.summary_status,
        "summary": brief.summary,
        "summary_sections": sections,
        "parties": brief.parties or [],
        "processing_status": "ready",
    }


async def _load_consultation(
    session: AsyncSession,
    consultation_id: uuid.UUID,
    user: User,
    *,
    case_id: Optional[uuid.UUID] = None,
) -> Consultation:
    res = await session.execute(
        select(Consultation)
        .options(selectinload(Consultation.segments), selectinload(Consultation.briefs))
        .where(Consultation.id == consultation_id)
    )
    consult = res.scalar_one_or_none()
    if consult is None or (case_id is not None and consult.case_id != case_id):
        raise HTTPException(status_code=404, detail="Consultation not found")
    await verify_case_access(session, consult.case_id, user)
    return consult


def _require_capture_open(consult: Consultation) -> None:
    """Capture needs consent (client modes) and a session that is still recording."""
    if (
        consult.session_type != ConsultationType.DICTATION
        and consult.consent_status != ConsentStatus.GRANTED
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Capture locked until client consent is granted",
        )
    if consult.status != ConsultationStatus.RECORDING:
        raise HTTPException(
            status_code=409,
            detail="This session has ended. Start a new session to add to the record.",
        )


async def _embed(text_value: str):
    """Search vector for a transcript line. Failure is harmless: it is filled in later."""
    try:
        return await asyncio.wait_for(get_llm_provider().embed_text(text_value), timeout=12)
    except Exception:
        return None


async def _append_segments(
    session: AsyncSession, consultation_id: uuid.UUID, items: list[dict]
) -> list[TranscriptSegment]:
    """Add lines with the next free indexes. Writers of one session are serialised (B-23) and the
    database also enforces unique (consultation, index). The caller commits."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"seg:{consultation_id}"}
    )
    top = (
        await session.execute(
            select(func.coalesce(func.max(TranscriptSegment.segment_index), -1)).where(
                TranscriptSegment.consultation_id == consultation_id
            )
        )
    ).scalar_one()
    created: list[TranscriptSegment] = []
    for offset, item in enumerate(items):
        idx = int(top) + 1 + offset
        seg = TranscriptSegment(
            consultation_id=consultation_id,
            segment_index=idx,
            source_segment_id=f"seg_{idx + 1:02d}",
            **item,
        )
        session.add(seg)
        created.append(seg)
    await session.flush()
    return created


async def _persist_segments(consultation_id: uuid.UUID, items: list[dict]) -> list[dict]:
    """Save lines from a live stream in their own short transaction."""
    async with async_session_factory() as s:
        segs = await _append_segments(s, consultation_id, items)
        await s.commit()
        return [_serialize_segment(x) for x in segs]


async def _reconcile(session: AsyncSession, consults: list[Consultation]) -> bool:
    """Heal sessions that were left in a state nobody can leave.

    * processing with no running job and older than the deadline -> failed (retry is offered);
    * recording, empty, and idle for half a day -> cancelled.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(
        seconds=_summary_deadline() + STALE_PROCESSING_GRACE_SECONDS
    )
    expired = now - timedelta(hours=EMPTY_SESSION_EXPIRY_HOURS)
    changed = False
    for c in consults:
        if c.status == ConsultationStatus.PROCESSING:
            job = _JOBS.get(c.id)
            started = c.processing_started_at or c.ended_at or c.started_at
            if (job is None or job.done()) and started is not None and started < cutoff:
                c.status = ConsultationStatus.FAILED
                c.processing_error = MSG_INTERRUPTED
                changed = True
        elif (
            c.status == ConsultationStatus.RECORDING
            and not c.segments
            and not c.audio_path
            and c.started_at is not None
            and c.started_at < expired
        ):
            c.status = ConsultationStatus.ABANDONED
            c.ended_at = c.ended_at or now
            c.processing_error = MSG_NEVER_STARTED
            changed = True
    if changed:
        await session.commit()
    return changed


async def _finalize_audio(session: AsyncSession, consult: Consultation) -> bool:
    """Turn the live audio spool into one playable WAV (full recordings only).

    The spool is the single copy of everything streamed so far, so this can run again after a
    reconnect and always produces the whole recording."""
    if consult.session_type != ConsultationType.FULL_RECORDING:
        return False
    if consult.audio_path and not consult.audio_path.endswith("session.wav"):
        return False
    pcm = await storage.read_live_audio(str(consult.id))
    if not pcm:
        return False
    consult.audio_path = await storage.save_audio_named(
        _wrap_pcm_as_wav(pcm), str(consult.id), "session.wav"
    )
    return True


async def _mark_failed(consultation_id: uuid.UUID, actor_id: Optional[uuid.UUID], message: str, reason: str) -> None:
    try:
        async with async_session_factory() as s:
            c = await s.get(Consultation, consultation_id)
            if c is None:
                return
            if c.status == ConsultationStatus.PROCESSING:
                c.status = ConsultationStatus.FAILED
                c.processing_error = message
            s.add(
                AuditLog(
                    user_id=actor_id or c.advocate_id,
                    case_id=c.case_id,
                    action="summary_failed",
                    details={
                        "consultation_id": str(c.id),
                        "entity_id": str(c.id),
                        "reason": reason,
                    },
                )
            )
            await s.commit()
    except Exception:
        logger.exception("Could not record the failed summary for %s", consultation_id)


async def _mark_empty(consultation_id: uuid.UUID, actor_id: Optional[uuid.UUID]) -> None:
    try:
        async with async_session_factory() as s:
            c = await s.get(Consultation, consultation_id)
            if c is None or c.status == ConsultationStatus.COMPLETED:
                return
            c.status = ConsultationStatus.ABANDONED
            c.processing_error = MSG_EMPTY
            c.ended_at = c.ended_at or datetime.now(timezone.utc)
            s.add(
                AuditLog(
                    user_id=actor_id or c.advocate_id,
                    case_id=c.case_id,
                    action="consultation_abandoned",
                    details={"consultation_id": str(c.id), "entity_id": str(c.id), "reason": "nothing captured"},
                )
            )
            await s.commit()
    except Exception:
        logger.exception("Could not close the empty session %s", consultation_id)


async def _summary_job(consultation_id: uuid.UUID, actor_id: uuid.UUID) -> dict:
    """Prepare the draft summary within a bounded time. Always leaves the session ready or failed."""
    try:
        async with async_session_factory() as s:
            actor = await s.get(User, actor_id)
            result = await asyncio.wait_for(
                generate_consultation_summary(
                    session=s,
                    consultation_id=consultation_id,
                    actor_user_id=actor_id,
                    actor=actor,
                ),
                timeout=_summary_deadline(),
            )
        result["processing_status"] = "ready"
        return result
    except asyncio.TimeoutError:
        await _mark_failed(consultation_id, actor_id, MSG_TIMEOUT, "timeout")
        raise SummaryJobError(MSG_TIMEOUT)
    except EmptyTranscriptError:
        await _mark_empty(consultation_id, actor_id)
        raise SummaryJobError(MSG_EMPTY)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Summary failed for consultation %s", consultation_id)
        await _mark_failed(consultation_id, actor_id, MSG_FAILED, "error")
        raise SummaryJobError(MSG_FAILED)


def _start_job(consultation_id: uuid.UUID, actor_id: uuid.UUID) -> asyncio.Task:
    existing = _JOBS.get(consultation_id)
    if existing is not None and not existing.done():
        return existing
    task = asyncio.create_task(_summary_job(consultation_id, actor_id))
    _JOBS[consultation_id] = task

    def _finished(t: asyncio.Task) -> None:
        if _JOBS.get(consultation_id) is t:
            _JOBS.pop(consultation_id, None)
        if not t.cancelled():
            t.exception()  # mark as retrieved; callers read the outcome from the task

    task.add_done_callback(_finished)
    return task


async def _claim_processing(session: AsyncSession, consultation_id: uuid.UUID) -> bool:
    """Atomically move recording / failed / abandoned-by-crash sessions to processing. Exactly one caller wins."""
    cutoff = datetime.now(timezone.utc) - timedelta(
        seconds=_summary_deadline() + STALE_PROCESSING_GRACE_SECONDS
    )
    started = func.coalesce(Consultation.processing_started_at, Consultation.ended_at, Consultation.started_at)
    res = await session.execute(
        update(Consultation)
        .where(
            Consultation.id == consultation_id,
            or_(
                Consultation.status.in_([ConsultationStatus.RECORDING, ConsultationStatus.FAILED]),
                and_(Consultation.status == ConsultationStatus.PROCESSING, started < cutoff),
            ),
        )
        .values(
            status=ConsultationStatus.PROCESSING,
            processing_error=None,
            processing_started_at=func.now(),
            ended_at=func.coalesce(Consultation.ended_at, func.now()),
        )
    )
    await session.commit()
    return (res.rowcount or 0) == 1


async def _poll_until_settled(consultation_id: uuid.UUID, seconds: float) -> Optional[ConsultationStatus]:
    deadline = asyncio.get_running_loop().time() + max(seconds, 0)
    while True:
        async with async_session_factory() as s:
            c = await s.get(Consultation, consultation_id)
            if c is None:
                return None
            if c.status != ConsultationStatus.PROCESSING:
                return c.status
        if asyncio.get_running_loop().time() >= deadline:
            return ConsultationStatus.PROCESSING
        await asyncio.sleep(0.5)


async def run_stop_flow(
    consultation_id: uuid.UUID,
    actor_id: uuid.UUID,
    *,
    inline_wait: float,
) -> dict:
    """End a session and prepare its summary. Safe to call again at any time (idempotent).

    Returns {"state": ready | processing | failed | empty | abandoned | missing, ...}:
      ready      summary prepared (or already prepared earlier)
      processing still running after `inline_wait`; poll GET /status
      failed     could not be prepared; the transcript is safe and retry is allowed
      empty      nothing was captured; the session was closed
      abandoned  the session had been cancelled
    """
    task: Optional[asyncio.Task] = None
    async with async_session_factory() as s:
        res = await s.execute(
            select(Consultation)
            .options(selectinload(Consultation.segments), selectinload(Consultation.briefs))
            .where(Consultation.id == consultation_id)
        )
        c = res.scalar_one_or_none()
        if c is None:
            return {"state": "missing", "message": "Consultation not found"}

        if c.status == ConsultationStatus.COMPLETED:
            brief = _first_brief(c)
            return {"state": "ready", "summary": _summary_payload(brief) if brief else None}
        if c.status == ConsultationStatus.ABANDONED:
            return {"state": "abandoned", "message": c.processing_error or "This session was cancelled."}

        await _finalize_audio(s, c)
        if c.status in (ConsultationStatus.RECORDING, ConsultationStatus.FAILED) and not has_usable_transcript(c.segments):
            c.status = ConsultationStatus.ABANDONED
            c.ended_at = c.ended_at or datetime.now(timezone.utc)
            c.processing_error = MSG_EMPTY
            s.add(
                AuditLog(
                    user_id=actor_id,
                    case_id=c.case_id,
                    action="consultation_abandoned",
                    details={"consultation_id": str(c.id), "entity_id": str(c.id), "reason": "nothing captured"},
                )
            )
            await s.commit()
            await storage.discard_live_audio(str(c.id))
            return {"state": "empty", "message": MSG_EMPTY}

        was_recording = c.status == ConsultationStatus.RECORDING
        case_id = c.case_id
        segment_count = len(c.segments)
        await s.commit()  # keeps the finished audio file reference
        claimed = await _claim_processing(s, consultation_id)
        if claimed:
            s.add(
                AuditLog(
                    user_id=actor_id,
                    case_id=case_id,
                    action="consultation_stopped",
                    details={
                        "consultation_id": str(consultation_id),
                        "entity_id": str(consultation_id),
                        "segments": segment_count,
                        **({} if was_recording else {"retry": True}),
                    },
                )
            )
            await s.commit()
            task = _start_job(consultation_id, actor_id)
        else:
            task = _JOBS.get(consultation_id)

    if task is not None and not task.done():
        await asyncio.wait({task}, timeout=inline_wait)
    elif task is None:
        settled = await _poll_until_settled(consultation_id, inline_wait)
        if settled == ConsultationStatus.PROCESSING:
            return {"state": "processing", "message": MSG_PROCESSING}

    if task is not None:
        if not task.done():
            return {"state": "processing", "message": MSG_PROCESSING}
        try:
            summary = task.result()
        except SummaryJobError as exc:
            state = "empty" if exc.message == MSG_EMPTY else "failed"
            return {"state": state, "message": exc.message}
        except asyncio.CancelledError:
            return {"state": "failed", "message": MSG_INTERRUPTED}
        await storage.discard_live_audio(str(consultation_id))
        return {"state": "ready", "summary": summary}

    # Another worker finished it: read the stored result.
    async with async_session_factory() as s:
        res = await s.execute(
            select(Consultation)
            .options(selectinload(Consultation.briefs))
            .where(Consultation.id == consultation_id)
        )
        c = res.scalar_one()
        if c.status == ConsultationStatus.COMPLETED and _first_brief(c) is not None:
            return {"state": "ready", "summary": _summary_payload(_first_brief(c))}
        if c.status == ConsultationStatus.FAILED:
            return {"state": "failed", "message": c.processing_error or MSG_FAILED}
        if c.status == ConsultationStatus.ABANDONED:
            return {"state": "empty", "message": c.processing_error or MSG_EMPTY}
    return {"state": "processing", "message": MSG_PROCESSING}


def _stop_response(consultation_id: uuid.UUID, outcome: dict):
    state = outcome["state"]
    if state == "ready":
        return outcome["summary"] if outcome.get("summary") else {
            "processing_status": "ready",
            "consultation_id": str(consultation_id),
        }
    if state == "processing":
        return JSONResponse(
            status_code=202,
            content={
                "processing_status": "processing",
                "consultation_id": str(consultation_id),
                "message": outcome.get("message") or MSG_PROCESSING,
                "retry_after_seconds": 5,
            },
        )
    if state == "failed":
        raise HTTPException(status_code=503, detail=outcome.get("message") or MSG_FAILED)
    if state == "empty":
        raise HTTPException(status_code=400, detail=outcome.get("message") or MSG_EMPTY)
    if state == "abandoned":
        raise HTTPException(status_code=409, detail=outcome.get("message") or "This session was cancelled.")
    raise HTTPException(status_code=404, detail="Consultation not found")


@router.post("/api/consultations/{consultation_id}/stop")
async def stop_and_process_consultation(
    consultation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """End the session and prepare the draft summary.

    Safe to call again: a finished session returns its summary, a running one is waited for. If the
    summary is not ready within a few seconds the answer is 202 {"processing_status": "processing"}
    and the client polls GET /status (or just reopens the session). Failures leave the transcript intact
    and the session in "failed" so it can be retried with POST /retry. An empty session is closed (400).
    """
    await _load_consultation(session, consultation_id, current_user)
    outcome = await run_stop_flow(
        consultation_id, current_user.id, inline_wait=settings.STOP_INLINE_WAIT_SECONDS
    )
    return _stop_response(consultation_id, outcome)


@router.post("/api/consultations/{consultation_id}/retry")
async def retry_consultation_processing(
    consultation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Try again after a failed summary. The transcript is never touched."""
    consult = await _load_consultation(session, consultation_id, current_user)
    await _reconcile(session, [consult])
    if consult.status == ConsultationStatus.RECORDING:
        raise HTTPException(status_code=409, detail="This session is still recording. End it first.")
    outcome = await run_stop_flow(
        consultation_id, current_user.id, inline_wait=settings.STOP_INLINE_WAIT_SECONDS
    )
    return _stop_response(consultation_id, outcome)


@router.post("/api/consultations/{consultation_id}/abandon")
@router.post("/api/consultations/{consultation_id}/cancel")
async def abandon_consultation(
    consultation_id: uuid.UUID,
    request: Request,
    payload: Optional[AbandonRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Cancel a session that has captured nothing (waiting for consent, never started, or empty).

    A session that already has a transcript is not cancelled: end it instead, so nothing is lost."""
    consult = await _load_consultation(session, consultation_id, current_user)
    if consult.status == ConsultationStatus.ABANDONED:
        return _serialize_consultation(consult, current_user.id)
    if consult.status != ConsultationStatus.RECORDING:
        raise HTTPException(
            status_code=409,
            detail="This session has already ended, so it cannot be cancelled.",
        )
    if has_usable_transcript(consult.segments):
        raise HTTPException(
            status_code=409,
            detail="This session already has a transcript. End it to prepare the summary instead of cancelling.",
        )
    reason = ((payload.reason if payload else None) or "").strip() or "Cancelled before anything was recorded."
    consult.status = ConsultationStatus.ABANDONED
    consult.ended_at = datetime.now(timezone.utc)
    consult.processing_error = reason
    await log_event(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="consultation_abandoned",
        details={"consultation_id": str(consult.id), "entity_id": str(consult.id), "reason": reason},
        request=request,
    )
    await session.commit()
    await _finalize_audio(session, consult)
    await session.commit()
    await storage.discard_live_audio(str(consult.id))
    await session.refresh(consult)
    return _serialize_consultation(consult, current_user.id)


@router.post("/api/consultations/{consultation_id}/simulate")
async def simulate_consultation(
    consultation_id: uuid.UUID,
    payload: Optional[SimulateRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Demo Mode only: add the sample conversation to this session. Refused while live speech is on."""
    consult = await _load_consultation(session, consultation_id, current_user)
    speech = get_speech_provider()
    if speech.provider_name != "mock":
        raise HTTPException(status_code=409, detail=MSG_SIMULATION_LIVE)
    _require_capture_open(consult)
    if consult.off_the_record:
        raise HTTPException(status_code=409, detail="Capture is paused (off the record). Resume it first.")
    case = (await session.execute(select(Case).where(Case.id == consult.case_id))).scalar_one()
    lang = (payload.language if payload else None) or case.language
    demo = speech.get_demo_stream_segments(case_language=lang, case_context=case.title)
    elapsed = max((s.end_time for s in consult.segments), default=0.0)
    items: list[dict] = []
    for d_seg in demo:
        start_t = round(elapsed, 1)
        end_t = round(start_t + max(4.0, round(d_seg.end_time - d_seg.start_time, 1)), 1)
        items.append(
            {
                "speaker": d_seg.speaker,
                "language": d_seg.language,
                "original_text": d_seg.original_text,
                "translated_text": d_seg.translated_text,
                "start_time": start_t,
                "end_time": end_t,
                "confidence": d_seg.confidence,
                "snr_db": d_seg.snr_db,
                "embedding": await _embed(d_seg.translated_text or d_seg.original_text),
            }
        )
        elapsed = end_t + 0.5
    created = await _append_segments(session, consult.id, items)
    await session.commit()
    return {"provider": "mock", "segments": [_serialize_segment(s) for s in created]}


# ═══════════════════════════════════════════════════════
#  SUMMARY AND SNAPSHOT
# ═══════════════════════════════════════════════════════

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


async def _load_brief(session: AsyncSession, brief_id: uuid.UUID, user: User) -> Brief:
    res = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = res.scalar_one_or_none()
    if brief is None:
        raise HTTPException(status_code=404, detail="Case summary not found")
    await verify_case_access(session, brief.case_id, user)
    return brief


@router.patch("/api/briefs/{brief_id}/summary")
async def update_brief_summary(
    brief_id: uuid.UUID,
    payload: SummaryEditRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3: Save lawyer edits to a coherent case summary before or after confirmation.

    Every change is versioned. `source` says how it was written (manual | voice | selection_edit | ai)
    and `note` why. Once confirmed, only an advocate can change the summary."""
    brief = await _load_brief(session, brief_id, current_user)
    cleaned = payload.summary.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Summary cannot be empty")
    if brief.summary_status == "confirmed" and not can(current_user, "confirm_summaries"):
        raise HTTPException(
            status_code=403,
            detail="Your role can't change a confirmed summary. You can suggest changes for an advocate to review.",
        )
    if cleaned == brief.summary:
        return _serialize_brief_summary(brief)

    consult = await session.get(Consultation, brief.consultation_id)
    before = snapshot(brief, SUMMARY_FIELDS)
    brief.summary = cleaned
    snap = dict(brief.structured_snapshot or {})
    sections = dict(snap.get("summary_sections") or {})
    if sections:
        sections["narrative_summary"] = cleaned
        snap["summary_sections"] = sections
        brief.structured_snapshot = snap
    row = await record_version(
        session,
        case_id=brief.case_id,
        entity_type="consultation_summary",
        entity_id=brief.id,
        data=snapshot(brief, SUMMARY_FIELDS),
        previous=before,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=payload.note,
        meta=_consult_meta(consult),
    )
    if row is not None:
        await log_event(
            session,
            user_id=current_user.id,
            case_id=brief.case_id,
            action="summary_edited",
            details={"brief_id": str(brief.id), "entity_id": str(brief.id), "source": payload.source},
            request=request,
        )
    await session.commit()
    await session.refresh(brief)
    return _serialize_brief_summary(brief)


def _consult_meta(consult: Optional[Consultation]) -> Optional[dict]:
    if consult is None:
        return None
    day = dates_svc.to_ist(consult.started_at).date().isoformat() if consult.started_at else None
    return {"consultation_id": str(consult.id), "consultation_date": day}


@router.post("/api/briefs/{brief_id}/regenerate-summary")
async def regenerate_brief_summary(
    brief_id: uuid.UUID,
    payload: Optional[RegenerateSummaryRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3: Regenerate the coherent case summary using optional lawyer guidance notes.

    The guidance is saved in the history note. A confirmed summary can only be regenerated by an advocate."""
    brief = await _load_brief(session, brief_id, current_user)
    if brief.summary_status == "confirmed":
        check(current_user, "confirm_summaries")
    guidance = (payload.guidance_notes if payload else None) or None
    try:
        return await asyncio.wait_for(
            generate_consultation_summary(
                session=session,
                consultation_id=brief.consultation_id,
                actor_user_id=current_user.id,
                guidance_notes=guidance,
                actor=current_user,
            ),
            timeout=_summary_deadline(),
        )
    except EmptyTranscriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except asyncio.TimeoutError:
        await session.rollback()
        raise HTTPException(status_code=503, detail=MSG_TIMEOUT)


@router.post("/api/briefs/{brief_id}/confirm")
async def confirm_brief_summary(
    brief_id: uuid.UUID,
    payload: Optional[ConfirmSummaryRequest] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Step 3 -> Step 4 Gate: Lawyer confirms summary and triggers 12-part Snapshot extraction.

    Only an advocate can confirm (verification is an advocate decision). Safe to repeat."""
    brief = await _load_brief(session, brief_id, current_user)
    check(current_user, "confirm_summaries")
    edited_summary = payload.summary if payload else None
    if edited_summary is not None and not edited_summary.strip():
        raise HTTPException(status_code=400, detail="Confirmed summary cannot be empty")

    try:
        return await asyncio.wait_for(
            confirm_summary_and_extract_snapshot(
                session=session,
                brief_id=brief.id,
                actor_user_id=current_user.id,
                edited_summary=edited_summary,
                actor=current_user,
                source=payload.source if payload else "manual",
                note=payload.note if payload else None,
            ),
            timeout=_summary_deadline(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except asyncio.TimeoutError:
        await session.rollback()
        raise HTTPException(
            status_code=503,
            detail="Confirming took longer than expected. Nothing was lost; please confirm again.",
        )


def _sync_brief_from_snapshot(brief: Brief, data: dict) -> None:
    if "parties_involved" in data:
        brief.parties = data["parties_involved"]
    if "missing_information" in data:
        brief.missing_information = data["missing_information"]
    if "follow_up_questions" in data:
        brief.follow_up_questions = data["follow_up_questions"]
    if "suggested_tasks" in data:
        brief.suggested_tasks = data["suggested_tasks"]
    if "important_evidence_and_documents" in data:
        brief.missing_documents = still_missing(data["important_evidence_and_documents"], data.get(COLLECTED_KEY))


@router.patch("/api/briefs/{brief_id}/snapshot")
async def update_brief_snapshot(
    brief_id: uuid.UUID,
    payload: SnapshotEditRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit sections of the case snapshot. Only the sections sent are replaced. Versioned; advocates only."""
    brief = await _load_brief(session, brief_id, current_user)
    check(current_user, "confirm_summaries")
    snap = dict(brief.structured_snapshot or {})
    current = snap.get("snapshot")
    if not isinstance(current, dict) or not current:
        raise HTTPException(
            status_code=409,
            detail="The case snapshot has not been prepared yet. Confirm the summary first.",
        )
    unknown = [k for k in payload.snapshot if k not in current]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail="These sections do not exist in the snapshot: " + ", ".join(sorted(unknown)),
        )
    new_snapshot = {**current, **payload.snapshot}
    if new_snapshot == current:
        return _serialize_brief_summary(brief)

    brief.structured_snapshot = {**snap, "snapshot": new_snapshot}
    _sync_brief_from_snapshot(brief, new_snapshot)
    consult = await session.get(Consultation, brief.consultation_id)
    changed = sorted(k for k in payload.snapshot if payload.snapshot[k] != current.get(k))
    await record_version(
        session,
        case_id=brief.case_id,
        entity_type="snapshot",
        entity_id=brief.id,
        data=new_snapshot,
        previous=current,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=payload.note,
        meta={**(_consult_meta(consult) or {}), "changed_sections": changed},
    )
    await log_event(
        session,
        user_id=current_user.id,
        case_id=brief.case_id,
        action="snapshot_edited",
        details={
            "brief_id": str(brief.id),
            "entity_id": str(brief.id),
            "sections": changed,
            "source": payload.source,
        },
        request=request,
    )
    await session.commit()
    await session.refresh(brief)
    return _serialize_brief_summary(brief)


class MissingDocumentResolveRequest(BaseModel):
    item: str = Field(min_length=1, max_length=1000)
    resolution: Literal["received", "not_needed"] = "received"
    # The uploaded file that is this document, when it is on file.
    document_id: Optional[uuid.UUID] = None
    source: ChangeSource = "manual"
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/api/cases/{case_id}/missing-documents/resolve")
async def resolve_missing_document(
    case_id: uuid.UUID,
    payload: MissingDocumentResolveRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Tick a document off the case's "still to collect" list: received (optionally linked to the uploaded
    file) or not needed. Any member of the case team can do this; collecting papers is everyday work, not a
    verification decision. Recorded in the case snapshot's history and in the activity log."""
    case = await verify_case_access(session, case_id, current_user)
    brief = (
        await session.execute(
            select(Brief).where(Brief.case_id == case.id).order_by(Brief.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    open_items = list((brief.missing_documents or []) if brief else [])
    want = normalise(payload.item)
    if brief is None or not any(normalise(x) == want for x in open_items):
        raise HTTPException(status_code=404, detail="That document is no longer on the list to collect.")

    doc_name: Optional[str] = None
    if payload.document_id is not None:
        if payload.resolution != "received":
            raise HTTPException(status_code=400, detail="Only a received document can be linked to a file.")
        doc = await session.get(Document, payload.document_id)
        if doc is None or doc.case_id != case.id:
            raise HTTPException(status_code=404, detail="That file is not in this case's documents.")
        doc_name = doc.filename

    now = datetime.now(timezone.utc)
    resolution = {
        "status": payload.resolution,
        "document_id": str(payload.document_id) if payload.document_id else None,
        "document_name": doc_name,
        "by": str(current_user.id),
        "by_name": current_user.full_name,
        "at": now.isoformat(),
    }
    snap = dict(brief.structured_snapshot or {})
    current = snap.get("snapshot") if isinstance(snap.get("snapshot"), dict) and snap.get("snapshot") else None
    statement = next(x for x in open_items if normalise(x) == want)
    remaining = [x for x in open_items if normalise(x) != want]
    if current is not None:
        items = [dict(i) if isinstance(i, dict) else i for i in (current.get(EVIDENCE_KEY) or [])]
        idx = find_open_item(items, statement)
        if idx is not None:
            items[idx] = {**items[idx], "resolution": resolution}
        collected = [c for c in (current.get(COLLECTED_KEY) or []) if isinstance(c, dict)]
        collected.append({"item": statement, **resolution, "position": open_items.index(statement)})
        new_snapshot = {**current, EVIDENCE_KEY: items, COLLECTED_KEY: collected}
        brief.structured_snapshot = {**snap, "snapshot": new_snapshot}
        brief.missing_documents = remaining
        consult = await session.get(Consultation, brief.consultation_id)
        word = "received" if payload.resolution == "received" else "not needed"
        await record_version(
            session,
            case_id=case.id,
            entity_type="snapshot",
            entity_id=brief.id,
            data=new_snapshot,
            previous=current,
            action="edited",
            actor=current_user,
            source=payload.source,
            note=payload.note or f"Marked {word}: {statement}" + (f" ({doc_name})" if doc_name else ""),
            meta={**(_consult_meta(consult) or {}), "changed_sections": [COLLECTED_KEY]},
        )
    else:
        # A list written before the snapshot was prepared: just take the item off it.
        brief.missing_documents = remaining

    action = "missing_document_received" if payload.resolution == "received" else "missing_document_not_needed"
    await log_event(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action=action,
        details={
            "brief_id": str(brief.id),
            "entity_id": str(brief.id),
            "entity_type": "snapshot",
            "item": statement,
            "document_id": resolution["document_id"],
            "document_name": doc_name,
            "source": payload.source,
        },
        request=request,
    )
    await session.commit()
    return {
        "item": statement,
        "resolution": resolution,
        "missing_documents": list(brief.missing_documents or []),
    }


class MissingDocumentReopenRequest(BaseModel):
    item: str = Field(min_length=1, max_length=1000)
    source: ChangeSource = "manual"


@router.post("/api/cases/{case_id}/missing-documents/reopen")
async def reopen_missing_document(
    case_id: uuid.UUID,
    payload: MissingDocumentReopenRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Put a ticked-off document back on the list to collect (undo of /resolve). Versioned and logged."""
    case = await verify_case_access(session, case_id, current_user)
    brief = (
        await session.execute(
            select(Brief).where(Brief.case_id == case.id).order_by(Brief.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    snap = dict((brief.structured_snapshot or {}) if brief else {})
    current = snap.get("snapshot") if isinstance(snap.get("snapshot"), dict) else None
    want = normalise(payload.item)
    collected = [c for c in ((current or {}).get(COLLECTED_KEY) or []) if isinstance(c, dict)]
    hit = next((i for i in range(len(collected) - 1, -1, -1) if normalise(collected[i].get("item")) == want), None)
    if brief is None or current is None or hit is None:
        raise HTTPException(status_code=404, detail="That document is not on the collected list.")
    collected_entry = collected.pop(hit)
    statement = str(collected_entry.get("item") or payload.item).strip()
    items = []
    for i in current.get(EVIDENCE_KEY) or []:
        if isinstance(i, dict) and i.get("resolution") and normalise(i.get("statement")) == want:
            i = {k: v for k, v in i.items() if k != "resolution"}
        items.append(i)
    new_snapshot = {**current, EVIDENCE_KEY: items, COLLECTED_KEY: collected}
    brief.structured_snapshot = {**snap, "snapshot": new_snapshot}
    open_items = list(brief.missing_documents or [])
    if not any(normalise(x) == want for x in open_items):
        # Back where it was on the list, when that is known.
        pos = collected_entry.get("position")
        at = pos if isinstance(pos, int) and 0 <= pos <= len(open_items) else len(open_items)
        open_items.insert(at, statement)
    brief.missing_documents = open_items
    consult = await session.get(Consultation, brief.consultation_id)
    await record_version(
        session,
        case_id=case.id,
        entity_type="snapshot",
        entity_id=brief.id,
        data=new_snapshot,
        previous=current,
        action="edited",
        actor=current_user,
        source=payload.source,
        note=f"Put back on the list to collect: {statement}",
        meta={**(_consult_meta(consult) or {}), "changed_sections": [COLLECTED_KEY]},
    )
    await log_event(
        session,
        user_id=current_user.id,
        case_id=case.id,
        action="missing_document_reopened",
        details={"brief_id": str(brief.id), "entity_id": str(brief.id), "entity_type": "snapshot", "item": statement},
        request=request,
    )
    await session.commit()
    return {"item": statement, "missing_documents": list(brief.missing_documents or [])}


# ═══════════════════════════════════════════════════════
#  AUDIO PLAYBACK
# ═══════════════════════════════════════════════════════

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
    consult = await _load_consultation(session, consultation_id, current_user)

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

    await log_event(
        session,
        user_id=current_user.id,
        case_id=consult.case_id,
        action="audio_playback",
        details={"consultation_id": str(consult.id), "entity_id": str(consult.id)},
        request=request,
    )
    await session.commit()

    try:
        audio_bytes = await storage.read_file(consult.audio_path)
    except (StoragePathError, OSError):
        raise HTTPException(status_code=404, detail="No stored audio file for this session")
    return Response(content=audio_bytes, media_type="audio/wav")


# ═══════════════════════════════════════════════════════
#  TRANSCRIPT: simple reading view + download
# ═══════════════════════════════════════════════════════

async def _transcript_document(
    session: AsyncSession,
    case_id: uuid.UUID,
    consultation_id: uuid.UUID,
    user: User,
    lang: Optional[str],
) -> tuple[Consultation, Case, transcript_doc.TranscriptDoc, dict]:
    case = await verify_case_access(session, case_id, user)
    consult = await _load_consultation(session, consultation_id, user, case_id=case_id)
    turns, gaps = transcript_doc.build_turns(list(consult.segments))

    meta = {"reading_language": None, "translated": False, "translation_note": None}
    target = None
    if lang:
        target = langs.normalize_language(lang)
        if not target:
            raise HTTPException(status_code=400, detail="That reading language is not supported.")
    if target and turns:
        from services.documents.translate import translate_texts

        translated, ok, _err = await translate_texts(
            [t.text for t in turns], target, None, context="consultation transcript"
        )
        meta["reading_language"] = target
        if ok:
            for t, new_text in zip(turns, translated):
                t.text = new_text
            meta["translated"] = True
        else:
            meta["translation_note"] = (
                "Translation is not available right now, so the transcript is shown as recorded."
            )

    advocate = await session.get(User, consult.advocate_id)
    people = []
    if advocate is not None:
        people.append(f"{advocate.full_name} (advocate)")
    if case.client is not None and case.client.name:
        people.append(f"{case.client.name} (client)")
    duration = max((s.end_time for s in consult.segments if not _is_off_record_text(s.original_text)), default=0.0)
    doc = transcript_doc.TranscriptDoc(
        case_number=case.case_number,
        case_title=case.title,
        started_at=consult.started_at,
        mode=consult.session_type.value,
        duration_seconds=duration,
        participants=people,
        turns=turns,
        gaps=gaps,
        language=case.language,
        translated_to=langs.english_name(target) if meta["translated"] and target else None,
    )
    return consult, case, doc, meta


@router.get("/api/cases/{case_id}/consultations/{consultation_id}/transcript")
async def get_consultation_transcript(
    case_id: uuid.UUID,
    consultation_id: uuid.UUID,
    request: Request,
    lang: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The transcript as one readable document: speaker turns, not line fragments.

    `lang` (optional) reads it in another language when translation is available."""
    consult, case, doc, meta = await _transcript_document(session, case_id, consultation_id, current_user, lang)
    if await log_view_once(
        session,
        user_id=current_user.id,
        action="transcript_viewed",
        case_id=case_id,
        entity_id=consult.id,
        details={"consultation_id": str(consult.id)},
        request=request,
    ):
        await session.commit()
    return {
        "consultation_id": str(consult.id),
        "case_id": str(case.id),
        "case_number": case.case_number,
        "case_title": case.title,
        "session_type": consult.session_type.value,
        "status": consult.status.value,
        "started_at": consult.started_at.isoformat() if consult.started_at else None,
        "duration_seconds": doc.duration_seconds,
        "participants": doc.participants,
        "language": case.language,
        "turns": [t.as_dict() for t in doc.turns],
        "off_record_gaps": [g.as_dict() for g in doc.gaps],
        "reading_language": meta["reading_language"],
        "translated": meta["translated"],
        "translation_note": meta["translation_note"],
        "ai_label": transcript_doc.FOOTER_LABEL,
        "downloads": {
            "txt": f"/api/cases/{case.id}/consultations/{consult.id}/transcript/export?format=txt",
            "docx": f"/api/cases/{case.id}/consultations/{consult.id}/transcript/export?format=docx",
            "pdf": f"/api/cases/{case.id}/consultations/{consult.id}/transcript/export?format=pdf",
        },
    }


_EXPORT_TYPES = {
    "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@router.get("/api/cases/{case_id}/consultations/{consultation_id}/transcript/export")
async def export_consultation_transcript(
    case_id: uuid.UUID,
    consultation_id: uuid.UUID,
    request: Request,
    format: str = "docx",
    lang: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Download the transcript as Text, Word or PDF (header, speaker turns, off-the-record gaps, footer)."""
    fmt = (format or "").strip().lower()
    if fmt not in _EXPORT_TYPES:
        raise HTTPException(status_code=400, detail="Choose a format: txt, docx or pdf.")
    consult, case, doc, _meta = await _transcript_document(session, case_id, consultation_id, current_user, lang)
    if not doc.turns:
        raise HTTPException(status_code=409, detail="There is nothing in this transcript to download yet.")

    if fmt == "txt":
        content = transcript_doc.render_txt(doc)
    elif fmt == "docx":
        content = transcript_doc.render_docx(doc)
    else:
        try:
            content = await transcript_doc.render_pdf(doc)
        except transcript_doc.PdfUnavailable as exc:
            raise HTTPException(status_code=501, detail=str(exc))

    if await log_view_once(
        session,
        user_id=current_user.id,
        action="transcript_exported",
        case_id=case_id,
        entity_id=f"{consult.id}:{fmt}",
        details={"consultation_id": str(consult.id), "format": fmt},
        request=request,
    ):
        await session.commit()

    name = transcript_doc.export_filename(case.case_number, consult.started_at, fmt)
    return Response(
        content=content,
        media_type=_EXPORT_TYPES[fmt],
        headers={
            "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "no-store",
        },
    )


# ═══════════════════════════════════════════════════════
#  WEBSOCKET LIVE CAPTION STREAM (/ws/consultations/{id})
# ═══════════════════════════════════════════════════════

MSG_SIMULATION_LIVE = (
    "The sample conversation is only available in Demo Mode. "
    "Live speech is switched on, so speak into the microphone instead."
)


class _WsState:
    def __init__(self, *, session_type, case_lang, case_title, elapsed, off_the_record, hint):
        self.session_type = session_type
        self.case_lang = case_lang
        self.case_title = case_title
        self.elapsed = elapsed
        self.off_the_record = off_the_record
        self.seg_hint = hint
        self.unavailable_notified_at = 0.0  # when the user was last told that transcription is unavailable
        self.unavailable_seen = False  # transcription was unavailable (no credit, quota or outage) at some point in this session


async def _ws_send(websocket: WebSocket, payload: dict) -> bool:
    try:
        await websocket.send_json(payload)
        return True
    except Exception:
        return False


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
          {"action": "simulate_demo", "language": "hi"|"te"|"en"}     (Demo Mode only)
          {"action": "off_the_record", "enabled": true|false}
          {"action": "stop"}
    Frames sent: connected, segment, quality_alert, status, simulation_complete, processing,
    processing_complete, processing_failed, error.

    Robustness: audio is written to disk as it arrives (a dropped connection loses nothing and the
    recording is finished on disconnect); a failing step sends an `error` frame and the stream keeps
    going; the summary runs as a bounded background job.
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
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            await websocket.close(code=4001, reason="Invalid authentication token")
            return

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

        case_res = await session.execute(select(Case).where(Case.id == consult.case_id))
        case = case_res.scalar_one()
        if case.deleted_at is not None:
            await websocket.close(code=4003, reason="Case is in the Trash Bin")
            return

        if (
            consult.session_type != ConsultationType.DICTATION
            and consult.consent_status != ConsentStatus.GRANTED
        ):
            await websocket.close(code=4003, reason="Client consent required")
            return
        if consult.status != ConsultationStatus.RECORDING:
            await websocket.close(code=4009, reason="This session has ended")
            return

        state = _WsState(
            session_type=consult.session_type,
            case_lang=case.language,
            case_title=case.title,
            elapsed=max((s.end_time for s in consult.segments), default=0.0),
            # A reconnect must not silently resume capture that was paused off the record.
            off_the_record=bool(consult.off_the_record),
            hint=len(consult.segments),
        )

    await websocket.accept()
    speech = get_speech_provider()
    llm = get_llm_provider()

    await _ws_send(
        websocket,
        {
            "type": "connected",
            "consultation_id": str(consultation_id),
            "provider": speech.provider_name,
            "off_the_record": state.off_the_record,
            "session_type": state.session_type.value,
        },
    )

    async def save_one(item: dict) -> dict:
        saved = await _persist_segments(consultation_id, [item])
        state.seg_hint += 1
        return saved[0]

    async def handle_audio(chunk: bytes) -> None:
        if state.off_the_record:
            return
        if len(chunk) > MAX_WS_CHUNK_BYTES:
            await _ws_send(
                websocket,
                {"type": "error", "code": "chunk_too_large", "message": "That piece of audio was too large and was skipped."},
            )
            return
        if len(chunk) < 2:
            return
        # Full recordings are written to disk first, so nothing is lost if transcription or the connection fails.
        if state.session_type == ConsultationType.FULL_RECORDING:
            await storage.append_live_audio(str(consultation_id), chunk)
        metrics = audio_quality.analyze_pcm16(chunk)
        chunk_seconds = len(chunk) / 32000.0
        try:
            stt_seg = await asyncio.wait_for(
                speech.transcribe_chunk(
                    chunk,
                    segment_index=state.seg_hint,
                    start_time=state.elapsed,
                    language_hint=state.case_lang,
                ),
                timeout=CHUNK_STT_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.warning("Live transcription step failed for %s", consultation_id, exc_info=True)
            state.elapsed += chunk_seconds
            await _ws_send(
                websocket,
                {
                    "type": "error",
                    "code": "transcription_failed",
                    "reason": "busy",
                    "message": "A moment of speech could not be transcribed. Recording is still on.",
                },
            )
            return

        clean_text = (stt_seg.original_text or "").strip()
        if is_non_speech_or_error_text(clean_text):
            state.elapsed = stt_seg.end_time + 0.5
            if getattr(stt_seg, "reason", None) == "unavailable":
                # No credit or quota, or an outage: tell the user once in a while (not for every chunk) and keep recording.
                state.unavailable_seen = True
                now = time.monotonic()
                if now - state.unavailable_notified_at > 30.0:
                    state.unavailable_notified_at = now
                    saved = state.session_type == ConsultationType.FULL_RECORDING
                    await _ws_send(
                        websocket,
                        {
                            "type": "error",
                            "code": "transcription_unavailable",
                            "reason": "unavailable",
                            "message": MSG_UNAVAILABLE_SAVED if saved else MSG_UNAVAILABLE,
                        },
                    )
            elif stt_seg.quality_alert:
                await _ws_send(websocket, {"type": "quality_alert", "alert": stt_seg.quality_alert})
            return

        translated = (stt_seg.translated_text or clean_text).strip()
        seg_payload = await save_one(
            {
                "speaker": "Advocate" if state.session_type == ConsultationType.DICTATION else stt_seg.speaker,
                "language": stt_seg.language,
                "original_text": clean_text[:MAX_SEGMENT_CHARS],
                "translated_text": translated[:MAX_SEGMENT_CHARS],
                "start_time": stt_seg.start_time,
                "end_time": stt_seg.end_time,
                "confidence": stt_seg.confidence,
                "snr_db": stt_seg.snr_db,
                "embedding": await _embed(translated),
            }
        )
        state.elapsed = stt_seg.end_time + 0.5
        alerts = audio_quality.quality_alerts(
            confidence=stt_seg.confidence,
            snr_db=stt_seg.snr_db if stt_seg.snr_db is not None else metrics.get("snr_db"),
            start_time=stt_seg.start_time,
            peak_dbfs=metrics.get("peak_dbfs"),
            rms_dbfs=metrics.get("rms_dbfs"),
            clipped_samples=metrics.get("clipped_samples") or 0,
        )
        await _ws_send(
            websocket,
            {
                "type": "segment",
                "segment": seg_payload,
                "quality_alert": alerts[0].message if alerts else None,
                "quality_alerts": [a.as_dict() for a in alerts],
            },
        )

    async def handle_off_the_record(enabled: bool) -> None:
        state.off_the_record = enabled
        async with async_session_factory() as s:
            c = await s.get(Consultation, consultation_id)
            if c is not None:
                c.off_the_record = enabled
                s.add(
                    AuditLog(
                        user_id=user_id,
                        case_id=c.case_id,
                        action="off_the_record_toggled",
                        details={
                            "consultation_id": str(consultation_id),
                            "entity_id": str(consultation_id),
                            "enabled": enabled,
                        },
                    )
                )
                await s.commit()
        if enabled:
            seg_payload = await save_one(
                {
                    "speaker": "System",
                    "language": "EN",
                    "original_text": "[OFF THE RECORD GAP]",
                    "translated_text": "[OFF THE RECORD GAP]",
                    "start_time": round(state.elapsed, 1),
                    "end_time": round(state.elapsed + 1.0, 1),
                    "confidence": 1.0,
                    "snr_db": None,
                    "embedding": None,
                }
            )
            state.elapsed += 1.0
            await _ws_send(
                websocket, {"type": "segment", "segment": seg_payload, "off_the_record": True}
            )
        else:
            await _ws_send(websocket, {"type": "status", "off_the_record": False})

    async def handle_simulation(language: Optional[str]) -> None:
        if speech.provider_name != "mock":
            await _ws_send(
                websocket,
                {
                    "type": "error",
                    "code": "simulation_unavailable",
                    "status": 409,
                    "message": MSG_SIMULATION_LIVE,
                },
            )
            return
        demo_segs = speech.get_demo_stream_segments(
            case_language=language or state.case_lang,
            case_context=state.case_title,
        )
        for d_seg in demo_segs:
            if state.off_the_record:
                break
            await asyncio.sleep(0.85)
            start_t = round(state.elapsed, 1)
            dur = max(4.0, round(d_seg.end_time - d_seg.start_time, 1))
            end_t = round(start_t + dur, 1)
            seg_payload = await save_one(
                {
                    "speaker": d_seg.speaker,
                    "language": d_seg.language,
                    "original_text": d_seg.original_text,
                    "translated_text": d_seg.translated_text,
                    "start_time": start_t,
                    "end_time": end_t,
                    "confidence": d_seg.confidence,
                    "snr_db": d_seg.snr_db,
                    "embedding": await _embed(d_seg.translated_text or d_seg.original_text),
                }
            )
            state.elapsed = end_t + 0.5
            await _ws_send(
                websocket,
                {
                    "type": "segment",
                    "segment": seg_payload,
                    "quality_alert": seg_payload["quality_alert"],
                    "quality_alerts": seg_payload["quality_alerts"],
                },
            )
        await _ws_send(websocket, {"type": "simulation_complete"})

    async def handle_stop() -> None:
        await _ws_send(websocket, {"type": "processing", "message": MSG_PROCESSING})
        outcome = await run_stop_flow(
            consultation_id, user_id, inline_wait=_summary_deadline() + 15
        )
        if outcome["state"] == "ready":
            await _ws_send(
                websocket, {"type": "processing_complete", "summary": outcome.get("summary")}
            )
        else:
            message = outcome.get("message") or MSG_FAILED
            reason = outcome["state"]  # empty | failed | processing | abandoned | missing
            if outcome["state"] == "empty" and state.unavailable_seen:
                # nothing was captured because transcription was unavailable, not because nobody spoke
                reason = "unavailable"
                message = MSG_UNAVAILABLE_SAVED if state.session_type == ConsultationType.FULL_RECORDING else MSG_UNAVAILABLE
            await _ws_send(
                websocket,
                {
                    "type": "processing_failed",
                    "state": outcome["state"],
                    "reason": reason,
                    "message": message,
                    "can_retry": outcome["state"] in {"failed", "processing"} or reason == "unavailable",
                    "consultation_id": str(consultation_id),
                },
            )
            await _ws_send(websocket, {"type": "error", "code": "processing_failed", "reason": reason, "message": message})

    stopped = False
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            try:
                if message.get("bytes") is not None:
                    await handle_audio(message["bytes"])
                elif message.get("text") is not None:
                    try:
                        data = json.loads(message["text"])
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    action = data.get("action")
                    if action == "off_the_record":
                        await handle_off_the_record(bool(data.get("enabled", False)))
                    elif action == "simulate_demo":
                        await handle_simulation(data.get("language"))
                    elif action == "stop":
                        await handle_stop()
                        stopped = True
                        break
                    elif action == "ping":
                        await _ws_send(websocket, {"type": "pong"})
            except WebSocketDisconnect:
                raise
            except Exception:
                logger.exception("Live session step failed for %s", consultation_id)
                alive = await _ws_send(
                    websocket,
                    {
                        "type": "error",
                        "code": "step_failed",
                        "message": "Something went wrong with that last step. Recording is still on.",
                    },
                )
                if not alive:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        if not stopped:
            # The connection dropped: finish the recording file so nothing streamed so far is lost.
            try:
                async with async_session_factory() as s:
                    c = await s.get(Consultation, consultation_id)
                    if c is not None and c.status == ConsultationStatus.RECORDING:
                        if await _finalize_audio(s, c):
                            await s.commit()
            except Exception:
                logger.exception("Could not finish the recording for %s", consultation_id)
