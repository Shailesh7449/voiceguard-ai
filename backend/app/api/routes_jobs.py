"""Processing queue retrieval and safe job-retry API routes."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_ingestion_service
from app.audit.service import AuditService
from app.core.security import Principal, Role, require_roles
from app.database.models import ProcessingJob
from app.ingestion.service import CallIngestionService
from app.schemas.calls import CallDetailOut
from app.schemas.jobs import ProcessingJobListResponse, ProcessingJobOut
from app.workers.pool import AuditWorkerPool

router = APIRouter(prefix="/api/v1", tags=["jobs"])


@router.get("/jobs", response_model=ProcessingJobListResponse, summary="List audio & audit processing jobs")
def list_processing_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    stage: str | None = Query(default=None),
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobListResponse:
    """Return persistent audio processing jobs with real-time progress and ETA."""
    filters = [ProcessingJob.stage == stage] if stage else []
    total = int(db.execute(select(func.count(ProcessingJob.id)).where(*filters)).scalar_one())
    rows = (
        db.execute(
            select(ProcessingJob)
            .where(*filters)
            .order_by(ProcessingJob.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    active_count = int(
        db.execute(
            select(func.count(ProcessingJob.id)).where(
                ProcessingJob.stage.in_(["UPLOADED", "QUEUED", "TRANSCRIBING", "TRANSCRIBED", "AUDITING"])
            )
        ).scalar_one()
    )
    queued_count = int(
        db.execute(
            select(func.count(ProcessingJob.id)).where(ProcessingJob.stage == "QUEUED")
        ).scalar_one()
    )
    failed_count = int(
        db.execute(
            select(func.count(ProcessingJob.id)).where(ProcessingJob.stage == "FAILED")
        ).scalar_one()
    )
    return ProcessingJobListResponse(
        items=[ProcessingJobOut.model_validate(r) for r in rows],
        total=total,
        active_count=active_count,
        queued_count=queued_count,
        failed_count=failed_count,
    )


@router.get("/jobs/{job_id}", response_model=ProcessingJobOut, summary="Get processing job status")
def get_processing_job(
    job_id: str,
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobOut:
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Processing job '{job_id}' not found.",
        )
    return ProcessingJobOut.model_validate(job)


@router.post("/jobs/{job_id}/retry", response_model=ProcessingJobOut, summary="Retry a failed or interrupted job")
async def retry_processing_job(
    job_id: str,
    request: Request,
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST)),
    db: Session = Depends(get_db),
):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Processing job '{job_id}' not found.",
        )
    audit_service: AuditService = request.app.state.audit_service
    worker_pool: AuditWorkerPool = request.app.state.worker_pool
    run_out, should_exec = audit_service.prepare_retry_for_call(job.call_id)
    if should_exec:
        await worker_pool.enqueue(run_out.id)

    db.expire_all()
    refreshed = db.get(ProcessingJob, job_id)
    out = ProcessingJobOut.model_validate(refreshed or job)
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=out.model_dump(mode="json"))


@router.post("/calls/{call_id}/retry", response_model=CallDetailOut, summary="Retry failed transcription or audit for a call")
async def retry_call_processing(
    call_id: str,
    request: Request,
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST)),
    ingestion: CallIngestionService = Depends(get_ingestion_service),
):
    audit_service: AuditService = request.app.state.audit_service
    worker_pool: AuditWorkerPool = request.app.state.worker_pool
    run_out, should_exec = audit_service.prepare_retry_for_call(call_id)
    if should_exec:
        await worker_pool.enqueue(run_out.id)
    detail = ingestion.get_call(call_id)
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=detail.model_dump(mode="json"))
