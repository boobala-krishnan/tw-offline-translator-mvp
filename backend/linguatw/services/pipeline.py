"""Inference orchestration: audio -> transcript -> zh-TW text -> English."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any, Protocol

from .. import __version__
from ..audio.wav import DecodedAudio
from ..config import Settings
from ..errors import AppError
from ..schemas import (
    AsrModelsResponse,
    AudioResponse,
    AudioTimingMs,
    HealthResponse,
    TimingMs,
    TranslateResponse,
)
from .manager import SETUP_COMMAND, ModelManager
from .text import IdentityConverter, TraditionalConverter


class ManagerLike(Protocol):
    def models_status(self) -> Any: ...
    def device_status(self) -> Any: ...
    def describe_asr(self, engine_id: str | None = None) -> Any: ...
    def list_asr_models(self) -> Any: ...
    def get_asr(self, engine_id: str | None = None) -> Any: ...
    def get_translator(self) -> Any: ...


def has_meaningful_text(text: str) -> bool:
    """True when the text contains at least one letter or digit (any script)."""
    return any(char.isalnum() for char in text)


# ~-80 dBFS. Rejects only effectively digital silence; normal speech, even very
# quiet speech, sits far above this. This matters because Whisper can emit
# hallucinated phrases from a purely silent clip (observed during live checks).
SILENCE_PEAK_THRESHOLD = 1e-4


def is_effectively_silent(samples: Sequence[float], threshold: float = SILENCE_PEAK_THRESHOLD) -> bool:
    return max((abs(sample) for sample in samples), default=0.0) < threshold


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


class InferenceService:
    def __init__(
        self,
        settings: Settings,
        manager: ManagerLike | ModelManager,
        converter: TraditionalConverter | None = None,
    ) -> None:
        self._settings = settings
        self._manager = manager
        self._converter: TraditionalConverter = converter or IdentityConverter()

    def converter_name(self) -> str:
        return "opencc-s2twp" if self._converter.name == "opencc-s2twp" else "none"

    def health(self) -> HealthResponse:
        models = self._manager.models_status()
        ready = bool(models.asr.ready and models.translation.ready)
        missing_files = not (models.asr.installed and models.translation.installed)
        return HealthResponse(
            status="ok" if ready else "degraded",
            service="linguatw-backend",
            version=__version__,
            mode="local",
            models_ready=ready,
            setup_required=missing_files,
            download_allowed=self._settings.allow_model_download,
            setup_command=SETUP_COMMAND,
            models=models,
            device=self._manager.device_status(),
        )

    def asr_models(self) -> AsrModelsResponse:
        return self._manager.list_asr_models()

    def resolve_asr_engine_id(self, engine_id: str | None = None) -> str:
        """Validate a requested engine ID and return its canonical ID (422 if unknown)."""
        return self._manager.describe_asr(engine_id).id

    def translate(self, text: str) -> TranslateResponse:
        started = time.perf_counter()
        translator = self._manager.get_translator()
        try:
            translation = translator.translate(text).strip()
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "inference_failed",
                "Local translation failed. Check the backend logs (no user text is logged) and try again.",
                500,
                retryable=True,
            ) from exc
        if not translation:
            raise AppError(
                "inference_failed",
                "The translation model returned an empty result. Try rephrasing the phrase.",
                500,
                retryable=True,
            )
        return TranslateResponse(
            mode="local",
            input_text=text,
            translation_en=translation,
            model=self._settings.translation_model_id,
            timing_ms=TimingMs(total=_elapsed_ms(started)),
        )

    def process_audio(
        self,
        decoded: DecodedAudio,
        decode_ms: int = 0,
        *,
        client_segment_id: str | None = None,
        sequence: int | None = None,
        asr_engine_id: str | None = None,
    ) -> AudioResponse:
        started = time.perf_counter()
        descriptor = self._manager.describe_asr(asr_engine_id)
        if is_effectively_silent(decoded.samples):
            raise AppError(
                "no_speech",
                "No speech was detected in that recording. Try again and speak clearly into the microphone.",
                422,
                retryable=True,
            )

        asr = self._manager.get_asr(descriptor.id)
        asr_started = time.perf_counter()
        try:
            raw_transcript = asr.transcribe(decoded.samples, decoded.sample_rate).strip()
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "inference_failed",
                "Local speech recognition failed. Check the backend logs (no audio is logged) and try again.",
                500,
                retryable=True,
            ) from exc
        asr_ms = _elapsed_ms(asr_started)

        transcript = self._converter.convert(raw_transcript).strip()
        if not has_meaningful_text(transcript):
            raise AppError(
                "no_speech",
                "No speech was detected in that recording. Try again and speak clearly into the microphone.",
                422,
                retryable=True,
            )

        translator = self._manager.get_translator()
        translation_started = time.perf_counter()
        try:
            translation = translator.translate(transcript).strip()
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "inference_failed",
                "Local translation failed. Check the backend logs (no transcript is logged) and try again.",
                500,
                retryable=True,
            ) from exc
        translation_ms = _elapsed_ms(translation_started)

        if not translation:
            raise AppError(
                "inference_failed",
                "The translation model returned an empty result. Try recording the phrase again.",
                500,
                retryable=True,
            )

        return AudioResponse(
            mode="local",
            transcript_zh_tw=transcript,
            translation_en=translation,
            asr_model=descriptor.model_id,
            asr_engine=descriptor.id,
            asr_engine_name=descriptor.display_name,
            asr_runtime=descriptor.runtime_label,
            translation_model=self._settings.translation_model_id,
            audio_duration_ms=round(decoded.duration_seconds * 1000),
            traditional_conversion=self.converter_name(),
            timing_ms=AudioTimingMs(
                decode=decode_ms,
                asr=asr_ms,
                translation=translation_ms,
                total=_elapsed_ms(started),
            ),
            client_segment_id=client_segment_id,
            sequence=sequence,
        )
