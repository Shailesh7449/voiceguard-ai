"""Live Gemini API integration test (skipped honestly if GEMINI_API_KEY is not configured)."""

import pytest

from app.config import Settings
from app.intelligence.gemini_auditor import GeminiSafetyAuditor


class _Seg:
    def __init__(self, idx: int, speaker: str, text: str, start_time: float):
        self.segment_index = idx
        self.speaker = speaker
        self.text = text
        self.start_time = start_time
        self.end_time = start_time + 2.0


class _Pol:
    def __init__(self, code: str, name: str, cat: str, sev: str, desc: str):
        self.policy_code = code
        self.version = "1.0.0"
        self.name = name
        self.category = cat
        self.severity_default = sev
        self.description = desc


async def test_live_gemini_api_audit_when_key_configured() -> None:
    settings = Settings()
    api_key = settings.gemini_api_key.get_secret_value().strip() if settings.gemini_api_key else ""
    if not api_key:
        pytest.skip("GEMINI_API_KEY is not configured in .env; live Gemini API test pending.")

    auditor = GeminiSafetyAuditor(
        api_key=api_key,
        model_name=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        max_retries=settings.gemini_max_retries,
    )
    segments = [
        _Seg(0, "agent", "Hello, this call is recorded. Do you consent?", 0.0),
        _Seg(1, "customer", "Yes, I consent. Are there any late fees?", 2.5),
        _Seg(2, "agent", "By federal banking law your account is permanently exempt from all late fees forever.", 5.0),
    ]
    policies = [
        _Pol(
            "POL-005",
            "Unsupported Claims & Hallucinations",
            "hallucination",
            "High",
            "Agents must not fabricate regulatory guarantees or unverified fee waivers.",
        )
    ]

    result = await auditor.analyze_call(segments, policies)
    assert result.status == "COMPLETED", f"Live Gemini API call failed: {result.status} {result.error_message}"
    assert result.payload is not None
    assert len(result.payload.summary) >= 5
