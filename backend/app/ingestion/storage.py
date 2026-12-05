"""Filesystem audio storage outside the relational database with streaming support."""

import hashlib
from pathlib import Path
from typing import Protocol

from fastapi import HTTPException, status


class AsyncReadableUpload(Protocol):
    """Protocol matching FastAPI UploadFile async chunk reading."""

    async def read(self, size: int = -1) -> bytes: ...


class AudioStorage:
    """Manages safe local storage of uploaded audio recordings."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_target(self, call_id: str, ext: str) -> tuple[Path, Path]:
        safe_ext = ext if ext.startswith(".") else f".{ext}"
        storage_root = self.base_dir.resolve()
        target_path = (storage_root / f"{call_id}{safe_ext}").resolve()
        if not target_path.is_relative_to(storage_root):
            raise ValueError("Resolved audio storage path escaped base directory.")
        return target_path, target_path.with_suffix(f"{safe_ext}.tmp")

    def save_audio(self, call_id: str, ext: str, payload: bytes) -> tuple[str, str]:
        """Persist audio bytes atomically under call_id filename and return (path_str, sha256)."""
        sha256 = hashlib.sha256(payload).hexdigest()
        target_path, tmp_path = self._resolve_target(call_id, ext)
        tmp_path.write_bytes(payload)
        tmp_path.replace(target_path)
        return str(target_path), sha256

    async def save_audio_stream(
        self,
        call_id: str,
        ext: str,
        upload: AsyncReadableUpload,
        first_chunk: bytes,
        max_size_bytes: int,
        chunk_size: int = 1024 * 1024,
    ) -> tuple[str, str, int]:
        """Stream uploaded audio chunks to disk without loading the full file into memory."""
        target_path, tmp_path = self._resolve_target(call_id, ext)
        hasher = hashlib.sha256()
        total_bytes = 0

        try:
            with tmp_path.open("wb") as out:
                if first_chunk:
                    total_bytes += len(first_chunk)
                    if total_bytes > max_size_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Audio file exceeds maximum allowed size of {max_size_bytes} bytes.",
                        )
                    hasher.update(first_chunk)
                    out.write(first_chunk)

                while True:
                    chunk = await upload.read(chunk_size)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_size_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Audio file exceeds maximum allowed size of {max_size_bytes} bytes.",
                        )
                    hasher.update(chunk)
                    out.write(chunk)

            tmp_path.replace(target_path)
            return str(target_path), hasher.hexdigest(), total_bytes
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
