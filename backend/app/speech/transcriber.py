"""Faster-Whisper transcription engine with streaming container probing and CPU fallback."""

import asyncio
import ctypes
import logging
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import av
import ctranslate2
from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


class AudioProcessingError(Exception):
    """Base error for speech audio processing failures."""


class CorruptedAudioError(AudioProcessingError):
    """Raised when an audio file cannot be decoded or has a corrupted stream."""


class EmptyAudioError(AudioProcessingError):
    """Raised when an audio file has zero duration or zero audio samples."""


class UnsupportedAudioError(AudioProcessingError):
    """Raised when an audio container/extension is unsupported."""


@dataclass(frozen=True)
class SpeechSegment:
    """Single timestamped transcription segment without fabricated diarization."""

    segment_index: int
    speaker: str
    text: str
    start_time: float
    end_time: float
    confidence: float | None
    no_speech_prob: float | None = None


@dataclass
class TranscriptionReport:
    """Complete speech transcription result and measured performance telemetry."""

    status: Literal["COMPLETED", "EMPTY_AUDIO", "FAILED"]
    segments: list[SpeechSegment] = field(default_factory=list)
    detected_language: str | None = None
    language_probability: float | None = None
    audio_duration_seconds: float | None = None
    transcription_latency_ms: float = 0.0
    real_time_factor: float | None = None
    mean_confidence: float | None = None
    low_quality_audio: bool = False
    model_descriptor: str = ""
    device_used: str = "cpu"
    compute_type_used: str = "int8"
    error_message: str | None = None
    attempts: int = 1


ProgressCallback = Callable[[float, float, int], None]


class SpeechTranscriber(Protocol):
    """Replaceable speech-to-text transcription interface."""

    async def transcribe_file(
        self,
        audio_path: Path,
        language: str | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> TranscriptionReport:
        """Transcribe an audio file from disk."""
        ...


def probe_audio_duration_quick(audio_path: Path) -> float | None:
    """Fast header-only duration inspection for WAV/MP3 uploads (<5ms when headers specify duration)."""
    try:
        if not audio_path.exists() or audio_path.stat().st_size == 0:
            return None
        with av.open(str(audio_path)) as container:
            if not container.streams.audio:
                return None
            stream = container.streams.audio[0]
            if container.duration is not None and container.duration > 0:
                return round(float(container.duration) / float(av.time_base), 3)
            if stream.duration is not None and stream.time_base is not None and stream.duration > 0:
                return round(float(stream.duration * stream.time_base), 3)
    except Exception:
        return None
    return None


def _probe_audio_stream(audio_path: Path) -> float:
    """Validate audio container/stream iteratively via PyAV and return duration in seconds."""
    if not audio_path.exists():
        raise CorruptedAudioError(f"Audio file not found: {audio_path}")
    if audio_path.stat().st_size == 0:
        raise EmptyAudioError("Audio file is 0 bytes.")
    if audio_path.suffix.lower() not in {".wav", ".mp3"}:
        raise UnsupportedAudioError(f"Unsupported audio extension: {audio_path.suffix}")

    try:
        with av.open(str(audio_path)) as container:
            if not container.streams.audio:
                raise CorruptedAudioError("Audio file contains no audio streams.")
            stream = container.streams.audio[0]
            sample_rate = stream.rate or 16000

            decoded_samples = 0
            for frame in container.decode(audio=0):
                decoded_samples += frame.samples
                # Validate at least the opening frames and estimate duration cleanly
                if container.duration is not None and decoded_samples > 0:
                    break

            if decoded_samples == 0:
                raise EmptyAudioError("Audio stream decoded 0 samples.")

            if container.duration is not None and container.duration > 0:
                duration_s = float(container.duration) / float(av.time_base)
            elif stream.duration is not None and stream.time_base is not None and stream.duration > 0:
                duration_s = float(stream.duration * stream.time_base)
            else:
                # Re-iterate frames if container header lacked duration
                total_samples = 0
                with av.open(str(audio_path)) as c2:
                    for frame in c2.decode(audio=0):
                        total_samples += frame.samples
                duration_s = float(total_samples) / float(sample_rate)

            if duration_s <= 0.05:
                raise EmptyAudioError(f"Audio duration too short ({duration_s:.3f}s).")
            return round(duration_s, 3)
    except (EmptyAudioError, CorruptedAudioError, UnsupportedAudioError):
        raise
    except (av.FFmpegError, EOFError, OSError, ValueError) as exc:
        raise CorruptedAudioError(f"Failed to decode audio container: {exc}") from exc


_SHARED_CACHE_LOCK = threading.Lock()
_SHARED_MODEL_CACHE: dict[tuple[str, str, str], WhisperModel] = {}


def _cuda_runtime_available() -> bool:
    """Verify both a CUDA device and required CUDA runtime libraries are available."""
    try:
        if ctranslate2.get_cuda_device_count() <= 0:
            return False
    except Exception:
        return False

    if sys.platform == "win32":
        for dll in ("cublas64_12.dll", "cublas64_11.dll"):
            try:
                ctypes.WinDLL(dll)
                return True
            except OSError:
                continue
        return False
    return True


class FasterWhisperTranscriber:
    """Faster-Whisper transcription service with automatic CPU fallback and bounded concurrency."""

    def __init__(
        self,
        model_size: str = "base",
        device: str = "auto",
        compute_type: str = "int8",
        timeout_seconds: float = 300.0,
        max_retries: int = 2,
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self.model_size = model_size
        self.requested_device = device
        self.requested_compute_type = compute_type
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.semaphore = semaphore or asyncio.Semaphore(2)
        self._lock = threading.Lock()
        self._model: WhisperModel | None = None
        self._device_used: str = "cpu"
        self._compute_type_used: str = "int8"

    def _resolve_device(self) -> tuple[str, str]:
        if self.requested_device == "cpu":
            return "cpu", self.requested_compute_type or "int8"
        if self.requested_device in {"auto", "cuda"} and _cuda_runtime_available():
            return "cuda", "float16" if self.requested_compute_type == "default" else self.requested_compute_type
        return "cpu", "int8"

    def _get_model(self) -> tuple[WhisperModel, str, str]:
        with self._lock:
            if self._model is not None:
                return self._model, self._device_used, self._compute_type_used

            device, compute_type = self._resolve_device()
            cpu_threads = min(8, os.cpu_count() or 4)
            cache_key = (self.model_size, device, compute_type)

            with _SHARED_CACHE_LOCK:
                cached = _SHARED_MODEL_CACHE.get(cache_key)
                if cached is not None:
                    self._model = cached
                    self._device_used = device
                    self._compute_type_used = compute_type
                    return self._model, self._device_used, self._compute_type_used

                try:
                    model = WhisperModel(
                        self.model_size,
                        device=device,
                        compute_type=compute_type,
                        cpu_threads=cpu_threads,
                    )
                except Exception as exc:
                    if device != "cpu":
                        logger.warning(
                            "Failed to initialize Faster-Whisper on %s (%s); falling back to CPU int8",
                            device,
                            type(exc).__name__,
                        )
                        device, compute_type = "cpu", "int8"
                        cache_key = (self.model_size, device, compute_type)
                        model = _SHARED_MODEL_CACHE.get(cache_key) or WhisperModel(
                            self.model_size,
                            device="cpu",
                            compute_type="int8",
                            cpu_threads=cpu_threads,
                        )
                    else:
                        raise

                _SHARED_MODEL_CACHE[cache_key] = model
                self._model = model
                self._device_used = device
                self._compute_type_used = compute_type
                return self._model, self._device_used, self._compute_type_used

    def _run_whisper(
        self,
        audio_path: Path,
        language: str | None,
        progress_callback: ProgressCallback | None = None,
    ) -> TranscriptionReport:
        duration_s = _probe_audio_stream(audio_path)
        started = time.perf_counter()
        if progress_callback is not None:
            try:
                progress_callback(0.0, duration_s, 0)
            except Exception:
                logger.debug("Ignoring progress callback init error", exc_info=True)
        model, device_used, compute_used = self._get_model()

        def _decode_segments(use_vad: bool) -> tuple[list[SpeechSegment], str | None, float | None]:
            try:
                effective_lang = None if language in (None, "", "auto") else language
                raw_segments, info = model.transcribe(
                    str(audio_path),
                    language=effective_lang,
                    beam_size=2,
                    vad_filter=use_vad,
                    condition_on_previous_text=True,
                )
                det_lang = getattr(info, "language", None) or effective_lang
                raw_prob = getattr(info, "language_probability", None)
                det_prob = round(float(raw_prob), 4) if raw_prob is not None else None
                collected: list[SpeechSegment] = []
                last_report_at = time.monotonic()
                for idx, seg in enumerate(raw_segments):
                    raw_end = float(getattr(seg, "end", 0.0) or 0.0)
                    text = (seg.text or "").strip()
                    no_speech_prob = getattr(seg, "no_speech_prob", None)
                    skip_seg = not text or (no_speech_prob is not None and float(no_speech_prob) >= 0.75)
                    if not skip_seg:
                        avg_logprob = getattr(seg, "avg_logprob", None)
                        conf = (
                            round(max(0.0, min(1.0, math.exp(float(avg_logprob)))), 4)
                            if avg_logprob is not None
                            else None
                        )
                        collected.append(
                            SpeechSegment(
                                segment_index=len(collected),
                                speaker="unknown",
                                text=text,
                                start_time=round(max(0.0, float(seg.start)), 3),
                                end_time=round(max(float(seg.start), raw_end), 3),
                                confidence=conf,
                                no_speech_prob=no_speech_prob,
                            )
                        )
                    if progress_callback is not None and duration_s > 0:
                        now_mono = time.monotonic()
                        if idx == 0 or (idx + 1) % 4 == 0 or (now_mono - last_report_at) >= 1.0:
                            last_report_at = now_mono
                            try:
                                progress_callback(
                                    min(duration_s, round(max(0.0, raw_end), 3)),
                                    duration_s,
                                    len(collected),
                                )
                            except Exception:
                                logger.debug("Ignoring progress callback update error", exc_info=True)
                if progress_callback is not None and duration_s > 0:
                    try:
                        progress_callback(duration_s, duration_s, len(collected))
                    except Exception:
                        logger.debug("Ignoring progress callback final error", exc_info=True)
                return collected, det_lang, det_prob
            except Exception as exc:
                if device_used != "cpu" and ("cublas" in str(exc).lower() or "cudnn" in str(exc).lower() or "cuda" in str(exc).lower()):
                    raise RuntimeError(f"CUDA runtime unavailable: {exc}") from exc
                raise

        try:
            segments, det_lang, det_prob = _decode_segments(use_vad=True)
        except RuntimeError as exc:
            if "CUDA runtime unavailable" in str(exc):
                with self._lock:
                    self._model = WhisperModel(
                        self.model_size,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=min(8, os.cpu_count() or 4),
                    )
                    self._device_used = "cpu"
                    self._compute_type_used = "int8"
                model, device_used, compute_used = self._get_model()
                segments, det_lang, det_prob = _decode_segments(use_vad=True)
            else:
                raise

        latency_s = time.perf_counter() - started
        latency_ms = round(latency_s * 1000.0, 2)
        rtf = round(latency_s / duration_s, 4) if duration_s > 0 else None

        confs = [s.confidence for s in segments if s.confidence is not None]
        mean_conf = round(sum(confs) / len(confs), 4) if confs else None
        model_desc = f"faster-whisper:{self.model_size}:{device_used}:{compute_used}"

        if not segments:
            return TranscriptionReport(
                status="EMPTY_AUDIO",
                segments=[],
                detected_language=det_lang,
                language_probability=det_prob,
                audio_duration_seconds=duration_s,
                transcription_latency_ms=latency_ms,
                real_time_factor=rtf,
                mean_confidence=None,
                low_quality_audio=True,
                model_descriptor=model_desc,
                device_used=device_used,
                compute_type_used=compute_used,
                error_message="Audio contained no intelligible speech segments.",
            )

        low_quality = mean_conf is not None and mean_conf < 0.45
        return TranscriptionReport(
            status="COMPLETED",
            segments=segments,
            detected_language=det_lang,
            language_probability=det_prob,
            audio_duration_seconds=duration_s,
            transcription_latency_ms=latency_ms,
            real_time_factor=rtf,
            mean_confidence=mean_conf,
            low_quality_audio=low_quality,
            model_descriptor=model_desc,
            device_used=device_used,
            compute_type_used=compute_used,
        )

    async def transcribe_file(
        self,
        audio_path: Path,
        language: str | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> TranscriptionReport:
        """Transcribe audio file with bounded concurrency, duration-scaled timeouts, and transient retries."""
        duration_hint = probe_audio_duration_quick(audio_path)
        effective_timeout = self.timeout_seconds
        if duration_hint is not None and self.timeout_seconds >= 30.0:
            # Allow long audio (8-15+ min) sufficient time even under CPU contention without infinite hangs.
            effective_timeout = max(self.timeout_seconds, duration_hint * 1.8 + 120.0)

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with self.semaphore:
                    run_args = (
                        (audio_path, language, progress_callback)
                        if progress_callback is not None
                        else (audio_path, language)
                    )
                    report = await asyncio.wait_for(
                        asyncio.to_thread(self._run_whisper, *run_args),
                        timeout=effective_timeout,
                    )
                report.attempts = attempt + 1
                return report
            except (CorruptedAudioError, EmptyAudioError, UnsupportedAudioError) as exc:
                status_val: Literal["EMPTY_AUDIO", "FAILED"] = (
                    "EMPTY_AUDIO" if isinstance(exc, EmptyAudioError) else "FAILED"
                )
                return TranscriptionReport(
                    status=status_val,
                    model_descriptor=f"faster-whisper:{self.model_size}:{self._device_used}:{self._compute_type_used}",
                    device_used=self._device_used,
                    compute_type_used=self._compute_type_used,
                    error_message=str(exc),
                    low_quality_audio=isinstance(exc, EmptyAudioError),
                    attempts=attempt + 1,
                )
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Whisper transcription attempt %s/%s failed (%s: %s)",
                    attempt + 1,
                    self.max_retries + 1,
                    type(exc).__name__,
                    str(exc)[:160],
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(min(2.0, 0.5 * (2**attempt)))
                    continue

        return TranscriptionReport(
            status="FAILED",
            model_descriptor=f"faster-whisper:{self.model_size}:{self._device_used}:{self._compute_type_used}",
            device_used=self._device_used,
            compute_type_used=self._compute_type_used,
            error_message=f"{type(last_exc).__name__}: {str(last_exc)[:240]}" if last_exc else "Transcription failed",
            attempts=self.max_retries + 1,
        )
