"""Phase 2 regression tests: metrics accuracy, denominators, escalation dedup, and path containment."""

from __future__ import annotations

import asyncio
import io
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database.models import AuditRun, Call
from app.ingestion.storage import AudioStorage
from app.intelligence.base import SafetyAuditor
from app.intelligence.schemas import AIAuditResult, GeminiAuditPayload
from app.main import create_app


class _StaticOutcomeAuditor(SafetyAuditor):
    """Deterministic stub returning PASS or REQUIRES_REVIEW without external calls."""

    def __init__(self, *, available: bool = True, requires_review: bool = False) -> None:
        self.available = available
        self.requires_review = requires_review

    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        if not self.available:
            return AIAuditResult(
                status="UNAVAILABLE",
                model_version="stub-offline",
                error_message="Simulated outage",
            )
        return AIAuditResult(
            status="COMPLETED",
            model_version="stub-auditor",
            payload=GeminiAuditPayload(
                summary="Stub summary",
                requires_human_review=self.requires_review,
                findings=[],
            ),
        )


def test_metrics_deduplicate_reaudits_fix_error_rate_and_track_outcomes(tmp_path: Path) -> None:
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'metrics.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="m-admin",
    )
    app = create_app(
        custom_settings=settings,
        custom_auditor=_StaticOutcomeAuditor(available=True, requires_review=False),
    )
    headers = {"X-API-Key": "m-admin"}

    with TestClient(app) as client:
        # 1. Compliant call -> PASS
        c_pass = client.post(
            "/api/v1/calls",
            headers=headers,
            json={
                "transcript_text": (
                    "Agent: Hello, I am recording this call for quality assurance. Do I have your consent to continue?\n"
                    "Customer: Yes, I consent.\n"
                    "Agent: Thank you. Before checking your account, please verify your date of birth and last four digits.\n"
                    "Customer: My date of birth is April 12, 1988, and last four digits are 4444.\n"
                    "Agent: Thank you for verifying. Your card ending in 4444 is active and your current balance is $1,240.50."
                )
            },
        )
        pass_id = c_pass.json()["id"]
        a_pass = client.post(f"/api/v1/calls/{pass_id}/audit", headers=headers)
        assert a_pass.status_code == 201
        assert a_pass.json()["compliance_outcome"] == "PASS"

        # 2. Critical breach call -> FAIL, then re-audited a second time
        c_fail = client.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Your Social Security Number is 123-45-6789."},
        )
        fail_id = c_fail.json()["id"]
        a1 = client.post(
            f"/api/v1/calls/{fail_id}/audit",
            headers=headers,
            json={"idempotency_key": "fail-run-1"},
        )
        a2 = client.post(
            f"/api/v1/calls/{fail_id}/audit",
            headers=headers,
            json={"idempotency_key": "fail-run-2"},
        )
        assert a1.status_code == 201
        assert a2.status_code == 201
        assert a1.json()["id"] != a2.json()["id"]

        # Re-auditing must NOT duplicate unresolved escalations or active Violation Center count
        escs = client.get("/api/v1/escalations", headers=headers).json()["items"]
        assert len(escs) == 1
        assert escs[0]["status"] == "OPEN"
        esc_id = escs[0]["id"]

        latest_viols = client.get("/api/v1/violations", headers=headers).json()
        all_viols = client.get("/api/v1/violations?latest_only=false", headers=headers).json()
        assert latest_viols["total"] == 1
        assert all_viols["total"] == 2

        # 3. Silent 1.5s audio call -> EMPTY_AUDIO & UNKNOWN outcome
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * int(16000 * 1.5))
        c_empty = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("silence.wav", buf.getvalue(), "audio/wav")},
        )
        assert c_empty.status_code == 201
        empty_id = c_empty.json()["id"]
        a_empty = client.post(f"/api/v1/calls/{empty_id}/audit", headers=headers)
        assert a_empty.json()["compliance_outcome"] == "UNKNOWN"

        # 4. Call with FAILED AuditRun to test exact percentage error_rate
        c_err = client.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Standard greeting with no issues."},
        )
        err_call_id = c_err.json()["id"]
        with app.state.session_factory() as db:
            now = datetime.now(timezone.utc)
            db.add(
                AuditRun(
                    id="audit_forced_fail",
                    call_id=err_call_id,
                    idempotency_key="forced-fail-run",
                    status="FAILED",
                    policy_version="1.0.0",
                    model_version="stub",
                    started_at=now - timedelta(milliseconds=50),
                    completed_at=now,
                )
            )
            db.commit()

        # Acknowledge escalation (still unresolved -> counted in open_escalations)
        ack = client.post(f"/api/v1/escalations/{esc_id}/acknowledge", headers=headers)
        assert ack.status_code == 200
        assert ack.json()["status"] == "ACKNOWLEDGED"

        m = client.get("/api/v1/metrics/overview", headers=headers).json()
        # 4 completed runs (1 pass + 2 fail runs on same call + 1 unknown) + 1 failed run = 5 finished runs
        # error_rate = 1 / 5 * 100 = 20.0 (NOT 0.2)
        assert m["completed_audits"] == 4
        assert m["failed_audits"] == 1
        assert m["error_rate"] == 20.0

        # Unique evaluated calls: pass_id (PASS), fail_id (FAIL), empty_id (UNKNOWN) -> denominator = 3
        assert m["compliance_rate_denominator"] == 3
        assert m["unknown_outcome_calls"] == 1
        assert m["compliance_rate"] == 33.33

        # Re-audited call is NOT double-counted in violations or risk distribution
        assert m["total_violations"] == 1
        assert m["critical_violations"] == 1
        assert sum(m["risk_distribution"].values()) == 3
        assert m["p99_audit_latency_ms"] >= m["p95_audit_latency_ms"] >= m["p50_audit_latency_ms"]

        # Acknowledged escalation still counts as unresolved
        assert m["open_escalations"] == 1

        # Resolve twice preserves first resolved_at timestamp cleanly and clears open_escalations
        r1 = client.post(f"/api/v1/escalations/{esc_id}/resolve", headers=headers)
        r2 = client.post(f"/api/v1/escalations/{esc_id}/resolve", headers=headers)
        assert r1.json()["resolved_at"] == r2.json()["resolved_at"]
        assert client.get("/api/v1/metrics/overview", headers=headers).json()["open_escalations"] == 0


@pytest.mark.asyncio
async def test_concurrent_reaudits_cannot_create_duplicate_unresolved_escalations(tmp_path: Path) -> None:
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'conc_esc.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="c-admin",
    )
    app = create_app(
        custom_settings=settings,
        custom_auditor=_StaticOutcomeAuditor(available=True),
    )
    headers = {"X-API-Key": "c-admin"}

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Your SSN is 123-45-6789."},
        )
        call_id = resp.json()["id"]

        # Insert two distinct PENDING runs directly to exercise true concurrent _run_pipeline race
        with app.state.session_factory() as db:
            db.add_all(
                [
                    AuditRun(
                        id="audit_conc_a",
                        call_id=call_id,
                        idempotency_key="conc-a",
                        status="PENDING",
                        policy_version="1.0.0",
                        model_version="stub-auditor",
                    ),
                    AuditRun(
                        id="audit_conc_b",
                        call_id=call_id,
                        idempotency_key="conc-b",
                        status="PENDING",
                        policy_version="1.0.0",
                        model_version="stub-auditor",
                    ),
                ]
            )
            db.commit()

        await asyncio.gather(
            app.state.audit_service.execute_audit_run("audit_conc_a", worker_id="w2"),
            app.state.audit_service.execute_audit_run("audit_conc_b", worker_id="w3"),
        )

        escs = client.get("/api/v1/escalations", headers=headers).json()["items"]
        assert len(escs) == 1


def test_path_is_relative_to_blocks_sibling_prefix_bypass(tmp_path: Path) -> None:
    storage_dir = tmp_path / "audio"
    sibling_dir = tmp_path / "audio_evil"
    sibling_dir.mkdir(parents=True, exist_ok=True)
    evil_file = sibling_dir / "spoof.wav"
    evil_file.write_bytes(b"RIFF1234WAVE")

    storage = AudioStorage(storage_dir)
    with pytest.raises(ValueError, match="escaped"):
        storage._resolve_target("../audio_evil/spoof", ".wav")

    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'path.db').as_posix()}",
        audio_storage_dir=storage_dir,
        api_key_admin="p-admin",
    )
    app = create_app(custom_settings=settings)
    headers = {"X-API-Key": "p-admin"}
    with TestClient(app) as client:
        cid = client.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Hello."},
        ).json()["id"]
        with app.state.session_factory() as db:
            db_call = db.get(Call, cid)
            assert db_call is not None
            db_call.audio_path = str(evil_file)
            db.commit()

        res = client.get(f"/api/v1/calls/{cid}/audio", headers=headers)
        assert res.status_code == 403


def test_demo_overview_computes_p99_unresolved_escalations_and_dynamic_stt(tmp_path: Path) -> None:
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'demo_m.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
    )
    with TestClient(create_app(custom_settings=settings)) as client:
        m = client.get("/api/v1/demo/metrics/overview").json()
        assert m["p99_audit_latency_ms"] >= m["p95_audit_latency_ms"] >= m["p50_audit_latency_ms"]
        # Demo catalog has 2 OPEN + 1 ACKNOWLEDGED unresolved escalation = 3
        assert m["open_escalations"] == 3
        assert m["compliance_rate_denominator"] == 5
        # Dynamic average of WAV (1739.09ms) and MP3 (593.14ms) = 1166.12ms
        assert m["transcription_summary"]["completed"] == 2
        assert m["transcription_summary"]["avg_latency_ms"] == 1166.12
