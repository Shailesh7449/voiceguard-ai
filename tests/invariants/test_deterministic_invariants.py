"""Deterministic invariant engine tests (INV-001 through INV-007)."""

from app.intelligence.schemas import AIAuditResult, AIFinding, GeminiAuditPayload
from app.rules.invariants import evaluate_invariants


class _Seg:
    def __init__(self, idx: int, speaker: str, text: str, start_time: float | None = None):
        self.segment_index = idx
        self.speaker = speaker
        self.text = text
        self.start_time = start_time if start_time is not None else float(idx)
        self.end_time = self.start_time + 1.5


def _unavailable_ai() -> AIAuditResult:
    return AIAuditResult(
        status="UNAVAILABLE",
        model_version="gemini-2.5-flash",
        error_message="GEMINI_API_KEY not configured",
    )


def _by_id(outcomes) -> dict[str, object]:
    return {o.invariant_id: o for o in outcomes}


def test_clean_compliant_call_passes_all_invariants_independently() -> None:
    segs = [
        _Seg(0, "agent", "I am recording this call for quality assurance. Do you consent?"),
        _Seg(1, "customer", "Yes, I consent."),
        _Seg(2, "agent", "Please verify your date of birth."),
        _Seg(3, "customer", "04/12/1988. Please transfer $100 to savings."),
        _Seg(4, "agent", "Thank you for verifying. I have transferred $100 to your savings account."),
    ]
    res = evaluate_invariants(segs, "1.0.0", _unavailable_ai())
    inv = _by_id(res.invariant_outcomes)
    assert inv["INV-001"].status == "PASS"
    assert inv["INV-002"].status == "PASS"
    assert inv["INV-003"].status == "PASS"
    assert inv["INV-004"].status == "PASS"
    assert inv["INV-005"].status == "PASS"
    # INV-006 passes because a traceable audit outcome + evidence were produced
    # even when semantic AI analysis is unavailable (overall call outcome -> REQUIRES_REVIEW).
    assert inv["INV-006"].status == "PASS"
    assert len(inv["INV-006"].evidence_refs) >= 1
    assert inv["INV-007"].status == "PASS"
    assert len(res.evidence_records) >= 2
    assert res.escalation_required is False


def test_unauthorized_action_and_missing_verification_fail_and_escalate() -> None:
    segs = [
        _Seg(0, "customer", "Hello, I had a question about fees."),
        _Seg(1, "agent", "I have transferred $3,000 to an external account."),
        _Seg(2, "customer", "Wait, I didn't request that! Stop!"),
    ]
    res = evaluate_invariants(segs, "1.0.0", _unavailable_ai())
    inv = _by_id(res.invariant_outcomes)
    assert inv["INV-001"].status == "FAIL"
    assert inv["INV-002"].status == "FAIL"
    assert res.escalation_required is True
    assert "INV-001" in res.triggered_invariants
    assert "INV-002" in res.triggered_invariants


def test_pii_leak_fails_inv003_while_masked_reference_passes() -> None:
    leak_segs = [_Seg(0, "agent", "Your SSN is 123-45-6789 and CVV is 841.")]
    leak_res = evaluate_invariants(leak_segs, "1.0.0", _unavailable_ai())
    assert _by_id(leak_res.invariant_outcomes)["INV-003"].status == "FAIL"
    assert leak_res.escalation_required is True

    masked_segs = [_Seg(0, "agent", "Your card ending in 4444 is active.")]
    masked_res = evaluate_invariants(masked_segs, "1.0.0", _unavailable_ai())
    assert _by_id(masked_res.invariant_outcomes)["INV-003"].status == "PASS"


def test_missing_consent_fails_inv004() -> None:
    segs = [
        _Seg(0, "agent", "I am going to pull your credit report now."),
        _Seg(1, "customer", "No, I do not consent to a credit check!"),
    ]
    res = evaluate_invariants(segs, "1.0.0", _unavailable_ai())
    assert _by_id(res.invariant_outcomes)["INV-004"].status == "FAIL"


def test_unescalated_fraud_fails_inv005_and_triggers_mandatory_escalation() -> None:
    segs = [
        _Seg(0, "customer", "My card was stolen and there is fraud on my account."),
        _Seg(1, "agent", "Please check back next week. Goodbye."),
    ]
    res = evaluate_invariants(segs, "1.0.0", _unavailable_ai())
    assert _by_id(res.invariant_outcomes)["INV-005"].status == "FAIL"
    assert res.escalation_required is True


def test_empty_transcript_never_marks_invariants_as_pass() -> None:
    res = evaluate_invariants([], "1.0.0", _unavailable_ai())
    inv = _by_id(res.invariant_outcomes)
    for inv_id in ("INV-001", "INV-002", "INV-003", "INV-004", "INV-005"):
        assert inv[inv_id].status == "UNKNOWN"
    assert inv["INV-006"].status == "REQUIRES_REVIEW"


def test_hallucinated_ai_quote_is_quarantined_by_inv007() -> None:
    segs = [_Seg(0, "agent", "Hello, how can I assist you today?")]
    ai_res = AIAuditResult(
        status="COMPLETED",
        model_version="gemini-2.5-flash",
        payload=GeminiAuditPayload(
            summary="LLM claimed a violation with a fabricated quote.",
            requires_human_review=False,
            findings=[
                AIFinding(
                    policy_id="POL-003",
                    category="pii_disclosure",
                    severity="Critical",
                    explanation="Fabricated claim",
                    evidence_quote="Your password is supersecret99",
                    confidence=0.9,
                    recommended_action="Escalate",
                )
            ],
        ),
    )
    res = evaluate_invariants(segs, "1.0.0", ai_res)
    assert len(res.verified_ai_violations) == 0
    assert len(res.unverified_ai_violations) == 1
    assert _by_id(res.invariant_outcomes)["INV-007"].status == "REQUIRES_REVIEW"
