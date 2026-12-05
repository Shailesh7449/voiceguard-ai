"""Database-backed speech transcription orchestration service."""

import asyncio
import inspect
import logging
import time
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.database.models import Call, ProcessingJob, TranscriptSegment
from app.ingestion.service import _to_detail
from app.jobs.tracker import (
    compute_eta_metrics,
    estimate_historical_audit_seconds,
    estimate_historical_rtf,
    get_or_create_job_for_call,
    mark_job_failed,
    utc_now,
)
from app.schemas.calls import CallDetailOut
from app.speech.transcriber import SpeechTranscriber

logger = logging.getLogger(__name__)


class SpeechTranscriptionService:
    """Claims audio calls, runs Faster-Whisper, and persists timestamped segments and progress."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        transcriber: SpeechTranscriber,
    ) -> None:
        self.session_factory = session_factory
        self.transcriber = transcriber

    def _load_call_detail(self, db: Session, call_id: str) -> CallDetailOut:
        call = db.execute(
            select(Call)
            .options(
                selectinload(Call.segments),
                selectinload(Call.audit_runs),
                selectinload(Call.processing_jobs),
            )
            .where(Call.id == call_id)
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Call '{call_id}' not found.",
            )
        return _to_detail(call)

    async def transcribe_call(self, call_id: str, force: bool = False) -> CallDetailOut:
        """Transcribe an audio call and persist timestamped TranscriptSegment records."""
        with self.session_factory() as db:
            call = db.get(Call, call_id)
            if call is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Call '{call_id}' not found.",
                )
            if not call.audio_path:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Call '{call_id}' has no audio file attached.",
                )
            if call.transcription_status == "COMPLETED" and not force:
                return self._load_call_detail(db, call_id)

            eligible_statuses = (
                ["PENDING", "FAILED", "EMPTY_AUDIO", "COMPLETED", "NOT_REQUIRED"]
                if force
                else ["PENDING", "FAILED"]
            )
            claimed = db.execute(
                update(Call)
                .where(
                    Call.id == call_id,
                    Call.transcription_status.in_(eligible_statuses),
                )
                .values(
                    status="TRANSCRIBING",
                    transcription_status="PROCESSING",
                    transcription_error=None,
                )
            )
            if claimed.rowcount != 1:
                return self._load_call_detail(db, call_id)

            call = db.get(Call, call_id)
            assert call is not None
            job = get_or_create_job_for_call(db, call)
            now = utc_now()
            job.status = "RUNNING"
            job.stage = "QUEUED"
            job.started_at = job.started_at or now
            job.queued_at = job.queued_at or now
            job.error_stage = None
            job.error_message = None
            job.completed_at = None
            hist_rtf = estimate_historical_rtf(db)
            hist_audit = estimate_historical_audit_seconds(db)
            audio_path = Path(call.audio_path)
            language = call.language
            db.commit()

        stt_clock_start: float | None = None

        def _on_progress(processed_s: float, duration_s: float, segments_count: int) -> None:
            nonlocal stt_clock_start
            if stt_clock_start is None:
                stt_clock_start = time.perf_counter()
            stt_elapsed = time.perf_counter() - stt_clock_start
            pct_stt = (
                min(99.0, round((processed_s / duration_s) * 100.0, 1))
                if duration_s > 0
                else 0.0
            )
            overall_pct = round(5.0 + 0.70 * pct_stt, 1)
            with self.session_factory() as p_db:
                p_call = p_db.get(Call, call_id)
                p_job = (
                    p_db.execute(
                        select(ProcessingJob)
                        .where(ProcessingJob.call_id == call_id)
                        .order_by(ProcessingJob.created_at.desc())
                    )
                    .scalars()
                    .first()
                )
                if p_call is not None and not p_call.duration_seconds and duration_s > 0:
                    p_call.duration_seconds = duration_s
                if p_job is not None and p_job.stage in ("UPLOADED", "QUEUED", "TRANSCRIBING"):
                    now_inner = utc_now()
                    p_job.stage = "TRANSCRIBING"
                    p_job.status = "RUNNING"
                    p_job.transcription_started_at = p_job.transcription_started_at or now_inner
                    p_job.audio_duration_seconds = duration_s if duration_s > 0 else p_job.audio_duration_seconds
                    p_job.processed_audio_seconds = round(processed_s, 2)
                    p_job.segments_transcribed = segments_count
                    p_job.transcription_progress_pct = pct_stt
                    p_job.progress_pct = overall_pct
                    est_rtf, est_total, est_rem, est_comp = compute_eta_metrics(
                        stage="TRANSCRIBING",
                        audio_duration_seconds=p_job.audio_duration_seconds,
                        processed_audio_seconds=processed_s,
                        stt_elapsed_seconds=stt_elapsed,
                        audit_elapsed_seconds=None,
                        historical_rtf=hist_rtf,
                        historical_audit_seconds=hist_audit,
                        started_at=p_job.started_at,
                    )
                    p_job.estimated_rtf = est_rtf
                    p_job.estimated_total_seconds = est_total
                    p_job.estimated_remaining_seconds = est_rem
                    p_job.estimated_completion_at = est_comp
                    p_job.updated_at = now_inner
                p_db.commit()

        try:
            sig = inspect.signature(self.transcriber.transcribe_file)
            if "progress_callback" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                report = await self.transcriber.transcribe_file(
                    audio_path,
                    language=language,
                    progress_callback=_on_progress,
                )
            else:
                report = await self.transcriber.transcribe_file(audio_path, language=language)
        except (asyncio.CancelledError, BaseException) as exc:
            err_text = f"Transcription cancelled or interrupted ({type(exc).__name__})."
            with self.session_factory() as err_db:
                err_call = err_db.get(Call, call_id)
                if err_call is not None:
                    err_call.transcription_status = "FAILED"
                    err_call.status = "TRANSCRIPTION_FAILED"
                    err_call.transcription_error = err_text
                mark_job_failed(
                    err_db,
                    call_id,
                    error_stage="TRANSCRIBING",
                    error_message=err_text,
                )
                err_db.commit()
            raise

        with self.session_factory() as db:
            call = db.get(Call, call_id)
            if call is None:
                raise HTTPException(status_code=404, detail=f"Call '{call_id}' disappeared.")

            if report.status == "COMPLETED":
                db.execute(delete(TranscriptSegment).where(TranscriptSegment.call_id == call_id))
                for seg in report.segments:
                    db.add(
                        TranscriptSegment(
                            call_id=call_id,
                            segment_index=seg.segment_index,
                            speaker=seg.speaker,
                            text=seg.text,
                            start_time=seg.start_time,
                            end_time=seg.end_time,
                            confidence=seg.confidence,
                        )
                    )

            if report.detected_language:
                call.language = report.detected_language
            if report.language_probability is not None:
                call.language_probability = report.language_probability
            call.duration_seconds = report.audio_duration_seconds or call.duration_seconds
            call.transcription_status = report.status
            call.transcription_error = report.error_message
            call.transcription_attempts = call.transcription_attempts + report.attempts
            call.transcription_model = report.model_descriptor
            call.transcription_latency_ms = report.transcription_latency_ms
            call.real_time_factor = report.real_time_factor
            call.mean_transcription_confidence = report.mean_confidence
            call.low_quality_audio = report.low_quality_audio

            job = get_or_create_job_for_call(db, call)
            now_done = utc_now()
            job.audio_duration_seconds = call.duration_seconds or job.audio_duration_seconds
            if report.status == "COMPLETED":
                call.status = "TRANSCRIBED"
                job.stage = "TRANSCRIBED"
                job.status = "RUNNING"
                job.transcription_progress_pct = 100.0
                job.progress_pct = 75.0
                job.processed_audio_seconds = call.duration_seconds or job.processed_audio_seconds
                job.segments_transcribed = len(report.segments)
                job.estimated_rtf = report.real_time_factor or job.estimated_rtf
                job.transcription_completed_at = now_done
                job.updated_at = now_done
            elif report.status == "EMPTY_AUDIO":
                call.status = "REQUIRES_REVIEW"
                job.stage = "TRANSCRIBED"
                job.status = "RUNNING"
                job.transcription_progress_pct = 100.0
                job.progress_pct = 75.0
                job.transcription_completed_at = now_done
                job.updated_at = now_done
            else:
                call.status = "TRANSCRIPTION_FAILED"
                mark_job_failed(
                    db,
                    call_id,
                    error_stage="TRANSCRIBING",
                    error_message=report.error_message or "Audio transcription failed.",
                )

            db.commit()
            logger.info(
                "Audio transcription finished",
                extra={"call_id": call_id, "status": report.status},
            )
            return self._load_call_detail(db, call_id)
