"""FastAPI application factory and entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_calls import router as calls_router
from app.api.routes_health import router as health_router
from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.database.session import create_db_engine, create_session_factory, init_db
from app.ingestion.storage import AudioStorage


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    settings = custom_settings or get_settings()
    configure_logging(settings.log_level)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    audio_storage = AudioStorage(settings.audio_storage_dir)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        init_db(engine)
        yield
        engine.dispose()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="VoiceGuard AI — Explainable AI Voice Agent Safety & Invariant Verification Platform",
        lifespan=lifespan,
    )

    application.state.settings = settings
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.audio_storage = audio_storage

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(calls_router)

    return application


app = create_app()
