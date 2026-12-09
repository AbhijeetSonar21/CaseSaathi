"""
CaseSaathi Database Models — SQLAlchemy 2.0 declarative models with pgvector.

16 tables covering users, cases, consultations, transcripts, facts, timeline,
hearings, documents, tasks, handovers, client updates, and audit logging.
"""

import enum
import uuid
from datetime import date, datetime
from typing import List, Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


# ═══════════════════════════════════════════════════════
#  ENUMS
# ═══════════════════════════════════════════════════════

class UserRole(str, enum.Enum):
    SENIOR_ADVOCATE = "senior_advocate"
    JUNIOR_ADVOCATE = "junior_advocate"
    PARALEGAL = "paralegal"


class CaseStatus(str, enum.Enum):
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class ConsultationType(str, enum.Enum):
    DICTATION = "dictation"
    LIVE_NO_AUDIO = "live_no_audio"
    FULL_RECORDING = "full_recording"


class ConsultationStatus(str, enum.Enum):
    RECORDING = "recording"
    PROCESSING = "processing"
    COMPLETED = "completed"  # "ready": the draft summary exists
    FAILED = "failed"  # summary could not be prepared; transcript is safe; retry allowed
    ABANDONED = "abandoned"  # cancelled before capture, or ended with nothing captured


class ConsentStatus(str, enum.Enum):
    PENDING = "pending"
    GRANTED = "granted"
    DECLINED = "declined"


class FactCategory(str, enum.Enum):
    PARTY = "party"
    FACT = "fact"
    CLAIM = "claim"
    OPPOSING_CLAIM = "opposing_claim"
    EVIDENCE = "evidence"


class VerificationStatus(str, enum.Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REJECTED = "rejected"


class ConfidenceLevel(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class TaskPriority(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TaskSource(str, enum.Enum):
    MANUAL = "manual"
    AI_SUGGESTED = "ai_suggested"


class HandoverStatus(str, enum.Enum):
    DRAFT = "draft"
    RELEASED = "released"
    ACKNOWLEDGED = "acknowledged"


class UpdateStatus(str, enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"


class HearingStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    ADJOURNED = "adjourned"


# ═══════════════════════════════════════════════════════
#  MODELS
# ═══════════════════════════════════════════════════════

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    phone: Mapped[Optional[str]] = mapped_column(
        String(20), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(10), default="en")
    # Language the user reads case content in (translations are shown in it). Falls back to preferred_language.
    reading_language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    participations: Mapped[List["CaseParticipant"]] = relationship(
        back_populates="user", lazy="selectin"
    )
    consultations: Mapped[List["Consultation"]] = relationship(
        back_populates="advocate", lazy="selectin"
    )
    audit_logs: Mapped[List["AuditLog"]] = relationship(
        back_populates="user", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<User {self.email} ({self.role.value})>"


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    language: Mapped[str] = mapped_column(String(10), default="en")
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    cases: Mapped[List["Case"]] = relationship(back_populates="client", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Client {self.name}>"


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_number: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    court: Mapped[str] = mapped_column(String(255), nullable=False)
    judge: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    case_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[CaseStatus] = mapped_column(
        Enum(CaseStatus), default=CaseStatus.ACTIVE
    )
    language: Mapped[str] = mapped_column(String(10), default="en")
    client_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("clients.id"), nullable=False
    )
    next_hearing_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    client: Mapped["Client"] = relationship(back_populates="cases", lazy="selectin")
    participants: Mapped[List["CaseParticipant"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    consultations: Mapped[List["Consultation"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    facts: Mapped[List["CaseFact"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    timeline_events: Mapped[List["TimelineEvent"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    hearings: Mapped[List["Hearing"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    documents: Mapped[List["Document"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    tasks: Mapped[List["Task"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    briefs: Mapped[List["Brief"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    handovers: Mapped[List["Handover"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    client_updates: Mapped[List["ClientUpdate"]] = relationship(
        back_populates="case", lazy="selectin"
    )
    generated_documents: Mapped[List["GeneratedDocument"]] = relationship(
        back_populates="case", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<Case {self.case_number}: {self.title}>"


class CaseParticipant(Base):
    __tablename__ = "case_participants"
    __table_args__ = (
        Index("ix_case_participants_case_user", "case_id", "user_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="participants")
    user: Mapped["User"] = relationship(back_populates="participations")


class Consultation(Base):
    __tablename__ = "consultations"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    advocate_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    session_type: Mapped[ConsultationType] = mapped_column(
        Enum(ConsultationType), default=ConsultationType.DICTATION
    )
    consent_status: Mapped[ConsentStatus] = mapped_column(
        Enum(ConsentStatus), default=ConsentStatus.PENDING
    )
    consent_language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    consent_timestamp_utc: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[ConsultationStatus] = mapped_column(
        Enum(ConsultationStatus), default=ConsultationStatus.RECORDING
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    audio_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Plain-language reason when status is failed / abandoned.
    processing_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # When the current summary run started (used to detect and recover runs that were interrupted).
    processing_started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Persisted "off the record" pause so a reconnect cannot silently resume capture.
    off_the_record: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="consultations")
    advocate: Mapped["User"] = relationship(back_populates="consultations")
    segments: Mapped[List["TranscriptSegment"]] = relationship(
        back_populates="consultation", lazy="selectin",
        order_by="TranscriptSegment.segment_index"
    )
    briefs: Mapped[List["Brief"]] = relationship(
        back_populates="consultation", lazy="selectin"
    )


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        Index("ix_segments_consultation", "consultation_id", "segment_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    consultation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("consultations.id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_segment_id: Mapped[str] = mapped_column(String(50), nullable=False)
    speaker: Mapped[str] = mapped_column(String(100), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    translated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    edited_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.95)
    snr_db: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    embedding = mapped_column(Vector(768), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    consultation: Mapped["Consultation"] = relationship(back_populates="segments")

    def __repr__(self) -> str:
        return (
            f"<Segment {self.source_segment_id} [{self.start_time:.0f}s-{self.end_time:.0f}s] "
            f"{self.speaker} ({self.language})>"
        )


class Brief(Base):
    __tablename__ = "briefs"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    consultation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("consultations.id", ondelete="CASCADE"),
        nullable=False,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    summary_status: Mapped[str] = mapped_column(String(30), default="draft")  # draft | confirmed
    structured_snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    confirmed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    parties: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    missing_documents: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    missing_information: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    follow_up_questions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    suggested_tasks: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="briefs")
    consultation: Mapped["Consultation"] = relationship(back_populates="briefs")
    facts: Mapped[List["CaseFact"]] = relationship(
        back_populates="brief", lazy="selectin"
    )


class CaseFact(Base):
    __tablename__ = "case_facts"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    brief_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("briefs.id"), nullable=True
    )
    # The consultation the fact was taken from. Together with source_segment_id this
    # identifies exactly one transcript line (segment ids repeat across consultations).
    consultation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("consultations.id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[FactCategory] = mapped_column(Enum(FactCategory), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL when the fact has no transcript source (typed in by a person, or not found in the transcript).
    source_segment_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    start_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    end_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confidence: Mapped[ConfidenceLevel] = mapped_column(
        Enum(ConfidenceLevel), default=ConfidenceLevel.MEDIUM
    )
    source_basis: Mapped[str] = mapped_column(
        String(40), default="explicitly_mentioned"
    )  # explicitly_mentioned | ai_inferred | missing_needs_confirmation
    needs_verification: Mapped[bool] = mapped_column(Boolean, default=True)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus), default=VerificationStatus.UNVERIFIED
    )
    verified_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="facts")
    brief: Mapped[Optional["Brief"]] = relationship(back_populates="facts")

    def __repr__(self) -> str:
        return f"<CaseFact [{self.category.value}] {self.statement[:50]}>"


class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    date_text: Mapped[str] = mapped_column(String(100), nullable=False)
    event_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    is_approximate: Mapped[bool] = mapped_column(Boolean, default=False)
    source_segment_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    consultation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("consultations.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(
        String(50), default="consultation"
    )  # consultation, hearing, manual, candidate
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="timeline_events")


class Hearing(Base):
    __tablename__ = "hearings"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    hearing_date: Mapped[date] = mapped_column(Date, nullable=False)
    court_directions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    next_hearing_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    orders_passed: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    arguments_made: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    pending_tasks: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    status: Mapped[HearingStatus] = mapped_column(
        Enum(HearingStatus), default=HearingStatus.SCHEDULED
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="hearings")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(150), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    extracted_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # How the text was obtained: "text" (digital text), "ocr" (read from an image/scan),
    # "placeholder" (could not be read; no text is invented), None for older rows.
    ocr_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Main language of the extracted text (registry code).
    text_language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="documents")
    chunks: Mapped[List["DocumentChunk"]] = relationship(
        back_populates="document", lazy="selectin"
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding = mapped_column(Vector(768), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    document: Mapped["Document"] = relationship(back_populates="chunks")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assigned_to: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus), default=TaskStatus.PENDING
    )
    priority: Mapped[TaskPriority] = mapped_column(
        Enum(TaskPriority), default=TaskPriority.MEDIUM
    )
    source: Mapped[TaskSource] = mapped_column(
        Enum(TaskSource), default=TaskSource.MANUAL
    )
    ai_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="tasks")


class Handover(Base):
    __tablename__ = "handovers"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    senior_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    junior_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    senior_instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Language the senior wrote senior_instructions in (readers get it translated on request / automatically).
    language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    case_background: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # The full compilation (critical notes, pending items, key parties) as generated, and the case package
    # frozen at the moment of release, so the junior reads what the senior released, not a moving target.
    compiled: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    released_package: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[HandoverStatus] = mapped_column(
        Enum(HandoverStatus), default=HandoverStatus.DRAFT
    )
    released_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="handovers")


class ClientUpdate(Base):
    __tablename__ = "client_updates"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[UpdateStatus] = mapped_column(
        Enum(UpdateStatus), default=UpdateStatus.DRAFT
    )
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # How it was shared: whatsapp | copy | email | other
    sent_via: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="client_updates")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # SET NULL (not CASCADE): audit rows outlive a permanently deleted case; the database
    # stamps the case number/title into details.case_ref before the link is cleared.
    case_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="audit_logs")


class GeneratedDocument(Base):
    __tablename__ = "generated_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    brief_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("briefs.id", ondelete="SET NULL"), nullable=True
    )
    doc_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    missing_placeholders: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft | finalized
    created_by: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # ── Document engine (services/documents) ──────────────────────────────
    # Typed document IR (schema-versioned JSON). `content` stays populated as a plain-text
    # rendering of it for backward compatibility. NULL for legacy rows (built lazily from content).
    # deferred: a case load must not drag every draft's full IR along; queries that need it use undefer().
    ir: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, deferred=True)
    template_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("document_templates.id", ondelete="SET NULL"), nullable=True
    )
    language: Mapped[str] = mapped_column(String(10), default="en", server_default="en")
    # Latest record_versions.version for this draft; the optimistic-concurrency token for edits.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    translated_from_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("generated_documents.id", ondelete="SET NULL"), nullable=True
    )
    finalized_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    finalized_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    generation_meta: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # Who saved the latest version (NULL on drafts older than this column: shown as the creator).
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships
    case: Mapped["Case"] = relationship(back_populates="generated_documents")


class DocumentTemplate(Base):
    """A court format uploaded by the firm (Word or PDF) plus the spec extracted from it.

    The original file lives in storage (`templates/<id>/<filename>`); `spec` is the format
    spec the advocate reviews (page, margins, fonts, spacing, placeholders, sections).
    """

    __tablename__ = "document_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    doc_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="en", server_default="en")
    source_format: Mapped[str] = mapped_column(String(10), nullable=False)  # docx | pdf
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    spec: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="needs_review", server_default="needs_review")  # needs_review | ready
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sample_key: Mapped[Optional[str]] = mapped_column(String(60), nullable=True, unique=True)
    # The firm's default format for `doc_type` (and, optionally, for one court). At most one per (doc_type, court).
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    default_court: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RecordVersion(Base):
    """Append-only change history for every user-editable record.

    One row per change to a fact, consultation summary, snapshot, legal draft,
    handover, client update, task, hearing, case details, transcript segment, …
    `data` is the full user-facing state AFTER the change, so any version can be
    shown, compared or restored without replaying deltas. Written through
    services/versioning.record_version(); never updated or deleted by the app
    (rows go only when the whole case is permanently deleted).
    """

    __tablename__ = "record_versions"
    __table_args__ = (
        Index("ix_record_versions_entity", "entity_type", "entity_id", "version"),
        Index("ix_record_versions_case_time", "case_id", "created_at"),
        Index("ux_record_versions_entity_version", "entity_type", "entity_id", "version", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # created | edited | verified | rejected | approved | released | acknowledged |
    # finalized | status_changed | regenerated | translated | restored | deleted
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    # manual | voice | ai | selection_edit | restore | system | import
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    changed_fields: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Extra context shown in the history UI: consultation date, restored_from_version,
    # bulk action flag, status reset reason, ...
    meta: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ContentTranslation(Base):
    """Cache of verified translations so re-viewing translated content is instant.

    Keyed by the SHA-256 of the (normalised) source text plus language pair, mode and
    engine version. The source text itself is NOT stored (the hash is enough to look it up),
    only the translation. Only translations that passed number/section verification are cached.
    """

    __tablename__ = "content_translations"
    __table_args__ = (
        Index(
            "uq_content_translation_key",
            "text_hash", "source_lang", "target_lang", "mode", "engine_version",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_lang: Mapped[str] = mapped_column(String(10), nullable=False)
    target_lang: Mapped[str] = mapped_column(String(10), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="formal")
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)
    engine: Mapped[str] = mapped_column(String(60), nullable=False)
    translated_text: Mapped[str] = mapped_column(Text, nullable=False)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CasePassage(Base):
    """
    One searchable passage of one case: a transcript line, a document page chunk, or a structured record
    (hearing, verified fact, task, confirmed summary, handover, ...). This is the ONLY table the case search reads.

    Every row carries `case_id`, and every query filters on it, so a passage can never be returned for another
    case. `embedding_model` stamps the vector space the row was embedded in: vectors are only compared with a
    query embedded by the same model, and rows with a stale stamp are re-embedded by `services.retrieval.sync_case`.
    Rows are derived data and are rebuilt from the source records (diffed by `content_hash`).
    """

    __tablename__ = "case_passages"
    __table_args__ = (
        Index("ix_case_passages_case", "case_id"),
        Index("ux_case_passages_key", "case_id", "source_key", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    # transcript | document | hearing | fact | task | summary | timeline | case | handover | client_update
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)  # the record the passage came from
    source_key: Mapped[str] = mapped_column(String(160), nullable=False)  # stable per passage, used to diff on sync
    source_label: Mapped[str] = mapped_column(String(255), nullable=False)  # "Session #2", "Sale_Deed.pdf", "Hearing 2 Nov 2026"
    location: Mapped[str] = mapped_column(String(60), nullable=False)  # "02:15" or "p.3" or ""
    page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    start_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    end_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ord: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # order inside the source (for neighbours)
    speaker: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    language: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    record_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)  # verbatim, what a citation quotes
    text_en: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # English rendering when `text` is not English
    search_text: Mapped[str] = mapped_column(Text, nullable=False)  # context prefix + text (+ English); embedded and indexed
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    audience: Mapped[str] = mapped_column(String(20), nullable=False, default="all")  # all | senior (draft handovers)
    embedding = mapped_column(Vector(768), nullable=True)
    embedding_model: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AppSetting(Base):
    """Workspace-wide settings changed from the app (e.g. where the assistant runs). One row per key."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class RolePermission(Base):
    """One saved change to what a role may do, set in Team & roles. Only choices that differ from the built-in
    defaults are stored, so an empty table means "everyone has the standard access"."""

    __tablename__ = "role_permissions"

    role: Mapped[str] = mapped_column(String(30), primary_key=True)
    capability: Mapped[str] = mapped_column(String(64), primary_key=True)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CaseInsight(Base):
    """Cached insights for one case: the prepared analysis (kind "analysis") and web research results (kind "research",
    one row per question). Derived data: safe to delete, rebuilt on request. `fingerprint` is a hash of the records the
    analysis was built from, so a later change shows as "the case has changed since this was prepared"."""

    __tablename__ = "case_insights"
    __table_args__ = (Index("ux_case_insights_key", "case_id", "kind", "key", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # analysis | research
    key: Mapped[str] = mapped_column(String(64), nullable=False, default="default")  # "default", or a hash of the research question
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    mode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # demo | local | cloud
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(PgUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
