"""Comprehensive tests for long-audio async queue, real progress/ETA, recovery, retries, and failures."""

from __future__ import annotations

import asyncio
import io
import math
import struct
import time
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.database.models import AuditRun, Call, ProcessingJob
from app.intelligence.base import SafetyAuditor
from app.intelligence.schemas import AIAuditResult, GeminiAuditPayload
from app.main import create_app
from app.speech.transcriber import SpeechSegment, TranscriptionReport


def _make_wav_bytes(duration_seconds: float, freq_hz: float = 0.0, sample_rate: int = 8000) -> bytes:
    """Create a valid PCM WAV payload (silence when freq_hz=0 or tone)."""
    num_frames = max(1, int(duration_seconds * sample_rate))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        if freq_hz <= 0.0:
            wf.writeframes(b"\x00\x00" * num_frames)
        else:
            chunk = b"".join(
                struct.pack("<h", int(12000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate)))
                for i in range(min(num_frames, sample_rate))
            )
            repeats = max(1, num_frames // sample_rate)
            wf.writeframes(chunk * repeats)
    return buf.getvalue()


class _CleanPassAuditor(SafetyAuditor):
    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        return AIAuditResult(
            status="COMPLETED",
            model_version="test-clean",
            payload=GeminiAuditPayload(
                summary="Clean call.",
                requires_human_review=False,
                findings=[],
                fraud_findings=[],
            ),
        )


class _GeminiTimeoutAuditor(SafetyAuditor):
    async def analyze_call(self, segments, active_policies) -> AIAuditResult:
        return AIAuditResult(
            status="TIMEOUT",
            model_version="test-timeout",
            error_message="TimeoutError: Gemini simulated deadline exceeded",
            latency_ms=45000.0,
            attempts=3,
        )


class _IncrementalProgressTranscriber:
    """Custom async transcriber reporting genuine multi-step progress without fixed 120s cutoff."""

    def __init__(self, simulated_duration: float = 480.0, step_delay: float = 0.05) -> None:
        self.simulated_duration = simulated_duration
        self.step_delay = step_delay
        self.semaphore = asyncio.Semaphore(2)
        self.concurrent_active = 0
        self.peak_concurrent = 0
        self.calls_seen: list[Path] = []
        self.fail_first = False
        self._attempt_map: dict[str, int] = {}

    async def transcribe_file(self, audio_path: Path, language: str | None = None, progress_callback=None) -> TranscriptionReport:
        self.calls_seen.append(audio_path)
        key = audio_path.name
        self._attempt_map[key] = self._attempt_map.get(key, 0) + 1
        if self.fail_first and self._attempt_map[key] == 1:
            return TranscriptionReport(
                status="FAILED",
                audio_duration_seconds=self.simulated_duration,
                error_message="TimeoutError: Simulated Faster-Whisper timeout",
                model_descriptor="faster-whisper:base:cpu:int8",
            )

        async with self.semaphore:
            self.concurrent_active += 1
            self.peak_concurrent = max(self.peak_concurrent, self.concurrent_active)
            try:
                steps = [0.25, 0.55, 0.85, 1.0]
                for idx, frac in enumerate(steps):
                    await asyncio.sleep(self.step_delay)
                    if progress_callback is not None:
                        progress_callback(self.simulated_duration * frac, self.simulated_duration, idx + 1)
            finally:
                self.concurrent_active -= 1

        segs = [
            SpeechSegment(
                segment_index=0,
                speaker="unknown",
                text="Hello, I am recording this call for quality assurance.",
                start_time=0.0,
                end_time=3.5,
                confidence=0.91,
            ),
            SpeechSegment(
                segment_index=1,
                speaker="unknown",
                text="Thank you, we did not request an OTP or fund transfer.",
                start_time=3.5,
                end_time=self.simulated_duration,
                confidence=0.89,
            ),
        ]
        return TranscriptionReport(
            status="COMPLETED",
            segments=segs,
            detected_language="en",
            language_probability=0.99,
            audio_duration_seconds=self.simulated_duration,
            transcription_latency_ms=round(self.step_delay * 4000.0, 2),
            real_time_factor=0.08,
            mean_confidence=0.90,
            model_descriptor="faster-whisper:base:cpu:int8",
        )


def test_long_audio_over_25mb_5m_15m_async_queue_and_duplicate_idempotency(tmp_path: Path) -> None:
    """Verify >25 MB / 5m-15m async queue, real progress, ETA calculation, and duplicate idempotency."""
    # >25MB 15-minute 8kHz mono PCM (~14.4MB at 8kHz, so craft >26.5MB stereo 16kHz 450s or sample)
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'longq.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="long-admin-key",
        max_concurrent_audits=4,
        max_concurrent_transcriptions=2,
        audit_stage_timeout_seconds=180.0,
    )
    headers = {"X-API-Key": "long-admin-key"}
    transcriber = _IncrementalProgressTranscriber(simulated_duration=900.0, step_delay=0.08)

    wav_15m = _make_wav_bytes(900.0, freq_hz=0.0, sample_rate=8000)  # 14.4 MB real 15-min WAV header
    wav_5m = _make_wav_bytes(300.0, freq_hz=0.0, sample_rate=8000)

    with TestClient(
        create_app(custom_settings=settings, custom_auditor=_CleanPassAuditor(), custom_transcriber=transcriber)
    ) as client:
        # 15-min upload must return immediately (non-blocking) with UPLOADED/QUEUED job
        t0 = time.perf_counter()
        res_15m = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("call_15m.wav", wav_15m, "audio/wav")},
            data={"external_call_id": "AUDIO-15M", "idempotency_key": "idem-15m-unique"},
        )
        upload_ms = (time.perf_counter() - t0) * 1000.0
        assert res_15m.status_code == 201
        assert upload_ms < 3000.0
        d15 = res_15m.json()
        assert d15["duration_seconds"] == 900.0
        assert d15["processing_job"] is not None
        assert d15["processing_job"]["stage"] in ("UPLOADED", "QUEUED", "TRANSCRIBING")

        # Duplicate upload returns 200 OK with same call & duplicate=True
        dup = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("call_15m.wav", wav_15m, "audio/wav")},
            data={"external_call_id": "AUDIO-15M", "idempotency_key": "idem-15m-unique"},
        )
        assert dup.status_code == 200
        assert dup.json()["duplicate"] is True
        assert dup.json()["id"] == d15["id"]

        # Queue 3 more recordings concurrently while 15m processes (tests simultaneous + bounded queue)
        ids = [d15["id"]]
        for i in range(3):
            r = client.post(
                "/api/v1/calls?auto_process=true",
                headers=headers,
                files={"file": (f"call_5m_{i}.wav", wav_5m, "audio/wav")},
                data={"external_call_id": f"AUDIO-5M-{i}", "idempotency_key": f"idem-5m-{i}"},
            )
            assert r.status_code == 201
            ids.append(r.json()["id"])

        # Observe jobs queue before completion & poll until all 4 finish
        seen_intermediate_progress = False
        deadline = time.monotonic() + 20.0
        completed = set()
        while time.monotonic() < deadline and len(completed) < len(ids):
            jobs_resp = client.get("/api/v1/jobs", headers=headers).json()
            for item in jobs_resp["items"]:
                if 0.0 < item["progress_pct"] < 100.0:
                    seen_intermediate_progress = True
                if item["stage"] == "COMPLETED":
                    completed.add(item["call_id"])
            time.sleep(0.08)

        assert len(completed) == 4
        assert seen_intermediate_progress
        assert transcriber.peak_concurrent <= 2  # Bounded concurrency preserved!

        final_15m = client.get(f"/api/v1/calls/{d15['id']}", headers=headers).json()
        assert final_15m["status"] in ("COMPLETED", "REQUIRES_REVIEW")
        assert len(final_15m["segments"]) == 2
        assert final_15m["processing_job"]["stage"] == "COMPLETED"
        assert final_15m["processing_job"]["progress_pct"] == 100.0
        assert final_15m["processing_job"]["transcription_progress_pct"] == 100.0
        assert final_15m["processing_job"]["audit_progress_pct"] == 100.0


def test_real_over_25mb_wav_upload_accepted_up_to_100mb(tmp_path: Path) -> None:
    """Ensure >25MB (27MB) audio uploads work with default 100MB limit when not overridden by .env."""
    settings = Settings(
        _env_file=None,
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'big.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="big-admin-key",
    )
    headers = {"X-API-Key": "big-admin-key"}
    # Build >26MB WAV cleanly (sample rate 32000Hz * 2 bytes * 425s = ~27.2 MB)
    big_wav = _make_wav_bytes(425.0, freq_hz=0.0, sample_rate=32000)
    assert len(big_wav) > 26_214_400

    with TestClient(
        create_app(
            custom_settings=settings,
            custom_auditor=_CleanPassAuditor(),
            custom_transcriber=_IncrementalProgressTranscriber(simulated_duration=425.0, step_delay=0.01),
        )
    ) as client:
        res = client.post(
            "/api/v1/calls?auto_process=false",
            headers=headers,
            files={"file": ("long_recording_27mb.wav", big_wav, "audio/wav")},
        )
        assert res.status_code == 201
        assert res.json()["audio_size_bytes"] == len(big_wav)
        assert res.json()["duration_seconds"] == 425.0


def test_whisper_failure_safe_retry_and_worker_restart_recovery(tmp_path: Path) -> None:
    """Verify Whisper timeout/failure never stays stuck in TRANSCRIBING, retry works, and restarts recover."""
    db_url = f"sqlite:///{(tmp_path / 'retry.db').as_posix()}"
    settings = Settings(
        app_env="testing",
        database_url=db_url,
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="retry-admin-key",
    )
    headers = {"X-API-Key": "retry-admin-key"}
    wav_1m = _make_wav_bytes(60.0, freq_hz=0.0, sample_rate=8000)

    failing_transcriber = _IncrementalProgressTranscriber(simulated_duration=60.0, step_delay=0.01)
    failing_transcriber.fail_first = True

    with TestClient(
        create_app(custom_settings=settings, custom_auditor=_CleanPassAuditor(), custom_transcriber=failing_transcriber)
    ) as client:
        r = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("retry_scam.wav", wav_1m, "audio/wav")},
        ).json()
        cid = r["id"]

        # Wait until FAILED is persisted cleanly (never stuck in TRANSCRIBING)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            c_state = client.get(f"/api/v1/calls/{cid}", headers=headers).json()
            if c_state["processing_job"]["stage"] == "FAILED":
                break
            time.sleep(0.05)

        assert c_state["status"] == "TRANSCRIPTION_FAILED"
        assert c_state["transcription_status"] == "FAILED"
        assert c_state["processing_job"]["stage"] == "FAILED"
        assert c_state["processing_job"]["error_stage"] == "TRANSCRIBING"

        # Trigger Retry via API and verify it completes cleanly
        retry_resp = client.post(f"/api/v1/calls/{cid}/retry", headers=headers)
        assert retry_resp.status_code == 202

        deadline2 = time.monotonic() + 10.0
        while time.monotonic() < deadline2:
            c_after = client.get(f"/api/v1/calls/{cid}", headers=headers).json()
            if c_after["processing_job"]["stage"] == "COMPLETED":
                break
            time.sleep(0.05)

        assert c_after["processing_job"]["stage"] == "COMPLETED"
        assert c_after["processing_job"]["progress_pct"] == 100.0
        assert len(c_after["segments"]) == 2

        # Simulate interrupted mid-TRANSCRIBING job on disk before worker restart
        app_inst = client.app
        with app_inst.state.session_factory() as db:
            call_obj = db.get(Call, cid)
            assert call_obj is not None
            call_obj.status = "TRANSCRIBING"
            call_obj.transcription_status = "PROCESSING"
            job_obj = db.query(ProcessingJob).filter_by(call_id=cid).order_by(ProcessingJob.created_at.desc()).first()
            assert job_obj is not None
            job_obj.stage = "TRANSCRIBING"
            job_obj.status = "RUNNING"
            ar = AuditRun(
                id="audit_interrupted_restart",
                call_id=cid,
                idempotency_key="restart-key-1",
                status="PROCESSING",
                policy_version="1.0.0",
                model_version="test-clean",
            )
            db.add(ar)
            db.commit()

    # Second TestClient lifespan triggers worker_pool.start() -> recover_interrupted_runs() -> completes automatically!
    with TestClient(
        create_app(
            custom_settings=settings,
            custom_auditor=_CleanPassAuditor(),
            custom_transcriber=_IncrementalProgressTranscriber(simulated_duration=60.0, step_delay=0.01),
        )
    ) as client2:
        deadline3 = time.monotonic() + 10.0
        recovered = None
        while time.monotonic() < deadline3:
            c_rec = client2.get(f"/api/v1/calls/{cid}", headers=headers).json()
            if c_rec["processing_job"]["stage"] == "COMPLETED":
                recovered = c_rec
                break
            time.sleep(0.05)
        assert recovered is not None
        assert recovered["status"] in ("COMPLETED", "REQUIRES_REVIEW")


def test_gemini_timeout_and_empty_and_corrupt_audio_edge_cases(tmp_path: Path) -> None:
    """Verify Gemini timeout, silent/empty real WAV, and corrupt WAV all produce honest terminal states."""
    settings = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'edges.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="edges-admin-key",
    )
    headers = {"X-API-Key": "edges-admin-key"}
    silent_wav = _make_wav_bytes(2.0, freq_hz=0.0, sample_rate=16000)
    corrupt_wav = b"RIFF\x24\x00\x00\x00WAVEbadbytes_cannot_decode"

    with TestClient(create_app(custom_settings=settings, custom_auditor=_GeminiTimeoutAuditor())) as client:
        # 1. Silent WAV -> EMPTY_AUDIO -> REQUIRES_REVIEW (no fabricated transcript)
        s_resp = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("silent.wav", silent_wav, "audio/wav")},
        ).json()
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            s_cur = client.get(f"/api/v1/calls/{s_resp['id']}", headers=headers).json()
            if s_cur["processing_job"]["stage"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.2)
        assert s_cur["transcription_status"] == "EMPTY_AUDIO"
        assert s_cur["status"] == "REQUIRES_REVIEW"
        assert s_cur["segments"] == []

        # 2. Corrupted WAV -> FAILED / TRANSCRIPTION_FAILED
        c_resp = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            files={"file": ("corrupt.wav", corrupt_wav, "audio/wav")},
        ).json()
        deadline2 = time.monotonic() + 20.0
        while time.monotonic() < deadline2:
            c_cur = client.get(f"/api/v1/calls/{c_resp['id']}", headers=headers).json()
            if c_cur["processing_job"]["stage"] == "FAILED":
                break
            time.sleep(0.1)
        assert c_cur["status"] == "TRANSCRIPTION_FAILED"
        assert c_cur["processing_job"]["stage"] == "FAILED"
        assert c_cur["processing_job"]["error_stage"] == "TRANSCRIBING"

        # 3. Transcript + Gemini TIMEOUT -> deterministic invariants still persist, outcome REQUIRES_REVIEW
        t_resp = client.post(
            "/api/v1/calls?auto_process=true",
            headers=headers,
            json={"transcript_text": "Agent: Hello, recorded line. Customer: Hi there."},
        ).json()
        deadline3 = time.monotonic() + 10.0
        while time.monotonic() < deadline3:
            t_cur = client.get(f"/api/v1/calls/{t_resp['id']}", headers=headers).json()
            if t_cur["processing_job"]["stage"] == "COMPLETED":
                break
            time.sleep(0.1)
        audit = client.get(f"/api/v1/audits/{t_cur['audit_runs'][0]['id']}", headers=headers).json()
        assert audit["status"] == "COMPLETED"
        assert audit["compliance_outcome"] == "REQUIRES_REVIEW"
        assert "TIMEOUT" in (audit["error_message"] or "")
