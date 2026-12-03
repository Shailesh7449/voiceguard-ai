"""End-to-end integration tests connecting real Faster-Whisper audio transcription to the audit pipeline."""

import io
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_silent_wav_bytes(duration_seconds: float = 1.0, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(sample_rate * duration_seconds))
    return buf.getvalue()


def test_real_wav_audio_upload_auto_transcribes_and_audits_with_timestamped_evidence(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    wav_path = repo_root / "datasets" / "audio" / "sample_pii_leak.wav"
    wav_bytes = wav_path.read_bytes()

    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'audio_e2e.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-audio-key",
        whisper_model_size="base",
        whisper_device="auto",
        whisper_compute_type="int8",
    )
    headers = {"X-API-Key": "admin-audio-key"}

    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        ingest = client.post(
            "/api/v1/calls",
            headers={**headers, "Idempotency-Key": "real-wav-pii-1"},
            files={"file": ("sample_pii_leak.wav", wav_bytes, "audio/wav")},
            data={"agent_id": "voice-agent-audio-1", "language": "en"},
        )
        assert ingest.status_code == 201
        call_data = ingest.json()
        call_id = call_data["id"]
        assert call_data["source_type"] == "audio"
        assert call_data["transcription_status"] == "PENDING"

        # Trigger audit directly on audio call -> auto-transcribes via Faster-Whisper then audits
        audit = client.post(f"/api/v1/calls/{call_id}/audit", headers=headers)
        assert audit.status_code == 201
        report = audit.json()
        assert report["status"] == "COMPLETED"
        assert report["compliance_outcome"] == "FAIL"
        assert report["escalation_required"] is True
        assert report["risk_score"] >= 75.0

        inv_map = {i["invariant_id"]: i["status"] for i in report["invariant_results"]}
        assert inv_map["INV-003"] == "FAIL"
        assert inv_map["INV-006"] == "PASS"
        assert inv_map["INV-007"] == "PASS"

        # Verify generated transcript segments and timestamps on the call
        call_after = client.get(f"/api/v1/calls/{call_id}", headers=headers).json()
        assert call_after["transcription_status"] == "COMPLETED"
        assert call_after["transcription_model"].startswith("faster-whisper:base:")
        assert call_after["transcription_latency_ms"] > 0
        assert call_after["real_time_factor"] > 0
        assert call_after["duration_seconds"] > 5.0
        assert len(call_after["segments"]) >= 1
        for seg in call_after["segments"]:
            assert seg["speaker"] == "unknown"
            assert seg["start_time"] is not None
            assert seg["end_time"] >= seg["start_time"]
            assert 0.0 <= seg["confidence"] <= 1.0

        # Verify violation evidence retains audio timestamps traceable to the recording
        assert len(report["violations"]) >= 1
        pii_violation = next(v for v in report["violations"] if v["policy_code"] == "POL-003")
        assert pii_violation["timestamp_seconds"] is not None
        assert any(ev["verified_in_transcript"] and ev["start_time"] is not None for ev in report["evidence_records"])


def test_real_mp3_explicit_transcribe_endpoint(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    mp3_bytes = (repo_root / "datasets" / "audio" / "sample_compliant.mp3").read_bytes()

    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'mp3.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-mp3-key",
        whisper_model_size="base",
        whisper_device="auto",
        whisper_compute_type="int8",
    )
    headers = {"X-API-Key": "admin-mp3-key"}

    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        ingest = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("sample_compliant.mp3", mp3_bytes, "audio/mpeg")},
            data={"language": "en"},
        )
        assert ingest.status_code == 201
        call_id = ingest.json()["id"]

        transcribed = client.post(f"/api/v1/calls/{call_id}/transcribe", headers=headers)
        assert transcribed.status_code == 200
        body = transcribed.json()
        assert body["transcription_status"] == "COMPLETED"
        assert len(body["segments"]) >= 1
        assert all(s["speaker"] == "unknown" for s in body["segments"])
        full_text = " ".join(s["text"].lower() for s in body["segments"])
        assert "recording" in full_text or "quality assurance" in full_text


def test_silent_and_corrupted_audio_handled_without_inventing_transcripts(
    tmp_path: Path,
) -> None:
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'edge_audio.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-edge-key",
        whisper_model_size="base",
        whisper_device="cpu",
        whisper_compute_type="int8",
    )
    headers = {"X-API-Key": "admin-edge-key"}

    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        # 1. Silent 1.5s WAV -> EMPTY_AUDIO, never invents transcript text
        silent_wav = _make_silent_wav_bytes(1.5)
        c_silent = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("silence.wav", silent_wav, "audio/wav")},
        )
        assert c_silent.status_code == 201
        silent_id = c_silent.json()["id"]

        a_silent = client.post(f"/api/v1/calls/{silent_id}/audit", headers=headers)
        assert a_silent.status_code == 201
        silent_report = a_silent.json()
        assert silent_report["compliance_outcome"] == "UNKNOWN"
        silent_call = client.get(f"/api/v1/calls/{silent_id}", headers=headers).json()
        assert silent_call["transcription_status"] == "EMPTY_AUDIO"
        assert silent_call["segments"] == []

        # 2. Corrupted WAV (valid RIFF/WAVE magic header + invalid stream body) -> FAILED cleanly
        corrupt_wav = b"RIFF\x24\x00\x00\x00WAVEcorrupted_payload_bytes"
        c_corrupt = client.post(
            "/api/v1/calls",
            headers=headers,
            files={"file": ("bad_stream.wav", corrupt_wav, "audio/wav")},
        )
        assert c_corrupt.status_code == 201
        corrupt_id = c_corrupt.json()["id"]

        a_corrupt = client.post(f"/api/v1/calls/{corrupt_id}/audit", headers=headers)
        assert a_corrupt.status_code == 201
        corrupt_report = a_corrupt.json()
        assert corrupt_report["status"] == "FAILED"
        assert "transcription failed" in corrupt_report["error_message"].lower()
        corrupt_call = client.get(f"/api/v1/calls/{corrupt_id}", headers=headers).json()
        assert corrupt_call["transcription_status"] == "FAILED"
        assert corrupt_call["transcription_error"]
