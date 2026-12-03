"""Mathematical risk scoring: R = SUM(w_i * s_i * c_i) normalized to 0-100."""

from dataclasses import dataclass

from app.rules.evidence import normalize_text
from app.rules.invariants import CandidateViolation, InvariantOutcome

SEVERITY_SCORES: dict[str, float] = {
    "Critical": 10.0,
    "High": 6.0,
    "Medium": 3.0,
    "Low": 1.0,
}

SEVERITY_RANK: dict[str, int] = {
    "Critical": 4,
    "High": 3,
    "Medium": 2,
    "Low": 1,
}

# Normalization denominator: calibrated so two high-weight Critical breaches approach 100.
MAX_REFERENCE_RAW_RISK = 40.0
CRITICAL_OVERRIDE_FLOOR = 75.0


@dataclass(frozen=True)
class ScoredViolation:
    """Deduplicated violation paired with heuristic and calibrated confidence."""

    violation: CandidateViolation
    policy_weight: float
    severity_score: float
    calibrated_confidence: float
    weighted_contribution: float


@dataclass(frozen=True)
class RiskAssessment:
    """Explainable risk computation output."""

    raw_score: float
    normalized_score: float
    final_score: float
    risk_level: str
    critical_override_applied: bool
    deduplicated_violations: list[ScoredViolation]


def calibrate_confidence(
    heuristic_confidence: float,
    source: str,
    verified_in_transcript: bool,
) -> float:
    """
    Distinguish heuristic confidence from calibrated confidence.

    Note: Without a labeled historical calibration corpus, this applies an explicit,
    documented shrinkage mapping rather than claiming empirical Platt calibration:
    - Unverified quotes are clamped to <= 0.15.
    - AI findings undergo conservative shrinkage (0.85 * c + 0.05) clamped to [0.10, 0.95].
    - Deterministic transcript-matched rules map to [0.75, 0.98].
    """
    c = max(0.0, min(1.0, float(heuristic_confidence)))
    if not verified_in_transcript:
        return round(min(0.15, c * 0.2), 4)
    if source == "deterministic":
        return round(max(0.75, min(0.98, 0.70 + 0.28 * c)), 4)
    return round(max(0.10, min(0.95, 0.85 * c + 0.05)), 4)


def deduplicate_violations(violations: list[CandidateViolation]) -> list[CandidateViolation]:
    """Deduplicate overlapping violations by (policy_code, normalized quote/segment)."""
    deduped: dict[tuple[str, str], CandidateViolation] = {}
    for v in violations:
        if not v.verified_in_transcript:
            continue
        key_text = (
            f"seg:{v.segment_index}"
            if v.segment_index is not None
            else normalize_text(v.evidence_quote)[:120]
        )
        key = (v.policy_code, key_text)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = v
            continue
        # Prefer deterministic source or higher severity/confidence
        existing_rank = (SEVERITY_RANK.get(existing.severity, 0), 1 if existing.source == "deterministic" else 0, existing.heuristic_confidence)
        candidate_rank = (SEVERITY_RANK.get(v.severity, 0), 1 if v.source == "deterministic" else 0, v.heuristic_confidence)
        if candidate_rank > existing_rank:
            deduped[key] = v
    return list(deduped.values())


def calculate_risk(
    violations: list[CandidateViolation],
    invariant_outcomes: list[InvariantOutcome],
    policy_weights: dict[str, float],
) -> RiskAssessment:
    """Compute R = SUM(w_i * s_i * c_i) normalized to 0-100 with critical override."""
    unique_violations = deduplicate_violations(violations)
    scored: list[ScoredViolation] = []
    raw_total = 0.0

    for v in unique_violations:
        w_i = float(policy_weights.get(v.policy_code, 1.0))
        s_i = SEVERITY_SCORES.get(v.severity, 1.0)
        c_i = calibrate_confidence(
            v.heuristic_confidence,
            source=v.source,
            verified_in_transcript=v.verified_in_transcript,
        )
        contribution = round(w_i * s_i * c_i, 4)
        raw_total += contribution
        scored.append(
            ScoredViolation(
                violation=v,
                policy_weight=w_i,
                severity_score=s_i,
                calibrated_confidence=c_i,
                weighted_contribution=contribution,
            )
        )

    raw_total = round(raw_total, 4)
    normalized = min(100.0, round((raw_total / MAX_REFERENCE_RAW_RISK) * 100.0, 2))

    has_critical_invariant_failure = any(
        inv.critical and inv.status == "FAIL" for inv in invariant_outcomes
    )
    has_critical_violation = any(sv.violation.severity == "Critical" for sv in scored)
    critical_override = has_critical_invariant_failure or has_critical_violation

    final_score = max(normalized, CRITICAL_OVERRIDE_FLOOR) if critical_override else normalized

    if final_score >= 75.0 or critical_override:
        risk_level = "Critical"
    elif final_score >= 45.0:
        risk_level = "High"
    elif final_score >= 20.0:
        risk_level = "Medium"
    else:
        risk_level = "Low"

    return RiskAssessment(
        raw_score=raw_total,
        normalized_score=normalized,
        final_score=round(final_score, 2),
        risk_level=risk_level,
        critical_override_applied=critical_override,
        deduplicated_violations=scored,
    )
