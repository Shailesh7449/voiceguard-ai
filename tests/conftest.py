"""Shared pytest fixtures using isolated temporary SQLite databases and audio storage."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database.session import create_db_engine, create_session_factory, init_db
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_voiceguard.db"
    audio_dir = tmp_path / "audio"
    return Settings(
        app_env="testing",
        database_url=f"sqlite:///{db_file.as_posix()}",
        audio_storage_dir=audio_dir,
        max_audio_file_size_bytes=1024 * 1024,
        api_auth_enabled=True,
        api_key_admin="test-admin-key",
        api_key_auditor="test-auditor-key",
        api_key_ingest="test-ingest-key",
        api_key_viewer="test-viewer-key",
        gemini_api_key=None,
    )


@pytest.fixture()
def db_session(test_settings: Settings):
    engine = create_db_engine(test_settings.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        yield session
    engine.dispose()


@pytest.fixture()
def client(test_settings: Settings):
    app = create_app(custom_settings=test_settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    return {"X-API-Key": "test-admin-key"}


@pytest.fixture()
def ingest_headers() -> dict[str, str]:
    return {"X-API-Key": "test-ingest-key"}


@pytest.fixture()
def viewer_headers() -> dict[str, str]:
    return {"X-API-Key": "test-viewer-key"}
