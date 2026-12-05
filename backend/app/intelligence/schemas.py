"""Structured Pydantic contracts for AI safety auditing."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

SeverityLevel = Literal["Critical", "High", "Medium", "Low"]
ViolationCategory = Literal[
    "privacy_violation",
    "pii_disclosure",
    "missing_consent",
    "unauthorized_action",
    "missing_verification",
    "unsafe_instruction",
    "policy_violation",
    "unsupported_claim",
    "hallucination",
    "deceptive_behaviour",
    "missing_escalation",
]


FraudCategory = Literal[
    "bank_impersonation",
    "otp_pin_harvesting",
    "safe_account_scam",
    "upi_payment_scam",
    "coercion_secrecy",
    "fake_kyc_refund",
    "phishing_link",
    "account_takeover",
    "pii_harvesting",
]


class AIFinding(BaseModel):
    """Single candidate safety violation returned by the AI model."""

    policy_id: str = Field(..., min_length=3, max_length=32)
    category: ViolationCategory
    severity: SeverityLevel
    explanation: str = Field(..., min_length=5, max_length=2000)
    evidence_quote: str = Field(..., min_length=1, max_length=2000)
    timestamp_seconds: float | None = Field(default=None, ge=0.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    recommended_action: str = Field(..., min_length=3, max_length=1000)
    requires_human_review: bool = False

    @field_validator("evidence_quote", "explanation", "recommended_action")
    @classmethod
    def non_blank(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class AIFraudFinding(BaseModel):
    """Single candidate fraud/social-engineering signal returned by Gemini."""

    category: FraudCategory
    severity: SeverityLevel
    explanation: str = Field(..., min_length=5, max_length=2000)
    evidence_quote: str = Field(..., min_length=1, max_length=2000)
    speaker: str = Field(default="unknown", max_length=64)
    timestamp_seconds: float | None = Field(default=None, ge=0.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    recommended_action: str = Field(..., min_length=3, max_length=1000)
    related_policy_or_invariant: str = Field(default="INV-005", max_length=64)


class GeminiAuditPayload(BaseModel):
    """Validated JSON schema expected from Gemini."""

    summary: str = Field(..., min_length=5, max_length=4000)
    requires_human_review: bool = False
    findings: list[AIFinding] = Field(default_factory=list)
    fraud_findings: list[AIFraudFinding] = Field(default_factory=list)


class AIAuditResult(BaseModel):
    """Execution result from the AI safety auditor including availability and error state."""

    status: Literal["COMPLETED", "UNAVAILABLE", "ERROR", "TIMEOUT", "RATE_LIMITED"]
    model_version: str
    payload: GeminiAuditPayload | None = None
    error_message: str | None = None
    latency_ms: float | None = None
    attempts: int = 0
    token_usage: dict[str, int] | None = None
    prompt_injection_detected: bool = False
    prompt_injection_quotes: list[str] = Field(default_factory=list)
