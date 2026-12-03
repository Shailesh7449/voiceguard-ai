"""Filesystem audio storage outside the relational database."""

import hashlib
from pathlib import Path


class AudioStorage:
    """Manages safe local storage of uploaded audio recordings."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_audio(self, call_id: str, ext: str, payload: bytes) -> tuple[str, str]:
        """Persist audio bytes atomically under call_id filename and return (path_str, sha256)."""
        safe_ext = ext if ext.startswith(".") else f".{ext}"
        sha256 = hashlib.sha256(payload).hexdigest()
        target_path = (self.base_dir / f"{call_id}{safe_ext}").resolve()
        if not str(target_path).startswith(str(self.base_dir.resolve())):
            raise ValueError("Resolved audio storage path escaped base directory.")
        tmp_path = target_path.with_suffix(f"{safe_ext}.tmp")
        tmp_path.write_bytes(payload)
        tmp_path.replace(target_path)
        return str(target_path), sha256
