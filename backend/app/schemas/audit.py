"""Audit execution, violation, invariant, escalation, policy, and metrics schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AuditTriggerRequest(BaseModel):
    """Request body for triggering an audit on an ingested call."""

    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)
    async_mode: bool = False


class ViolationOut(BaseModel):
    """Serialized safety or compliance violation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    audit_run_id: str
    call_id: str
    policy_code: str
    category: str
    severity: str
    explanation: str
    evidence_quote: str
    timestamp_seconds: float | None
    heuristic_confidence: float
    calibrated_confidence: float | None = None
    confidence_source: str = "heuristic"
    recommended_action: str
    source: str
    created_at: datetime


class FraudFindingOut(BaseModel):
    """Serialized evidence-backed fraud or social-engineering indicator."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    audit_run_id: str
    call_id: str
    category: str
    severity: str
    explanation: str
    evidence_quote: str
    speaker: str
    start_time: float | None
    end_time: float | None
    confidence: float
    confidence_source: str = "heuristic"
    detection_method: str = "deterministic"
    recommended_action: str
    related_policy_or_invariant: str
    verified_in_transcript: bool = True
    created_at: datetime


class InvariantResultOut(BaseModel):
    """Serialized deterministic invariant verification outcome."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    invariant_id: str
    name: str
    status: str
    critical: bool
    rationale: str
    policy_version: str
    evidence_refs_json: list[dict[str, Any]]


class EvidenceRecordOut(BaseModel):
    """Serialized traceable transcript evidence record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    segment_index: int | None
    quote: str
    start_time: float | None
    end_time: float | None
    evidence_hash: str
    verified_in_transcript: bool


class EscalationRecordOut(BaseModel):
    """Serialized mandatory escalation record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    audit_run_id: str
    call_id: str
    reason: str
    severity: str
    status: str
    triggered_by_invariants_json: list[str]
    created_at: datetime
    resolved_at: datetime | None


class AuditRunDetailOut(BaseModel):
    """Complete explainable audit report."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    call_id: str
    idempotency_key: str
    status: str
    worker_id: str | None
    policy_version: str
    model_version: str
    risk_score: float | None
    risk_level: str | None
    fraud_risk_score: float | None = None
    fraud_risk_level: str | None = None
    policy_violation_score: float | None = None
    compliance_outcome: str | None
    escalation_required: bool
    summary: str | None
    error_message: str | None
    attempt_count: int
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    duplicate: bool = False
    violations: list[ViolationOut] = Field(default_factory=list)
    fraud_findings: list[FraudFindingOut] = Field(default_factory=list)
    invariant_results: list[InvariantResultOut] = Field(default_factory=list)
    evidence_records: list[EvidenceRecordOut] = Field(default_factory=list)
    escalations: list[EscalationRecordOut] = Field(default_factory=list)


class AuditRunListResponse(BaseModel):
    """Paginated list of audit runs."""

    items: list[AuditRunDetailOut]
    total: int
    limit: int
    offset: int


class ViolationListResponse(BaseModel):
    """Paginated list of violations."""

    items: list[ViolationOut]
    total: int
    limit: int
    offset: int


class EscalationListResponse(BaseModel):
    """Paginated list of escalations."""

    items: list[EscalationRecordOut]
    total: int


class PolicyOut(BaseModel):
    """Serialized policy definition."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    policy_code: str
    version: str
    name: str
    category: str
    description: str
    severity_default: str
    weight: float
    is_active: bool
    rules_json: dict[str, Any]
    created_at: datetime


class PolicyCreateRequest(BaseModel):
    """Create or version a compliance policy."""

    policy_code: str = Field(..., min_length=3, max_length=32)
    version: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=3, max_length=200)
    category: str = Field(..., min_length=2, max_length=64)
    description: str = Field(..., min_length=5, max_length=2000)
    severity_default: str = Field(default="High")
    weight: float = Field(default=1.0, gt=0.0, le=10.0)
    is_active: bool = True
    rules_json: dict[str, Any] = Field(default_factory=dict)


class PolicyUpdateRequest(BaseModel):
    """Update active state of a policy version."""

    is_active: bool


class PolicyListResponse(BaseModel):
    """List of compliance policies."""

    items: list[PolicyOut]
    total: int


class WorkerHealthOut(BaseModel):
    """Live worker pool telemetry."""

    active_workers: int
    max_workers: int
    queue_backlog: int
    processed_count: int
    failed_count: int


class CallVolumePoint(BaseModel):
    """Time-bucketed call ingestion and audit volume."""

    bucket: str
    calls: int
    audited: int


class ViolationTrendPoint(BaseModel):
    """Aggregated violation count by category and severity."""

    category: str
    total: int
    critical: int
    high: int
    medium: int
    low: int


class TranscriptionSummaryOut(BaseModel):
    """Aggregated speech-to-text processing telemetry."""

    pending: int
    processing: int
    completed: int
    empty_audio: int
    failed: int
    not_required: int
    avg_latency_ms: float
    avg_real_time_factor: float
    whisper_model: str


class OverviewMetricsOut(BaseModel):
    """Real database-backed compliance and system health telemetry."""

    total_calls: int
    audited_calls: int
    processing_calls: int
    pending_audits: int
    completed_audits: int
    failed_audits: int
    requires_review_calls: int
    unknown_outcome_calls: int = 0
    compliance_rate: float
    compliance_rate_denominator: int = 0
    compliance_rate_definition: str = (
        "Percentage of evaluated calls whose latest completed audit outcome is PASS "
        "over (PASS + FAIL + REQUIRES_REVIEW + UNKNOWN)."
    )
    critical_violations: int
    total_violations: int
    open_escalations: int
    avg_risk_score: float
    risk_distribution: dict[str, int]
    fraud_risk_calls: int = 0
    fraud_risk_distribution: dict[str, int] = Field(default_factory=dict)
    avg_audit_latency_ms: float
    p50_audit_latency_ms: float = 0.0
    p95_audit_latency_ms: float = 0.0
    p99_audit_latency_ms: float = 0.0
    error_rate: float
    gemini_configured: bool
    gemini_model: str = ""
    worker_health: WorkerHealthOut
    call_volume_series: list[CallVolumePoint] = Field(default_factory=list)
    violation_trends: list[ViolationTrendPoint] = Field(default_factory=list)
    transcription_summary: TranscriptionSummaryOut | None = None
