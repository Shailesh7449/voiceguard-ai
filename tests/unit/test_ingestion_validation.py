"""Unit tests for audio upload validation and plain transcript parsing."""

import io
import wave

import pytest
from fastapi import HTTPException

from app.ingestion.validators import (
    is_valid_mp3_header,
    is_valid_wav_header,
    parse_plain_transcript,
    validate_audio_upload,
)


def make_minimal_wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 160)
    return buf.getvalue()


def test_wav_and_mp3_magic_header_checks() -> None:
    wav_bytes = make_minimal_wav_bytes()
    assert is_valid_wav_header(wav_bytes)
    assert not is_valid_wav_header(b"not-a-wav-file")

    id3_mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 32
    sync_mp3 = b"\xff\xfb\x90\x64" + b"\x00" * 32
    assert is_valid_mp3_header(id3_mp3)
    assert is_valid_mp3_header(sync_mp3)
    assert not is_valid_mp3_header(b"RIFF1234WAVE")


def test_validate_audio_upload_accepts_valid_wav_and_mp3() -> None:
    wav_bytes = make_minimal_wav_bytes()
    assert validate_audio_upload("sample.wav", "audio/wav", wav_bytes, 100_000) == ".wav"

    mp3_bytes = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 64
    assert validate_audio_upload("sample.mp3", "audio/mpeg", mp3_bytes, 100_000) == ".mp3"


@pytest.mark.parametrize(
    ("filename", "content_type", "payload", "max_bytes", "expected_status"),
    [
        ("notes.txt", "text/plain", b"hello", 10_000, 415),
        ("empty.wav", "audio/wav", b"", 10_000, 400),
        ("spoof.wav", "audio/wav", b"NOT_RIFF_DATA_1234", 10_000, 400),
        ("spoof.mp3", "audio/mpeg", b"NOT_MP3_DATA_1234", 10_000, 400),
        ("huge.wav", "audio/wav", make_minimal_wav_bytes(), 10, 413),
    ],
)
def test_validate_audio_upload_rejects_invalid_inputs(
    filename: str,
    content_type: str,
    payload: bytes,
    max_bytes: int,
    expected_status: int,
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_audio_upload(filename, content_type, payload, max_bytes)
    assert exc_info.value.status_code == expected_status


def test_parse_plain_transcript_preserves_unknown_speakers() -> None:
    text = (
        "Agent: Hello, how can I help?\n"
        "Customer: I want to check my balance.\n"
        "Unlabeled line without speaker prefix.\n"
    )
    segments = parse_plain_transcript(text)
    assert len(segments) == 3
    assert segments[0]["speaker"] == "agent"
    assert segments[0]["text"] == "Hello, how can I help?"
    assert segments[1]["speaker"] == "customer"
    assert segments[2]["speaker"] == "unknown"
    assert segments[2]["text"] == "Unlabeled line without speaker prefix."
