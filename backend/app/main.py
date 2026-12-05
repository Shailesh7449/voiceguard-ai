"""FastAPI application factory and entrypoint."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes_audits import router as audits_router
from app.api.routes_calls import router as calls_router
from app.api.routes_compliance import router as compliance_router
from app.api.routes_demo import router as demo_router
from app.api.routes_health import router as health_router
from app.api.routes_jobs import router as jobs_router
from app.audit.service import AuditService
from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import InMemoryRateLimiter
from app.database.session import create_db_engine, create_session_factory, init_db
from app.ingestion.storage import AudioStorage
from app.intelligence.base import SafetyAuditor
from app.intelligence.gemini_auditor import GeminiSafetyAuditor
from app.speech.service import SpeechTranscriptionService
from app.speech.transcriber import FasterWhisperTranscriber, SpeechTranscriber
from app.workers.pool import AuditWorkerPool


def create_app(
    custom_settings: Settings | None = None,
    custom_auditor: SafetyAuditor | None = None,
    custom_transcriber: SpeechTranscriber | None = None,
) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    settings = custom_settings or get_settings()
    configure_logging(settings.log_level)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    audio_storage = AudioStorage(settings.audio_storage_dir)

    transcriber: SpeechTranscriber = custom_transcriber or FasterWhisperTranscriber(
        model_size=settings.whisper_model_size,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
        timeout_seconds=settings.whisper_timeout_seconds,
        max_retries=settings.whisper_max_retries,
        semaphore=asyncio.Semaphore(settings.max_concurrent_transcriptions),
    )
    speech_service = SpeechTranscriptionService(
        session_factory=session_factory,
        transcriber=transcriber,
    )

    gemini_key = (
        settings.gemini_api_key.get_secret_value()
        if settings.gemini_api_key is not None
        else None
    )
    auditor: SafetyAuditor = custom_auditor or GeminiSafetyAuditor(
        api_key=gemini_key,
        model_name=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        max_retries=settings.gemini_max_retries,
        model_semaphore=asyncio.Semaphore(settings.max_concurrent_model_calls),
    )
    audit_service = AuditService(
        session_factory=session_factory,
        auditor=auditor,
        model_version=settings.gemini_model,
        speech_service=speech_service,
        audit_semaphore=asyncio.Semaphore(settings.max_concurrent_audits),
        processing_timeout_seconds=settings.audit_stage_timeout_seconds,
        max_attempts=settings.job_max_attempts,
    )
    worker_pool = AuditWorkerPool(
        audit_service=audit_service,
        num_workers=settings.max_concurrent_audits,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        init_db(engine)
        await worker_pool.start()
        try:
            yield
        finally:
            await worker_pool.stop()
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
    application.state.transcriber = transcriber
    application.state.speech_service = speech_service
    application.state.auditor = auditor
    application.state.audit_service = audit_service
    application.state.worker_pool = worker_pool

    rate_limiter = InMemoryRateLimiter(window_seconds=60.0)
    application.state.rate_limiter = rate_limiter

    cors_list = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def rate_limit_middleware(request, call_next):
        enforce = settings.rate_limit_enabled and (
            settings.app_env != "testing" or settings.rate_limit_enforce_in_tests
        )
        if enforce and request.url.path.startswith("/api/v1/"):
            client_host = request.client.host if request.client else "unknown"
            is_write = request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
            bucket = "write" if is_write else "read"
            limit = settings.rate_limit_write_rpm if is_write else settings.rate_limit_read_rpm
            allowed, retry_after = rate_limiter.check(client_host, bucket, limit)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please wait before retrying."},
                    headers={"Retry-After": str(retry_after)},
                )
        return await call_next(request)

    @application.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    application.include_router(health_router)
    application.include_router(demo_router)
    application.include_router(calls_router)
    application.include_router(audits_router)
    application.include_router(jobs_router)
    application.include_router(compliance_router)

    return application


app = create_app()
