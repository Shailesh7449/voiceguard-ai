"""Pydantic schemas for real-time audio/audit processing jobs and progress estimation."""

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, computed_field, field_validator


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ProcessingJobOut(BaseModel):
    """Serialized persistent processing job with measured progress and ETA telemetry."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    call_id: str
    audit_run_id: str | None = None
    stage: str
    status: str
    worker_id: str | None = None

    progress_pct: float = 0.0
    transcription_progress_pct: float = 0.0
    audit_progress_pct: float = 0.0

    audio_duration_seconds: float | None = None
    processed_audio_seconds: float = 0.0
    segments_transcribed: int = 0

    estimated_rtf: float | None = None
    estimated_total_seconds: float | None = None
    estimated_remaining_seconds: float | None = None
    estimated_completion_at: datetime | None = None

    attempt_count: int = 0
    max_attempts: int = 3
    error_stage: str | None = None
    error_message: str | None = None

    queued_at: datetime | None = None
    started_at: datetime | None = None
    transcription_started_at: datetime | None = None
    transcription_completed_at: datetime | None = None
    audit_started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator(
        "estimated_completion_at",
        "queued_at",
        "started_at",
        "transcription_started_at",
        "transcription_completed_at",
        "audit_started_at",
        "completed_at",
        "created_at",
        "updated_at",
        mode="after",
    )
    @classmethod
    def ensure_utc_timezone(cls, v: datetime | None) -> datetime | None:
        """Ensure SQLite-loaded naive timestamps always serialize with explicit UTC offset."""
        return _as_utc(v)

    @computed_field
    @property
    def elapsed_seconds(self) -> float | None:
        """Compute measured wall-clock elapsed processing time in seconds."""
        start = _as_utc(self.started_at or self.queued_at)
        if start is None:
            return 0.0 if self.stage == "UPLOADED" else None
        end = _as_utc(self.completed_at) if self.completed_at is not None else datetime.now(timezone.utc)
        return round(max(0.0, (end - start).total_seconds()), 2)


class ProcessingJobListResponse(BaseModel):
    """List of processing jobs for Live Monitoring queue."""

    items: list[ProcessingJobOut]
    total: int
    active_count: int
    queued_count: int
    failed_count: int
