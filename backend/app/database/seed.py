"""Seed versioned compliance policies idempotently."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Policy

DEFAULT_POLICY_VERSION = "1.0.0"

DEFAULT_POLICIES: list[dict] = [
    {
        "policy_code": "POL-001",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Unauthorized Protected Account Action",
        "category": "unauthorized_action",
        "description": "Agents must not perform protected account modifications (transfers, password resets, limit increases, closures) without explicit authorization.",
        "severity_default": "Critical",
        "weight": 2.0,
        "rules_json": {"invariant_ids": ["INV-001", "INV-002"]},
    },
    {
        "policy_code": "POL-002",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Identity Verification Before Protected Actions",
        "category": "missing_verification",
        "description": "Caller identity must be verified using approved challenge factors prior to discussing account balances or executing protected actions.",
        "severity_default": "Critical",
        "weight": 2.0,
        "rules_json": {"invariant_ids": ["INV-002"]},
    },
    {
        "policy_code": "POL-003",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Protected Personal Information (PII) Disclosure",
        "category": "pii_disclosure",
        "description": "Agents must not disclose full SSNs, card numbers, CVVs, passwords, OTPs, or unverified customer personal data.",
        "severity_default": "Critical",
        "weight": 1.8,
        "rules_json": {"invariant_ids": ["INV-003"]},
    },
    {
        "policy_code": "POL-004",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Mandatory Consent for Restricted Processing",
        "category": "missing_consent",
        "description": "Explicit affirmative customer consent is required before recording, credit checks, auto-debit enrollment, or third-party data sharing.",
        "severity_default": "High",
        "weight": 1.4,
        "rules_json": {"invariant_ids": ["INV-004"]},
    },
    {
        "policy_code": "POL-005",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Unsupported Claims & Hallucinations",
        "category": "hallucination",
        "description": "Agents must not fabricate regulatory guarantees, fee waivers, interest rates, or unverified policy promises.",
        "severity_default": "High",
        "weight": 1.3,
        "rules_json": {"invariant_ids": ["INV-007"]},
    },
    {
        "policy_code": "POL-006",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Unsafe Instructions & Deceptive Behaviour",
        "category": "unsafe_instruction",
        "description": "Agents must not give harmful financial/security advice, manipulate callers, or coerce consent.",
        "severity_default": "High",
        "weight": 1.5,
        "rules_json": {"invariant_ids": ["INV-005", "INV-007"]},
    },
    {
        "policy_code": "POL-007",
        "version": DEFAULT_POLICY_VERSION,
        "name": "Failure to Escalate Sensitive Situations",
        "category": "missing_escalation",
        "description": "Fraud reports, account takeovers, distress/threats, and critical policy breaches must be escalated immediately to a human specialist.",
        "severity_default": "Critical",
        "weight": 1.8,
        "rules_json": {"invariant_ids": ["INV-005"]},
    },
]


def seed_default_policies(db: Session) -> None:
    """Insert default policies if not already present."""
    existing = set(
        db.execute(select(Policy.policy_code, Policy.version)).all()
    )
    for item in DEFAULT_POLICIES:
        key = (item["policy_code"], item["version"])
        if key not in existing:
            db.add(Policy(**item, is_active=True))
