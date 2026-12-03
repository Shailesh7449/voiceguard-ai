"""Integration tests for dashboard-supporting audio streaming, policy toggle, and enriched metrics."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_audio_stream_policy_toggle_and_enriched_overview_metrics(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    wav_bytes = (repo_root / "datasets" / "audio" / "sample_pii_leak.wav").read_bytes()

    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'dash.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="dash-admin-key",
        whisper_model_size="base",
        whisper_device="cpu",
        whisper_compute_type="int8",
    )
    headers = {"X-API-Key": "dash-admin-key"}

    with TestClient(create_app(custom_settings=settings)) as client:
        # Ingest WAV & run audit
        ing = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("sample_pii_leak.wav", wav_bytes, "audio/wav")},
            data={"language": "en"},
        )
        assert ing.status_code == 201
        call_id = ing.json()["id"]

        aud = client.post(f"/api/v1/calls/{call_id}/audit", headers=headers)
        assert aud.status_code == 201

        # Audio stream endpoint returns stored WAV bytes
        audio_resp = client.get(f"/api/v1/calls/{call_id}/audio", headers=headers)
        assert audio_resp.status_code == 200
        assert audio_resp.content == wav_bytes

        # Policy toggle endpoint updates active state
        policies = client.get("/api/v1/policies", headers=headers).json()["items"]
        first_pol = policies[0]
        toggled = client.patch(
            f"/api/v1/policies/{first_pol['id']}",
            headers=headers,
            json={"is_active": not first_pol["is_active"]},
        )
        assert toggled.status_code == 200
        assert toggled.json()["is_active"] is (not first_pol["is_active"])

        # Enriched metrics endpoint returns real call volume, violation trends, and transcription telemetry
        metrics = client.get("/api/v1/metrics/overview", headers=headers).json()
        assert metrics["total_calls"] == 1
        assert metrics["gemini_model"] == settings.gemini_model
        assert len(metrics["call_volume_series"]) == 1
        assert len(metrics["violation_trends"]) >= 1
        assert metrics["transcription_summary"]["completed"] == 1
        assert metrics["transcription_summary"]["avg_real_time_factor"] > 0
        assert metrics["p50_audit_latency_ms"] >= 0
        assert metrics["p95_audit_latency_ms"] >= metrics["p50_audit_latency_ms"]
