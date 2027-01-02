"""Typed request and response models shared by the API and the frontend client."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ModelStatus(BaseModel):
    id: str
    revision: str
    installed: bool = Field(description="Model files are present in the local cache.")
    dependencies_available: bool = Field(description="The local inference runtime imports successfully.")
    loaded: bool = Field(description="Model is loaded in this process.")
    ready: bool
    state: Literal["ready", "not_installed", "runtime_unavailable"]


class ModelsStatus(BaseModel):
    asr: ModelStatus
    translation: ModelStatus


class AsrEngineInfo(BaseModel):
    id: str = Field(description="Stable engine ID accepted by POST /audio asr_model.")
    name: str
    family: str
    runtime: str
    language: str
    script: str
    offline: bool
    download_bytes: int = Field(ge=0, description="Verified compressed download size in bytes.")
    download_label: str = Field(
        description="Human-readable compressed download size; not installed app size or peak RAM."
    )
    ram_note: str = Field(description="Labelled upstream estimate or local measurement.")
    source: str = Field(description="Pinned upstream model/asset repository and revision/source.")
    license: str = Field(description="License identifier(s) and required attribution summary.")
    attribution: str = Field(description="Attribution names to preserve with redistribution.")
    installed: bool
    dependencies_available: bool
    loaded: bool
    ready: bool
    state: Literal["ready", "not_installed", "runtime_unavailable"]
    setup: str


class AsrModelsResponse(BaseModel):
    default: str
    engines: list[AsrEngineInfo]


class DeviceStatus(BaseModel):
    requested: str
    resolved: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: Literal["linguatw-backend"]
    version: str
    mode: Literal["local"]
    models_ready: bool
    setup_required: bool
    download_allowed: bool
    setup_command: str
    models: ModelsStatus
    device: DeviceStatus


class DemoRequest(BaseModel):
    index: int = Field(default=0, ge=0, le=1_000_000)


class DemoResponse(BaseModel):
    mode: Literal["demo"]
    demo: Literal[True]
    transcript_zh_tw: str
    translation_en: str
    index: int
    total_phrases: int
    note: str


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500, description="Traditional Chinese text to translate.")

    @field_validator("text")
    @classmethod
    def _strip_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text must contain at least one non-whitespace character")
        return stripped


class TimingMs(BaseModel):
    total: int


class TranslateResponse(BaseModel):
    mode: Literal["local"]
    input_text: str
    translation_en: str
    model: str
    timing_ms: TimingMs


class AudioTimingMs(BaseModel):
    decode: int
    asr: int
    translation: int
    total: int


class AudioResponse(BaseModel):
    mode: Literal["local"]
    transcript_zh_tw: str
    translation_en: str
    asr_model: str
    asr_engine: str
    asr_engine_name: str
    asr_runtime: str
    translation_model: str
    audio_duration_ms: int
    traditional_conversion: Literal["opencc-s2twp", "none"]
    timing_ms: AudioTimingMs
    client_segment_id: str | None = None
    sequence: int | None = None
