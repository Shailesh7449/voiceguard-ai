"""Shared persistent ProcessingJob lifecycle and honest ETA estimation logic."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AuditRun, Call, ProcessingJob


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def estimate_historical_rtf(db: Session, limit: int = 20) -> float | None:
    """Return median historical Whisper real-time factor from completed audio calls, or None if unavailable."""
    values = [
        float(v)
        for v in db.execute(
            select(Call.real_time_factor)
            .where(
                Call.source_type == "audio",
                Call.transcription_status == "COMPLETED",
                Call.real_time_factor.is_not(None),
                Call.real_time_factor > 0.0,
            )
            .order_by(Call.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    ]
    if not values:
        return None
    values.sort()
    mid = len(values) // 2
    if len(values) % 2 == 1:
        return round(values[mid], 4)
    return round((values[mid - 1] + values[mid]) / 2.0, 4)


def estimate_historical_audit_seconds(db: Session, limit: int = 20) -> float | None:
    """Return median audit duration (excluding long Whisper STT when available) from completed runs."""
    rows = db.execute(
        select(AuditRun.started_at, AuditRun.completed_at, Call.transcription_latency_ms)
        .join(Call, Call.id == AuditRun.call_id)
        .where(
            AuditRun.status == "COMPLETED",
            AuditRun.started_at.is_not(None),
            AuditRun.completed_at.is_not(None),
        )
        .order_by(AuditRun.completed_at.desc())
        .limit(limit)
    ).all()
    durations: list[float] = []
    for started_at, completed_at, stt_ms in rows:
        s_dt = _as_utc(started_at)
        c_dt = _as_utc(completed_at)
        if s_dt is None or c_dt is None:
            continue
        total_s = max(0.2, (c_dt - s_dt).total_seconds())
        stt_s = (float(stt_ms) / 1000.0) if stt_ms else 0.0
        post_stt_s = total_s - stt_s if total_s > stt_s + 0.2 else total_s
        durations.append(max(0.5, post_stt_s))
    if not durations:
        return None
    durations.sort()
    mid = len(durations) // 2
    return round(durations[mid], 2)


def compute_eta_metrics(
    *,
    stage: str,
    audio_duration_seconds: float | None,
    processed_audio_seconds: float,
    stt_elapsed_seconds: float | None,
    audit_elapsed_seconds: float | None,
    historical_rtf: float | None,
    historical_audit_seconds: float | None,
    started_at: datetime | None,
) -> tuple[float | None, float | None, float | None, datetime | None]:
    """Compute (estimated_rtf, estimated_total_seconds, estimated_remaining_seconds, estimated_completion_at).

    Returns None values when no honest measurement or historical baseline exists.
    """
    now = utc_now()
    audit_tail_s = historical_audit_seconds if historical_audit_seconds is not None else 4.0

    if stage == "COMPLETED":
        return historical_rtf, None, 0.0, now
    if stage in {"UPLOADED", "FAILED"}:
        return historical_rtf, None, None, None

    if stage == "AUDITING":
        if historical_audit_seconds is None:
            return historical_rtf, None, None, None
        elapsed_audit = audit_elapsed_seconds or 0.0
        rem = max(1.0, round(historical_audit_seconds - elapsed_audit, 1))
        total_so_far = ((now - _as_utc(started_at)).total_seconds() if started_at else 0.0) + rem
        return historical_rtf, round(total_so_far, 1), rem, now + timedelta(seconds=rem)

    if stage == "TRANSCRIBED":
        if historical_audit_seconds is None:
            return historical_rtf, None, None, None
        rem = max(1.0, round(historical_audit_seconds, 1))
        total_so_far = ((now - _as_utc(started_at)).total_seconds() if started_at else 0.0) + rem
        return historical_rtf, round(total_so_far, 1), rem, now + timedelta(seconds=rem)

    # QUEUED or TRANSCRIBING
    if not audio_duration_seconds or audio_duration_seconds <= 0:
        if stage == "QUEUED" and historical_audit_seconds is not None and audio_duration_seconds is None:
            # Transcript-only queued job
            return None, round(historical_audit_seconds, 1), round(historical_audit_seconds, 1), now + timedelta(seconds=historical_audit_seconds)
        return None, None, None, None

    live_rtf: float | None = None
    if (
        stage == "TRANSCRIBING"
        and processed_audio_seconds >= 6.0
        and stt_elapsed_seconds is not None
        and stt_elapsed_seconds >= 1.2
    ):
        live_rtf = max(0.01, min(5.0, stt_elapsed_seconds / processed_audio_seconds))

    effective_rtf: float | None
    if live_rtf is not None and historical_rtf is not None:
        # Weight live measured speed heavier as more audio decodes
        live_weight = min(0.85, max(0.35, processed_audio_seconds / max(1.0, audio_duration_seconds)))
        effective_rtf = round(live_weight * live_rtf + (1.0 - live_weight) * historical_rtf, 4)
    elif live_rtf is not None:
        effective_rtf = round(live_rtf, 4)
    elif historical_rtf is not None:
        effective_rtf = historical_rtf
    else:
        return None, None, None, None

    remaining_audio = max(0.0, audio_duration_seconds - processed_audio_seconds)
    est_stt_total = audio_duration_seconds * effective_rtf
    est_stt_rem = remaining_audio * effective_rtf
    est_total = round(est_stt_total + audit_tail_s, 1)
    est_rem = round(max(1.0, est_stt_rem + audit_tail_s), 1)
    return effective_rtf, est_total, est_rem, now + timedelta(seconds=est_rem)


def get_or_create_job_for_call(
    db: Session,
    call: Call,
    *,
    audit_run_id: str | None = None,
    max_attempts: int = 3,
) -> ProcessingJob:
    """Return latest ProcessingJob for a call or create a fresh UPLOADED job row."""
    job = db.execute(
        select(ProcessingJob)
        .where(ProcessingJob.call_id == call.id)
        .order_by(ProcessingJob.created_at.desc())
    ).scalars().first()
    if job is None:
        job = ProcessingJob(
            id=f"job_{uuid4().hex[:16]}",
            call_id=call.id,
            audit_run_id=audit_run_id,
            stage="UPLOADED",
            status="PENDING",
            audio_duration_seconds=call.duration_seconds,
            max_attempts=max_attempts,
        )
        db.add(job)
        db.flush()
    else:
        if audit_run_id is not None:
            job.audit_run_id = audit_run_id
        if call.duration_seconds and not job.audio_duration_seconds:
            job.audio_duration_seconds = call.duration_seconds
    return job


def mark_job_queued(db: Session, call: Call, audit_run_id: str | None = None, max_attempts: int = 3) -> ProcessingJob:
    """Transition call's active/latest job to QUEUED with initial historical ETA."""
    job = get_or_create_job_for_call(db, call, audit_run_id=audit_run_id, max_attempts=max_attempts)
    now = utc_now()
    hist_rtf = estimate_historical_rtf(db)
    hist_audit = estimate_historical_audit_seconds(db)
    is_audio = bool(call.audio_path and call.transcription_status in ("PENDING", "FAILED"))

    job.stage = "QUEUED"
    job.status = "PENDING"
    job.error_stage = None
    job.error_message = None
    job.completed_at = None
    job.queued_at = job.queued_at or now
    job.audio_duration_seconds = call.duration_seconds or job.audio_duration_seconds
    if is_audio:
        job.progress_pct = 5.0
        job.transcription_progress_pct = 0.0
        job.audit_progress_pct = 0.0
        job.processed_audio_seconds = 0.0
        job.segments_transcribed = 0
    else:
        job.progress_pct = 75.0 if call.source_type == "audio" else 10.0
        job.transcription_progress_pct = 100.0 if call.source_type == "audio" else 0.0
        job.audit_progress_pct = 0.0

    est_rtf, est_total, est_rem, est_comp = compute_eta_metrics(
        stage="QUEUED",
        audio_duration_seconds=job.audio_duration_seconds if is_audio else None,
        processed_audio_seconds=0.0,
        stt_elapsed_seconds=None,
        audit_elapsed_seconds=None,
        historical_rtf=hist_rtf if is_audio else None,
        historical_audit_seconds=hist_audit,
        started_at=job.started_at,
    )
    job.estimated_rtf = est_rtf
    job.estimated_total_seconds = est_total
    job.estimated_remaining_seconds = est_rem
    job.estimated_completion_at = est_comp
    job.updated_at = now
    db.flush()
    return job


def mark_job_failed(
    db: Session,
    call_id: str,
    *,
    error_stage: str,
    error_message: str,
) -> ProcessingJob | None:
    """Persist FAILED stage without wiping prior measured progress."""
    job = db.execute(
        select(ProcessingJob)
        .where(ProcessingJob.call_id == call_id)
        .order_by(ProcessingJob.created_at.desc())
    ).scalars().first()
    if job is None:
        return None
    now = utc_now()
    job.stage = "FAILED"
    job.status = "FAILED"
    job.error_stage = error_stage
    job.error_message = error_message[:500]
    job.estimated_remaining_seconds = None
    job.estimated_completion_at = None
    job.completed_at = now
    job.updated_at = now
    db.flush()
    return job
