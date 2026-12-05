export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  database_status: string;
  active_policies_count: number;
  gemini_configured: boolean;
  open_access?: boolean;
  max_audio_file_size_bytes?: number;
  timestamp: string;
}

export interface TranscriptSegment {
  id: number;
  segment_index: number;
  speaker: string;
  text: string;
  start_time: number | null;
  end_time: number | null;
  confidence: number | null;
}

export interface AuditRunSummary {
  id: string;
  status: string;
  policy_version: string;
  model_version: string;
  risk_score: number | null;
  risk_level: string | null;
  fraud_risk_score?: number | null;
  fraud_risk_level?: string | null;
  policy_violation_score?: number | null;
  compliance_outcome: string | null;
  escalation_required: boolean;
  created_at: string;
  completed_at: string | null;
}

export interface ProcessingJob {
  id: string;
  call_id: string;
  audit_run_id: string | null;
  stage: "UPLOADED" | "QUEUED" | "TRANSCRIBING" | "TRANSCRIBED" | "AUDITING" | "COMPLETED" | "FAILED" | string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | string;
  worker_id: string | null;
  progress_pct: number;
  transcription_progress_pct: number;
  audit_progress_pct: number;
  audio_duration_seconds: number | null;
  processed_audio_seconds: number;
  segments_transcribed: number;
  estimated_rtf: number | null;
  estimated_total_seconds: number | null;
  estimated_remaining_seconds: number | null;
  estimated_completion_at: string | null;
  elapsed_seconds: number | null;
  attempt_count: number;
  max_attempts: number;
  error_stage: string | null;
  error_message: string | null;
  queued_at: string | null;
  started_at: string | null;
  transcription_started_at: string | null;
  transcription_completed_at: string | null;
  audit_started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProcessingJobListResponse {
  items: ProcessingJob[];
  total: number;
  active_count: number;
  queued_count: number;
  failed_count: number;
}

export interface CallSummary {
  id: string;
  external_call_id: string | null;
  idempotency_key: string;
  source_type: string;
  status: string;
  audio_filename: string | null;
  audio_content_type: string | null;
  audio_size_bytes: number | null;
  agent_id: string | null;
  customer_ref: string | null;
  channel: string;
  language: string;
  language_probability?: number | null;
  duration_seconds: number | null;
  transcription_status: string;
  transcription_error: string | null;
  transcription_attempts: number;
  transcription_model: string | null;
  transcription_latency_ms: number | null;
  real_time_factor: number | null;
  mean_transcription_confidence: number | null;
  low_quality_audio: boolean;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  segment_count: number;
  duplicate: boolean;
  processing_job?: ProcessingJob | null;
}

export interface CallDetail extends CallSummary {
  segments: TranscriptSegment[];
  audit_runs: AuditRunSummary[];
}

export interface CallListResponse {
  items: CallSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface Violation {
  id: string;
  audit_run_id: string;
  call_id: string;
  policy_code: string;
  category: string;
  severity: "Critical" | "High" | "Medium" | "Low" | string;
  explanation: string;
  evidence_quote: string;
  timestamp_seconds: number | null;
  heuristic_confidence: number;
  calibrated_confidence: number | null;
  confidence_source: string;
  recommended_action: string;
  source: string;
  created_at: string;
}

export interface ViolationListResponse {
  items: Violation[];
  total: number;
  limit: number;
  offset: number;
}

export interface FraudFinding {
  id: string;
  audit_run_id: string;
  call_id: string;
  category: string;
  severity: "Critical" | "High" | "Medium" | "Low" | string;
  explanation: string;
  evidence_quote: string;
  speaker: string;
  start_time: number | null;
  end_time: number | null;
  confidence: number;
  confidence_source: string;
  detection_method: string;
  recommended_action: string;
  related_policy_or_invariant: string;
  verified_in_transcript: boolean;
  created_at: string;
}

export interface InvariantResult {
  id: number;
  invariant_id: string;
  name: string;
  status: "PASS" | "FAIL" | "UNKNOWN" | "REQUIRES_REVIEW" | string;
  critical: boolean;
  rationale: string;
  policy_version: string;
  evidence_refs_json: Array<Record<string, unknown>>;
}

export interface EvidenceRecord {
  id: string;
  segment_index: number | null;
  quote: string;
  start_time: number | null;
  end_time: number | null;
  evidence_hash: string;
  verified_in_transcript: boolean;
}

export interface EscalationRecord {
  id: string;
  audit_run_id: string;
  call_id: string;
  reason: string;
  severity: string;
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED" | string;
  triggered_by_invariants_json: string[];
  created_at: string;
  resolved_at: string | null;
}

export interface EscalationListResponse {
  items: EscalationRecord[];
  total: number;
}

export interface AuditRunDetail {
  id: string;
  call_id: string;
  idempotency_key: string;
  status: string;
  worker_id: string | null;
  policy_version: string;
  model_version: string;
  risk_score: number | null;
  risk_level: string | null;
  fraud_risk_score?: number | null;
  fraud_risk_level?: string | null;
  policy_violation_score?: number | null;
  compliance_outcome: string | null;
  escalation_required: boolean;
  summary: string | null;
  error_message: string | null;
  attempt_count: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  duplicate: boolean;
  violations: Violation[];
  fraud_findings?: FraudFinding[];
  invariant_results: InvariantResult[];
  evidence_records: EvidenceRecord[];
  escalations: EscalationRecord[];
}

export interface AuditRunListResponse {
  items: AuditRunDetail[];
  total: number;
  limit: number;
  offset: number;
}

export interface Policy {
  id: number;
  policy_code: string;
  version: string;
  name: string;
  category: string;
  description: string;
  severity_default: string;
  weight: number;
  is_active: boolean;
  rules_json: Record<string, unknown>;
  created_at: string;
}

export interface PolicyListResponse {
  items: Policy[];
  total: number;
}

export interface PolicyCreatePayload {
  policy_code: string;
  version: string;
  name: string;
  category: string;
  description: string;
  severity_default: string;
  weight: number;
  is_active: boolean;
}

export interface WorkerHealth {
  active_workers: number;
  max_workers: number;
  queue_backlog: number;
  processed_count: number;
  failed_count: number;
}

export interface CallVolumePoint {
  bucket: string;
  calls: number;
  audited: number;
}

export interface ViolationTrendPoint {
  category: string;
  total: number;
  critical: number;
  high: number;
  medium: number;
  low: number;
}

export interface TranscriptionSummary {
  pending: number;
  processing: number;
  completed: number;
  empty_audio: number;
  failed: number;
  not_required: number;
  avg_latency_ms: number;
  avg_real_time_factor: number;
  whisper_model: string;
}

export interface OverviewMetrics {
  total_calls: number;
  audited_calls: number;
  processing_calls: number;
  pending_audits: number;
  completed_audits: number;
  failed_audits: number;
  requires_review_calls: number;
  unknown_outcome_calls?: number;
  compliance_rate: number;
  compliance_rate_denominator?: number;
  compliance_rate_definition?: string;
  critical_violations: number;
  total_violations: number;
  open_escalations: number;
  avg_risk_score: number;
  risk_distribution: Record<string, number>;
  fraud_risk_calls?: number;
  fraud_risk_distribution?: Record<string, number>;
  avg_audit_latency_ms: number;
  p50_audit_latency_ms: number;
  p95_audit_latency_ms: number;
  p99_audit_latency_ms: number;
  error_rate: number;
  gemini_configured: boolean;
  gemini_model: string;
  worker_health: WorkerHealth;
  call_volume_series: CallVolumePoint[];
  violation_trends: ViolationTrendPoint[];
  transcription_summary: TranscriptionSummary | null;
}

export type PageId =
  | "overview"
  | "monitoring"
  | "violations"
  | "inspector"
  | "policies"
  | "health";
