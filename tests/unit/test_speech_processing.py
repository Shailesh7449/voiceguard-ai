"""Unit and edge-case tests for speech audio probing, streaming storage, and Faster-Whisper handling."""

import io
import wave
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.ingestion.storage import AudioStorage
from app.speech.transcriber import (
    CorruptedAudioError,
    EmptyAudioError,
    FasterWhisperTranscriber,
    UnsupportedAudioError,
    _probe_audio_stream,
)


def _make_silent_wav(duration_seconds: float, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(sample_rate * duration_seconds))
    return buf.getvalue()


def test_probe_audio_stream_validates_wav_mp3_empty_and_corrupted(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    wav_dur = _probe_audio_stream(repo_root / "datasets" / "audio" / "sample_pii_leak.wav")
    assert wav_dur > 5.0

    mp3_dur = _probe_audio_stream(repo_root / "datasets" / "audio" / "sample_compliant.mp3")
    assert mp3_dur > 5.0

    zero_file = tmp_path / "zero.wav"
    zero_file.write_bytes(b"")
    with pytest.raises(EmptyAudioError):
        _probe_audio_stream(zero_file)

    short_file = tmp_path / "tiny.wav"
    short_file.write_bytes(_make_silent_wav(0.01))
    with pytest.raises(EmptyAudioError):
        _probe_audio_stream(short_file)

    corrupt_file = tmp_path / "corrupt.wav"
    corrupt_file.write_bytes(b"RIFF\x24\x00\x00\x00WAVEjunk_corrupted_stream_data")
    with pytest.raises(CorruptedAudioError):
        _probe_audio_stream(corrupt_file)

    bad_ext = tmp_path / "notes.ogg"
    bad_ext.write_bytes(b"OggS123456")
    with pytest.raises(UnsupportedAudioError):
        _probe_audio_stream(bad_ext)


async def test_streaming_storage_enforces_size_limit_and_cleans_temp_file(tmp_path: Path) -> None:
    storage = AudioStorage(tmp_path / "audio")

    class _FakeChunkUpload:
        def __init__(self, chunks: list[bytes]):
            self._chunks = list(chunks)

        async def read(self, _size: int = -1) -> bytes:
            return self._chunks.pop(0) if self._chunks else b""

    upload = _FakeChunkUpload([b"a" * 500, b"b" * 500, b"c" * 500])
    first = await upload.read(500)
    with pytest.raises(HTTPException) as exc:
        await storage.save_audio_stream(
            call_id="call_big",
            ext=".wav",
            upload=upload,
            first_chunk=first,
            max_size_bytes=800,
            chunk_size=500,
        )
    assert exc.value.status_code == 413
    assert list((tmp_path / "audio").glob("*")) == []


async def test_transcriber_retries_transient_errors_and_handles_missing_file(tmp_path: Path) -> None:
    transcriber = FasterWhisperTranscriber(model_size="base", device="cpu", max_retries=2)
    calls = {"n": 0}

    def _flaky_run(_path: Path, _lang: str | None):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("transient io hiccup")
        raise EmptyAudioError("0 samples after retry")

    transcriber._run_whisper = _flaky_run  # type: ignore[method-assign]
    rep = await transcriber.transcribe_file(tmp_path / "any.wav", "en")
    assert calls["n"] == 2
    assert rep.status == "EMPTY_AUDIO"
    assert rep.attempts == 2
