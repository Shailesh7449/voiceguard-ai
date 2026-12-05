"""Security and isolation tests for Recruiter Demo Mode."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_demo_mode_endpoints_work_without_auth_and_are_read_only_and_isolated(
    tmp_path: Path,
) -> None:
    secret_gemini = "AIzaSySecretDemoIsolationTestKey123456"
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'demo_iso.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_auth_enabled=True,
        api_key_admin="prod-admin-secret-key",
        api_key_viewer="prod-viewer-secret-key",
        gemini_api_key=secret_gemini,  # type: ignore[arg-type]
    )
    admin_headers = {"X-API-Key": "prod-admin-secret-key"}

    with TestClient(create_app(custom_settings=settings)) as client:
        # 1. Seed a real private call in the production DB
        real_call = client.post(
            "/api/v1/calls",
            headers=admin_headers,
            json={
                "external_call_id": "REAL-PRIVATE-CUSTOMER-999",
                "transcript_text": "Agent: Private customer record.",
            },
        )
        assert real_call.status_code == 201
        real_call_id = real_call.json()["id"]

        # 2. Protected production endpoints MUST still reject unauthenticated requests
        for protected_path in (
            "/api/v1/calls",
            f"/api/v1/calls/{real_call_id}",
            "/api/v1/audits",
            "/api/v1/violations",
            "/api/v1/escalations",
            "/api/v1/policies",
            "/api/v1/metrics/overview",
        ):
            assert client.get(protected_path).status_code == 401

        assert (
            client.post("/api/v1/policies", json={"policy_code": "POL-X"}).status_code
            == 401
        )

        # 3. Demo endpoints work WITHOUT credentials and NEVER leak real customer calls or secrets
        demo_health = client.get("/api/v1/demo/health")
        assert demo_health.status_code == 200
        dh = demo_health.json()
        assert dh["environment"] == "demo-readonly"
        assert dh["open_access"] is True
        assert dh["max_audio_file_size_bytes"] > 0
        assert secret_gemini not in json.dumps(demo_health.json())

        demo_overview = client.get("/api/v1/demo/metrics/overview")
        assert demo_overview.status_code == 200
        assert demo_overview.json()["total_calls"] == 5
        assert secret_gemini not in json.dumps(demo_overview.json())
        assert "prod-admin-secret-key" not in json.dumps(demo_overview.json())

        demo_calls = client.get("/api/v1/demo/calls")
        assert demo_calls.status_code == 200
        ids = {c["id"] for c in demo_calls.json()["items"]}
        assert real_call_id not in ids
        assert "demo_call_audio_pii" in ids

        # Real call ID cannot be accessed through demo endpoints
        assert client.get(f"/api/v1/demo/calls/{real_call_id}").status_code == 404
        assert client.get(f"/api/v1/demo/calls/{real_call_id}/audio").status_code == 404

        # Synthetic demo audio streams cleanly without credentials
        demo_audio = client.get("/api/v1/demo/calls/demo_call_audio_pii/audio")
        assert demo_audio.status_code == 200
        assert len(demo_audio.content) > 1000

        # Demo violations filtering, audits, escalations, and policies work
        demo_viols = client.get("/api/v1/demo/violations?severity=Critical&escalated=true")
        assert demo_viols.status_code == 200
        assert demo_viols.json()["total"] >= 3

        demo_audit = client.get("/api/v1/demo/audits/demo_audit_audio_pii")
        assert demo_audit.status_code == 200
        assert len(demo_audit.json()["invariant_results"]) == 7

        assert client.get("/api/v1/demo/escalations").status_code == 200
        assert client.get("/api/v1/demo/policies").json()["total"] == 7

        # 4. Mutations under /api/v1/demo/* are strictly disallowed (read-only)
        assert client.post("/api/v1/demo/calls", json={}).status_code == 405
        assert client.post("/api/v1/demo/policies", json={}).status_code == 405
        assert client.post("/api/v1/demo/escalations/demo_esc_1/resolve").status_code in (404, 405)
