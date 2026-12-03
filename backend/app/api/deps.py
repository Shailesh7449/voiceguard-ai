"""Shared FastAPI dependencies for database sessions, storage, and services."""

from collections.abc import Generator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.ingestion.service import CallIngestionService
from app.ingestion.storage import AudioStorage


def get_app_settings(request: Request) -> Settings:
    """Retrieve application settings bound to app state."""
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session, None, None]:
    """Provide a request-scoped SQLAlchemy session."""
    session_factory = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_audio_storage(request: Request) -> AudioStorage:
    """Retrieve AudioStorage service from app state."""
    return request.app.state.audio_storage


def get_ingestion_service(
    db: Session = Depends(get_db),
    storage: AudioStorage = Depends(get_audio_storage),
    settings: Settings = Depends(get_app_settings),
) -> CallIngestionService:
    """Construct CallIngestionService for the current request."""
    return CallIngestionService(
        db=db,
        storage=storage,
        max_audio_size_bytes=settings.max_audio_file_size_bytes,
    )
