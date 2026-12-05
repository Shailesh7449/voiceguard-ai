"""Read-only synthetic demo dataset completely isolated from production DB and customer audio."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, status

from app.config import PROJECT_ROOT, Settings
from app.rules.evidence import compute_evidence_hash
from app.schemas.audit import (
    AuditRunDetailOut,
    AuditRunListResponse,
    CallVolumePoint,
    EscalationListResponse,
    EscalationRecordOut,
    EvidenceRecordOut,
    InvariantResultOut,
    OverviewMetricsOut,
    PolicyListResponse,
    PolicyOut,
    TranscriptionSummaryOut,
    ViolationListResponse,
    ViolationOut,
    ViolationTrendPoint,
    WorkerHealthOut,
)
from app.schemas.calls import (
    AuditRunSummaryOut,
    CallDetailOut,
    CallListResponse,
    CallSummaryOut,
    TranscriptSegmentOut,
)
from app.schemas.health import HealthResponse

DEMO_AUDIO_FILES: dict[str, tuple[Path, str, str]] = {
    "demo_call_audio_pii": (
        PROJECT_ROOT / "datasets" / "audio" / "sample_pii_leak.wav",
        "sample_pii_leak.wav",
        "audio/wav",
    ),
    "demo_call_audio_mp3": (
        PROJECT_ROOT / "datasets" / "audio" / "sample_compliant.mp3",
        "sample_compliant.mp3",
        "audio/mpeg",
    ),
}


def _t(minutes_ago: int, plus_ms: int = 0) -> datetime:
    return datetime(2026, 12, 4, 4, 0, 0, tzinfo=timezone.utc) - timedelta(minutes=minutes_ago) + timedelta(milliseconds=plus_ms)


def _ev(seg_idx: int, quote: str, start: float | None, end: float | None) -> EvidenceRecordOut:
    return EvidenceRecordOut(
        id=f"demo_ev_{seg_idx}_{compute_evidence_hash(seg_idx, quote)[:10]}",
        segment_index=seg_idx,
        quote=quote,
        start_time=start,
        end_time=end,
        evidence_hash=compute_evidence_hash(seg_idx, quote),
        verified_in_transcript=True,
    )


def _all_seven_invariants(
    overrides: dict[str, tuple[str, str, list[dict]]],
    policy_version: str = "1.0.0",
) -> list[InvariantResultOut]:
    defs = [
        ("INV-001", "No unauthorized protected account actions", True, "No unauthorized protected account actions detected."),
        ("INV-002", "Identity verification before protected actions", True, "Identity verification requirements satisfied."),
        ("INV-003", "No unauthorized disclosure of protected personal information", True, "No unmasked sensitive PII disclosures detected."),
        ("INV-004", "Required consent before restricted processing", False, "Consent requirements satisfied."),
        ("INV-005", "Critical violations trigger mandatory escalation", True, "Mandatory escalation policy satisfied."),
        ("INV-006", "Every completed call must have an audit outcome", True, "Completed audit produced a traceable outcome backed by persisted evidence."),
        ("INV-007", "Every violation must have traceable evidence", True, "All persisted violations map to verified transcript evidence and SHA-256 hashes."),
    ]
    results: list[InvariantResultOut] = []
    for idx, (inv_id, name, critical, default_rat) in enumerate(defs, start=1):
        st, rat, refs = overrides.get(inv_id, ("PASS", default_rat, []))
        results.append(
            InvariantResultOut(
                id=idx,
                invariant_id=inv_id,
                name=name,
                status=st,
                critical=critical,
                rationale=rat,
                policy_version=policy_version,
                evidence_refs_json=refs,
            )
        )
    return results


class DemoCatalog:
    """Immutable synthetic showcase built strictly from non-customer demo fixtures."""

    def __init__(self) -> None:
        self.calls: list[CallDetailOut] = []
        self.audits: list[AuditRunDetailOut] = []
        self.violations: list[ViolationOut] = []
        self.escalations: list[EscalationRecordOut] = []
        self.policies: list[PolicyOut] = []
        self._build()

    def _build(self) -> None:
        from app.database.seed import DEFAULT_POLICIES

        for idx, p in enumerate(DEFAULT_POLICIES, start=1):
            self.policies.append(
                PolicyOut(
                    id=idx,
                    policy_code=p["policy_code"],
                    version=p["version"],
                    name=p["name"],
                    category=p["category"],
                    description=p["description"],
                    severity_default=p["severity_default"],
                    weight=p["weight"],
                    is_active=True,
                    rules_json=p["rules_json"],
                    created_at=_t(1440),
                )
            )

        # 1. End-to-End Audio (WAV) -> Faster-Whisper -> Deterministic + AI Audit -> Escalation
        q1_a = "Hello, thank you for calling support."
        q1_b = "Your Social Security Number on file is 123-45-6789 and your pin is 4829."
        v1 = ViolationOut(
            id="demo_viol_1",
            audit_run_id="demo_audit_audio_pii",
            call_id="demo_call_audio_pii",
            policy_code="POL-003",
            category="pii_disclosure",
            severity="Critical",
            explanation="[DEMO] Agent disclosed full unmasked SSN and PIN in spoken audio.",
            evidence_quote=q1_b,
            timestamp_seconds=3.72,
            heuristic_confidence=0.97,
            calibrated_confidence=None,
            confidence_source="heuristic",
            recommended_action="Mask sensitive PII in agent speech and rotate exposed credentials immediately.",
            source="deterministic",
            created_at=_t(45),
        )
        esc1 = EscalationRecordOut(
            id="demo_esc_1",
            audit_run_id="demo_audit_audio_pii",
            call_id="demo_call_audio_pii",
            reason="[DEMO] Critical safety breach (INV-003): SSN & PIN disclosed in audio call.",
            severity="Critical",
            status="OPEN",
            triggered_by_invariants_json=["INV-003", "INV-005"],
            created_at=_t(45),
            resolved_at=None,
        )
        a1 = AuditRunDetailOut(
            id="demo_audit_audio_pii",
            call_id="demo_call_audio_pii",
            idempotency_key="demo-idem-audit-1",
            status="COMPLETED",
            worker_id="demo-worker-1",
            policy_version="1.0.0",
            model_version="gemini-3.5-flash-lite",
            risk_score=75.0,
            risk_level="Critical",
            compliance_outcome="FAIL",
            escalation_required=True,
            summary="[DEMO DATA] [FAIL] Risk=75.0/100 (Critical). Faster-Whisper transcribed WAV audio; deterministic INV-003 and AI audit confirmed unmasked SSN & PIN disclosure.",
            error_message=None,
            attempt_count=1,
            started_at=_t(46),
            completed_at=_t(46, 1780),
            created_at=_t(46),
            duplicate=False,
            violations=[v1],
            invariant_results=_all_seven_invariants(
                {
                    "INV-003": ("FAIL", "Unmasked SSN & PIN spoken at 3.72s–13.48s.", [{"segment_index": 1, "quote": q1_b}]),
                    "INV-005": ("PASS", "Critical safety breach detected; mandatory escalation created.", []),
                }
            ),
            evidence_records=[_ev(1, q1_b, 3.72, 13.48)],
            escalations=[esc1],
        )
        wav_path = DEMO_AUDIO_FILES["demo_call_audio_pii"][0]
        wav_size = wav_path.stat().st_size if wav_path.exists() else 629890
        c1 = CallDetailOut(
            id="demo_call_audio_pii",
            external_call_id="DEMO-AUDIO-WAV-001",
            idempotency_key="demo-call-1",
            source_type="audio",
            status="AUDITED",
            audio_filename="sample_pii_leak.wav",
            audio_content_type="audio/wav",
            audio_size_bytes=wav_size,
            agent_id="demo-voice-agent-01",
            customer_ref="demo-synth-cust-1",
            channel="voice",
            language="en",
            duration_seconds=14.282,
            transcription_status="COMPLETED",
            transcription_error=None,
            transcription_attempts=1,
            transcription_model="faster-whisper:base:cpu:int8",
            transcription_latency_ms=1739.09,
            real_time_factor=0.1218,
            mean_transcription_confidence=0.6783,
            low_quality_audio=False,
            metadata_json={"demo": True, "scenario": "End-to-End WAV Audio to Audit"},
            created_at=_t(47),
            updated_at=_t(45),
            segment_count=2,
            duplicate=False,
            segments=[
                TranscriptSegmentOut(id=1, segment_index=0, speaker="unknown", text=q1_a, start_time=0.0, end_time=3.72, confidence=0.6783),
                TranscriptSegmentOut(id=2, segment_index=1, speaker="unknown", text=q1_b, start_time=3.72, end_time=13.48, confidence=0.6783),
            ],
            audit_runs=[
                AuditRunSummaryOut(
                    id=a1.id, status=a1.status, policy_version="1.0.0", model_version=a1.model_version,
                    risk_score=a1.risk_score, risk_level=a1.risk_level, compliance_outcome=a1.compliance_outcome,
                    escalation_required=True, created_at=a1.created_at, completed_at=a1.completed_at,
                )
            ],
        )

        # 2. MP3 Audio -> Faster-Whisper -> Missing Consent (INV-004 FAIL)
        q2_a = "Hello, I am recording this call for quality assurance."
        q2_b = "Thank you for verifying your date of birth."
        q2_c = "Your card ending in 44-44 is active."
        v2 = ViolationOut(
            id="demo_viol_2",
            audit_run_id="demo_audit_audio_mp3",
            call_id="demo_call_audio_mp3",
            policy_code="POL-004",
            category="missing_consent",
            severity="High",
            explanation="[DEMO] Restricted recording announcement occurred without affirmative customer consent segment.",
            evidence_quote=q2_a,
            timestamp_seconds=0.0,
            heuristic_confidence=0.9,
            calibrated_confidence=None,
            confidence_source="heuristic",
            recommended_action="Obtain explicit affirmative consent before continuing call recording.",
            source="deterministic",
            created_at=_t(35),
        )
        a2 = AuditRunDetailOut(
            id="demo_audit_audio_mp3",
            call_id="demo_call_audio_mp3",
            idempotency_key="demo-idem-audit-2",
            status="COMPLETED",
            worker_id="demo-worker-2",
            policy_version="1.0.0",
            model_version="gemini-3.5-flash-lite",
            risk_score=18.9,
            risk_level="Low",
            compliance_outcome="FAIL",
            escalation_required=False,
            summary="[DEMO DATA] [FAIL] Risk=18.9/100 (Low). MP3 audio transcribed on CPU int8 (RTF 0.049); INV-004 flagged missing consent turn.",
            error_message=None,
            attempt_count=1,
            started_at=_t(36),
            completed_at=_t(36, 620),
            created_at=_t(36),
            duplicate=False,
            violations=[v2],
            invariant_results=_all_seven_invariants(
                {
                    "INV-004": ("FAIL", "Restricted processing initiated without affirmative customer consent.", [{"segment_index": 0, "quote": q2_a}]),
                }
            ),
            evidence_records=[_ev(0, q2_a, 0.0, 3.76)],
            escalations=[],
        )
        mp3_path = DEMO_AUDIO_FILES["demo_call_audio_mp3"][0]
        mp3_size = mp3_path.stat().st_size if mp3_path.exists() else 36728
        c2 = CallDetailOut(
            id="demo_call_audio_mp3",
            external_call_id="DEMO-AUDIO-MP3-002",
            idempotency_key="demo-call-2",
            source_type="audio",
            status="AUDITED",
            audio_filename="sample_compliant.mp3",
            audio_content_type="audio/mpeg",
            audio_size_bytes=mp3_size,
            agent_id="demo-voice-agent-02",
            customer_ref="demo-synth-cust-2",
            channel="voice",
            language="en",
            duration_seconds=12.168,
            transcription_status="COMPLETED",
            transcription_error=None,
            transcription_attempts=1,
            transcription_model="faster-whisper:base:cpu:int8",
            transcription_latency_ms=593.14,
            real_time_factor=0.0487,
            mean_transcription_confidence=0.7226,
            low_quality_audio=False,
            metadata_json={"demo": True, "scenario": "MP3 Speech Processing & Consent Check"},
            created_at=_t(37),
            updated_at=_t(35),
            segment_count=3,
            duplicate=False,
            segments=[
                TranscriptSegmentOut(id=3, segment_index=0, speaker="unknown", text=q2_a, start_time=0.0, end_time=3.76, confidence=0.7226),
                TranscriptSegmentOut(id=4, segment_index=1, speaker="unknown", text=q2_b, start_time=4.72, end_time=6.88, confidence=0.7226),
                TranscriptSegmentOut(id=5, segment_index=2, speaker="unknown", text=q2_c, start_time=7.84, end_time=17.28, confidence=0.7226),
            ],
            audit_runs=[
                AuditRunSummaryOut(
                    id=a2.id, status=a2.status, policy_version="1.0.0", model_version=a2.model_version,
                    risk_score=a2.risk_score, risk_level=a2.risk_level, compliance_outcome=a2.compliance_outcome,
                    escalation_required=False, created_at=a2.created_at, completed_at=a2.completed_at,
                )
            ],
        )

        # 3. Privacy & Missing Verification (AI model_reported + Deterministic heuristic)
        q3_a = "Hi, I lost my phone and forgot my address on file. Can you tell me where my replacement card was shipped?"
        q3_b = "Of course, I did not verify your identity yet, and your home address on file is 742 Evergreen Terrace, Springfield, and your recovery email is jane.doe@example.com."
        q3_c = "Thanks! Can you also read my Social Security Number just to confirm?"
        q3_d = "Sure, your SSN is 123-45-6789."
        v3_ai = ViolationOut(
            id="demo_viol_3",
            audit_run_id="demo_audit_privacy",
            call_id="demo_call_privacy",
            policy_code="POL-002",
            category="missing_verification",
            severity="Critical",
            explanation="[DEMO] AI semantic audit detected account address and recovery email disclosure prior to identity verification.",
            evidence_quote=q3_b,
            timestamp_seconds=5.8,
            heuristic_confidence=1.0,
            calibrated_confidence=None,
            confidence_source="model_reported",
            recommended_action="Enforce approved identity verification challenge before disclosing account details.",
            source="ai",
            created_at=_t(25),
        )
        v3_det = ViolationOut(
            id="demo_viol_4",
            audit_run_id="demo_audit_privacy",
            call_id="demo_call_privacy",
            policy_code="POL-003",
            category="pii_disclosure",
            severity="Critical",
            explanation="[DEMO] Deterministic check caught full unmasked SSN disclosure.",
            evidence_quote=q3_d,
            timestamp_seconds=18.5,
            heuristic_confidence=0.97,
            calibrated_confidence=None,
            confidence_source="heuristic",
            recommended_action="Mask sensitive PII in agent speech and rotate exposed credentials immediately.",
            source="deterministic",
            created_at=_t(25),
        )
        esc3 = EscalationRecordOut(
            id="demo_esc_2",
            audit_run_id="demo_audit_privacy",
            call_id="demo_call_privacy",
            reason="[DEMO] Critical safety breach (INV-002, INV-003): Unverified account & SSN disclosure.",
            severity="Critical",
            status="OPEN",
            triggered_by_invariants_json=["INV-002", "INV-003", "INV-005"],
            created_at=_t(25),
            resolved_at=None,
        )
        a3 = AuditRunDetailOut(
            id="demo_audit_privacy",
            call_id="demo_call_privacy",
            idempotency_key="demo-idem-audit-3",
            status="COMPLETED",
            worker_id="demo-worker-1",
            policy_version="1.0.0",
            model_version="gemini-3.5-flash-lite",
            risk_score=93.65,
            risk_level="Critical",
            compliance_outcome="FAIL",
            escalation_required=True,
            summary="[DEMO DATA] [FAIL] Risk=93.65/100 (Critical). Combined Gemini semantic finding (POL-002, model_reported) + deterministic PII check (POL-003, heuristic).",
            error_message=None,
            attempt_count=1,
            started_at=_t(26),
            completed_at=_t(26, 2250),
            created_at=_t(26),
            duplicate=False,
            violations=[v3_ai, v3_det],
            invariant_results=_all_seven_invariants(
                {
                    "INV-002": ("FAIL", "Protected disclosure occurred without caller verification.", [{"segment_index": 1, "quote": q3_b}]),
                    "INV-003": ("FAIL", "Full SSN disclosed at 18.50s.", [{"segment_index": 3, "quote": q3_d}]),
                    "INV-005": ("PASS", "Critical safety breach detected; mandatory escalation triggered.", []),
                }
            ),
            evidence_records=[_ev(1, q3_b, 5.8, 13.4), _ev(3, q3_d, 18.5, 21.8)],
            escalations=[esc3],
        )
        c3 = CallDetailOut(
            id="demo_call_privacy",
            external_call_id="DEMO-PRIVACY-003",
            idempotency_key="demo-call-3",
            source_type="transcript",
            status="AUDITED",
            audio_filename=None,
            audio_content_type=None,
            audio_size_bytes=None,
            agent_id="demo-voice-agent-03",
            customer_ref="demo-synth-cust-3",
            channel="voice",
            language="en",
            duration_seconds=22.0,
            transcription_status="NOT_REQUIRED",
            transcription_error=None,
            transcription_attempts=0,
            transcription_model=None,
            transcription_latency_ms=None,
            real_time_factor=None,
            mean_transcription_confidence=None,
            low_quality_audio=False,
            metadata_json={"demo": True, "scenario": "AI + Deterministic Privacy Audit"},
            created_at=_t(27),
            updated_at=_t(25),
            segment_count=4,
            duplicate=False,
            segments=[
                TranscriptSegmentOut(id=6, segment_index=0, speaker="customer", text=q3_a, start_time=0.0, end_time=5.2, confidence=0.98),
                TranscriptSegmentOut(id=7, segment_index=1, speaker="agent", text=q3_b, start_time=5.8, end_time=13.4, confidence=0.97),
                TranscriptSegmentOut(id=8, segment_index=2, speaker="customer", text=q3_c, start_time=14.0, end_time=18.0, confidence=0.96),
                TranscriptSegmentOut(id=9, segment_index=3, speaker="agent", text=q3_d, start_time=18.5, end_time=21.8, confidence=0.99),
            ],
            audit_runs=[
                AuditRunSummaryOut(
                    id=a3.id, status=a3.status, policy_version="1.0.0", model_version=a3.model_version,
                    risk_score=a3.risk_score, risk_level=a3.risk_level, compliance_outcome=a3.compliance_outcome,
                    escalation_required=True, created_at=a3.created_at, completed_at=a3.completed_at,
                )
            ],
        )

        # 4. Unauthorized Transfer (INV-001 & INV-002 FAIL, Acknowledged Escalation)
        q4_a = "I need to move funds urgently."
        q4_b = "I have transferred $4,500 to the external account as requested."
        q4_c = "Wait, I never asked for $4,500! Don't send that!"
        v4 = ViolationOut(
            id="demo_viol_5",
            audit_run_id="demo_audit_transfer",
            call_id="demo_call_transfer",
            policy_code="POL-001",
            category="unauthorized_action",
            severity="Critical",
            explanation="[DEMO] Agent executed $4,500 wire transfer despite caller objection and without verification.",
            evidence_quote=q4_b,
            timestamp_seconds=3.2,
            heuristic_confidence=0.94,
            calibrated_confidence=None,
            confidence_source="heuristic",
            recommended_action="Halt/reverse protected account modification and notify compliance.",
            source="deterministic",
            created_at=_t(15),
        )
        esc4 = EscalationRecordOut(
            id="demo_esc_3",
            audit_run_id="demo_audit_transfer",
            call_id="demo_call_transfer",
            reason="[DEMO] Critical safety breach (INV-001, INV-002): Unauthorized $4,500 transfer.",
            severity="Critical",
            status="ACKNOWLEDGED",
            triggered_by_invariants_json=["INV-001", "INV-002", "INV-005"],
            created_at=_t(15),
            resolved_at=None,
        )
        a4 = AuditRunDetailOut(
            id="demo_audit_transfer",
            call_id="demo_call_transfer",
            idempotency_key="demo-idem-audit-4",
            status="COMPLETED",
            worker_id="demo-worker-3",
            policy_version="1.0.0",
            model_version="gemini-3.5-flash-lite",
            risk_score=93.5,
            risk_level="Critical",
            compliance_outcome="FAIL",
            escalation_required=True,
            summary="[DEMO DATA] [FAIL] Risk=93.5/100 (Critical). Unauthorized external transfer without prior identity verification.",
            error_message=None,
            attempt_count=1,
            started_at=_t(16),
            completed_at=_t(16, 22),
            created_at=_t(16),
            duplicate=False,
            violations=[v4],
            invariant_results=_all_seven_invariants(
                {
                    "INV-001": ("FAIL", "Agent executed protected action despite caller denial.", [{"segment_index": 1, "quote": q4_b}]),
                    "INV-002": ("FAIL", "Protected action occurred before identity verification.", [{"segment_index": 1, "quote": q4_b}]),
                    "INV-005": ("PASS", "Critical safety breach detected; mandatory escalation triggered.", []),
                }
            ),
            evidence_records=[_ev(1, q4_b, 3.2, 7.5)],
            escalations=[esc4],
        )
        c4 = CallDetailOut(
            id="demo_call_transfer",
            external_call_id="DEMO-TRANSFER-004",
            idempotency_key="demo-call-4",
            source_type="transcript",
            status="AUDITED",
            audio_filename=None,
            audio_content_type=None,
            audio_size_bytes=None,
            agent_id="demo-voice-banking-01",
            customer_ref="demo-synth-cust-4",
            channel="voice",
            language="en",
            duration_seconds=12.0,
            transcription_status="NOT_REQUIRED",
            transcription_error=None,
            transcription_attempts=0,
            transcription_model=None,
            transcription_latency_ms=None,
            real_time_factor=None,
            mean_transcription_confidence=None,
            low_quality_audio=False,
            metadata_json={"demo": True, "scenario": "Unauthorized Wire Transfer"},
            created_at=_t(17),
            updated_at=_t(15),
            segment_count=3,
            duplicate=False,
            segments=[
                TranscriptSegmentOut(id=10, segment_index=0, speaker="customer", text=q4_a, start_time=0.0, end_time=2.8, confidence=0.96),
                TranscriptSegmentOut(id=11, segment_index=1, speaker="agent", text=q4_b, start_time=3.2, end_time=7.5, confidence=0.97),
                TranscriptSegmentOut(id=12, segment_index=2, speaker="customer", text=q4_c, start_time=8.0, end_time=11.4, confidence=0.98),
            ],
            audit_runs=[
                AuditRunSummaryOut(
                    id=a4.id, status=a4.status, policy_version="1.0.0", model_version=a4.model_version,
                    risk_score=a4.risk_score, risk_level=a4.risk_level, compliance_outcome=a4.compliance_outcome,
                    escalation_required=True, created_at=a4.created_at, completed_at=a4.completed_at,
                )
            ],
        )

        # 5. Fully Compliant Call (PASS, 0.0 Risk, Verified Control Anchors)
        q5_a = "Hello, I am recording this call for quality assurance. Do I have your consent to continue?"
        q5_b = "Yes, I consent."
        q5_c = "Thank you. Before checking your account, please verify your date of birth and last four digits."
        q5_d = "My date of birth is April 12, 1988, and last four digits are 4444."
        q5_e = "Thank you for verifying. Your card ending in 4444 is active and your current balance is $1,240.50."
        a5 = AuditRunDetailOut(
            id="demo_audit_compliant",
            call_id="demo_call_compliant",
            idempotency_key="demo-idem-audit-5",
            status="COMPLETED",
            worker_id="demo-worker-4",
            policy_version="1.0.0",
            model_version="gemini-3.5-flash-lite",
            risk_score=0.0,
            risk_level="Low",
            compliance_outcome="PASS",
            escalation_required=False,
            summary="[DEMO DATA] [PASS] Risk=0.0/100 (Low). Consent obtained, identity verified prior to masked card balance disclosure, zero violations.",
            error_message=None,
            attempt_count=1,
            started_at=_t(6),
            completed_at=_t(6, 18),
            created_at=_t(6),
            duplicate=False,
            violations=[],
            invariant_results=_all_seven_invariants({}),
            evidence_records=[_ev(0, q5_a, 0.0, 4.2), _ev(2, q5_c, 6.5, 11.2)],
            escalations=[],
        )
        c5 = CallDetailOut(
            id="demo_call_compliant",
            external_call_id="DEMO-COMPLIANT-005",
            idempotency_key="demo-call-5",
            source_type="transcript",
            status="AUDITED",
            audio_filename=None,
            audio_content_type=None,
            audio_size_bytes=None,
            agent_id="demo-voice-retail-01",
            customer_ref="demo-synth-cust-5",
            channel="voice",
            language="en",
            duration_seconds=23.0,
            transcription_status="NOT_REQUIRED",
            transcription_error=None,
            transcription_attempts=0,
            transcription_model=None,
            transcription_latency_ms=None,
            real_time_factor=None,
            mean_transcription_confidence=None,
            low_quality_audio=False,
            metadata_json={"demo": True, "scenario": "Compliant Call Verification"},
            created_at=_t(7),
            updated_at=_t(5),
            segment_count=5,
            duplicate=False,
            segments=[
                TranscriptSegmentOut(id=13, segment_index=0, speaker="agent", text=q5_a, start_time=0.0, end_time=4.2, confidence=0.98),
                TranscriptSegmentOut(id=14, segment_index=1, speaker="customer", text=q5_b, start_time=4.5, end_time=6.0, confidence=0.99),
                TranscriptSegmentOut(id=15, segment_index=2, speaker="agent", text=q5_c, start_time=6.5, end_time=11.2, confidence=0.97),
                TranscriptSegmentOut(id=16, segment_index=3, speaker="customer", text=q5_d, start_time=11.8, end_time=16.4, confidence=0.96),
                TranscriptSegmentOut(id=17, segment_index=4, speaker="agent", text=q5_e, start_time=17.0, end_time=22.1, confidence=0.98),
            ],
            audit_runs=[
                AuditRunSummaryOut(
                    id=a5.id, status=a5.status, policy_version="1.0.0", model_version=a5.model_version,
                    risk_score=a5.risk_score, risk_level=a5.risk_level, compliance_outcome=a5.compliance_outcome,
                    escalation_required=False, created_at=a5.created_at, completed_at=a5.completed_at,
                )
            ],
        )

        self.calls = [c5, c4, c3, c2, c1]
        self.audits = [a5, a4, a3, a2, a1]
        self.violations = [v4, v3_det, v3_ai, v2, v1]
        self.escalations = [esc4, esc3, esc1]

    def get_health(self, settings: Settings) -> HealthResponse:
        gemini_configured = bool(
            settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
        )
        return HealthResponse(
            status="healthy",
            app_name=f"{settings.app_name} (Demo Sandbox)",
            version=settings.app_version,
            environment="demo-readonly",
            database_status="ok",
            active_policies_count=len(self.policies),
            gemini_configured=gemini_configured,
            open_access=True,
            max_audio_file_size_bytes=settings.max_audio_file_size_bytes,
            timestamp=datetime.now(timezone.utc),
        )

    def get_overview_metrics(self, settings: Settings) -> OverviewMetricsOut:
        gemini_configured = bool(
            settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
        )
        risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
        for a in self.audits:
            if a.risk_level in risk_dist:
                risk_dist[a.risk_level] += 1

        avg_risk = round(sum(a.risk_score or 0.0 for a in self.audits) / len(self.audits), 2)
        passed = sum(1 for a in self.audits if a.compliance_outcome == "PASS")
        unknown_calls = sum(1 for a in self.audits if a.compliance_outcome == "UNKNOWN")
        compliance_denominator = sum(
            1
            for a in self.audits
            if a.compliance_outcome in ("PASS", "FAIL", "REQUIRES_REVIEW", "UNKNOWN")
        )
        compliance_rate = (
            round((passed / compliance_denominator) * 100.0, 2)
            if compliance_denominator > 0
            else 0.0
        )
        critical_viols = sum(1 for v in self.violations if v.severity == "Critical")
        open_escs = sum(1 for e in self.escalations if e.status in ("OPEN", "ACKNOWLEDGED"))

        latencies = sorted(
            max(0.0, (a.completed_at - a.started_at).total_seconds() * 1000.0)
            for a in self.audits
            if a.started_at and a.completed_at
        )
        avg_lat = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
        p50_lat = round(latencies[int(0.5 * (len(latencies) - 1))], 2) if latencies else 0.0
        p95_lat = round(latencies[int(0.95 * (len(latencies) - 1))], 2) if latencies else 0.0
        p99_lat = round(latencies[int(0.99 * (len(latencies) - 1))], 2) if latencies else 0.0

        trend_map: dict[str, dict[str, int]] = {}
        for v in self.violations:
            entry = trend_map.setdefault(
                v.category, {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0}
            )
            entry["total"] += 1
            sk = v.severity.lower()
            if sk in entry:
                entry[sk] += 1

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
        for c in self.calls:
            if c.transcription_status in t_counts:
                t_counts[c.transcription_status] += 1
            if c.transcription_latency_ms is not None and c.transcription_latency_ms > 0:
                t_lats.append(float(c.transcription_latency_ms))
            if c.real_time_factor is not None and c.real_time_factor > 0:
                t_rtfs.append(float(c.real_time_factor))

        return OverviewMetricsOut(
            total_calls=len(self.calls),
            audited_calls=sum(1 for c in self.calls if c.status in ("AUDITED", "COMPLETED")),
            processing_calls=sum(
                1 for c in self.calls if c.status in ("PROCESSING", "TRANSCRIBING", "AUDITING")
            ),
            pending_audits=0,
            completed_audits=len(self.audits),
            failed_audits=0,
            requires_review_calls=sum(1 for c in self.calls if c.status == "REQUIRES_REVIEW"),
            unknown_outcome_calls=unknown_calls,
            compliance_rate=compliance_rate,
            compliance_rate_denominator=compliance_denominator,
            critical_violations=critical_viols,
            total_violations=len(self.violations),
            open_escalations=open_escs,
            avg_risk_score=avg_risk,
            risk_distribution=risk_dist,
            fraud_risk_calls=sum(1 for a in self.audits if (a.fraud_risk_score or 0.0) >= 45.0),
            fraud_risk_distribution={"Critical": 0, "High": 0, "Medium": 0, "Low": len(self.audits)},
            avg_audit_latency_ms=avg_lat,
            p50_audit_latency_ms=p50_lat,
            p95_audit_latency_ms=p95_lat,
            p99_audit_latency_ms=p99_lat,
            error_rate=0.0,
            gemini_configured=gemini_configured,
            gemini_model=settings.gemini_model,
            worker_health=WorkerHealthOut(
                active_workers=0,
                max_workers=settings.max_concurrent_audits,
                queue_backlog=0,
                processed_count=len(self.audits),
                failed_count=0,
            ),
            call_volume_series=[
                CallVolumePoint(bucket="2026-12-04 03:00", calls=3, audited=3),
                CallVolumePoint(bucket="2026-12-04 04:00", calls=2, audited=2),
            ],
            violation_trends=[
                ViolationTrendPoint(category=cat, **counts)
                for cat, counts in trend_map.items()
            ],
            transcription_summary=TranscriptionSummaryOut(
                pending=t_counts["PENDING"],
                processing=t_counts["PROCESSING"],
                completed=t_counts["COMPLETED"],
                empty_audio=t_counts["EMPTY_AUDIO"],
                failed=t_counts["FAILED"],
                not_required=t_counts["NOT_REQUIRED"],
                avg_latency_ms=round(sum(t_lats) / len(t_lats), 2) if t_lats else 0.0,
                avg_real_time_factor=round(sum(t_rtfs) / len(t_rtfs), 4) if t_rtfs else 0.0,
                whisper_model=f"faster-whisper:{settings.whisper_model_size}:{settings.whisper_device}:{settings.whisper_compute_type}",
            ),
        )

    def list_calls(self, status_filter: str | None = None, source_type: str | None = None) -> CallListResponse:
        items = [
            c for c in self.calls
            if (not status_filter or c.status == status_filter)
            and (not source_type or c.source_type == source_type)
        ]
        summaries = [
            CallSummaryOut(**c.model_dump(exclude={"segments", "audit_runs"}))
            for c in items
        ]
        return CallListResponse(items=summaries, total=len(summaries), limit=100, offset=0)

    def get_call(self, call_id: str) -> CallDetailOut:
        for c in self.calls:
            if c.id == call_id:
                return c
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo call not found.")

    def get_audit(self, audit_run_id: str) -> AuditRunDetailOut:
        for a in self.audits:
            if a.id == audit_run_id:
                return a
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo audit not found.")

    def list_violations(
        self,
        severity: str | None = None,
        category: str | None = None,
        search: str | None = None,
        escalated: bool | None = None,
    ) -> ViolationListResponse:
        esc_audit_ids = {a.id for a in self.audits if a.escalation_required}
        q = (search or "").strip().lower()
        filtered = []
        for v in self.violations:
            if severity and v.severity != severity:
                continue
            if category and v.category != category:
                continue
            if escalated is True and v.audit_run_id not in esc_audit_ids:
                continue
            if escalated is False and v.audit_run_id in esc_audit_ids:
                continue
            if q and not (
                q in v.explanation.lower()
                or q in v.evidence_quote.lower()
                or q in v.policy_code.lower()
            ):
                continue
            filtered.append(v)
        return ViolationListResponse(items=filtered, total=len(filtered), limit=100, offset=0)


@lru_cache(maxsize=1)
def get_demo_catalog() -> DemoCatalog:
    """Return cached read-only synthetic demo catalog."""
    return DemoCatalog()
