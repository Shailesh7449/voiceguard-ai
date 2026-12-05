"""Read-only Recruiter Demo Mode routes serving isolated synthetic data."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.api.deps import get_app_settings
from app.config import Settings
from app.demo.service import DEMO_AUDIO_FILES, DemoCatalog, get_demo_catalog
from app.schemas.audit import (
    AuditRunDetailOut,
    AuditRunListResponse,
    EscalationListResponse,
    OverviewMetricsOut,
    PolicyListResponse,
    ViolationListResponse,
)
from app.schemas.calls import CallDetailOut, CallListResponse
from app.schemas.health import HealthResponse
from app.schemas.jobs import ProcessingJobListResponse, ProcessingJobOut

router = APIRouter(prefix="/api/v1/demo", tags=["demo-readonly"])


@router.get("/health", response_model=HealthResponse, summary="Read-only demo health telemetry")
def demo_health(
    settings: Settings = Depends(get_app_settings),
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> HealthResponse:
    return catalog.get_health(settings)


@router.get("/metrics/overview", response_model=OverviewMetricsOut, summary="Read-only demo overview metrics")
def demo_overview_metrics(
    settings: Settings = Depends(get_app_settings),
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> OverviewMetricsOut:
    return catalog.get_overview_metrics(settings)


@router.get("/calls", response_model=CallListResponse, summary="List synthetic demo calls")
def demo_list_calls(
    status_filter: str | None = Query(default=None, alias="status"),
    source_type: str | None = Query(default=None),
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> CallListResponse:
    return catalog.list_calls(status_filter=status_filter, source_type=source_type)


@router.get("/calls/{call_id}", response_model=CallDetailOut, summary="Get synthetic demo call details")
def demo_get_call(
    call_id: str,
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> CallDetailOut:
    return catalog.get_call(call_id)


@router.get("/calls/{call_id}/audio", summary="Stream synthetic demo TTS sample audio")
def demo_get_call_audio(call_id: str):
    entry = DEMO_AUDIO_FILES.get(call_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo audio recording not found.",
        )
    audio_path, filename, media_type = entry
    if not audio_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Synthetic demo audio asset missing on disk.",
        )
    return FileResponse(path=str(audio_path), media_type=media_type, filename=filename)


@router.get("/audits", response_model=AuditRunListResponse, summary="List synthetic demo audits")
def demo_list_audits(
    limit: int = Query(default=50, ge=1, le=200),
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> AuditRunListResponse:
    items = catalog.audits[:limit]
    return AuditRunListResponse(items=items, total=len(catalog.audits), limit=limit, offset=0)


@router.get("/audits/{audit_run_id}", response_model=AuditRunDetailOut, summary="Get synthetic demo audit report")
def demo_get_audit(
    audit_run_id: str,
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> AuditRunDetailOut:
    return catalog.get_audit(audit_run_id)


@router.get("/violations", response_model=ViolationListResponse, summary="Filter synthetic demo violations")
def demo_list_violations(
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    escalated: bool | None = Query(default=None),
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> ViolationListResponse:
    return catalog.list_violations(
        severity=severity,
        category=category,
        search=search,
        escalated=escalated,
    )


@router.get("/escalations", response_model=EscalationListResponse, summary="List synthetic demo escalations")
def demo_list_escalations(
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> EscalationListResponse:
    return EscalationListResponse(items=catalog.escalations, total=len(catalog.escalations))


@router.get("/policies", response_model=PolicyListResponse, summary="List synthetic demo policies")
def demo_list_policies(
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> PolicyListResponse:
    return PolicyListResponse(items=catalog.policies, total=len(catalog.policies))


@router.get("/jobs", response_model=ProcessingJobListResponse, summary="List synthetic demo processing jobs")
def demo_list_jobs(
    catalog: DemoCatalog = Depends(get_demo_catalog),
) -> ProcessingJobListResponse:
    demo_jobs = [
        ProcessingJobOut(
            id=f"demo_job_{c.id}",
            call_id=c.id,
            audit_run_id=None,
            stage="COMPLETED",
            status="COMPLETED",
            worker_id="demo-worker",
            progress_pct=100.0,
            transcription_progress_pct=100.0 if c.source_type == "audio" else 0.0,
            audit_progress_pct=100.0,
            audio_duration_seconds=c.duration_seconds,
            processed_audio_seconds=c.duration_seconds or 0.0,
            segments_transcribed=c.segment_count,
            estimated_rtf=c.real_time_factor,
            estimated_total_seconds=None,
            estimated_remaining_seconds=0.0,
            estimated_completion_at=c.updated_at,
            attempt_count=1,
            max_attempts=3,
            queued_at=c.created_at,
            started_at=c.created_at,
            completed_at=c.updated_at,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in catalog.calls
    ]
    return ProcessingJobListResponse(
        items=demo_jobs,
        total=len(demo_jobs),
        active_count=0,
        queued_count=0,
        failed_count=0,
    )
