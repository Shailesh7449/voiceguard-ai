"""Health check response schemas."""

from datetime import datetime
from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Service liveness and readiness status."""

    status: str
    app_name: str
    version: str
    environment: str
    database_status: str
    active_policies_count: int
    gemini_configured: bool
    open_access: bool = False
    max_audio_file_size_bytes: int = 104_857_600
    timestamp: datetime
