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
    CallVolumePoint,
    EscalationListResponse,
    EscalationRecordOut,
    OverviewMetricsOut,
    PolicyCreateRequest,
    PolicyListResponse,
    PolicyOut,
    PolicyUpdateRequest,
    TranscriptionSummaryOut,
    ViolationListResponse,
    ViolationTrendPoint,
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


@router.patch(
    "/policies/{policy_id}",
    response_model=PolicyOut,
    summary="Activate or deactivate a compliance policy version",
)
def update_policy_status(
    policy_id: int,
    payload: PolicyUpdateRequest,
    _principal: Principal = Depends(require_roles(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> Policy:
    pol = db.get(Policy, policy_id)
    if pol is None:
        raise HTTPException(status_code=404, detail="Policy not found.")
    pol.is_active = payload.is_active
    db.commit()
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

    sorted_lat = sorted(latencies_ms)
    if sorted_lat:
        p50_idx = int(0.50 * (len(sorted_lat) - 1))
        p95_idx = int(0.95 * (len(sorted_lat) - 1))
        p50_latency_ms = round(sorted_lat[p50_idx], 2)
        p95_latency_ms = round(sorted_lat[p95_idx], 2)
    else:
        p50_latency_ms = 0.0
        p95_latency_ms = 0.0

    # Call volume time buckets (hourly UTC)
    all_calls_rows = db.execute(
        select(Call.created_at, Call.status).order_by(Call.created_at.asc())
    ).all()
    volume_map: dict[str, dict[str, int]] = {}
    for created_at, call_status in all_calls_rows:
        bucket = created_at.strftime("%Y-%m-%d %H:00") if created_at else "unknown"
        entry = volume_map.setdefault(bucket, {"calls": 0, "audited": 0})
        entry["calls"] += 1
        if call_status in ("AUDITED", "REQUIRES_REVIEW"):
            entry["audited"] += 1
    call_volume_series = [
        CallVolumePoint(bucket=b, calls=v["calls"], audited=v["audited"])
        for b, v in volume_map.items()
    ]

    # Violation breakdown by category & severity
    viol_rows = db.execute(select(Violation.category, Violation.severity)).all()
    trend_map: dict[str, dict[str, int]] = {}
    for cat, sev in viol_rows:
        entry = trend_map.setdefault(
            cat, {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0}
        )
        entry["total"] += 1
        sev_key = sev.lower()
        if sev_key in entry:
            entry[sev_key] += 1
    violation_trends = [
        ViolationTrendPoint(category=cat, **counts)
        for cat, counts in sorted(trend_map.items(), key=lambda kv: kv[1]["total"], reverse=True)
    ]

    # Transcription summary
    trans_rows = db.execute(
        select(
            Call.transcription_status,
            Call.transcription_latency_ms,
            Call.real_time_factor,
        )
    ).all()
    t_counts = {
        "PENDING": 0,
        "PROCESSING": 0,
        "COMPLETED": 0,
        "EMPTY_AUDIO": 0,
        "FAILED": 0,
        "NOT_REQUIRED": 0,
    }
    t_lats: list[float] = []
    t_rtfs: list[float] = []
    for t_status, t_lat, t_rtf in trans_rows:
        if t_status in t_counts:
            t_counts[t_status] += 1
        if t_lat is not None and t_lat > 0:
            t_lats.append(float(t_lat))
        if t_rtf is not None and t_rtf > 0:
            t_rtfs.append(float(t_rtf))

    transcription_summary = TranscriptionSummaryOut(
        pending=t_counts["PENDING"],
        processing=t_counts["PROCESSING"],
        completed=t_counts["COMPLETED"],
        empty_audio=t_counts["EMPTY_AUDIO"],
        failed=t_counts["FAILED"],
        not_required=t_counts["NOT_REQUIRED"],
        avg_latency_ms=round(sum(t_lats) / len(t_lats), 2) if t_lats else 0.0,
        avg_real_time_factor=round(sum(t_rtfs) / len(t_rtfs), 4) if t_rtfs else 0.0,
        whisper_model=f"faster-whisper:{settings.whisper_model_size}:{settings.whisper_device}:{settings.whisper_compute_type}",
    )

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
        p50_audit_latency_ms=p50_latency_ms,
        p95_audit_latency_ms=p95_latency_ms,
        error_rate=error_rate,
        gemini_configured=gemini_configured,
        gemini_model=settings.gemini_model,
        worker_health=worker_health,
        call_volume_series=call_volume_series,
        violation_trends=violation_trends,
        transcription_summary=transcription_summary,
    )
