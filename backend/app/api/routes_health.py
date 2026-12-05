"""Health check endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db
from app.config import Settings
from app.database.models import Policy
from app.schemas.health import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    """Verify service and database connectivity without exposing secrets."""
    db_status = "ok"
    active_policies = 0
    http_status = status.HTTP_200_OK
    overall = "healthy"

    try:
        db.execute(text("SELECT 1"))
        active_policies = int(
            db.execute(
                select(func.count(Policy.id)).where(Policy.is_active.is_(True))
            ).scalar_one()
        )
    except Exception:
        db_status = "error"
        overall = "degraded"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE

    gemini_configured = bool(
        settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
    )

    payload = HealthResponse(
        status=overall,
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database_status=db_status,
        active_policies_count=active_policies,
        gemini_configured=gemini_configured,
        open_access=not settings.api_auth_enabled,
        max_audio_file_size_bytes=settings.max_audio_file_size_bytes,
        timestamp=datetime.now(timezone.utc),
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump(mode="json"))
