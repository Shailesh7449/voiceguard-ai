"""Validation helpers for uploaded audio files and transcript inputs."""

from pathlib import Path

from fastapi import HTTPException, status

ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3"}
ALLOWED_CONTENT_TYPES = {
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/vnd.wave",
    "audio/mpeg",
    "audio/mp3",
    "application/octet-stream",
}


def is_valid_wav_header(data: bytes) -> bool:
    """Check RIFF/WAVE magic bytes."""
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def is_valid_mp3_header(data: bytes) -> bool:
    """Check ID3 tag or MPEG audio frame sync header."""
    if len(data) < 3:
        return False
    if data[:3] == b"ID3":
        return True
    return data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


def validate_audio_header(
    filename: str | None,
    content_type: str | None,
    header_bytes: bytes,
) -> str:
    """Validate audio extension, content type, and initial magic bytes without full buffering."""
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded audio file must have a filename.",
        )

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported audio file extension '{ext}'. Allowed: .wav, .mp3.",
        )

    if content_type and content_type.split(";")[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported Content-Type '{content_type}'.",
        )

    if len(header_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded audio file is empty.",
        )

    if ext == ".wav" and not is_valid_wav_header(header_bytes):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid WAV file header (expected RIFF/WAVE).",
        )

    if ext == ".mp3" and not is_valid_mp3_header(header_bytes):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid MP3 file header (expected ID3 tag or MPEG frame sync).",
        )

    return ext


def validate_audio_upload(
    filename: str | None,
    content_type: str | None,
    payload: bytes,
    max_size_bytes: int,
) -> str:
    """Validate audio extension, content type, size, and magic bytes. Returns normalized extension."""
    ext = validate_audio_header(filename, content_type, payload)
    if len(payload) > max_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Audio file exceeds maximum allowed size of {max_size_bytes} bytes.",
        )
    return ext


def parse_plain_transcript(transcript_text: str) -> list[dict]:
    """Parse plain-text transcript lines into structured segments without inventing speakers."""
    lines = [line.strip() for line in transcript_text.splitlines() if line.strip()]
    segments: list[dict] = []
    for idx, line in enumerate(lines):
        speaker = "unknown"
        text = line
        if ":" in line:
            prefix, rest = line.split(":", 1)
            candidate = prefix.strip().lower()
            if candidate in {"agent", "assistant", "bot", "ai", "customer", "user", "caller"} and rest.strip():
                speaker = "agent" if candidate in {"agent", "assistant", "bot", "ai"} else "customer"
                text = rest.strip()
        segments.append(
            {
                "segment_index": idx,
                "speaker": speaker,
                "text": text,
                "start_time": None,
                "end_time": None,
                "confidence": None,
            }
        )
    return segments
