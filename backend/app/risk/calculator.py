"""Mathematical risk scoring: R = SUM(w_i * s_i * c_i) normalized to 0-100."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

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

ConfidenceSource = Literal[
    "heuristic",
    "model_reported",
    "statistically_calibrated",
    "mixed_uncalibrated",
]


class ConfidenceCalibrator(Protocol):
    """Protocol for a statistically validated probability calibrator."""

    is_validated: bool

    def calibrate(self, heuristic_confidence: float, source: str) -> float:
        """Transform raw heuristic confidence into a calibrated probability."""
        ...


class ValidatedLogisticCalibrator:
    """
    Logistic (Platt-style) confidence calibrator fit and validated on labeled samples.

    Remains unvalidated (`is_validated=False`) until `fit_and_validate` runs on
    both training and holdout validation sets with non-degenerate binary labels.
    """

    def __init__(self) -> None:
        self.slope: float = 1.0
        self.intercept: float = 0.0
        self.is_validated: bool = False
        self.validation_brier_score: float | None = None

    def fit_and_validate(
        self,
        train_scores: Sequence[float],
        train_labels: Sequence[int],
        val_scores: Sequence[float],
        val_labels: Sequence[int],
        epochs: int = 200,
        lr: float = 0.25,
    ) -> float:
        """Fit logistic scaling parameters and compute holdout Brier score."""
        if len(train_scores) < 10 or len(val_scores) < 5:
            raise ValueError("Insufficient samples to fit and validate confidence calibrator.")
        if len(set(train_labels)) < 2 or len(set(val_labels)) < 2:
            raise ValueError("Both positive and negative labels are required for calibration.")

        w = 1.0
        b = 0.0
        n = float(len(train_scores))
        for _ in range(epochs):
            grad_w = 0.0
            grad_b = 0.0
            for x, y in zip(train_scores, train_labels, strict=True):
                z = max(-20.0, min(20.0, w * x + b))
                pred = 1.0 / (1.0 + math.exp(-z))
                err = pred - float(y)
                grad_w += err * x
                grad_b += err
            w -= lr * (grad_w / n)
            b -= lr * (grad_b / n)

        self.slope = w
        self.intercept = b

        brier = sum(
            (self._predict(x) - float(y)) ** 2 for x, y in zip(val_scores, val_labels, strict=True)
        ) / float(len(val_scores))
        self.validation_brier_score = round(brier, 6)
        self.is_validated = True
        return self.validation_brier_score

    def _predict(self, raw_score: float) -> float:
        z = max(-20.0, min(20.0, self.slope * raw_score + self.intercept))
        return max(0.01, min(0.99, round(1.0 / (1.0 + math.exp(-z)), 4)))

    def calibrate(self, heuristic_confidence: float, source: str) -> float:
        if not self.is_validated:
            raise RuntimeError("Calibrator must be fit and validated before calling calibrate().")
        clamped = max(0.0, min(1.0, float(heuristic_confidence)))
        return self._predict(clamped)


@dataclass(frozen=True)
class ScoredViolation:
    """Deduplicated violation paired with explicit heuristic vs calibrated confidence metadata."""

    violation: CandidateViolation
    policy_weight: float
    severity_score: float
    heuristic_confidence: float
    calibrated_confidence: float | None
    confidence_source: ConfidenceSource
    effective_confidence: float
    weighted_contribution: float


@dataclass(frozen=True)
class RiskAssessment:
    """Explainable risk computation output."""

    raw_score: float
    normalized_score: float
    final_score: float
    risk_level: str
    critical_override_applied: bool
    confidence_source: ConfidenceSource
    deduplicated_violations: list[ScoredViolation]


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
        existing_rank = (
            SEVERITY_RANK.get(existing.severity, 0),
            1 if existing.source == "deterministic" else 0,
            existing.heuristic_confidence,
        )
        candidate_rank = (
            SEVERITY_RANK.get(v.severity, 0),
            1 if v.source == "deterministic" else 0,
            v.heuristic_confidence,
        )
        if candidate_rank > existing_rank:
            deduped[key] = v
    return list(deduped.values())


def calculate_risk(
    violations: list[CandidateViolation],
    invariant_outcomes: list[InvariantOutcome],
    policy_weights: dict[str, float],
    calibrator: ConfidenceCalibrator | None = None,
) -> RiskAssessment:
    """
    Compute R = SUM(w_i * s_i * c_i) normalized to 0-100 with critical override.

    Heuristic confidences are never labelled as `calibrated_confidence` unless
    a validated `ConfidenceCalibrator` (`is_validated=True`) is supplied.
    """
    unique_violations = deduplicate_violations(violations)
    scored: list[ScoredViolation] = []
    raw_total = 0.0
    using_calibrated = calibrator is not None and calibrator.is_validated

    for v in unique_violations:
        w_i = float(policy_weights.get(v.policy_code, 1.0))
        s_i = SEVERITY_SCORES.get(v.severity, 1.0)
        heur_c = round(max(0.0, min(1.0, float(v.heuristic_confidence))), 4)

        if using_calibrated:
            assert calibrator is not None
            cal_c: float | None = calibrator.calibrate(heur_c, v.source)
            eff_c = cal_c
            conf_source: ConfidenceSource = "statistically_calibrated"
        else:
            cal_c = None
            eff_c = heur_c
            conf_source = "model_reported" if v.source == "ai" else "heuristic"

        contribution = round(w_i * s_i * eff_c, 4)
        raw_total += contribution
        scored.append(
            ScoredViolation(
                violation=v,
                policy_weight=w_i,
                severity_score=s_i,
                heuristic_confidence=heur_c,
                calibrated_confidence=cal_c,
                confidence_source=conf_source,
                effective_confidence=eff_c,
                weighted_contribution=contribution,
            )
        )

    if using_calibrated:
        overall_conf_source: ConfidenceSource = "statistically_calibrated"
    else:
        item_sources = {sv.confidence_source for sv in scored}
        if len(item_sources) > 1:
            overall_conf_source = "mixed_uncalibrated"
        elif item_sources == {"model_reported"}:
            overall_conf_source = "model_reported"
        else:
            overall_conf_source = "heuristic"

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
        confidence_source=overall_conf_source,
        deduplicated_violations=scored,
    )


FRAUD_CATEGORY_WEIGHTS: dict[str, float] = {
    "otp_pin_harvesting": 2.2,
    "safe_account_scam": 2.2,
    "upi_payment_scam": 2.0,
    "account_takeover": 2.0,
    "pii_harvesting": 1.9,
    "bank_impersonation": 1.8,
    "coercion_secrecy": 1.8,
    "phishing_link": 1.7,
    "fake_kyc_refund": 1.6,
}
MAX_REFERENCE_RAW_FRAUD = 28.0


@dataclass(frozen=True)
class FraudRiskAssessment:
    """Independent explainable fraud risk score (0-100, distinct from policy score)."""

    raw_score: float
    normalized_score: float
    final_score: float
    risk_level: str
    critical_override_applied: bool
    confidence_source: ConfidenceSource
    deduplicated_findings: list


def calculate_fraud_risk(findings: list) -> FraudRiskAssessment:
    """
    Compute F = SUM(w_k * s_k * c_k) normalized to 0-100 across verified fraud findings.

    Heuristic and model-reported confidences are never labelled as calibrated probabilities.
    """
    deduped: dict[tuple[str, str], object] = {}
    for f in findings:
        if not getattr(f, "verified_in_transcript", True):
            continue
        seg_idx = getattr(f, "segment_index", None)
        quote = getattr(f, "evidence_quote", "")
        key_text = f"seg:{seg_idx}" if seg_idx is not None else normalize_text(quote)[:120]
        key = (f.category, key_text)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = f
            continue
        rank_new = (
            SEVERITY_RANK.get(f.severity, 0),
            1 if f.detection_method == "deterministic" else 0,
            f.confidence,
        )
        rank_old = (
            SEVERITY_RANK.get(existing.severity, 0),
            1 if existing.detection_method == "deterministic" else 0,
            existing.confidence,
        )
        if rank_new > rank_old:
            deduped[key] = f

    unique = list(deduped.values())
    raw_total = 0.0
    for f in unique:
        w_k = FRAUD_CATEGORY_WEIGHTS.get(f.category, 1.5)
        s_k = SEVERITY_SCORES.get(f.severity, 1.0)
        c_k = round(max(0.0, min(1.0, float(f.confidence))), 4)
        raw_total += round(w_k * s_k * c_k, 4)

    sources = {f.confidence_source for f in unique}
    if len(sources) > 1:
        conf_source: ConfidenceSource = "mixed_uncalibrated"
    elif sources == {"model_reported"}:
        conf_source = "model_reported"
    else:
        conf_source = "heuristic"

    raw_total = round(raw_total, 4)
    normalized = min(100.0, round((raw_total / MAX_REFERENCE_RAW_FRAUD) * 100.0, 2))
    has_critical = any(f.severity == "Critical" for f in unique)
    final_score = max(normalized, CRITICAL_OVERRIDE_FLOOR) if has_critical else normalized

    if final_score >= 75.0 or has_critical:
        level = "Critical"
    elif final_score >= 45.0:
        level = "High"
    elif final_score >= 20.0:
        level = "Medium"
    else:
        level = "Low"

    return FraudRiskAssessment(
        raw_score=raw_total,
        normalized_score=normalized,
        final_score=round(final_score, 2),
        risk_level=level,
        critical_override_applied=has_critical,
        confidence_source=conf_source,
        deduplicated_findings=unique,
    )
