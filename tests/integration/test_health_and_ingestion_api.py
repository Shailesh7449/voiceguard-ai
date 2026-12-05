"""Integration tests for Health and Call Ingestion endpoints."""

import io
import json
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings


def _make_wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x01\x00" * 320)
    return buf.getvalue()


def test_health_endpoint_returns_healthy_without_exposing_secrets(
    client: TestClient,
    tmp_path: Path,
) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["database_status"] == "ok"
    assert body["active_policies_count"] == 7
    assert body["gemini_configured"] is False
    assert body["open_access"] is False
    assert isinstance(body["max_audio_file_size_bytes"], int) and body["max_audio_file_size_bytes"] > 0
    assert "api_key" not in json.dumps(body).lower()

    # Open-access mode advertises open_access=True without exposing secrets
    from app.main import create_app

    open_settings = Settings(
        _env_file=None,
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'open_health.db').as_posix()}",
        audio_storage_dir=tmp_path / "open_audio",
        api_auth_enabled=False,
        max_audio_file_size_bytes=52_428_800,
    )
    with TestClient(create_app(custom_settings=open_settings)) as open_client:
        open_body = open_client.get("/api/v1/health").json()
        assert open_body["open_access"] is True
        assert open_body["max_audio_file_size_bytes"] == 52_428_800
        assert "api_key" not in json.dumps(open_body).lower()


def test_rbac_enforcement_on_call_endpoints(
    client: TestClient,
    viewer_headers: dict[str, str],
    ingest_headers: dict[str, str],
) -> None:
    # Unauthenticated request rejected
    unauth = client.get("/api/v1/calls")
    assert unauth.status_code == 401

    # Viewer cannot ingest calls
    forbidden = client.post(
        "/api/v1/calls",
        headers=viewer_headers,
        json={"transcript_text": "Agent: Hi"},
    )
    assert forbidden.status_code == 403

    # Ingest role can submit calls and list calls
    created = client.post(
        "/api/v1/calls",
        headers=ingest_headers,
        json={"transcript_text": "Agent: Hi\nCustomer: Hello"},
    )
    assert created.status_code == 201


def test_json_transcript_ingestion_and_idempotency(
    client: TestClient,
    ingest_headers: dict[str, str],
    viewer_headers: dict[str, str],
) -> None:
    payload = {
        "external_call_id": "ext-1001",
        "idempotency_key": "idem-key-1001",
        "agent_id": "voice-agent-alpha",
        "customer_ref": "cust-889",
        "duration_seconds": 42.5,
        "segments": [
            {
                "speaker": "agent",
                "text": "Hello, please verify your date of birth.",
                "start_time": 0.0,
                "end_time": 3.2,
                "confidence": 0.98,
            },
            {
                "speaker": "customer",
                "text": "Sure, it is 01/02/1990.",
                "start_time": 3.5,
                "end_time": 6.0,
                "confidence": 0.96,
            },
        ],
        "metadata": {"region": "us-east"},
    }

    first = client.post("/api/v1/calls", headers=ingest_headers, json=payload)
    assert first.status_code == 201
    data1 = first.json()
    assert data1["id"].startswith("call_")
    assert data1["source_type"] == "transcript"
    assert data1["status"] == "INGESTED"
    assert data1["duplicate"] is False
    assert data1["segment_count"] == 2
    assert len(data1["segments"]) == 2

    # Replay with same idempotency_key must return existing call without creating duplicate
    second = client.post("/api/v1/calls", headers=ingest_headers, json=payload)
    assert second.status_code == 200
    data2 = second.json()
    assert data2["id"] == data1["id"]
    assert data2["duplicate"] is True

    listing = client.get("/api/v1/calls", headers=viewer_headers)
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    fetched = client.get(f"/api/v1/calls/{data1['id']}", headers=viewer_headers)
    assert fetched.status_code == 200
    assert fetched.json()["external_call_id"] == "ext-1001"


def test_multipart_audio_upload_stores_file_outside_db(
    client: TestClient,
    test_settings: Settings,
    ingest_headers: dict[str, str],
) -> None:
    wav_bytes = _make_wav_bytes()
    resp = client.post(
        "/api/v1/calls",
        headers={**ingest_headers, "Idempotency-Key": "audio-idem-01"},
        files={"file": ("call_recording.wav", wav_bytes, "audio/wav")},
        data={"agent_id": "voice-agent-beta", "external_call_id": "ext-wav-1"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["source_type"] == "audio"
    assert body["audio_filename"] == "call_recording.wav"
    assert body["audio_size_bytes"] == len(wav_bytes)

    stored_files = list(Path(test_settings.audio_storage_dir).glob("*.wav"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == wav_bytes


def test_invalid_audio_and_missing_call_errors(
    client: TestClient,
    ingest_headers: dict[str, str],
    viewer_headers: dict[str, str],
) -> None:
    bad_audio = client.post(
        "/api/v1/calls",
        headers=ingest_headers,
        files={"file": ("corrupt.wav", b"not-real-wav", "audio/wav")},
    )
    assert bad_audio.status_code == 400

    empty_payload = client.post("/api/v1/calls", headers=ingest_headers, json={})
    assert empty_payload.status_code == 400

    not_found = client.get("/api/v1/calls/call_does_not_exist", headers=viewer_headers)
    assert not_found.status_code == 404


def test_open_access_demo_allows_unauthenticated_workflows_and_enforces_rate_limits(
    tmp_path: Path,
) -> None:
    """Default open-access mode works without X-API-Key while enforcing upload validation & rate limiting."""
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'open_demo.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        rate_limit_enabled=True,
        rate_limit_write_rpm=3,
        rate_limit_read_rpm=50,
        rate_limit_enforce_in_tests=True,
    )
    assert settings.api_auth_enabled is False

    wav_bytes = _make_wav_bytes()
    with TestClient(create_app(custom_settings=settings)) as open_client:
        health = open_client.get("/api/v1/health").json()
        assert health["open_access"] is True
        assert "api_key" not in json.dumps(health).lower()

        # Upload & read works with zero credentials
        c_res = open_client.post(
            "/api/v1/calls",
            files={"file": ("open.wav", wav_bytes, "audio/wav")},
        )
        assert c_res.status_code == 201
        cid = c_res.json()["id"]

        assert open_client.get(f"/api/v1/calls/{cid}").status_code == 200
        assert open_client.get("/api/v1/metrics/overview").status_code == 200

        # Invalid extension still rejected cleanly (2nd write)
        bad = open_client.post(
            "/api/v1/calls",
            files={"file": ("evil.txt", b"hello", "text/plain")},
        )
        assert bad.status_code == 415

        # 3rd write succeeds
        third = open_client.post(
            "/api/v1/calls",
            json={"transcript_text": "Agent: Hello, I am recording. Do you consent?"},
        )
        assert third.status_code == 201

        # 4th write exceeds write RPM=3 -> HTTP 429 + Retry-After header
        fourth = open_client.post(
            "/api/v1/calls",
            json={"transcript_text": "Agent: Rate limit check."},
        )
        assert fourth.status_code == 429
        assert "Retry-After" in fourth.headers
