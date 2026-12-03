"""Official google-genai SDK integration for semantic voice call auditing."""

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from app.intelligence.prompt_guard import (
    SYSTEM_INSTRUCTION,
    build_untrusted_transcript_prompt,
    detect_prompt_injection_signals,
)
from app.intelligence.schemas import AIAuditResult, GeminiAuditPayload

logger = logging.getLogger(__name__)


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    code = getattr(exc, "code", None)
    return code == 429 or "429" in msg or "RESOURCE_EXHAUSTED" in msg or "RATE" in msg


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    if _is_rate_limit_error(exc):
        return True
    code = getattr(exc, "code", None)
    if code in {408, 429, 500, 502, 503, 504}:
        return True
    msg = str(exc).upper()
    return any(tok in msg for tok in ("UNAVAILABLE", "TIMEOUT", "DEADLINE", "503", "500"))


class GeminiSafetyAuditor:
    """Gemini-backed semantic safety auditor with retries, timeouts, and strict JSON validation."""

    def __init__(
        self,
        api_key: str | None,
        model_name: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        model_semaphore: asyncio.Semaphore | None = None,
        client_factory: Callable[[str, float], Any] | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.model_semaphore = model_semaphore or asyncio.Semaphore(2)
        self._client_factory = client_factory

    def _create_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory(self.api_key, self.timeout_seconds)
        timeout_ms = max(1000, int(self.timeout_seconds * 1000))
        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )

    def _invoke_sync(self, prompt: str) -> tuple[str, dict[str, int] | None]:
        client = self._create_client()
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=GeminiAuditPayload,
        )
        response = client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=config,
        )
        raw_text = getattr(response, "text", None)
        if not raw_text:
            raise ValueError("Gemini returned an empty response body.")
        usage = getattr(response, "usage_metadata", None)
        token_usage = None
        if usage is not None:
            token_usage = {
                k: int(v)
                for k, v in {
                    "prompt_tokens": getattr(usage, "prompt_token_count", None),
                    "candidates_tokens": getattr(usage, "candidates_token_count", None),
                    "total_tokens": getattr(usage, "total_token_count", None),
                }.items()
                if isinstance(v, int)
            } or None
        return raw_text, token_usage

    async def analyze_call(
        self,
        segments: Sequence[object],
        policies: Sequence[object],
    ) -> AIAuditResult:
        """Analyze call transcript via Gemini, returning structured findings or explicit unavailable/error state."""
        injection_quotes = detect_prompt_injection_signals(segments)
        injection_detected = len(injection_quotes) > 0

        if not segments:
            return AIAuditResult(
                status="UNAVAILABLE",
                model_version=self.model_name,
                error_message="No transcript segments available for AI analysis.",
                prompt_injection_detected=injection_detected,
                prompt_injection_quotes=injection_quotes,
            )

        if not self.api_key:
            return AIAuditResult(
                status="UNAVAILABLE",
                model_version=self.model_name,
                error_message="GEMINI_API_KEY is not configured; semantic AI audit unavailable.",
                prompt_injection_detected=injection_detected,
                prompt_injection_quotes=injection_quotes,
            )

        prompt = build_untrusted_transcript_prompt(segments, policies)
        started = time.perf_counter()
        last_error: Exception | None = None
        attempts = 0

        for attempt in range(self.max_retries + 1):
            attempts = attempt + 1
            try:
                async with self.model_semaphore:
                    raw_text, token_usage = await asyncio.wait_for(
                        asyncio.to_thread(self._invoke_sync, prompt),
                        timeout=self.timeout_seconds,
                    )
                payload = GeminiAuditPayload.model_validate_json(raw_text)
                latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                return AIAuditResult(
                    status="COMPLETED",
                    model_version=self.model_name,
                    payload=payload,
                    latency_ms=latency_ms,
                    attempts=attempts,
                    token_usage=token_usage,
                    prompt_injection_detected=injection_detected,
                    prompt_injection_quotes=injection_quotes,
                )
            except (ValidationError, ValueError) as exc:
                last_error = exc
                logger.warning("Gemini response schema validation failed: %s", type(exc).__name__)
                break
            except (genai_errors.APIError, TimeoutError, asyncio.TimeoutError, Exception) as exc:
                last_error = exc
                logger.warning(
                    "Gemini call attempt %s/%s failed (%s)",
                    attempts,
                    self.max_retries + 1,
                    type(exc).__name__,
                )
                if attempt < self.max_retries and _is_retryable_error(exc):
                    backoff = min(4.0, 0.5 * (2**attempt))
                    await asyncio.sleep(backoff)
                    continue
                break

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if isinstance(last_error, (TimeoutError, asyncio.TimeoutError)):
            status_val = "TIMEOUT"
        elif last_error is not None and _is_rate_limit_error(last_error):
            status_val = "RATE_LIMITED"
        else:
            status_val = "ERROR"

        err_msg = f"{type(last_error).__name__}: {str(last_error)[:240]}" if last_error else "Unknown AI error"
        return AIAuditResult(
            status=status_val,
            model_version=self.model_name,
            error_message=err_msg,
            latency_ms=latency_ms,
            attempts=attempts,
            prompt_injection_detected=injection_detected,
            prompt_injection_quotes=injection_quotes,
        )
