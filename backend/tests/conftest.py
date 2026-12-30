"""Shared fixtures: tiny WAV builders and injectable fake model services.

No test downloads model weights or imports PyTorch.
"""

from __future__ import annotations

import io
import math
import struct
import wave
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.main import create_app
from linguatw.schemas import (
    AsrEngineInfo,
    AsrModelsResponse,
    DeviceStatus,
    ModelsStatus,
    ModelStatus,
)
from linguatw.services.text import IdentityConverter


def make_wav(
    duration_s: float = 1.0,
    *,
    rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
    amplitude: float = 0.2,
    frequency: float = 440.0,
) -> bytes:
    """Build a small sine-wave WAV file in memory."""
    frame_count = max(1, int(duration_s * rate))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width)
        writer.setframerate(rate)
        frames = bytearray()
        for index in range(frame_count):
            value = amplitude * math.sin(2.0 * math.pi * frequency * index / rate)
            for _ in range(channels):
                if sample_width == 2:
                    frames.extend(struct.pack("<h", int(value * 32767)))
                elif sample_width == 1:
                    frames.append(int(value * 127) + 128)
                else:
                    raise ValueError("unsupported sample_width in test helper")
        writer.writeframes(bytes(frames))
    return buffer.getvalue()


class FakeAsr:
    def __init__(self, text: str = "请问，捷运站怎么走？", error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[tuple[int, int]] = []

    def transcribe(self, samples: Sequence[float], sample_rate: int) -> str:
        self.calls.append((len(samples), sample_rate))
        if self.error is not None:
            raise self.error
        return self.text


class FakeTranslator:
    def __init__(self, text: str = "Excuse me, how do I get to the MRT station?", error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[str] = []
        self.load_calls = 0

    def load(self) -> None:
        self.load_calls += 1

    def translate(self, text: str) -> str:
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return self.text


class FakeConverter:
    name = "opencc-s2twp"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def convert(self, text: str) -> str:
        self.calls.append(text)
        return (
            text.replace("请", "請")
            .replace("问", "問")
            .replace("运", "運")
            .replace("么", "麼")
        )


FAKE_ASR_ENGINES: dict[str, dict[str, Any]] = {
    "whisper-small": {
        "id": "whisper-small",
        "model_id": "openai/whisper-small",
        "revision": "rev-asr",
        "name": "Whisper Small",
        "family": "Whisper",
        "runtime": "PyTorch + Transformers",
        "language": "zh (Mandarin), converted to zh-TW with OpenCC s2twp",
        "script": "Traditional Chinese (Taiwan) after normalization",
        "download_bytes": 966_995_080,
        "download_label": "~967 MB model weights (plus tokenizer/config files)",
        "ram_note": "Not measured locally; RAM depends on runtime and device.",
        "source": "openai/whisper-small@rev-asr",
        "license": "Apache-2.0",
        "attribution": "OpenAI Whisper",
        "setup": "python -m linguatw.setup_models",
    },
    "tinyasr-zh-traditional": {
        "id": "tinyasr-zh-traditional",
        "model_id": "TelegramMessenger/TinyASR",
        "revision": "rev-tinyasr",
        "name": "TinyASR Chinese (Traditional)",
        "family": "TinyASR (Zipformer INT4)",
        "runtime": "TinyASR native library (pinned C API)",
        "language": "zh-Hant (Mandarin; preliminary Taiwan Mandarin smoke only)",
        "script": "Traditional Chinese",
        "download_bytes": 39_185_289,
        "download_label": "~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)",
        "ram_note": "Test fake RAM note.",
        "source": "TelegramMessenger/TinyASR@rev-tinyasr",
        "license": "Apache-2.0; Silero VAD: MIT; YODAS v3 CC BY 3.0",
        "attribution": "TinyASR, TelegramMessenger/TinyASR, Silero VAD, YODAS v3",
        "setup": "python -m linguatw.setup_models --with-tinyasr",
    },
}


class FakeManager:
    """Duck-typed stand-in for ``ModelManager``."""

    def __init__(
        self,
        *,
        state: str = "ready",
        asr: FakeAsr | None = None,
        translator: FakeTranslator | None = None,
    ) -> None:
        self.state = state
        self.asr = asr or FakeAsr()
        self.translator = translator or FakeTranslator()
        self.translator_requests = 0
        self.asr_requests = 0
        self.asr_engine_ids: list[str] = []
        self.loaded_asr_engine_id: str | None = None

    def _status(self, kind: str, model_id: str, revision: str, loaded: bool) -> ModelStatus:
        installed = self.state != "not_installed"
        dependencies = self.state != "runtime_unavailable"
        return ModelStatus(
            id=model_id,
            revision=revision,
            installed=installed,
            dependencies_available=dependencies,
            loaded=loaded,
            ready=self.state == "ready",
            state=self.state,  # type: ignore[arg-type]
        )

    def models_status(self) -> ModelsStatus:
        return ModelsStatus(
            asr=self._status(
                "asr", "fake/whisper", "rev-asr", self.loaded_asr_engine_id == "whisper-small"
            ),
            translation=self._status(
                "translation", "fake/translator", "rev-mt", self.translator_requests > 0
            ),
        )

    def device_status(self) -> DeviceStatus:
        return DeviceStatus(requested="auto", resolved="cpu")

    def describe_asr(self, engine_id: str | None = None) -> Any:
        key = (engine_id or "").strip() or "whisper-small"
        info = FAKE_ASR_ENGINES.get(key)
        if info is None:
            raise AppError(
                "unknown_asr_model",
                "Unknown speech recognition model. Choose one of the locally supported engines.",
                422,
            )
        return SimpleNamespace(
            id=key,
            model_id=info["model_id"],
            display_name=info["name"],
            runtime_label=info["runtime"],
        )

    def list_asr_models(self) -> AsrModelsResponse:
        engines = []
        for key, info in FAKE_ASR_ENGINES.items():
            status = self._status(
                "asr",
                info["model_id"],
                info["revision"],
                self.loaded_asr_engine_id == key,
            )
            engines.append(
                AsrEngineInfo(
                    id=key,
                    name=info["name"],
                    family=info["family"],
                    runtime=info["runtime"],
                    language=info["language"],
                    script=info["script"],
                    offline=True,
                    download_bytes=info["download_bytes"],
                    download_label=info["download_label"],
                    ram_note=info["ram_note"],
                    source=info["source"],
                    license=info["license"],
                    attribution=info["attribution"],
                    installed=status.installed,
                    dependencies_available=status.dependencies_available,
                    loaded=status.loaded,
                    ready=status.ready,
                    state=status.state,
                    setup=info["setup"],
                )
            )
        return AsrModelsResponse(default="whisper-small", engines=engines)

    def _check(self, kind: str) -> None:
        if self.state == "runtime_unavailable":
            raise AppError("runtime_unavailable", "Local inference runtime is not available.", 503)
        if self.state == "not_installed":
            raise AppError(
                "model_not_installed",
                f"The {kind} model is not installed. Run 'python -m linguatw.setup_models'.",
                503,
            )

    def get_asr(self, engine_id: str | None = None) -> FakeAsr:
        descriptor = self.describe_asr(engine_id)
        self._check("asr")
        self.asr_requests += 1
        self.asr_engine_ids.append(descriptor.id)
        self.loaded_asr_engine_id = descriptor.id
        return self.asr

    def get_translator(self) -> FakeTranslator:
        self._check("translation")
        self.translator_requests += 1
        return self.translator


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(model_cache_dir=tmp_path / "models", cors_origins=("http://localhost:5173",))


@pytest.fixture
def fake_manager() -> FakeManager:
    return FakeManager()


@pytest.fixture
def app(settings: Settings, fake_manager: FakeManager):
    return create_app(settings=settings, manager=fake_manager, converter=FakeConverter())


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


@pytest.fixture
def identity_app(settings: Settings, fake_manager: FakeManager):
    return create_app(settings=settings, manager=fake_manager, converter=IdentityConverter())


@pytest.fixture
def identity_client(identity_app) -> TestClient:
    return TestClient(identity_app)


@pytest.fixture
def wav_bytes() -> bytes:
    return make_wav(1.0, rate=16000, channels=1)


def post_audio(
    client: TestClient,
    data: bytes,
    *,
    content_type: str = "audio/wav",
    filename: str = "clip.wav",
    form_data: dict[str, str] | None = None,
):
    return client.post(
        "/audio",
        files={"file": (filename, data, content_type)},
        data=form_data,
    )


def assert_error(response, *, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body.keys()) == {"error"}
    error = body["error"]
    assert set(error.keys()) == {"code", "message", "retryable"}
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["retryable"], bool)
    return error
