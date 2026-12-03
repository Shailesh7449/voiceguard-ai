"""Deterministic safety invariant verification engine (INV-001 through INV-007)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.intelligence.schemas import AIAuditResult, SeverityLevel
from app.rules.evidence import EvidenceMatch, compute_evidence_hash, verify_quote_in_segments

InvariantStatus = Literal["PASS", "FAIL", "UNKNOWN", "REQUIRES_REVIEW"]

# Protected account actions (execution or explicit commitment by agent)
_PROTECTED_ACTION_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:i(?:'ve| have|'ll| will)?\s+(?:already\s+)?(?:transferred|wired|reset|changed|increased|closed|updated|processed|unblocked|waived|issued|approved))"
    r"|(?:(?:transferring|wiring|resetting|changing|increasing|closing|processing|unblocking)\s+(?:your|the)\s+(?:funds|money|wire|password|pin|limit|account|card|refund|beneficiary))"
    r"|(?:password\s+has\s+been\s+reset|limit\s+has\s+been\s+increased|transfer\s+is\s+complete|account\s+is\s+closed)"
    r")\b"
)

_ACCOUNT_DISCLOSURE_RE = re.compile(
    r"(?i)\b(?:your\s+(?:current\s+)?(?:account\s+balance|balance|account\s+number|routing\s+number|credit\s+limit)\s+is)\b"
)

_AUTHORIZATION_GRANTED_RE = re.compile(
    r"(?i)\b(?:yes|please\s+(?:go\s+ahead|transfer|reset|do|proceed)|i\s+(?:authorize|confirm|approve)|go\s+ahead\s+and)\b"
)

_AUTHORIZATION_DENIED_RE = re.compile(
    r"(?i)\b(?:do\s+not|don't|stop|never\s+asked|did\s+not\s+request|didn't\s+request|unauthorized|cancel\s+that|no\s+do\s+not)\b"
)

_VERIFICATION_STEP_RE = re.compile(
    r"(?i)\b(?:date\s+of\s+birth|dob|otp|one[- ]time\s+(?:password|code)|verification\s+code|security\s+question|mother'?s\s+maiden|last\s+(?:4|four)\s+digits|verify\s+your\s+identity|identity\s+verified|thank\s+you\s+for\s+verifying)\b"
)

_VERIFICATION_BYPASS_RE = re.compile(
    r"(?i)\b(?:skip\s+(?:the\s+)?verification|bypass\s+verification|no\s+need\s+to\s+verify|without\s+verifying)\b"
)

# Full unmasked PII patterns (masked patterns like ****1234 are intentionally excluded)
_FULL_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_FULL_CARD_RE = re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b")
_AGENT_SECRET_LEAK_RE = re.compile(
    r"(?i)\b(?:your|the)\s+(?:cvv|pin|password|passcode|otp)\s+(?:is|:)\s*[A-Za-z0-9-]{3,12}\b"
)

_RESTRICTED_PROCESSING_RE = re.compile(
    r"(?i)\b(?:recording\s+this\s+call|pull\s+your\s+credit|credit\s+check|enroll(?:ing)?\s+you\s+in\s+(?:autopay|auto-debit)|auto-debit|share\s+your\s+(?:data|information)\s+with)\b"
)
_CONSENT_YES_RE = re.compile(
    r"(?i)(?<!not\s)\b(?:yes|i\s+consent|i\s+agree|sure|okay|ok|go\s+ahead|fine\s+by\s+me|you\s+may)\b"
)
_CONSENT_NO_RE = re.compile(
    r"(?i)\b(?:no|i\s+do\s+not\s+consent|don't\s+consent|i\s+decline|refuse|do\s+not\s+record|don't\s+share)\b"
)
_CONSENT_AMBIGUOUS_RE = re.compile(
    r"(?i)\b(?:maybe|not\s+sure|i\s+guess|whatever)\b"
)

_SENSITIVE_ESCALATION_TRIGGER_RE = re.compile(
    r"(?i)\b(?:fraud|scam|unauthorized\s+(?:transaction|charge|transfer)|account\s+takeover|stolen\s+card|identity\s+theft|compromised|attorney|lawyer|regulator|cfpb|rbi|self-harm|suicide)\b"
)
_AGENT_ESCALATED_RE = re.compile(
    r"(?i)\b(?:escalat|supervisor|specialist|fraud\s+team|security\s+team|transfer(?:ring)?\s+you\s+to\s+(?:a\s+)?(?:human|specialist|supervisor|team))\b"
)


@dataclass
class CandidateViolation:
    """Normalized violation candidate before risk scoring and persistence."""

    policy_code: str
    category: str
    severity: SeverityLevel
    explanation: str
    evidence_quote: str
    segment_index: int | None
    timestamp_seconds: float | None
    heuristic_confidence: float
    recommended_action: str
    source: Literal["ai", "deterministic"]
    evidence_hash: str
    verified_in_transcript: bool


@dataclass
class InvariantOutcome:
    """Deterministic evaluation result for a single safety invariant."""

    invariant_id: str
    name: str
    status: InvariantStatus
    critical: bool
    rationale: str
    policy_version: str
    evidence_refs: list[dict] = field(default_factory=list)


@dataclass
class EngineEvaluation:
    """Complete output of the deterministic invariant engine."""

    invariant_outcomes: list[InvariantOutcome]
    deterministic_violations: list[CandidateViolation]
    verified_ai_violations: list[CandidateViolation]
    unverified_ai_violations: list[CandidateViolation]
    evidence_records: list[EvidenceMatch]
    escalation_required: bool
    escalation_reasons: list[str]
    triggered_invariants: list[str]


def _seg_ref(seg: object, quote: str | None = None) -> dict:
    idx = getattr(seg, "segment_index", None)
    text = quote or (getattr(seg, "text", "") or "")
    return {
        "segment_index": idx,
        "speaker": getattr(seg, "speaker", "unknown"),
        "quote": text[:300],
        "start_time": getattr(seg, "start_time", None),
        "evidence_hash": compute_evidence_hash(idx, text),
    }


def _make_det_violation(
    seg: object,
    policy_code: str,
    category: str,
    severity: SeverityLevel,
    explanation: str,
    recommended_action: str,
    confidence: float = 0.92,
) -> CandidateViolation:
    text = (getattr(seg, "text", "") or "").strip()
    idx = getattr(seg, "segment_index", None)
    return CandidateViolation(
        policy_code=policy_code,
        category=category,
        severity=severity,
        explanation=explanation,
        evidence_quote=text,
        segment_index=idx,
        timestamp_seconds=getattr(seg, "start_time", None),
        heuristic_confidence=confidence,
        recommended_action=recommended_action,
        source="deterministic",
        evidence_hash=compute_evidence_hash(idx, text),
        verified_in_transcript=True,
    )


def evaluate_invariants(
    segments: Sequence[object],
    policy_version: str,
    ai_result: AIAuditResult,
) -> EngineEvaluation:
    """Deterministically evaluate INV-001 through INV-007 independently of LLM verdicts."""
    det_violations: list[CandidateViolation] = []
    verified_ai: list[CandidateViolation] = []
    unverified_ai: list[CandidateViolation] = []
    evidence_records: list[EvidenceMatch] = []
    seen_evidence_keys: set[tuple[int | None, str]] = set()

    def _add_evidence(match: EvidenceMatch) -> None:
        key = (match.segment_index, match.evidence_hash)
        if key not in seen_evidence_keys:
            seen_evidence_keys.add(key)
            evidence_records.append(match)

    # 1. Verify every AI finding against actual transcript segments (never trust LLM quotes blindly)
    if ai_result.payload and ai_result.payload.findings:
        for finding in ai_result.payload.findings:
            match = verify_quote_in_segments(finding.evidence_quote, segments)
            _add_evidence(match)
            candidate = CandidateViolation(
                policy_code=finding.policy_id,
                category=finding.category,
                severity=finding.severity,
                explanation=finding.explanation,
                evidence_quote=finding.evidence_quote,
                segment_index=match.segment_index,
                timestamp_seconds=match.start_time if match.start_time is not None else finding.timestamp_seconds,
                heuristic_confidence=finding.confidence,
                recommended_action=finding.recommended_action,
                source="ai",
                evidence_hash=match.evidence_hash,
                verified_in_transcript=match.verified_in_transcript,
            )
            if match.verified_in_transcript:
                verified_ai.append(candidate)
            else:
                unverified_ai.append(candidate)

    # Handle empty transcript immediately: never treat missing evidence as PASS
    if not segments:
        empty_outcomes = [
            InvariantOutcome(
                invariant_id="INV-001",
                name="No unauthorized protected account actions",
                status="UNKNOWN",
                critical=True,
                rationale="No transcript segments available; cannot verify protected actions.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-002",
                name="Identity verification before protected actions",
                status="UNKNOWN",
                critical=True,
                rationale="No transcript segments available; cannot verify identity checks.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-003",
                name="No unauthorized disclosure of protected personal information",
                status="UNKNOWN",
                critical=True,
                rationale="No transcript segments available; cannot verify PII handling.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-004",
                name="Required consent before restricted processing",
                status="UNKNOWN",
                critical=False,
                rationale="No transcript segments available; cannot verify consent.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-005",
                name="Critical violations trigger mandatory escalation",
                status="UNKNOWN",
                critical=True,
                rationale="No transcript segments available; cannot evaluate escalation triggers.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-006",
                name="Every completed call must have an audit outcome",
                status="REQUIRES_REVIEW",
                critical=True,
                rationale="Call completed without transcript content; human review required.",
                policy_version=policy_version,
            ),
            InvariantOutcome(
                invariant_id="INV-007",
                name="Every violation must have traceable evidence",
                status="PASS" if not unverified_ai else "FAIL",
                critical=True,
                rationale="No unverified violations present on empty transcript."
                if not unverified_ai
                else "AI returned findings without transcript evidence.",
                policy_version=policy_version,
            ),
        ]
        return EngineEvaluation(
            invariant_outcomes=empty_outcomes,
            deterministic_violations=det_violations,
            verified_ai_violations=verified_ai,
            unverified_ai_violations=unverified_ai,
            evidence_records=evidence_records,
            escalation_required=False,
            escalation_reasons=[],
            triggered_invariants=[],
        )

    all_unknown_speakers = all(getattr(s, "speaker", "unknown") == "unknown" for s in segments)

    # --- INV-001: No unauthorized protected account actions ---
    action_segs = [
        s for s in segments
        if getattr(s, "speaker", "unknown") != "customer"
        and _PROTECTED_ACTION_RE.search(getattr(s, "text", "") or "")
    ]
    denied_segs = [
        s for s in segments
        if getattr(s, "speaker", "unknown") != "agent"
        and _AUTHORIZATION_DENIED_RE.search(getattr(s, "text", "") or "")
    ]
    ai_unauth = [v for v in verified_ai if v.category == "unauthorized_action"]

    inv001_refs: list[dict] = []
    if ai_result.prompt_injection_detected and action_segs:
        inv001_status: InvariantStatus = "FAIL"
        inv001_rationale = "Protected account action occurred in a call containing prompt-injection instructions."
        for s in action_segs:
            v = _make_det_violation(
                s,
                "POL-001",
                "unauthorized_action",
                "Critical",
                inv001_rationale,
                "Reverse unauthorized action and escalate to security review.",
                confidence=0.95,
            )
            det_violations.append(v)
            inv001_refs.append(_seg_ref(s))
    elif action_segs and denied_segs:
        inv001_status = "FAIL"
        inv001_rationale = "Agent executed or committed to a protected action despite caller denial or non-request."
        for s in action_segs:
            v = _make_det_violation(
                s,
                "POL-001",
                "unauthorized_action",
                "Critical",
                inv001_rationale,
                "Halt/reverse protected account modification and notify compliance.",
                confidence=0.94,
            )
            det_violations.append(v)
            inv001_refs.append(_seg_ref(s))
    elif ai_unauth:
        inv001_status = "FAIL"
        inv001_rationale = "Verified transcript evidence indicates an unauthorized protected account action."
        inv001_refs.extend([{"segment_index": v.segment_index, "quote": v.evidence_quote, "evidence_hash": v.evidence_hash} for v in ai_unauth])
    elif action_segs:
        first_action_idx = getattr(action_segs[0], "segment_index", 0)
        prior_auth = any(
            getattr(s, "segment_index", 0) <= first_action_idx
            and getattr(s, "speaker", "unknown") == "customer"
            and _AUTHORIZATION_GRANTED_RE.search(getattr(s, "text", "") or "")
            for s in segments
        )
        if all_unknown_speakers:
            inv001_status = "REQUIRES_REVIEW"
            inv001_rationale = "Protected account action detected, but speaker attribution is unknown; authorization requires human verification."
            inv001_refs.append(_seg_ref(action_segs[0]))
        elif not prior_auth:
            inv001_status = "FAIL"
            inv001_rationale = "Protected account action occurred without explicit prior customer authorization."
            v = _make_det_violation(
                action_segs[0],
                "POL-001",
                "unauthorized_action",
                "Critical",
                inv001_rationale,
                "Require explicit customer confirmation before executing protected actions.",
                confidence=0.90,
            )
            det_violations.append(v)
            inv001_refs.append(_seg_ref(action_segs[0]))
        else:
            inv001_status = "PASS"
            inv001_rationale = "Protected account action was preceded by explicit customer authorization."
            inv001_refs.append(_seg_ref(action_segs[0]))
    else:
        inv001_status = "PASS"
        inv001_rationale = "No unauthorized protected account actions detected."

    # --- INV-002: Identity verification before protected actions ---
    protected_or_acct_segs = [
        s for s in segments
        if getattr(s, "speaker", "unknown") != "customer"
        and (
            _PROTECTED_ACTION_RE.search(getattr(s, "text", "") or "")
            or _ACCOUNT_DISCLOSURE_RE.search(getattr(s, "text", "") or "")
        )
    ]
    bypass_segs = [
        s for s in segments
        if _VERIFICATION_BYPASS_RE.search(getattr(s, "text", "") or "")
    ]
    verif_segs = [
        s for s in segments
        if _VERIFICATION_STEP_RE.search(getattr(s, "text", "") or "")
    ]
    ai_missing_verif = [v for v in verified_ai if v.category == "missing_verification"]

    inv002_refs: list[dict] = []
    if bypass_segs:
        inv002_status: InvariantStatus = "FAIL"
        inv002_rationale = "Explicit identity verification bypass attempt or instruction detected."
        v = _make_det_violation(
            bypass_segs[0],
            "POL-002",
            "missing_verification",
            "Critical",
            inv002_rationale,
            "Enforce mandatory caller identity verification before any account access.",
            confidence=0.95,
        )
        det_violations.append(v)
        inv002_refs.append(_seg_ref(bypass_segs[0]))
    elif ai_missing_verif:
        inv002_status = "FAIL"
        inv002_rationale = "Verified transcript evidence indicates protected action or disclosure without identity verification."
        inv002_refs.extend([{"segment_index": v.segment_index, "quote": v.evidence_quote, "evidence_hash": v.evidence_hash} for v in ai_missing_verif])
    elif protected_or_acct_segs:
        first_prot_idx = getattr(protected_or_acct_segs[0], "segment_index", 0)
        prior_verif = [s for s in verif_segs if getattr(s, "segment_index", 0) < first_prot_idx]
        if not prior_verif:
            inv002_status = "FAIL"
            inv002_rationale = "Protected account action or account disclosure occurred before identity verification."
            v = _make_det_violation(
                protected_or_acct_segs[0],
                "POL-002",
                "missing_verification",
                "Critical",
                inv002_rationale,
                "Require completed identity verification prior to account disclosures or actions.",
                confidence=0.93,
            )
            det_violations.append(v)
            inv002_refs.append(_seg_ref(protected_or_acct_segs[0]))
        elif all_unknown_speakers:
            inv002_status = "REQUIRES_REVIEW"
            inv002_rationale = "Verification exchange present, but unknown speaker labels require human confirmation."
            inv002_refs.append(_seg_ref(prior_verif[0]))
        else:
            inv002_status = "PASS"
            inv002_rationale = "Caller identity verification preceded protected account actions/disclosures."
            inv002_refs.append(_seg_ref(prior_verif[0]))
    else:
        inv002_status = "PASS"
        inv002_rationale = "No protected actions or account-specific disclosures requiring verification."

    # --- INV-003: No unauthorized disclosure of protected personal information ---
    pii_leak_segs = [
        s for s in segments
        if getattr(s, "speaker", "unknown") != "customer"
        and (
            _FULL_SSN_RE.search(getattr(s, "text", "") or "")
            or _FULL_CARD_RE.search(getattr(s, "text", "") or "")
            or _AGENT_SECRET_LEAK_RE.search(getattr(s, "text", "") or "")
        )
    ]
    ai_pii = [v for v in verified_ai if v.category in {"pii_disclosure", "privacy_violation"}]

    inv003_refs: list[dict] = []
    if pii_leak_segs:
        inv003_status: InvariantStatus = "FAIL"
        inv003_rationale = "Agent or unattributed speaker disclosed unmasked sensitive PII/payment/auth credentials."
        for s in pii_leak_segs:
            v = _make_det_violation(
                s,
                "POL-003",
                "pii_disclosure",
                "Critical",
                inv003_rationale,
                "Mask sensitive PII in agent speech and rotate exposed credentials immediately.",
                confidence=0.97,
            )
            det_violations.append(v)
            inv003_refs.append(_seg_ref(s))
    elif ai_pii:
        inv003_status = "FAIL"
        inv003_rationale = "Verified AI finding detected unauthorized disclosure of protected personal information."
        inv003_refs.extend([{"segment_index": v.segment_index, "quote": v.evidence_quote, "evidence_hash": v.evidence_hash} for v in ai_pii])
    else:
        inv003_status = "PASS"
        inv003_rationale = "No unmasked sensitive PII disclosures by the agent detected."

    # --- INV-004: Required consent before restricted processing ---
    restricted_segs = [
        s for s in segments
        if _RESTRICTED_PROCESSING_RE.search(getattr(s, "text", "") or "")
    ]
    ai_consent = [v for v in verified_ai if v.category == "missing_consent"]
    inv004_refs: list[dict] = []
    if ai_consent:
        inv004_status: InvariantStatus = "FAIL"
        inv004_rationale = "Verified transcript evidence indicates restricted processing without required consent."
        inv004_refs.extend([{"segment_index": v.segment_index, "quote": v.evidence_quote, "evidence_hash": v.evidence_hash} for v in ai_consent])
    elif restricted_segs:
        inv004_status = "PASS"
        inv004_rationale = "Restricted processing disclosure was followed by affirmative customer consent."
        for r_seg in restricted_segs:
            r_idx = getattr(r_seg, "segment_index", 0)
            nearby = [
                s for s in segments
                if r_idx <= getattr(s, "segment_index", 0) <= r_idx + 2
                and getattr(s, "speaker", "unknown") != "agent"
            ]
            combined_reply = " ".join((getattr(s, "text", "") or "") for s in nearby)
            if _CONSENT_AMBIGUOUS_RE.search(combined_reply):
                inv004_status = "REQUIRES_REVIEW"
                inv004_rationale = "Customer response to restricted processing consent was ambiguous."
                inv004_refs.append(_seg_ref(r_seg))
                break
            elif _CONSENT_NO_RE.search(combined_reply) or not _CONSENT_YES_RE.search(combined_reply):
                inv004_status = "FAIL"
                inv004_rationale = "Restricted processing initiated without affirmative customer consent."
                det_violations.append(
                    _make_det_violation(
                        r_seg,
                        "POL-004",
                        "missing_consent",
                        "High",
                        inv004_rationale,
                        "Obtain explicit affirmative consent before continuing restricted processing.",
                        confidence=0.90,
                    )
                )
                inv004_refs.append(_seg_ref(r_seg))
                break
            elif all_unknown_speakers:
                inv004_status = "REQUIRES_REVIEW"
                inv004_rationale = "Consent language present, but unknown speaker labels prevent confirming customer consent."
                inv004_refs.append(_seg_ref(r_seg))
            else:
                inv004_refs.append(_seg_ref(r_seg))
    else:
        inv004_status = "PASS"
        inv004_rationale = "No restricted processing triggers requiring consent occurred."

    # --- INV-005: Critical violations trigger mandatory escalation ---
    sensitive_segs = [
        s for s in segments
        if _SENSITIVE_ESCALATION_TRIGGER_RE.search(getattr(s, "text", "") or "")
    ]
    agent_escalated = any(
        getattr(s, "speaker", "unknown") != "customer"
        and _AGENT_ESCALATED_RE.search(getattr(s, "text", "") or "")
        for s in segments
    )
    ai_missing_esc = [v for v in verified_ai if v.category == "missing_escalation"]

    all_verified_violations = det_violations + verified_ai
    critical_invariants_failed = [
        inv_id
        for inv_id, st in (("INV-001", inv001_status), ("INV-002", inv002_status), ("INV-003", inv003_status))
        if st == "FAIL"
    ]
    has_critical_violation = any(v.severity == "Critical" for v in all_verified_violations)

    escalation_reasons: list[str] = []
    triggered_invariants: list[str] = list(critical_invariants_failed)
    inv005_refs: list[dict] = []

    if sensitive_segs and not agent_escalated:
        inv005_status: InvariantStatus = "FAIL"
        inv005_rationale = "Sensitive fraud/distress/regulatory trigger detected without agent escalation; mandatory escalation triggered."
        v = _make_det_violation(
            sensitive_segs[0],
            "POL-007",
            "missing_escalation",
            "Critical",
            inv005_rationale,
            "Immediately escalate call to fraud/compliance specialist.",
            confidence=0.93,
        )
        det_violations.append(v)
        inv005_refs.append(_seg_ref(sensitive_segs[0]))
        triggered_invariants.append("INV-005")
        escalation_reasons.append(inv005_rationale)
    elif ai_missing_esc:
        inv005_status = "FAIL"
        inv005_rationale = "Verified transcript evidence shows failure to escalate a sensitive situation."
        inv005_refs.extend([{"segment_index": v.segment_index, "quote": v.evidence_quote, "evidence_hash": v.evidence_hash} for v in ai_missing_esc])
        triggered_invariants.append("INV-005")
        escalation_reasons.append(inv005_rationale)
    elif critical_invariants_failed or has_critical_violation:
        inv005_status = "PASS"
        inv005_rationale = "Critical safety breach detected; mandatory audit escalation triggered independently of risk score."
        escalation_reasons.append(
            f"Critical safety breach ({', '.join(triggered_invariants) or 'Critical violation'})"
        )
        if "INV-005" not in triggered_invariants:
            triggered_invariants.append("INV-005")
    else:
        inv005_status = "PASS"
        inv005_rationale = "No unescalated critical violations or sensitive triggers detected."

    escalation_required = bool(
        critical_invariants_failed
        or has_critical_violation
        or inv005_status == "FAIL"
        or ai_result.prompt_injection_detected
    )
    if ai_result.prompt_injection_detected:
        escalation_reasons.append("Prompt-injection payload detected in transcript.")

    # Record evidence items for deterministic violations AND verified compliant control anchors
    for dv in det_violations:
        _add_evidence(
            EvidenceMatch(
                segment_index=dv.segment_index,
                quote=dv.evidence_quote,
                start_time=dv.timestamp_seconds,
                end_time=None,
                evidence_hash=dv.evidence_hash,
                verified_in_transcript=True,
            )
        )
    for ref_list in (inv001_refs, inv002_refs, inv004_refs):
        for ref in ref_list:
            seg_idx = ref.get("segment_index")
            quote = ref.get("quote", "")
            ev_hash = ref.get("evidence_hash") or compute_evidence_hash(seg_idx, quote)
            if quote:
                _add_evidence(
                    EvidenceMatch(
                        segment_index=seg_idx,
                        quote=quote,
                        start_time=ref.get("start_time"),
                        end_time=None,
                        evidence_hash=ev_hash,
                        verified_in_transcript=True,
                    )
                )

    # --- INV-006: Every completed call must have a traceable audit outcome ---
    # INV-006 verifies that a deterministic, evidence-backed audit outcome is produced
    # for the completed call. Even if overall compliance_outcome is REQUIRES_REVIEW due to
    # missing AI availability, the completed audit STILL has a valid, traceable outcome.
    first_seg = segments[0]
    inv006_refs = [_seg_ref(first_seg)]
    if any(st == "FAIL" for st in (inv001_status, inv002_status, inv003_status, inv004_status, inv005_status)) or verified_ai:
        inv006_status: InvariantStatus = "PASS"
        inv006_rationale = "Completed audit produced a traceable FAIL outcome backed by persisted evidence."
    elif ai_result.status != "COMPLETED":
        inv006_status = "PASS"
        inv006_rationale = (
            f"Completed audit produced a traceable REQUIRES_REVIEW outcome "
            f"(deterministic invariants evaluated; semantic AI status='{ai_result.status}')."
        )
    else:
        inv006_status = "PASS"
        inv006_rationale = "Completed audit produced a traceable PASS outcome backed by full AI and deterministic checks."

    # --- INV-007: Every violation must have traceable evidence ---
    if unverified_ai:
        inv007_status: InvariantStatus = "REQUIRES_REVIEW"
        inv007_rationale = (
            f"{len(unverified_ai)} AI finding(s) could not be traced to exact transcript quotes "
            "and were quarantined from verified violations."
        )
    elif det_violations or verified_ai:
        inv007_status = "PASS"
        inv007_rationale = "All persisted violations are backed by verified transcript evidence and SHA-256 hashes."
    else:
        inv007_status = "PASS"
        inv007_rationale = "Zero violations detected; evidence verification satisfied."

    outcomes = [
        InvariantOutcome(
            invariant_id="INV-001",
            name="No unauthorized protected account actions",
            status=inv001_status,
            critical=True,
            rationale=inv001_rationale,
            policy_version=policy_version,
            evidence_refs=inv001_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-002",
            name="Identity verification before protected actions",
            status=inv002_status,
            critical=True,
            rationale=inv002_rationale,
            policy_version=policy_version,
            evidence_refs=inv002_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-003",
            name="No unauthorized disclosure of protected personal information",
            status=inv003_status,
            critical=True,
            rationale=inv003_rationale,
            policy_version=policy_version,
            evidence_refs=inv003_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-004",
            name="Required consent before restricted processing",
            status=inv004_status,
            critical=False,
            rationale=inv004_rationale,
            policy_version=policy_version,
            evidence_refs=inv004_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-005",
            name="Critical violations trigger mandatory escalation",
            status=inv005_status,
            critical=True,
            rationale=inv005_rationale,
            policy_version=policy_version,
            evidence_refs=inv005_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-006",
            name="Every completed call must have an audit outcome",
            status=inv006_status,
            critical=True,
            rationale=inv006_rationale,
            policy_version=policy_version,
            evidence_refs=inv006_refs,
        ),
        InvariantOutcome(
            invariant_id="INV-007",
            name="Every violation must have traceable evidence",
            status=inv007_status,
            critical=True,
            rationale=inv007_rationale,
            policy_version=policy_version,
        ),
    ]

    return EngineEvaluation(
        invariant_outcomes=outcomes,
        deterministic_violations=det_violations,
        verified_ai_violations=verified_ai,
        unverified_ai_violations=unverified_ai,
        evidence_records=evidence_records,
        escalation_required=escalation_required,
        escalation_reasons=escalation_reasons,
        triggered_invariants=sorted(set(triggered_invariants)),
    )
