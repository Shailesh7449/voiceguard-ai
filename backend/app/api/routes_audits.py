"""Audit execution and retrieval API routes."""

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_db
from app.audit.service import AuditService, to_audit_detail
from app.core.security import Principal, Role, require_roles
from app.database.models import AuditRun
from app.schemas.audit import (
    AuditRunDetailOut,
    AuditRunListResponse,
    AuditTriggerRequest,
)
from app.workers.pool import AuditWorkerPool

router = APIRouter(prefix="/api/v1", tags=["audits"])


def get_audit_service(request: Request) -> AuditService:
    return request.app.state.audit_service


def get_worker_pool(request: Request) -> AuditWorkerPool:
    return request.app.state.worker_pool


@router.post(
    "/calls/{call_id}/audit",
    response_model=AuditRunDetailOut,
    summary="Trigger safety and invariant verification audit for a call",
)
async def trigger_call_audit(
    call_id: str,
    body: AuditTriggerRequest | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    audit_service: AuditService = Depends(get_audit_service),
    worker_pool: AuditWorkerPool = Depends(get_worker_pool),
):
    """Trigger idempotent call audit (synchronous or background queued)."""
    req = body or AuditTriggerRequest()
    resolved_key = req.idempotency_key or idempotency_key
    run_out, should_execute = audit_service.create_or_get_audit_run(
        call_id=call_id,
        idempotency_key=resolved_key,
    )

    if not should_execute:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=run_out.model_dump(mode="json"),
        )

    if req.async_mode:
        await worker_pool.enqueue(run_out.id)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=run_out.model_dump(mode="json"),
        )

    completed = await audit_service.execute_audit_run(run_out.id, worker_id="api-inline")
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=completed.model_dump(mode="json"),
    )


@router.get("/audits", response_model=AuditRunListResponse, summary="List audit runs")
def list_audits(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: str | None = Query(default=None, alias="status"),
    call_id: str | None = Query(default=None),
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> AuditRunListResponse:
    """List audit runs ordered by creation time descending."""
    filters = []
    if status_filter:
        filters.append(AuditRun.status == status_filter)
    if call_id:
        filters.append(AuditRun.call_id == call_id)

    total = int(db.execute(select(func.count(AuditRun.id)).where(*filters)).scalar_one())
    rows = (
        db.execute(
            select(AuditRun)
            .options(
                selectinload(AuditRun.violations),
                selectinload(AuditRun.fraud_findings),
                selectinload(AuditRun.invariant_results),
                selectinload(AuditRun.evidence_records),
                selectinload(AuditRun.escalations),
            )
            .where(*filters)
            .order_by(AuditRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return AuditRunListResponse(
        items=[to_audit_detail(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audits/{audit_run_id}", response_model=AuditRunDetailOut, summary="Get audit report")
def get_audit(
    audit_run_id: str,
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> AuditRunDetailOut:
    """Retrieve a complete explainable audit report."""
    run = db.execute(
        select(AuditRun)
        .options(
            selectinload(AuditRun.violations),
            selectinload(AuditRun.fraud_findings),
            selectinload(AuditRun.invariant_results),
            selectinload(AuditRun.evidence_records),
            selectinload(AuditRun.escalations),
        )
        .where(AuditRun.id == audit_run_id)
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"AuditRun '{audit_run_id}' not found.",
        )
    return to_audit_detail(run)
