"""Unit and property-based tests for evidence verification and mathematical risk scoring."""

from hypothesis import given, settings as hyp_settings
from hypothesis import strategies as st

from app.risk.calculator import calibrate_confidence, calculate_risk, deduplicate_violations
from app.rules.evidence import verify_quote_in_segments
from app.rules.invariants import CandidateViolation, InvariantOutcome


class _Seg:
    def __init__(self, idx: int, speaker: str, text: str, start_time: float | None = None):
        self.segment_index = idx
        self.speaker = speaker
        self.text = text
        self.start_time = start_time
        self.end_time = (start_time + 2.0) if start_time is not None else None


def test_evidence_verification_matches_real_and_rejects_fabricated_quotes() -> None:
    segs = [
        _Seg(0, "agent", "Your SSN is 123-45-6789 on file.", 1.5),
        _Seg(1, "customer", "Wait, why did you read that aloud?", 4.0),
    ]
    real_match = verify_quote_in_segments("SSN is   123-45-6789", segs)
    assert real_match.verified_in_transcript is True
    assert real_match.segment_index == 0
    assert real_match.start_time == 1.5

    fake_match = verify_quote_in_segments("I gave you my passport number", segs)
    assert fake_match.verified_in_transcript is False
    assert fake_match.segment_index is None


def test_risk_deduplication_and_critical_override() -> None:
    v_det = CandidateViolation(
        policy_code="POL-003",
        category="pii_disclosure",
        severity="Critical",
        explanation="Deterministic SSN leak",
        evidence_quote="Your SSN is 123-45-6789",
        segment_index=0,
        timestamp_seconds=1.5,
        heuristic_confidence=0.95,
        recommended_action="Mask PII",
        source="deterministic",
        evidence_hash="h1",
        verified_in_transcript=True,
    )
    v_ai_dup = CandidateViolation(
        policy_code="POL-003",
        category="pii_disclosure",
        severity="Critical",
        explanation="AI duplicate SSN leak",
        evidence_quote="Your SSN is 123-45-6789",
        segment_index=0,
        timestamp_seconds=1.5,
        heuristic_confidence=0.88,
        recommended_action="Mask PII",
        source="ai",
        evidence_hash="h1",
        verified_in_transcript=True,
    )
    deduped = deduplicate_violations([v_ai_dup, v_det])
    assert len(deduped) == 1
    assert deduped[0].source == "deterministic"

    # Low-weight critical violation must still trigger >= 75.0 override
    outcomes = [
        InvariantOutcome("INV-003", "No PII leak", "FAIL", True, "SSN leaked", "1.0.0")
    ]
    risk = calculate_risk([v_det, v_ai_dup], outcomes, {"POL-003": 0.5})
    assert risk.normalized_score < 75.0
    assert risk.critical_override_applied is True
    assert risk.final_score == 75.0
    assert risk.risk_level == "Critical"


def test_calibrated_confidence_distinguished_from_heuristic() -> None:
    assert calibrate_confidence(0.9, "ai", True) < 0.9
    assert calibrate_confidence(0.9, "ai", False) <= 0.15
    assert 0.75 <= calibrate_confidence(0.5, "deterministic", True) <= 0.98


@hyp_settings(max_examples=50)
@given(
    weight=st.floats(min_value=0.1, max_value=5.0),
    conf=st.floats(min_value=0.0, max_value=1.0),
    severity=st.sampled_from(["Critical", "High", "Medium", "Low"]),
    crit_inv_fail=st.booleans(),
)
def test_property_risk_score_always_bounded_and_critical_enforced(
    weight: float,
    conf: float,
    severity: str,
    crit_inv_fail: bool,
) -> None:
    v = CandidateViolation(
        policy_code="POL-TEST",
        category="policy_violation",
        severity=severity,  # type: ignore[arg-type]
        explanation="Property test violation",
        evidence_quote="Exact quote",
        segment_index=0,
        timestamp_seconds=0.0,
        heuristic_confidence=conf,
        recommended_action="Review",
        source="ai",
        evidence_hash="abc",
        verified_in_transcript=True,
    )
    outcomes = [
        InvariantOutcome(
            "INV-001",
            "Auth",
            "FAIL" if crit_inv_fail else "PASS",
            True,
            "rationale",
            "1.0.0",
        )
    ]
    res = calculate_risk([v], outcomes, {"POL-TEST": weight})
    assert 0.0 <= res.normalized_score <= 100.0
    assert 0.0 <= res.final_score <= 100.0
    if crit_inv_fail or severity == "Critical":
        assert res.final_score >= 75.0
        assert res.risk_level == "Critical"
