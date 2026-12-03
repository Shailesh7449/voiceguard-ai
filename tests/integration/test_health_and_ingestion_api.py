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


def test_health_endpoint_returns_healthy_without_exposing_secrets(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["database_status"] == "ok"
    assert body["active_policies_count"] == 7
    assert body["gemini_configured"] is False
    assert "api_key" not in json.dumps(body).lower()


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
