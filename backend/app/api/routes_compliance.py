"""Compliance endpoints: violations, escalations, policies, and real DB metrics."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db
from app.config import Settings
from app.core.security import Principal, Role, require_roles
from app.database.models import AuditRun, Call, EscalationRecord, Policy, Violation
from app.schemas.audit import (
    EscalationListResponse,
    EscalationRecordOut,
    OverviewMetricsOut,
    PolicyCreateRequest,
    PolicyListResponse,
    PolicyOut,
    ViolationListResponse,
)

router = APIRouter(prefix="/api/v1", tags=["compliance"])


@router.get("/violations", response_model=ViolationListResponse, summary="List violations")
def list_violations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    escalated: bool | None = Query(default=None),
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> ViolationListResponse:
    """Query violations with severity, category, search, and escalation filters."""
    filters = []
    if severity:
        filters.append(Violation.severity == severity)
    if category:
        filters.append(Violation.category == category)
    if search:
        like = f"%{search.strip()}%"
        filters.append(
            or_(
                Violation.explanation.ilike(like),
                Violation.evidence_quote.ilike(like),
                Violation.policy_code.ilike(like),
            )
        )
    if escalated is True:
        filters.append(
            Violation.audit_run_id.in_(
                select(AuditRun.id).where(AuditRun.escalation_required.is_(True))
            )
        )
    elif escalated is False:
        filters.append(
            Violation.audit_run_id.in_(
                select(AuditRun.id).where(AuditRun.escalation_required.is_(False))
            )
        )

    total = int(db.execute(select(func.count(Violation.id)).where(*filters)).scalar_one())
    items = (
        db.execute(
            select(Violation)
            .where(*filters)
            .order_by(Violation.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return ViolationListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/escalations", response_model=EscalationListResponse, summary="List escalations")
def list_escalations(
    status_filter: str | None = Query(default=None, alias="status"),
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> EscalationListResponse:
    filters = [EscalationRecord.status == status_filter] if status_filter else []
    items = (
        db.execute(
            select(EscalationRecord)
            .where(*filters)
            .order_by(EscalationRecord.created_at.desc())
        )
        .scalars()
        .all()
    )
    return EscalationListResponse(items=items, total=len(items))


@router.post(
    "/escalations/{escalation_id}/acknowledge",
    response_model=EscalationRecordOut,
    summary="Acknowledge an open escalation",
)
def acknowledge_escalation(
    escalation_id: str,
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
) -> EscalationRecord:
    rec = db.get(EscalationRecord, escalation_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Escalation not found.")
    if rec.status == "OPEN":
        rec.status = "ACKNOWLEDGED"
        db.commit()
        db.refresh(rec)
    return rec


@router.post(
    "/escalations/{escalation_id}/resolve",
    response_model=EscalationRecordOut,
    summary="Resolve an escalation",
)
def resolve_escalation(
    escalation_id: str,
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR)),
    db: Session = Depends(get_db),
) -> EscalationRecord:
    rec = db.get(EscalationRecord, escalation_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Escalation not found.")
    rec.status = "RESOLVED"
    rec.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(rec)
    return rec


@router.get("/policies", response_model=PolicyListResponse, summary="List compliance policies")
def list_policies(
    active_only: bool = Query(default=False),
    _principal: Principal = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> PolicyListResponse:
    stmt = select(Policy)
    if active_only:
        stmt = stmt.where(Policy.is_active.is_(True))
    items = db.execute(stmt.order_by(Policy.policy_code.asc(), Policy.version.desc())).scalars().all()
    return PolicyListResponse(items=items, total=len(items))


@router.post(
    "/policies",
    response_model=PolicyOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new versioned compliance policy",
)
def create_policy(
    payload: PolicyCreateRequest,
    _principal: Principal = Depends(require_roles(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> Policy:
    pol = Policy(
        policy_code=payload.policy_code,
        version=payload.version,
        name=payload.name,
        category=payload.category,
        description=payload.description,
        severity_default=payload.severity_default,
        weight=payload.weight,
        is_active=payload.is_active,
        rules_json=payload.rules_json,
    )
    db.add(pol)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Policy '{payload.policy_code}' version '{payload.version}' already exists.",
        ) from exc
    db.refresh(pol)
    return pol


@router.get("/metrics/overview", response_model=OverviewMetricsOut, summary="Dashboard and health metrics")
def get_overview_metrics(
    request: Request,
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> OverviewMetricsOut:
    """Compute real aggregates directly from database tables and live worker telemetry."""
    total_calls = int(db.execute(select(func.count(Call.id))).scalar_one())
    audited_calls = int(db.execute(select(func.count(Call.id)).where(Call.status == "AUDITED")).scalar_one())
    processing_calls = int(db.execute(select(func.count(Call.id)).where(Call.status == "PROCESSING")).scalar_one())
    requires_review_calls = int(
        db.execute(select(func.count(Call.id)).where(Call.status == "REQUIRES_REVIEW")).scalar_one()
    )

    pending_audits = int(
        db.execute(select(func.count(AuditRun.id)).where(AuditRun.status == "PENDING")).scalar_one()
    )
    completed_audits = int(
        db.execute(select(func.count(AuditRun.id)).where(AuditRun.status == "COMPLETED")).scalar_one()
    )
    failed_audits = int(
        db.execute(select(func.count(AuditRun.id)).where(AuditRun.status == "FAILED")).scalar_one()
    )
    passed_audits = int(
        db.execute(
            select(func.count(AuditRun.id)).where(
                AuditRun.status == "COMPLETED",
                AuditRun.compliance_outcome == "PASS",
            )
        ).scalar_one()
    )

    compliance_rate = round((passed_audits / completed_audits) * 100.0, 2) if completed_audits > 0 else 0.0
    total_finished = completed_audits + failed_audits
    error_rate = round((failed_audits / total_finished) * 100.0, 2) if total_finished > 0 else 0.0

    total_violations = int(db.execute(select(func.count(Violation.id))).scalar_one())
    critical_violations = int(
        db.execute(select(func.count(Violation.id)).where(Violation.severity == "Critical")).scalar_one()
    )
    open_escalations = int(
        db.execute(select(func.count(EscalationRecord.id)).where(EscalationRecord.status == "OPEN")).scalar_one()
    )

    completed_runs = db.execute(
        select(AuditRun.risk_score, AuditRun.risk_level, AuditRun.started_at, AuditRun.completed_at).where(
            AuditRun.status == "COMPLETED"
        )
    ).all()

    risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
    risk_scores: list[float] = []
    latencies_ms: list[float] = []
    for score, level, started_at, completed_at in completed_runs:
        if score is not None:
            risk_scores.append(float(score))
        if level in risk_dist:
            risk_dist[level] += 1
        if started_at is not None and completed_at is not None:
            latencies_ms.append(max(0.0, (completed_at - started_at).total_seconds() * 1000.0))

    avg_risk_score = round(sum(risk_scores) / len(risk_scores), 2) if risk_scores else 0.0
    avg_latency_ms = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0

    gemini_configured = bool(
        settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
    )
    worker_health = request.app.state.worker_pool.health()

    return OverviewMetricsOut(
        total_calls=total_calls,
        audited_calls=audited_calls,
        processing_calls=processing_calls,
        pending_audits=pending_audits,
        completed_audits=completed_audits,
        failed_audits=failed_audits,
        requires_review_calls=requires_review_calls,
        compliance_rate=compliance_rate,
        critical_violations=critical_violations,
        total_violations=total_violations,
        open_escalations=open_escalations,
        avg_risk_score=avg_risk_score,
        risk_distribution=risk_dist,
        avg_audit_latency_ms=avg_latency_ms,
        error_rate=error_rate,
        gemini_configured=gemini_configured,
        worker_health=worker_health,
    )
