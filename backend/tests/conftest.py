"""Shared fixtures: tiny WAV builders and injectable fake model services.

No test downloads model weights or imports PyTorch.
"""

from __future__ import annotations

import io
import math
import struct
import wave
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.main import create_app
from linguatw.schemas import DeviceStatus, ModelsStatus, ModelStatus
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
            asr=self._status("asr", "fake/whisper", "rev-asr", self.asr_requests > 0),
            translation=self._status(
                "translation", "fake/translator", "rev-mt", self.translator_requests > 0
            ),
        )

    def device_status(self) -> DeviceStatus:
        return DeviceStatus(requested="auto", resolved="cpu")

    def _check(self, kind: str) -> None:
        if self.state == "runtime_unavailable":
            raise AppError("runtime_unavailable", "Local inference runtime is not available.", 503)
        if self.state == "not_installed":
            raise AppError(
                "model_not_installed",
                f"The {kind} model is not installed. Run 'python -m linguatw.setup_models'.",
                503,
            )

    def get_asr(self) -> FakeAsr:
        self._check("asr")
        self.asr_requests += 1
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
