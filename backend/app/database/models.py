"""SQLAlchemy ORM models for VoiceGuard AI."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    """Generate a string UUID4 identifier."""
    return str(uuid4())


class Call(Base):
    """Ingested voice call metadata and storage reference."""

    __tablename__ = "calls"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    external_call_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="INGESTED", index=True)

    audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    audio_filename: Mapped[str | None] = mapped_column(String(256), nullable=True)
    audio_content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    audio_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audio_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    agent_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    customer_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="voice")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    language_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    transcription_status: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_REQUIRED", index=True)
    transcription_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcription_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    transcription_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    transcription_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    real_time_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_transcription_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    low_quality_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    segments: Mapped[list["TranscriptSegment"]] = relationship(
        back_populates="call",
        cascade="all, delete-orphan",
        order_by="TranscriptSegment.segment_index",
    )
    audit_runs: Mapped[list["AuditRun"]] = relationship(
        back_populates="call",
        cascade="all, delete-orphan",
        order_by="AuditRun.created_at.desc()",
    )
    processing_jobs: Mapped[list["ProcessingJob"]] = relationship(
        back_populates="call",
        cascade="all, delete-orphan",
        order_by="ProcessingJob.created_at.desc()",
    )


class TranscriptSegment(Base):
    """Timestamped speaker segment belonging to a call."""

    __tablename__ = "transcript_segments"
    __table_args__ = (
        UniqueConstraint("call_id", "segment_index", name="uq_segment_call_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    call: Mapped["Call"] = relationship(back_populates="segments")


class Policy(Base):
    """Versioned safety and compliance policy definition."""

    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("policy_code", "version", name="uq_policy_code_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity_default: Mapped[str] = mapped_column(String(16), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    rules_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AuditRun(Base):
    """Single execution of the safety & invariant audit pipeline for a call."""

    __tablename__ = "audit_runs"
    __table_args__ = (
        Index("ix_audit_runs_call_status", "call_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING", index=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)

    risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fraud_risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fraud_risk_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    policy_violation_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    compliance_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    escalation_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    call: Mapped["Call"] = relationship(back_populates="audit_runs")
    violations: Mapped[list["Violation"]] = relationship(
        back_populates="audit_run", cascade="all, delete-orphan"
    )
    invariant_results: Mapped[list["InvariantResult"]] = relationship(
        back_populates="audit_run", cascade="all, delete-orphan"
    )
    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="audit_run", cascade="all, delete-orphan"
    )
    escalations: Mapped[list["EscalationRecord"]] = relationship(
        back_populates="audit_run", cascade="all, delete-orphan"
    )
    fraud_findings: Mapped[list["FraudFinding"]] = relationship(
        back_populates="audit_run", cascade="all, delete-orphan"
    )


class Violation(Base):
    """Detected safety or policy violation tied to an audit run and transcript evidence."""

    __tablename__ = "violations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    audit_run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    policy_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    heuristic_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    calibrated_confidence: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    confidence_source: Mapped[str] = mapped_column(String(32), nullable=False, default="heuristic")
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="ai")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    audit_run: Mapped["AuditRun"] = relationship(back_populates="violations")


class InvariantResult(Base):
    """Deterministic safety invariant verification outcome."""

    __tablename__ = "invariant_results"
    __table_args__ = (
        UniqueConstraint("audit_run_id", "invariant_id", name="uq_audit_invariant"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invariant_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_refs_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    audit_run: Mapped["AuditRun"] = relationship(back_populates="invariant_results")


class EvidenceRecord(Base):
    """Traceable transcript evidence snippet verified against call segments."""

    __tablename__ = "evidence_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    audit_run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    segment_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    verified_in_transcript: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    audit_run: Mapped["AuditRun"] = relationship(back_populates="evidence_records")


class EscalationRecord(Base):
    """Mandatory escalation record generated for critical violations or invariant failures."""

    __tablename__ = "escalation_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    audit_run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN", index=True)
    triggered_by_invariants_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    audit_run: Mapped["AuditRun"] = relationship(back_populates="escalations")


class FraudFinding(Base):
    """Evidence-backed fraud/social-engineering signal tied to an audit run and transcript quote."""

    __tablename__ = "fraud_findings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    audit_run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    speaker: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    confidence_source: Mapped[str] = mapped_column(String(32), nullable=False, default="heuristic")
    detection_method: Mapped[str] = mapped_column(String(32), nullable=False, default="deterministic")
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    related_policy_or_invariant: Mapped[str] = mapped_column(String(64), nullable=False, default="INV-005")
    verified_in_transcript: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    audit_run: Mapped["AuditRun"] = relationship(back_populates="fraud_findings")


class ProcessingJob(Base):
    """Persistent asynchronous pipeline job tracking real audio transcription and audit progress."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("ix_processing_jobs_call_stage", "call_id", "stage"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    call_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    audit_run_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("audit_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="UPLOADED", index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING", index=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    transcription_progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    audit_progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    audio_duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    processed_audio_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    segments_transcribed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    estimated_rtf: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_total_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_remaining_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_completion_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    error_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transcription_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transcription_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    audit_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    call: Mapped["Call"] = relationship(back_populates="processing_jobs")
