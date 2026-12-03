"""Database-backed speech transcription orchestration service."""

import logging
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.database.models import Call, TranscriptSegment
from app.ingestion.service import _to_detail
from app.schemas.calls import CallDetailOut
from app.speech.transcriber import SpeechTranscriber

logger = logging.getLogger(__name__)


class SpeechTranscriptionService:
    """Claims audio calls, runs Faster-Whisper, and persists timestamped segments."""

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
            .options(selectinload(Call.segments), selectinload(Call.audit_runs))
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
                    transcription_status="PROCESSING",
                    transcription_error=None,
                )
            )
            if claimed.rowcount != 1:
                return self._load_call_detail(db, call_id)

            audio_path = Path(call.audio_path)
            language = call.language
            db.commit()

        report = await self.transcriber.transcribe_file(audio_path, language=language)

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

            call.duration_seconds = report.audio_duration_seconds or call.duration_seconds
            call.transcription_status = report.status
            call.transcription_error = report.error_message
            call.transcription_attempts = call.transcription_attempts + report.attempts
            call.transcription_model = report.model_descriptor
            call.transcription_latency_ms = report.transcription_latency_ms
            call.real_time_factor = report.real_time_factor
            call.mean_transcription_confidence = report.mean_confidence
            call.low_quality_audio = report.low_quality_audio
            if report.status == "FAILED":
                call.status = "FAILED"

            db.commit()
            logger.info(
                "Audio transcription finished",
                extra={"call_id": call_id, "status": report.status},
            )
            return self._load_call_detail(db, call_id)
