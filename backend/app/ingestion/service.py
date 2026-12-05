"""Business logic for idempotent call ingestion and query operations."""

import logging
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database.models import Call, ProcessingJob, TranscriptSegment
from app.ingestion.storage import AsyncReadableUpload, AudioStorage
from app.ingestion.validators import (
    parse_plain_transcript,
    validate_audio_header,
    validate_audio_upload,
)
from app.jobs.tracker import get_or_create_job_for_call
from app.schemas.calls import (
    CallCreateRequest,
    CallDetailOut,
    CallListResponse,
    CallSummaryOut,
)
from app.speech.transcriber import probe_audio_duration_quick

logger = logging.getLogger(__name__)


def _to_summary(
    call: Call,
    segment_count: int,
    duplicate: bool = False,
    latest_job: ProcessingJob | None = None,
) -> CallSummaryOut:
    job = latest_job or (call.processing_jobs[0] if call.processing_jobs else None)
    return CallSummaryOut(
        id=call.id,
        external_call_id=call.external_call_id,
        idempotency_key=call.idempotency_key,
        source_type=call.source_type,
        status=call.status,
        audio_filename=call.audio_filename,
        audio_content_type=call.audio_content_type,
        audio_size_bytes=call.audio_size_bytes,
        agent_id=call.agent_id,
        customer_ref=call.customer_ref,
        channel=call.channel,
        language=call.language,
        language_probability=call.language_probability,
        duration_seconds=call.duration_seconds,
        transcription_status=call.transcription_status,
        transcription_error=call.transcription_error,
        transcription_attempts=call.transcription_attempts,
        transcription_model=call.transcription_model,
        transcription_latency_ms=call.transcription_latency_ms,
        real_time_factor=call.real_time_factor,
        mean_transcription_confidence=call.mean_transcription_confidence,
        low_quality_audio=call.low_quality_audio,
        metadata_json=call.metadata_json,
        created_at=call.created_at,
        updated_at=call.updated_at,
        segment_count=segment_count,
        duplicate=duplicate,
        processing_job=job,
    )


def _to_detail(call: Call, duplicate: bool = False) -> CallDetailOut:
    latest_job = call.processing_jobs[0] if call.processing_jobs else None
    return CallDetailOut(
        id=call.id,
        external_call_id=call.external_call_id,
        idempotency_key=call.idempotency_key,
        source_type=call.source_type,
        status=call.status,
        audio_filename=call.audio_filename,
        audio_content_type=call.audio_content_type,
        audio_size_bytes=call.audio_size_bytes,
        agent_id=call.agent_id,
        customer_ref=call.customer_ref,
        channel=call.channel,
        language=call.language,
        language_probability=call.language_probability,
        duration_seconds=call.duration_seconds,
        transcription_status=call.transcription_status,
        transcription_error=call.transcription_error,
        transcription_attempts=call.transcription_attempts,
        transcription_model=call.transcription_model,
        transcription_latency_ms=call.transcription_latency_ms,
        real_time_factor=call.real_time_factor,
        mean_transcription_confidence=call.mean_transcription_confidence,
        low_quality_audio=call.low_quality_audio,
        metadata_json=call.metadata_json,
        created_at=call.created_at,
        updated_at=call.updated_at,
        segment_count=len(call.segments),
        duplicate=duplicate,
        processing_job=latest_job,
        segments=call.segments,
        audit_runs=call.audit_runs,
    )


class CallIngestionService:
    """Handles validated, idempotent ingestion of audio recordings and transcripts."""

    def __init__(self, db: Session, storage: AudioStorage, max_audio_size_bytes: int) -> None:
        self.db = db
        self.storage = storage
        self.max_audio_size_bytes = max_audio_size_bytes

    def _find_by_idempotency_key(self, key: str) -> Call | None:
        stmt = (
            select(Call)
            .options(
                selectinload(Call.segments),
                selectinload(Call.audit_runs),
                selectinload(Call.processing_jobs),
            )
            .where(Call.idempotency_key == key)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    async def ingest_call_stream(
        self,
        payload: CallCreateRequest,
        audio_upload: AsyncReadableUpload | None = None,
        audio_filename: str | None = None,
        audio_content_type: str | None = None,
    ) -> CallDetailOut:
        """Stream-ingest an audio UploadFile (avoiding full-file RAM buffering) or transcript."""
        if audio_upload is None:
            return self.ingest_call(payload=payload)

        if payload.idempotency_key:
            existing = self._find_by_idempotency_key(payload.idempotency_key)
            if existing is not None:
                return _to_detail(existing, duplicate=True)

        first_chunk = await audio_upload.read(64 * 1024)
        ext = validate_audio_header(
            filename=audio_filename,
            content_type=audio_content_type,
            header_bytes=first_chunk,
        )
        call_id = f"call_{uuid4().hex[:16]}"
        audio_path, audio_sha256, audio_size = await self.storage.save_audio_stream(
            call_id=call_id,
            ext=ext,
            upload=audio_upload,
            first_chunk=first_chunk,
            max_size_bytes=self.max_audio_size_bytes,
        )
        return self._persist_ingested_call(
            call_id=call_id,
            payload=payload,
            audio_path=audio_path,
            audio_filename=audio_filename,
            audio_content_type=audio_content_type,
            audio_size=audio_size,
            audio_sha256=audio_sha256,
        )

    def ingest_call(
        self,
        payload: CallCreateRequest,
        audio_bytes: bytes | None = None,
        audio_filename: str | None = None,
        audio_content_type: str | None = None,
    ) -> CallDetailOut:
        """Ingest audio, transcript, or both idempotently."""
        if audio_bytes is None and not payload.transcript_text and not payload.segments:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide an audio file, transcript_text, or structured segments.",
            )

        if payload.idempotency_key:
            existing = self._find_by_idempotency_key(payload.idempotency_key)
            if existing is not None:
                logger.info(
                    "Duplicate call ingestion prevented via idempotency_key",
                    extra={"call_id": existing.id, "status": existing.status},
                )
                return _to_detail(existing, duplicate=True)

        call_id = f"call_{uuid4().hex[:16]}"
        audio_path: str | None = None
        audio_sha256: str | None = None
        audio_size: int | None = None

        if audio_bytes is not None:
            ext = validate_audio_upload(
                filename=audio_filename,
                content_type=audio_content_type,
                payload=audio_bytes,
                max_size_bytes=self.max_audio_size_bytes,
            )
            audio_path, audio_sha256 = self.storage.save_audio(call_id, ext, audio_bytes)
            audio_size = len(audio_bytes)

        return self._persist_ingested_call(
            call_id=call_id,
            payload=payload,
            audio_path=audio_path,
            audio_filename=audio_filename if audio_bytes is not None else None,
            audio_content_type=audio_content_type if audio_bytes is not None else None,
            audio_size=audio_size,
            audio_sha256=audio_sha256,
        )

    def _persist_ingested_call(
        self,
        call_id: str,
        payload: CallCreateRequest,
        audio_path: str | None,
        audio_filename: str | None,
        audio_content_type: str | None,
        audio_size: int | None,
        audio_sha256: str | None,
    ) -> CallDetailOut:
        idempotency_key = payload.idempotency_key or f"auto-{uuid4()}"
        existing = self._find_by_idempotency_key(idempotency_key)
        if existing is not None:
            return _to_detail(existing, duplicate=True)

        has_audio = audio_path is not None
        segments_data: list[dict] = []
        if payload.segments:
            for idx, seg in enumerate(payload.segments):
                if seg.start_time is not None and seg.end_time is not None and seg.end_time < seg.start_time:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"Segment {idx} has end_time < start_time.",
                    )
                segments_data.append(
                    {
                        "segment_index": idx,
                        "speaker": seg.speaker,
                        "text": seg.text,
                        "start_time": seg.start_time,
                        "end_time": seg.end_time,
                        "confidence": seg.confidence,
                    }
                )
        elif payload.transcript_text:
            segments_data = parse_plain_transcript(payload.transcript_text)
            if not segments_data and not has_audio:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Submitted transcript_text contains no non-empty lines.",
                )

        if has_audio and segments_data:
            source_type = "hybrid"
            transcription_status = "NOT_REQUIRED"
        elif has_audio:
            source_type = "audio"
            transcription_status = "PENDING"
        else:
            source_type = "transcript"
            transcription_status = "NOT_REQUIRED"

        safe_filename = Path(audio_filename).name if audio_filename else None
        probed_duration = (
            payload.duration_seconds
            if payload.duration_seconds is not None
            else (probe_audio_duration_quick(Path(audio_path)) if audio_path else None)
        )
        call = Call(
            id=call_id,
            external_call_id=payload.external_call_id,
            idempotency_key=idempotency_key,
            source_type=source_type,
            status="INGESTED",
            audio_path=audio_path,
            audio_filename=safe_filename,
            audio_content_type=audio_content_type,
            audio_size_bytes=audio_size,
            audio_sha256=audio_sha256,
            agent_id=payload.agent_id,
            customer_ref=payload.customer_ref,
            channel=payload.channel,
            language=payload.language,
            duration_seconds=probed_duration,
            transcription_status=transcription_status,
            metadata_json=payload.metadata,
        )
        for seg_dict in segments_data:
            call.segments.append(TranscriptSegment(**seg_dict))

        self.db.add(call)
        try:
            self.db.flush()
            get_or_create_job_for_call(self.db, call)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            concurrent_existing = self._find_by_idempotency_key(idempotency_key)
            if concurrent_existing is not None:
                return _to_detail(concurrent_existing, duplicate=True)
            raise

        refreshed = self._find_by_idempotency_key(idempotency_key)
        assert refreshed is not None
        logger.info(
            "Call ingested successfully",
            extra={"call_id": refreshed.id, "status": refreshed.status},
        )
        return _to_detail(refreshed, duplicate=False)

    def get_call(self, call_id: str) -> CallDetailOut:
        """Retrieve a call with transcript segments and audit runs."""
        stmt = (
            select(Call)
            .options(
                selectinload(Call.segments),
                selectinload(Call.audit_runs),
                selectinload(Call.processing_jobs),
            )
            .where(Call.id == call_id)
        )
        call = self.db.execute(stmt).scalar_one_or_none()
        if call is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Call '{call_id}' not found.",
            )
        return _to_detail(call)

    def list_calls(
        self,
        limit: int = 50,
        offset: int = 0,
        status_filter: str | None = None,
        agent_id: str | None = None,
        source_type: str | None = None,
    ) -> CallListResponse:
        """List calls with optional filters and pagination."""
        filters = []
        if status_filter:
            filters.append(Call.status == status_filter)
        if agent_id:
            filters.append(Call.agent_id == agent_id)
        if source_type:
            filters.append(Call.source_type == source_type)

        total_stmt = select(func.count(Call.id)).where(*filters)
        total = int(self.db.execute(total_stmt).scalar_one())

        seg_counts_subq = (
            select(
                TranscriptSegment.call_id,
                func.count(TranscriptSegment.id).label("seg_count"),
            )
            .group_by(TranscriptSegment.call_id)
            .subquery()
        )
        rows_stmt = (
            select(Call, func.coalesce(seg_counts_subq.c.seg_count, 0))
            .outerjoin(seg_counts_subq, Call.id == seg_counts_subq.c.call_id)
            .where(*filters)
            .order_by(Call.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self.db.execute(rows_stmt).all()
        call_ids = [call.id for call, _ in rows]
        latest_jobs: dict[str, ProcessingJob] = {}
        if call_ids:
            job_rows = (
                self.db.execute(
                    select(ProcessingJob)
                    .where(ProcessingJob.call_id.in_(call_ids))
                    .order_by(ProcessingJob.created_at.desc())
                )
                .scalars()
                .all()
            )
            for j in job_rows:
                if j.call_id not in latest_jobs:
                    latest_jobs[j.call_id] = j
        items = [
            _to_summary(call, int(seg_count), latest_job=latest_jobs.get(call.id))
            for call, seg_count in rows
        ]
        return CallListResponse(items=items, total=total, limit=limit, offset=offset)
