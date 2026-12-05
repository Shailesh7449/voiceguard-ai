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


def _latest_completed_audit_ids_subquery():
    """Subquery selecting the single latest completed AuditRun ID per call."""
    # Order by completed_at/created_at descending using max id tie-breaker via correlated scalar or Python helper.
    return (
        select(AuditRun.id, AuditRun.call_id)
        .where(AuditRun.status == "COMPLETED")
        .order_by(AuditRun.completed_at.desc(), AuditRun.created_at.desc(), AuditRun.id.desc())
    )


@router.get("/violations", response_model=ViolationListResponse, summary="List violations")
def list_violations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    escalated: bool | None = Query(default=None),
    latest_only: bool = Query(default=True, description="Exclude superseded findings from re-audited runs"),
    _principal: Principal = Depends(
        require_roles(Role.ADMIN, Role.AUDITOR, Role.VIEWER)
    ),
    db: Session = Depends(get_db),
) -> ViolationListResponse:
    """Query violations with severity, category, search, escalation, and deduplication filters."""
    filters = []
    if latest_only:
        latest_by_call: dict[str, str] = {}
        for run_id, call_id in db.execute(_latest_completed_audit_ids_subquery()).all():
            if call_id not in latest_by_call:
                latest_by_call[call_id] = run_id
        if latest_by_call:
            filters.append(Violation.audit_run_id.in_(list(latest_by_call.values())))
        else:
            return ViolationListResponse(items=[], total=0, limit=limit, offset=offset)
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
    if rec.status != "RESOLVED":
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
    audited_calls = int(
        db.execute(
            select(func.count(Call.id)).where(Call.status.in_(["AUDITED", "COMPLETED"]))
        ).scalar_one()
    )
    processing_calls = int(
        db.execute(
            select(func.count(Call.id)).where(
                Call.status.in_(["PROCESSING", "TRANSCRIBING", "TRANSCRIBED", "AUDITING"])
            )
        ).scalar_one()
    )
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

    total_finished = completed_audits + failed_audits
    error_rate = round((failed_audits / total_finished) * 100.0, 2) if total_finished > 0 else 0.0

    # Both OPEN and ACKNOWLEDGED escalations remain unresolved until RESOLVED.
    open_escalations = int(
        db.execute(
            select(func.count(EscalationRecord.id)).where(
                EscalationRecord.status.in_(["OPEN", "ACKNOWLEDGED"])
            )
        ).scalar_one()
    )

    completed_runs = db.execute(
        select(
            AuditRun.id,
            AuditRun.call_id,
            AuditRun.risk_score,
            AuditRun.risk_level,
            AuditRun.fraud_risk_score,
            AuditRun.fraud_risk_level,
            AuditRun.compliance_outcome,
            AuditRun.started_at,
            AuditRun.completed_at,
        )
        .where(AuditRun.status == "COMPLETED")
        .order_by(AuditRun.completed_at.desc(), AuditRun.created_at.desc(), AuditRun.id.desc())
    ).all()

    latencies_ms: list[float] = []
    latest_by_call: dict[str, tuple[str, float | None, str | None, float | None, str | None, str | None]] = {}
    for (
        run_id,
        call_id,
        score,
        level,
        fraud_score,
        fraud_level,
        outcome,
        started_at,
        completed_at,
    ) in completed_runs:
        if started_at is not None and completed_at is not None:
            latencies_ms.append(max(0.0, (completed_at - started_at).total_seconds() * 1000.0))
        if call_id not in latest_by_call:
            latest_by_call[call_id] = (run_id, score, level, fraud_score, fraud_level, outcome)

    latest_run_ids = [item[0] for item in latest_by_call.values()]
    risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
    fraud_risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
    risk_scores: list[float] = []
    passed_calls = 0
    unknown_outcome_calls = 0
    compliance_denominator = 0
    fraud_risk_calls = 0

    for _, score, level, fraud_score, fraud_level, outcome in latest_by_call.values():
        if score is not None:
            risk_scores.append(float(score))
        if level in risk_dist:
            risk_dist[level] += 1
        if fraud_level in fraud_risk_dist:
            fraud_risk_dist[fraud_level] += 1
        if fraud_score is not None and float(fraud_score) >= 45.0:
            fraud_risk_calls += 1
        if outcome in ("PASS", "FAIL", "REQUIRES_REVIEW", "UNKNOWN"):
            compliance_denominator += 1
        if outcome == "PASS":
            passed_calls += 1
        elif outcome == "UNKNOWN":
            unknown_outcome_calls += 1

    compliance_rate = (
        round((passed_calls / compliance_denominator) * 100.0, 2)
        if compliance_denominator > 0
        else 0.0
    )

    if latest_run_ids:
        total_violations = int(
            db.execute(
                select(func.count(Violation.id)).where(Violation.audit_run_id.in_(latest_run_ids))
            ).scalar_one()
        )
        critical_violations = int(
            db.execute(
                select(func.count(Violation.id)).where(
                    Violation.audit_run_id.in_(latest_run_ids),
                    Violation.severity == "Critical",
                )
            ).scalar_one()
        )
        viol_rows = db.execute(
            select(Violation.category, Violation.severity).where(
                Violation.audit_run_id.in_(latest_run_ids)
            )
        ).all()
    else:
        total_violations = 0
        critical_violations = 0
        viol_rows = []

    avg_risk_score = round(sum(risk_scores) / len(risk_scores), 2) if risk_scores else 0.0
    avg_latency_ms = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0

    sorted_lat = sorted(latencies_ms)
    if sorted_lat:
        p50_idx = int(0.50 * (len(sorted_lat) - 1))
        p95_idx = int(0.95 * (len(sorted_lat) - 1))
        p99_idx = int(0.99 * (len(sorted_lat) - 1))
        p50_latency_ms = round(sorted_lat[p50_idx], 2)
        p95_latency_ms = round(sorted_lat[p95_idx], 2)
        p99_latency_ms = round(sorted_lat[p99_idx], 2)
    else:
        p50_latency_ms = 0.0
        p95_latency_ms = 0.0
        p99_latency_ms = 0.0

    # Call volume time buckets (hourly UTC)
    all_calls_rows = db.execute(
        select(Call.created_at, Call.status).order_by(Call.created_at.asc())
    ).all()
    volume_map: dict[str, dict[str, int]] = {}
    for created_at, call_status in all_calls_rows:
        bucket = created_at.strftime("%Y-%m-%d %H:00") if created_at else "unknown"
        entry = volume_map.setdefault(bucket, {"calls": 0, "audited": 0})
        entry["calls"] += 1
        if call_status in ("AUDITED", "COMPLETED", "REQUIRES_REVIEW"):
            entry["audited"] += 1
    call_volume_series = [
        CallVolumePoint(bucket=b, calls=v["calls"], audited=v["audited"])
        for b, v in volume_map.items()
    ]

    # Violation breakdown by category & severity (deduplicated across latest runs per call)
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
        unknown_outcome_calls=unknown_outcome_calls,
        compliance_rate=compliance_rate,
        compliance_rate_denominator=compliance_denominator,
        critical_violations=critical_violations,
        total_violations=total_violations,
        open_escalations=open_escalations,
        avg_risk_score=avg_risk_score,
        risk_distribution=risk_dist,
        fraud_risk_calls=fraud_risk_calls,
        fraud_risk_distribution=fraud_risk_dist,
        avg_audit_latency_ms=avg_latency_ms,
        p50_audit_latency_ms=p50_latency_ms,
        p95_audit_latency_ms=p95_latency_ms,
        p99_audit_latency_ms=p99_latency_ms,
        error_rate=error_rate,
        gemini_configured=gemini_configured,
        gemini_model=settings.gemini_model,
        worker_health=worker_health,
        call_volume_series=call_volume_series,
        violation_trends=violation_trends,
        transcription_summary=transcription_summary,
    )
