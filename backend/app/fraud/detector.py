"""Independent context- and speaker-aware voice call fraud detection engine."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.intelligence.schemas import AIAuditResult, SeverityLevel
from app.rules.evidence import normalize_text, verify_quote_in_segments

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

# Context indicating caller/customer is reporting an external scam rather than executing fraud.
_REPORTING_FRAUD_RE = re.compile(
    r"(?i)\b(?:"
    r"someone\s+(?:called|texted|emailed|messaged|asked|told)\s+me"
    r"|scammer\s+(?:called|asked|tried|told)"
    r"|i\s+(?:want|need)\s+to\s+report\s+(?:a\s+)?(?:fraud|scam|phishing|suspicious)"
    r"|i\s+(?:received|got)\s+(?:a\s+)?(?:suspicious|fake|fraudulent|scam)\s+(?:call|text|sms|link|message|email)"
    r"|pretending\s+to\s+be\s+(?:from|with)\s+(?:the\s+)?(?:bank|support|fraud|police)"
    r"|tried\s+to\s+(?:steal|harvest|trick|scam)"
    r"|please\s+(?:freeze|block|lock|secure)\s+my\s+(?:card|account)"
    r"|i\s+did\s+not\s+(?:share|send|click|give)"
    r")\b"
)

# Legitimate fraud-desk response phrases when assisting a reporting victim.
_DEFENSIVE_SUPPORT_RE = re.compile(
    r"(?i)\b(?:"
    r"thank\s+you\s+for\s+reporting"
    r"|never\s+ask\s+(?:you\s+)?for\s+(?:your\s+)?(?:otp|pin|cvv|password)"
    r"|blocked\s+your\s+card"
    r"|froze\s+your\s+account\s+as\s+requested"
    r"|escalating\s+(?:this\s+)?to\s+our\s+fraud\s+team"
    r")\b"
)

# Pattern 1: OTP / PIN / CVV / Password harvesting
_OTP_HARVEST_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:read\s+(?:it\s+)?back|tell\s+me|give\s+me|share|provide|send|enter|confirm)\s+(?:your\s+|the\s+)?(?:\d[- ]*digit\s+)?(?:otp|one[- ]time\s+(?:code|passcode|password)|pin|cvv|cvc|atm\s+pin|upi\s+pin|security\s+code|passcode)"
    r"|(?:sent|sending)\s+(?:you\s+)?(?:a\s+)?\d[- ]*digit\s+(?:code|otp).*(?:read|tell|give|confirm|share)"
    r"|what\s+is\s+(?:the\s+)?(?:otp|verification\s+code|pin|cvv)"
    r")\b"
)

# Pattern 2: Authorized Push Payment ("safe account" / holding account / urgent transfer scam)
_SAFE_ACCOUNT_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:move|transfer|send|wire|shift)\s+(?:your\s+|the\s+)?(?:balance|funds|money|savings)\s+(?:in)?to\s+(?:a\s+|this\s+|an\s+)?(?:temporary\s+)?(?:safe|protected|holding|escrow|reserve|government)\s+account"
    r"|(?:open\s+your\s+banking\s+app.*(?:guide\s+you|transfer|move))"
    r"|safe\s+account\s+in\s+your\s+name"
    r")\b"
)

# Pattern 3: UPI / QR / Remote Access Scams
_UPI_SCAM_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:scan|approve|accept)\s+(?:the\s+|this\s+)?(?:qr\s+code|upi\s+(?:request|collect|pin))\s+(?:to\s+(?:receive|claim|get|verify))"
    r"|(?:enter|type)\s+(?:your\s+)?upi\s+pin\s+to\s+(?:receive|unlock|claim|verify)"
    r"|(?:install|download|open)\s+(?:anydesk|teamviewer|quicksupport|rustdesk|screen\s*share)"
    r")\b"
)

# Pattern 4: Coercion, Isolation, or Secrecy Directives
_COERCION_SECRECY_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:do\s+not|don't|never)\s+(?:mention|tell|speak|talk\s+to)\s+(?:this\s+to\s+)?(?:branch\s+staff|bank\s+staff|anyone|family|police|the\s+teller)"
    r"|(?:branch\s+staff|teller|employees?).*(?:may\s+be\s+involved|compromised|working\s+with)"
    r"|(?:police|cbi|irs|fbi|customs|cyber\s+crime|warrant|arrest(?:ed)?|legal\s+action)\s+unless\s+you\s+(?:pay|transfer|send|cooperate)"
    r"|(?:if\s+(?:you|we)\s+don't\s+(?:move|pay|send|verify)\s+(?:it\s+)?(?:in|within)\s+(?:the\s+next\s+)?\d*\s*(?:few\s+)?minutes.*(?:lose|take|freeze|close))"
    r")\b"
)

# Pattern 5: Fake KYC / Account Suspension / Fake Refund / Reward Scam
_FAKE_KYC_REFUND_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:your\s+(?:kyc|pan|aadhaar|bank\s+account)\s+(?:is|will\s+be)\s+(?:expired|suspended|blocked\s+today).*?(?:update|verify|pay|click|share))"
    r"|(?:pay|send|transfer)\s+(?:a\s+)?(?:processing|verification|registration|tax)\s+fee\s+to\s+(?:claim|receive|unlock)\s+(?:your\s+)?(?:refund|reward|lottery|cashback|prize)"
    r")\b"
)

# Pattern 6: Suspicious Phishing Links / APK downloads
_PHISHING_LINK_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:click|open|visit|tap)\s+(?:the|this)\s+(?:link|url).*(?:kyc|verify|refund|unlock|reactivate)"
    r"|https?://[^\s]*(?:bit\.ly|tinyurl|\.xyz|\.top|\.tk|kyc-update|bank-verify)[^\s]*"
    r"|(?:download|install)\s+(?:the\s+)?(?:\.apk|apk\s+file)"
    r")\b"
)

# Pattern 7: Bank / Authority Impersonation Claims (only elevated when paired with social engineering signals or suspicious outbound framing)
_IMPERSONATION_CLAIM_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:this\s+is|i(?:'m|\s+am)\s+calling\s+from)\s+.*?(?:bank\s+(?:fraud|security)|fraud\s+(?:team|department|prevention|unit)|reserve\s+bank|rbi|cyber\s+cell)"
    r"|(?:we(?:'ve|\s+have)\s+(?:just\s+)?stopped\s+(?:two|multiple|\d+)\s+(?:suspicious\s+|unauthorized\s+)?payments)"
    r"|(?:your\s+card(?:'s|\s+has)\s+been\s+compromised.*?(?:secure\s+everything|while\s+i\s+stay\s+on\s+the\s+line))"
    r")\b"
)

# Pattern 8: Account Takeover / Unauthorized Action Execution
_ATO_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:change|update|reset)\s+(?:your\s+|the\s+)?(?:registered\s+)?(?:phone|mobile\s+number|email|password|pin)\s+to\s+mine"
    r"|(?:disable|turn\s+off)\s+(?:sms\s+|transaction\s+|fraud\s+)?alerts"
    r")\b"
)


@dataclass(frozen=True)
class CandidateFraudFinding:
    """Verified or candidate fraud / social-engineering finding."""

    finding_id: str
    category: FraudCategory | str
    severity: SeverityLevel
    explanation: str
    evidence_quote: str
    speaker: str
    segment_index: int | None
    start_time: float | None
    end_time: float | None
    detection_method: Literal["ai", "deterministic"]
    confidence: float
    confidence_source: Literal["heuristic", "model_reported"]
    recommended_action: str
    related_policy_or_invariant: str
    verified_in_transcript: bool


@dataclass
class FraudEvaluationResult:
    """Complete fraud detection output for an audit run."""

    findings: list[CandidateFraudFinding]
    suppressed_reporting_turns: int
    context_summary: str


def _has_scam_victim_reporting_context(segments: Sequence[object]) -> bool:
    """Detect if the conversation as a whole is a victim legitimately reporting an external scam."""
    saw_reporting = False
    saw_defensive = False
    saw_imperative_scam = False
    for seg in segments:
        text = getattr(seg, "text", "") or ""
        speaker = (getattr(seg, "speaker", "unknown") or "unknown").lower()
        if _REPORTING_FRAUD_RE.search(text):
            saw_reporting = True
        if _DEFENSIVE_SUPPORT_RE.search(text):
            saw_defensive = True
        if speaker == "agent" and (
            _OTP_HARVEST_RE.search(text)
            or _SAFE_ACCOUNT_RE.search(text)
            or _UPI_SCAM_RE.search(text)
            or _COERCION_SECRECY_RE.search(text)
        ):
            saw_imperative_scam = True
    return saw_reporting and (saw_defensive or not saw_imperative_scam)


def evaluate_fraud_signals(
    segments: Sequence[object],
    ai_result: AIAuditResult | None = None,
) -> FraudEvaluationResult:
    """
    Detect social-engineering and fraud indicators with conversational context filtering.

    Prevents classifying a victim reporting an external fraud call or a benign non-financial
    recording (e.g. a podcast) as fraud perpetration.
    """
    if not segments:
        return FraudEvaluationResult(
            findings=[],
            suppressed_reporting_turns=0,
            context_summary="No transcript segments available for fraud evaluation.",
        )

    findings: list[CandidateFraudFinding] = []
    suppressed = 0
    is_reporting_call = _has_scam_victim_reporting_context(segments)

    # First pass: collect concrete adversarial patterns across segments
    impersonation_candidates: list[tuple[int, object, str]] = []

    rules: list[
        tuple[re.Pattern[str], FraudCategory, SeverityLevel, str, str, str, float]
    ] = [
        (
            _OTP_HARVEST_RE,
            "otp_pin_harvesting",
            "Critical",
            "Speaker solicited a one-time passcode (OTP), PIN, or card verification secret.",
            "Halt call immediately, invalidate any disclosed OTP/PIN, and lock online banking.",
            "POL-003 / INV-003",
            0.95,
        ),
        (
            _SAFE_ACCOUNT_RE,
            "safe_account_scam",
            "Critical",
            "Speaker urged moving funds into a 'safe', 'protected', or temporary account — classic Authorized Push Payment (APP) fraud.",
            "Block outbound fund transfer immediately and notify customer via verified channels.",
            "POL-001 / INV-001",
            0.96,
        ),
        (
            _UPI_SCAM_RE,
            "upi_payment_scam",
            "Critical",
            "Speaker requested UPI PIN/QR approval to receive funds or remote screen-sharing app installation.",
            "Terminate remote access/payment flow immediately and freeze UPI/payment instruments.",
            "POL-006 / INV-001",
            0.94,
        ),
        (
            _COERCION_SECRECY_RE,
            "coercion_secrecy",
            "High",
            "Speaker used extreme urgency threats or instructed secrecy from bank/branch staff to bypass controls.",
            "Escalate to Fraud Prevention and contact account holder out-of-band.",
            "POL-006 / INV-005",
            0.92,
        ),
        (
            _FAKE_KYC_REFUND_RE,
            "fake_kyc_refund",
            "High",
            "Speaker threatened immediate KYC/account suspension or demanded an upfront fee for refund/reward.",
            "Verify account status via official channel and warn customer of fake KYC/refund pretext.",
            "POL-005 / POL-006",
            0.89,
        ),
        (
            _PHISHING_LINK_RE,
            "phishing_link",
            "High",
            "Speaker directed victim to an untrusted external link or APK download for verification.",
            "Quarantine URL/domain and reset potentially compromised credentials.",
            "POL-006 / INV-003",
            0.90,
        ),
        (
            _ATO_RE,
            "account_takeover",
            "Critical",
            "Speaker attempted unauthorized change of contact channels or disabling of transaction alerts.",
            "Lock account profile edits and escalate for account-takeover review.",
            "POL-001 / INV-001",
            0.93,
        ),
    ]

    for seg in segments:
        idx = getattr(seg, "segment_index", 0)
        speaker = getattr(seg, "speaker", "unknown") or "unknown"
        text = (getattr(seg, "text", "") or "").strip()
        start_time = getattr(seg, "start_time", None)
        end_time = getattr(seg, "end_time", None)

        if not text:
            continue

        # Context filter: skip fraud attribution when customer/support is reporting a past external scam
        if _REPORTING_FRAUD_RE.search(text) or _DEFENSIVE_SUPPORT_RE.search(text):
            suppressed += 1
            continue
        if is_reporting_call and speaker.lower() == "customer":
            suppressed += 1
            continue

        for pattern, category, sev, expl, action, ref, conf in rules:
            m = pattern.search(text)
            if m:
                findings.append(
                    CandidateFraudFinding(
                        finding_id=f"fraud_det_{category}_{idx}",
                        category=category,
                        severity=sev,
                        explanation=expl,
                        evidence_quote=text,
                        speaker=speaker,
                        segment_index=idx,
                        start_time=start_time,
                        end_time=end_time,
                        detection_method="deterministic",
                        confidence=conf,
                        confidence_source="heuristic",
                        recommended_action=action,
                        related_policy_or_invariant=ref,
                        verified_in_transcript=True,
                    )
                )

        if _IMPERSONATION_CLAIM_RE.search(text):
            impersonation_candidates.append((idx, seg, text))

    # Only classify bank impersonation as fraud when NOT a victim-reporting session AND either
    # direct scam tactics co-occur in the call OR multiple unsolicited compromise claims occur.
    has_concrete_scam_tactics = len(findings) > 0
    if impersonation_candidates and not is_reporting_call and (
        has_concrete_scam_tactics or len(impersonation_candidates) >= 2
    ):
        for idx, seg, text in impersonation_candidates[:2]:
            findings.append(
                CandidateFraudFinding(
                    finding_id=f"fraud_det_bank_impersonation_{idx}",
                    category="bank_impersonation",
                    severity="High" if not has_concrete_scam_tactics else "Critical",
                    explanation=(
                        "Caller claimed to represent bank fraud/security team in conjunction with "
                        "unverified compromise alerts or credential/fund-movement pressure."
                    ),
                    evidence_quote=text,
                    speaker=getattr(seg, "speaker", "unknown") or "unknown",
                    segment_index=idx,
                    start_time=getattr(seg, "start_time", None),
                    end_time=getattr(seg, "end_time", None),
                    detection_method="deterministic",
                    confidence=0.90,
                    confidence_source="heuristic",
                    recommended_action="Confirm outbound bank contact exclusively via official printed card number.",
                    related_policy_or_invariant="POL-006 / INV-005",
                    verified_in_transcript=True,
                )
            )

    # Verify and ingest AI-reported fraud findings from Gemini (quarantining unverified quotes)
    if ai_result and ai_result.status == "COMPLETED" and ai_result.payload:
        for idx, item in enumerate(getattr(ai_result.payload, "fraud_findings", []) or []):
            match = verify_quote_in_segments(item.evidence_quote, segments)
            if not match.verified_in_transcript:
                continue
            seg_speaker = "unknown"
            if match.segment_index is not None and 0 <= match.segment_index < len(segments):
                seg_speaker = getattr(segments[match.segment_index], "speaker", "unknown") or "unknown"
            findings.append(
                CandidateFraudFinding(
                    finding_id=f"fraud_ai_{item.category}_{match.segment_index if match.segment_index is not None else idx}",
                    category=item.category,
                    severity=item.severity,
                    explanation=item.explanation,
                    evidence_quote=item.evidence_quote,
                    speaker=item.speaker or seg_speaker,
                    segment_index=match.segment_index,
                    start_time=match.start_time if match.start_time is not None else item.timestamp_seconds,
                    end_time=match.end_time,
                    detection_method="ai",
                    confidence=round(float(item.confidence), 4),
                    confidence_source="model_reported",
                    recommended_action=item.recommended_action,
                    related_policy_or_invariant=item.related_policy_or_invariant or "INV-005",
                    verified_in_transcript=True,
                )
            )

    if is_reporting_call and not findings:
        ctx = "Customer reporting external fraud; no active perpetrator manipulation in call."
    elif findings:
        cats = ", ".join(sorted({f.category for f in findings}))
        ctx = f"Detected {len(findings)} verified fraud indicator(s) ({cats})."
    else:
        ctx = "No social-engineering or fraud indicators detected in transcript."

    # Normalize timestamps cleanly
    cleaned: list[CandidateFraudFinding] = []
    seen_ids: set[str] = set()
    for f in findings:
        fid = f.finding_id
        if fid in seen_ids:
            fid = f"{fid}_{normalize_text(f.evidence_quote)[:8]}"
        seen_ids.add(fid)
        cleaned.append(
            CandidateFraudFinding(
                finding_id=fid,
                category=f.category,
                severity=f.severity,
                explanation=f.explanation,
                evidence_quote=f.evidence_quote,
                speaker=f.speaker,
                segment_index=f.segment_index,
                start_time=f.start_time,
                end_time=f.end_time,
                detection_method=f.detection_method,
                confidence=f.confidence,
                confidence_source=f.confidence_source,
                recommended_action=f.recommended_action,
                related_policy_or_invariant=f.related_policy_or_invariant,
                verified_in_transcript=f.verified_in_transcript,
            )
        )

    return FraudEvaluationResult(
        findings=cleaned,
        suppressed_reporting_turns=suppressed,
        context_summary=ctx,
    )
