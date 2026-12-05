"""Call ingestion and retrieval API routes."""

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from app.api.deps import get_db, get_ingestion_service
from app.core.security import Principal, Role, require_roles
from app.database.models import Call
from sqlalchemy.orm import Session
from app.ingestion.service import CallIngestionService
from app.schemas.calls import (
    CallCreateRequest,
    CallDetailOut,
    CallListResponse,
    TranscriptSegmentInput,
)

router = APIRouter(prefix="/api/v1/calls", tags=["calls"])


async def _parse_call_submission(
    request: Request,
    idempotency_key_header: str | None,
) -> tuple[CallCreateRequest, Any | None, str | None, str | None]:
    content_type = (request.headers.get("content-type") or "").lower()

    if "multipart/form-data" in content_type:
        form = await request.form()
        audio_upload: Any | None = None
        audio_filename: str | None = None
        audio_content_type: str | None = None

        file_field = form.get("file") or form.get("audio")
        if file_field is not None and hasattr(file_field, "read"):
            audio_upload = file_field
            audio_filename = getattr(file_field, "filename", None)
            audio_content_type = getattr(file_field, "content_type", None)

        raw_payload: dict[str, Any] = {}
        payload_json = form.get("payload")
        if isinstance(payload_json, str) and payload_json.strip():
            try:
                loaded = json.loads(payload_json)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid JSON in 'payload' form field: {exc.msg}",
                ) from exc
            if not isinstance(loaded, dict):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="'payload' form field must be a JSON object.",
                )
            raw_payload.update(loaded)

        for field_name in (
            "external_call_id",
            "idempotency_key",
            "agent_id",
            "customer_ref",
            "channel",
            "language",
            "transcript_text",
        ):
            val = form.get(field_name)
            if isinstance(val, str) and val != "":
                raw_payload[field_name] = val

        duration_val = form.get("duration_seconds")
        if isinstance(duration_val, str) and duration_val.strip() != "":
            try:
                raw_payload["duration_seconds"] = float(duration_val)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="duration_seconds must be numeric.",
                ) from exc

        metadata_str = form.get("metadata")
        if isinstance(metadata_str, str) and metadata_str.strip():
            try:
                meta = json.loads(metadata_str)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid JSON in 'metadata' form field: {exc.msg}",
                ) from exc
            if not isinstance(meta, dict):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="'metadata' form field must be a JSON object.",
                )
            raw_payload["metadata"] = meta

        segments_str = form.get("segments")
        if isinstance(segments_str, str) and segments_str.strip():
            try:
                segs = json.loads(segments_str)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid JSON in 'segments' form field: {exc.msg}",
                ) from exc
            raw_payload["segments"] = [TranscriptSegmentInput.model_validate(s) for s in segs]

        if not raw_payload.get("idempotency_key") and idempotency_key_header:
            raw_payload["idempotency_key"] = idempotency_key_header.strip()

        try:
            dto = CallCreateRequest.model_validate(raw_payload)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=exc.errors(),
            ) from exc

        return dto, audio_upload, audio_filename, audio_content_type

    # Default JSON submission
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Request body must be valid JSON or multipart/form-data.",
        ) from exc

    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="JSON body must be an object.",
        )

    if not body.get("idempotency_key") and idempotency_key_header:
        body["idempotency_key"] = idempotency_key_header.strip()

    try:
        dto = CallCreateRequest.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    return dto, None, None, None


@router.post(
    "",
    response_model=CallDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a voice call recording, transcript, or metadata",
)
async def create_call(
    request: Request,
    auto_process: bool = Query(default=False, description="Queue background Faster-Whisper + audit immediately"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.INGEST, Role.AUDITOR)),
    service: CallIngestionService = Depends(get_ingestion_service),
):
    """Ingest a call via JSON or multipart audio upload with idempotency protection."""
    dto, audio_upload, audio_filename, audio_content_type = await _parse_call_submission(
        request, idempotency_key
    )
    result = await service.ingest_call_stream(
        payload=dto,
        audio_upload=audio_upload,
        audio_filename=audio_filename,
        audio_content_type=audio_content_type,
    )
    if auto_process and not result.duplicate:
        run_out, should_exec = request.app.state.audit_service.create_or_get_audit_run(
            call_id=result.id
        )
        if should_exec:
            await request.app.state.worker_pool.enqueue(run_out.id)
        result = service.get_call(result.id)
    resp_status = status.HTTP_200_OK if result.duplicate else status.HTTP_201_CREATED
    return JSONResponse(status_code=resp_status, content=result.model_dump(mode="json"))


@router.get(
    "",
    response_model=CallListResponse,
    summary="List ingested calls",
)
def list_calls(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: str | None = Query(default=None, alias="status"),
    agent_id: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    service: CallIngestionService = Depends(get_ingestion_service),
) -> CallListResponse:
    """List paginated calls with optional filters."""
    return service.list_calls(
        limit=limit,
        offset=offset,
        status_filter=status_filter,
        agent_id=agent_id,
        source_type=source_type,
    )


@router.get(
    "/{call_id}",
    response_model=CallDetailOut,
    summary="Get call details, transcript segments, and audit summaries",
)
def get_call(
    call_id: str,
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    service: CallIngestionService = Depends(get_ingestion_service),
) -> CallDetailOut:
    """Fetch a single call by ID."""
    return service.get_call(call_id)


@router.get(
    "/{call_id}/audio",
    summary="Stream the stored audio recording for an ingested call",
)
def get_call_audio(
    call_id: str,
    request: Request,
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
):
    """Return the stored WAV/MP3 audio file for browser playback."""
    call = db.get(Call, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail=f"Call '{call_id}' not found.")
    if not call.audio_path:
        raise HTTPException(status_code=404, detail=f"Call '{call_id}' has no stored audio.")
    storage_root = request.app.state.audio_storage.base_dir.resolve()
    audio_file = Path(call.audio_path).resolve()
    if not audio_file.is_relative_to(storage_root):
        raise HTTPException(status_code=403, detail="Invalid audio storage path.")
    if not audio_file.exists():
        raise HTTPException(status_code=404, detail="Audio file missing from storage.")
    media_type = call.audio_content_type or ("audio/mpeg" if audio_file.suffix.lower() == ".mp3" else "audio/wav")
    return FileResponse(
        path=str(audio_file),
        media_type=media_type,
        filename=call.audio_filename or audio_file.name,
    )


@router.post(
    "/{call_id}/transcribe",
    response_model=CallDetailOut,
    summary="Transcribe an uploaded audio call using Faster-Whisper",
)
async def transcribe_call_audio(
    call_id: str,
    request: Request,
    force: bool = Query(default=False),
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST)),
) -> CallDetailOut:
    """Run or retry speech-to-text transcription on an ingested audio call."""
    speech_service = request.app.state.speech_service
    return await speech_service.transcribe_call(call_id=call_id, force=force)
