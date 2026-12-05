"""Application configuration loaded safely from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed application settings for VoiceGuard AI."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "VoiceGuard AI"
    app_env: str = "development"
    app_version: str = "0.1.0"
    log_level: str = "INFO"

    database_url: str = "sqlite:///./data/voiceguard.db"
    audio_storage_dir: Path = Path("./data/audio")
    max_audio_file_size_bytes: int = Field(default=104_857_600, ge=1024)

    api_auth_enabled: bool = False
    api_key_admin: str = "vg-dev-admin-key-change-me"
    api_key_auditor: str = "vg-dev-auditor-key-change-me"
    api_key_ingest: str = "vg-dev-ingest-key-change-me"
    api_key_viewer: str = "vg-dev-viewer-key-change-me"

    rate_limit_enabled: bool = True
    rate_limit_write_rpm: int = Field(default=60, ge=1)
    rate_limit_read_rpm: int = Field(default=300, ge=1)
    rate_limit_enforce_in_tests: bool = False

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = Field(default=45.0, gt=0)
    gemini_max_retries: int = Field(default=2, ge=0)

    whisper_model_size: str = "base"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    whisper_timeout_seconds: float = Field(default=900.0, gt=0)
    whisper_max_retries: int = Field(default=2, ge=0)
    max_concurrent_transcriptions: int = Field(default=2, ge=1)

    audit_stage_timeout_seconds: float = Field(default=180.0, gt=0)
    job_max_attempts: int = Field(default=3, ge=1)
    max_concurrent_audits: int = Field(default=4, ge=1)
    max_concurrent_model_calls: int = Field(default=2, ge=1)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
