"""Call ingestion and retrieval Pydantic schemas."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.jobs import ProcessingJobOut


class TranscriptSegmentInput(BaseModel):
    """Input schema for a single transcript segment."""

    speaker: str = Field(default="unknown", min_length=1, max_length=64)
    text: str = Field(..., min_length=1, max_length=20_000)
    start_time: float | None = Field(default=None, ge=0.0)
    end_time: float | None = Field(default=None, ge=0.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("speaker")
    @classmethod
    def normalize_speaker(cls, v: str) -> str:
        cleaned = v.strip().lower()
        return cleaned or "unknown"

    @field_validator("text")
    @classmethod
    def strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Transcript segment text cannot be empty.")
        return cleaned


class CallCreateRequest(BaseModel):
    """JSON payload for transcript-first or metadata-based call ingestion."""

    external_call_id: str | None = Field(default=None, max_length=128)
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)
    agent_id: str | None = Field(default=None, max_length=128)
    customer_ref: str | None = Field(default=None, max_length=128)
    channel: str = Field(default="voice", min_length=1, max_length=32)
    language: str = Field(default="auto", min_length=2, max_length=16)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    transcript_text: str | None = Field(default=None, max_length=500_000)
    segments: list[TranscriptSegmentInput] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TranscriptSegmentOut(BaseModel):
    """Serialized transcript segment."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    segment_index: int
    speaker: str
    text: str
    start_time: float | None
    end_time: float | None
    confidence: float | None


class AuditRunSummaryOut(BaseModel):
    """Summary of an audit run attached to a call."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    policy_version: str
    model_version: str
    risk_score: float | None
    risk_level: str | None
    fraud_risk_score: float | None = None
    fraud_risk_level: str | None = None
    policy_violation_score: float | None = None
    compliance_outcome: str | None
    escalation_required: bool
    created_at: datetime
    completed_at: datetime | None


class CallSummaryOut(BaseModel):
    """Summary representation of a call for listings and ingestion responses."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    external_call_id: str | None
    idempotency_key: str
    source_type: Literal["audio", "transcript", "hybrid"] | str
    status: str
    audio_filename: str | None
    audio_content_type: str | None
    audio_size_bytes: int | None
    agent_id: str | None
    customer_ref: str | None
    channel: str
    language: str
    language_probability: float | None = None
    duration_seconds: float | None
    transcription_status: str = "NOT_REQUIRED"
    transcription_error: str | None = None
    transcription_attempts: int = 0
    transcription_model: str | None = None
    transcription_latency_ms: float | None = None
    real_time_factor: float | None = None
    mean_transcription_confidence: float | None = None
    low_quality_audio: bool = False
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    segment_count: int = 0
    duplicate: bool = False
    processing_job: ProcessingJobOut | None = None


class CallDetailOut(CallSummaryOut):
    """Detailed representation of a call including transcript segments and audit runs."""

    segments: list[TranscriptSegmentOut] = Field(default_factory=list)
    audit_runs: list[AuditRunSummaryOut] = Field(default_factory=list)


class CallListResponse(BaseModel):
    """Paginated list of calls."""

    items: list[CallSummaryOut]
    total: int
    limit: int
    offset: int
