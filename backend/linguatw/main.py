"""FastAPI application factory for the LinguaTW local backend."""

from __future__ import annotations

import logging
import re
import time
from typing import Annotated

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .audio.wav import decode_wav
from .config import Settings
from .errors import AppError, error_body
from .schemas import (
    AsrModelsResponse,
    AudioResponse,
    DemoRequest,
    DemoResponse,
    ErrorResponse,
    HealthResponse,
    TranslateRequest,
    TranslateResponse,
)
from .services.demo import DEMO_NOTE, DEMO_PHRASES, demo_phrase
from .services.manager import SETUP_COMMAND, ModelManager
from .services.pipeline import InferenceService
from .services.text import TraditionalConverter, build_converter

logger = logging.getLogger("linguatw")

WAV_MEDIA_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"})
READ_CHUNK_BYTES = 1024 * 1024
LIVE_SEGMENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_LIVE_SEQUENCE = 100_000

ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorResponse, "description": "Invalid audio or request"},
    413: {"model": ErrorResponse, "description": "Audio upload too large"},
    415: {"model": ErrorResponse, "description": "Unsupported audio media type"},
    422: {
        "model": ErrorResponse,
        "description": "Validation error, unknown ASR model, or no speech detected",
    },
    500: {"model": ErrorResponse, "description": "Local inference failure"},
    503: {
        "model": ErrorResponse,
        "description": "Model not installed, runtime unavailable, or backend busy",
    },
}

API_DESCRIPTION = (
    "Local-only FastAPI backend for LinguaTW. It performs selectable local Mandarin speech "
    "recognition (Whisper Small default ID `whisper-small`; optional `tinyasr-zh-traditional`) "
    "and Traditional Chinese -> English translation on this machine. "
    "No cloud inference, telemetry, or cloud fallback is implemented; an explicitly selected "
    "unready/unknown ASR engine never falls back silently. "
    "Serving never downloads model weights: run `python -m linguatw.setup_models` once "
    "(add `--with-tinyasr` explicitly for TinyASR). "
    "Engine metadata, readiness, license and attribution are at /models/asr. "
    "Interactive docs UI is disabled so no CDN assets are loaded; the OpenAPI schema is at /openapi.json."
)


def create_app(
    settings: Settings | None = None,
    manager: object | None = None,
    converter: TraditionalConverter | None = None,
) -> FastAPI:
    """Build the app. Tests may inject a fake ``manager`` or ``converter``."""
    settings = settings or Settings.from_env()
    settings.apply_offline_environment()
    if converter is None:
        converter = build_converter(settings.traditional_conversion)
    model_manager = manager if manager is not None else ModelManager(settings)
    service = InferenceService(settings, model_manager, converter)  # type: ignore[arg-type]

    app = FastAPI(
        title="LinguaTW Local API",
        version=__version__,
        description=API_DESCRIPTION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.state.settings = settings
    app.state.manager = model_manager
    app.state.service = service

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        max_age=600,
    )

    # -- error handling -------------------------------------------------
    @app.exception_handler(AppError)
    async def _handle_app_error(_request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, retryable=exc.retryable),
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(_request, exc: RequestValidationError) -> JSONResponse:
        # Never echo submitted values (they may contain transcripts).
        first = exc.errors()[0] if exc.errors() else None
        if first:
            location = ".".join(str(part) for part in first.get("loc", ())[1:]) or "request"
            message = f"Invalid {location}: {first.get('msg', 'validation error')}"
        else:
            message = "Request validation failed."
        return JSONResponse(status_code=422, content=error_body("invalid_request", message))

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_error(_request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return JSONResponse(status_code=404, content=error_body("not_found", "Endpoint not found."))
        if exc.status_code == 405:
            return JSONResponse(
                status_code=405,
                content=error_body("method_not_allowed", "Method not allowed for this endpoint."),
            )
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body("http_error", "The request could not be processed."),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request, exc: Exception) -> JSONResponse:
        # Log only the exception type: request content and user data are never logged.
        logger.error("Unhandled backend error type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=error_body(
                "internal_error",
                "The backend encountered an unexpected error. Check the backend console and try again.",
                retryable=True,
            ),
        )

    # -- routes ---------------------------------------------------------
    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        """Report service, runtime, and model readiness without sensitive details."""
        return await run_in_threadpool(service.health)

    @app.get("/models/asr", response_model=AsrModelsResponse, tags=["system"])
    async def asr_models() -> AsrModelsResponse:
        """List selectable local ASR engines with metadata, license/attribution, and readiness.

        Cache/runtime metadata only: never downloads weights and never loads an engine.
        """
        return await run_in_threadpool(service.asr_models)

    @app.post("/demo", response_model=DemoResponse, tags=["demo"])
    async def demo(payload: DemoRequest | None = None) -> DemoResponse:
        """Deterministic phrasebook response. No audio is processed and no model is used."""
        phrase, resolved = demo_phrase(payload.index if payload is not None else 0)
        return DemoResponse(
            mode="demo",
            demo=True,
            transcript_zh_tw=phrase.transcript_zh_tw,
            translation_en=phrase.translation_en,
            index=resolved,
            total_phrases=len(DEMO_PHRASES),
            note=DEMO_NOTE,
        )

    @app.post("/translate", response_model=TranslateResponse, responses=ERROR_RESPONSES, tags=["inference"])
    async def translate(payload: TranslateRequest) -> TranslateResponse:
        """Translate Traditional Chinese text to English with the local model."""
        return await run_in_threadpool(service.translate, payload.text)

    @app.post("/audio", response_model=AudioResponse, responses=ERROR_RESPONSES, tags=["inference"])
    async def audio(
        request: Request,
        file: Annotated[UploadFile, File(description="16-bit PCM WAV, mono/stereo, 0.25-30 s.")],
        client_segment_id: Annotated[str | None, Form()] = None,
        sequence: Annotated[int | None, Form()] = None,
        asr_model: Annotated[
            str | None,
            Form(
                description=(
                    "Optional stable ASR engine ID from GET /models/asr: `whisper-small` "
                    "(default when omitted/blank) or `tinyasr-zh-traditional`. Unknown IDs "
                    "return 422 unknown_asr_model; known unready engines return structured "
                    "503; the backend never silently switches engines."
                )
            ),
        ] = None,
    ) -> AudioResponse:
        """Recognise Taiwan Mandarin speech and translate it to English, both locally.

        Whisper is the default; an explicitly selected engine is honored without fallback,
        and responses echo engine identity/runtime metadata.
        """
        if (client_segment_id is None) != (sequence is None):
            await file.close()
            raise AppError(
                "invalid_request",
                "client_segment_id and sequence must be supplied together.",
                422,
            )
        if client_segment_id is not None:
            if not LIVE_SEGMENT_ID_PATTERN.fullmatch(client_segment_id):
                await file.close()
                raise AppError(
                    "invalid_request",
                    "client_segment_id must match ^[A-Za-z0-9_-]{1,64}$.",
                    422,
                )
            if sequence is None or not 0 <= sequence <= MAX_LIVE_SEQUENCE:
                await file.close()
                raise AppError(
                    "invalid_request",
                    f"sequence must be between 0 and {MAX_LIVE_SEQUENCE}.",
                    422,
                )

        try:
            asr_engine_id = service.resolve_asr_engine_id(asr_model)
        except AppError:
            await file.close()
            raise

        declared_type = (file.content_type or "").split(";")[0].strip().lower()
        max_bytes = settings.max_audio_bytes
        max_mb = max_bytes // (1024 * 1024) or 1

        if declared_type not in WAV_MEDIA_TYPES:
            await file.close()
            raise AppError(
                "unsupported_media_type",
                "Unsupported audio type. Record 16-bit PCM WAV audio (the built-in recorder produces WAV automatically).",
                415,
            )

        buffer = bytearray()
        try:
            while True:
                chunk = await file.read(READ_CHUNK_BYTES)
                if not chunk:
                    break
                buffer.extend(chunk)
                if len(buffer) > max_bytes:
                    raise AppError(
                        "audio_too_large",
                        f"Audio upload exceeds the {max_mb} MB limit.",
                        413,
                    )
        finally:
            await file.close()

        data = bytes(buffer)
        if await request.is_disconnected():
            raise AppError(
                "client_disconnected",
                "The client disconnected before inference started.",
                499,
                retryable=True,
            )
        decode_started = time.perf_counter()
        decoded = await run_in_threadpool(
            lambda: decode_wav(
                data,
                target_sample_rate=settings.target_sample_rate,
                min_duration_s=settings.min_audio_duration_s,
                max_duration_s=settings.max_audio_duration_s,
            )
        )
        if await request.is_disconnected():
            raise AppError(
                "client_disconnected",
                "The client disconnected before inference started.",
                499,
                retryable=True,
            )
        decode_ms = round((time.perf_counter() - decode_started) * 1000)
        return await run_in_threadpool(
            service.process_audio,
            decoded,
            decode_ms,
            client_segment_id=client_segment_id,
            sequence=sequence,
            asr_engine_id=asr_engine_id,
        )

    return app


__all__ = ["create_app", "SETUP_COMMAND"]
