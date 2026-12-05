"""End-to-end tests for async audio auto-processing, fraud detection, dual scoring, and context safety."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.intelligence.base import SafetyAuditor
from app.intelligence.schemas import AIAuditResult, AIFraudFinding, GeminiAuditPayload
from app.main import create_app


class _OfflineAuditor(SafetyAuditor):
    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        return AIAuditResult(
            status="UNAVAILABLE",
            model_version="offline-stub",
            error_message="Gemini simulated outage",
        )


class _CleanPassAuditor(SafetyAuditor):
    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        return AIAuditResult(
            status="COMPLETED",
            model_version="clean-stub",
            payload=GeminiAuditPayload(
                summary="Stub clean assessment.",
                requires_human_review=False,
                findings=[],
                fraud_findings=[],
            ),
        )


def test_auto_process_mp3_upload_runs_end_to_end_without_blocking(tmp_path: Path) -> None:
    """Verify auto_process=true enqueues Faster-Whisper + Fraud + Audit on worker pool and reaches COMPLETED/REQUIRES_REVIEW."""
    repo_root = Path(__file__).resolve().parents[2]
    mp3_bytes = (repo_root / "datasets" / "audio" / "sample_compliant.mp3").read_bytes()

    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'auto_mp3.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="auto-admin-key",
        whisper_model_size="base",
        whisper_device="cpu",
        whisper_compute_type="int8",
    )
    headers = {"X-API-Key": "auto-admin-key"}

    with TestClient(create_app(custom_settings=settings, custom_auditor=_CleanPassAuditor())) as client:
        resp = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("sample_compliant.mp3", mp3_bytes, "audio/mpeg")},
            data={"external_call_id": "AUTO-MP3-001", "language": "auto"},
        )
        assert resp.status_code == 201
        call_id = resp.json()["id"]

        # Poll GET /api/v1/calls/{call_id} just like CallInspectorPage does
        deadline = time.monotonic() + 30.0
        call_data = resp.json()
        while time.monotonic() < deadline:
            call_data = client.get(f"/api/v1/calls/{call_id}", headers=headers).json()
            if call_data["status"] in ("COMPLETED", "REQUIRES_REVIEW", "TRANSCRIPTION_FAILED", "AUDIT_FAILED"):
                break
            time.sleep(0.2)

        assert call_data["status"] in ("COMPLETED", "REQUIRES_REVIEW")
        assert call_data["transcription_status"] == "COMPLETED"
        assert call_data["language"] == "en"
        assert call_data["language_probability"] is not None
        assert call_data["segment_count"] >= 1
        assert len(call_data["audit_runs"]) == 1

        audit = client.get(
            f"/api/v1/audits/{call_data['audit_runs'][0]['id']}",
            headers=headers,
        ).json()
        assert audit["status"] == "COMPLETED"
        assert audit["fraud_risk_score"] == 0.0
        assert audit["fraud_findings"] == []


def test_fraud_engine_detects_bank_impersonation_otp_safe_account_and_secrecy(tmp_path: Path) -> None:
    """Verify bank scam patterns produce Critical fraud_risk_score, verified evidence, and escalation."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'scam.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="scam-admin-key",
    )
    headers = {"X-API-Key": "scam-admin-key"}

    bank_scam_transcript = [
        {"speaker": "unknown", "start_time": 3.08, "end_time": 5.88, "text": "This is Daniel from the Northbridge Bank fraud team."},
        {"speaker": "unknown", "start_time": 49.68, "end_time": 54.32, "text": "I've sent a 6 digit code to your mobile, can you read it back?"},
        {"speaker": "unknown", "start_time": 54.32, "end_time": 57.96, "text": "Let me see, it's 492-817."},
        {"speaker": "unknown", "start_time": 60.96, "end_time": 69.04, "text": "Now, to stop the criminals reaching your money, we need to move your balance into a temporary safe account in your name."},
        {"speaker": "unknown", "start_time": 92.48, "end_time": 95.28, "text": "And please don't mention this to branch staff."},
    ]

    with TestClient(create_app(custom_settings=settings, custom_auditor=_CleanPassAuditor())) as client:
        c = client.post(
            "/api/v1/calls",
            headers=headers,
            json={"external_call_id": "BANK-SCAM-CTX", "segments": bank_scam_transcript},
        ).json()
        aud = client.post(f"/api/v1/calls/{c['id']}/audit", headers=headers).json()

        assert aud["status"] == "COMPLETED"
        assert aud["compliance_outcome"] == "FAIL"
        assert aud["fraud_risk_score"] >= 75.0
        assert aud["fraud_risk_level"] == "Critical"
        assert aud["escalation_required"] is True

        cats = {f["category"] for f in aud["fraud_findings"]}
        assert {"otp_pin_harvesting", "safe_account_scam", "coercion_secrecy", "bank_impersonation"} <= cats
        for ff in aud["fraud_findings"]:
            assert ff["verified_in_transcript"] is True
            assert ff["start_time"] is not None
            assert ff["confidence_source"] in ("heuristic", "model_reported")


def test_customer_reporting_fraud_and_benign_podcast_never_flagged_as_fraud(tmp_path: Path) -> None:
    """Context safety: customer reporting a scam or a benign podcast must NOT be classified as fraud."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'ctx.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="ctx-admin-key",
    )
    headers = {"X-API-Key": "ctx-admin-key"}

    with TestClient(create_app(custom_settings=settings, custom_auditor=_CleanPassAuditor())) as client:
        # 1. Victim reporting external bank scam -> fraud_risk_score == 0.0 + agent escalates properly
        victim_call = client.post(
            "/api/v1/calls",
            headers=headers,
            json={
                "transcript_text": (
                    "Agent: Hello, this call is recorded. Do you consent?\n"
                    "Customer: Yes, I consent. Someone called me pretending to be from the bank fraud team and asked for my OTP and safe account transfer.\n"
                    "Agent: Thank you for reporting that. We will never ask you for your OTP. I am escalating this to our fraud team now."
                )
            },
        ).json()
        a_victim = client.post(f"/api/v1/calls/{victim_call['id']}/audit", headers=headers).json()
        assert a_victim["fraud_risk_score"] == 0.0
        assert a_victim["fraud_findings"] == []

        # 2. Casual website/podcast transcript with banking-adjacent words -> zero fraud false positives
        podcast_call = client.post(
            "/api/v1/calls",
            headers=headers,
            json={
                "transcript_text": (
                    "Hello everyone, my website crashed with our hosting provider and I am moving files to a backup account.\n"
                    "The code for the podcast episode is available on the blog today."
                )
            },
        ).json()
        a_pod = client.post(f"/api/v1/calls/{podcast_call['id']}/audit", headers=headers).json()
        assert a_pod["fraud_risk_score"] == 0.0
        assert a_pod["fraud_findings"] == []


def test_upi_scam_and_phishing_detected_and_gemini_outage_safe(tmp_path: Path) -> None:
    """Verify UPI/phishing fraud signals still score & escalate even when Gemini API is UNAVAILABLE."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'upi.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="upi-admin-key",
    )
    headers = {"X-API-Key": "upi-admin-key"}

    with TestClient(create_app(custom_settings=settings, custom_auditor=_OfflineAuditor())) as client:
        c = client.post(
            "/api/v1/calls",
            headers=headers,
            json={
                "transcript_text": (
                    "Caller: Your KYC is expired and will be blocked today, update immediately.\n"
                    "Caller: Scan the QR code to receive your refund or enter your UPI PIN to receive the amount."
                )
            },
        ).json()
        aud = client.post(f"/api/v1/calls/{c['id']}/audit", headers=headers).json()
        assert aud["fraud_risk_score"] >= 75.0
        assert aud["compliance_outcome"] == "FAIL"
        assert aud["escalation_required"] is True
        cats = {f["category"] for f in aud["fraud_findings"]}
        assert "upi_payment_scam" in cats


def test_failed_transcription_sets_transcription_failed_state(tmp_path: Path) -> None:
    """Ensure corrupted WAV never passes audit and explicitly enters TRANSCRIPTION_FAILED."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'bad.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="bad-admin-key",
    )
    headers = {"X-API-Key": "bad-admin-key"}
    corrupt_wav = b"RIFF\x24\x00\x00\x00WAVEcorrupted_payload_bytes"

    with TestClient(create_app(custom_settings=settings)) as client:
        c = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("corrupt.wav", corrupt_wav, "audio/wav")},
        ).json()
        aud = client.post(f"/api/v1/calls/{c['id']}/audit", headers=headers).json()
        assert aud["status"] == "FAILED"
        call_after = client.get(f"/api/v1/calls/{c['id']}", headers=headers).json()
        assert call_after["status"] == "TRANSCRIPTION_FAILED"
        assert call_after["transcription_status"] == "FAILED"


class _AIFraudStubAuditor(SafetyAuditor):
    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        return AIAuditResult(
            status="COMPLETED",
            model_version="ai-fraud-stub",
            payload=GeminiAuditPayload(
                summary="AI fraud stub.",
                requires_human_review=True,
                findings=[],
                fraud_findings=[
                    AIFraudFinding(
                        category="bank_impersonation",
                        severity="Critical",
                        explanation="Verified AI fraud finding without explicit speaker field.",
                        evidence_quote="Please share the remote access code right now.",
                        speaker="",
                        timestamp_seconds=1.0,
                        confidence=0.91,
                        recommended_action="Disconnect immediately.",
                        related_policy_or_invariant="INV-005",
                    ),
                    AIFraudFinding(
                        category="phishing_link",
                        severity="High",
                        explanation="Hallucinated quote that must be rejected cleanly.",
                        evidence_quote="Click http://evil-example.invalid/never-spoken",
                        speaker="caller",
                        timestamp_seconds=2.0,
                        confidence=0.88,
                        recommended_action="Ignore.",
                        related_policy_or_invariant="POL-006",
                    ),
                ],
            ),
        )


def test_ai_fraud_findings_verified_and_hallucinations_rejected(tmp_path: Path) -> None:
    """Verify EvidenceMatch integration on Gemini fraud_findings accepts verbatim quotes and drops hallucinations."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'aifraud.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="aifraud-admin-key",
    )
    headers = {"X-API-Key": "aifraud-admin-key"}

    with TestClient(create_app(custom_settings=settings, custom_auditor=_AIFraudStubAuditor())) as client:
        c = client.post(
            "/api/v1/calls",
            headers=headers,
            json={
                "transcript_text": (
                    "Caller: Please share the remote access code right now.\n"
                    "Customer: Why do you need that?"
                )
            },
        ).json()
        aud = client.post(f"/api/v1/calls/{c['id']}/audit", headers=headers).json()
        assert aud["status"] == "COMPLETED"
        assert aud["compliance_outcome"] == "FAIL"
        assert aud["fraud_risk_score"] >= 75.0
        quotes = {f["evidence_quote"] for f in aud["fraud_findings"]}
        assert "Please share the remote access code right now." in quotes
        assert "Click http://evil-example.invalid/never-spoken" not in quotes
        ai_items = [f for f in aud["fraud_findings"] if f["detection_method"] == "ai"]
        assert len(ai_items) == 1
        assert ai_items[0]["speaker"] == "customer"
