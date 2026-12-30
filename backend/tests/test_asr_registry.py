"""ASR engine contract, registry, and manager selection tests."""

from __future__ import annotations

import pytest

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.services import manager as manager_module
from linguatw.services.asr import (
    DEFAULT_ASR_ENGINE_ID,
    AsrEngineDescriptor,
    AsrEngineRegistry,
)
from linguatw.services.engines import LocalWhisperAsr, TinyAsrEngine, WhisperAsrEngine
from linguatw.services.manager import ModelManager, default_asr_registry


class FakeEngine:
    def __init__(self, text: str = "你好") -> None:
        self.text = text
        self.load_calls = 0
        self.calls: list[tuple[int, int]] = []

    def load(self) -> None:
        self.load_calls += 1

    def transcribe(self, samples, sample_rate) -> str:
        self.calls.append((len(samples), sample_rate))
        return self.text


class Tracker:
    def __init__(self) -> None:
        self.factory_calls = 0
        self.installed_calls = 0
        self.runtime_calls = 0


def make_descriptor(
    engine_id: str,
    *,
    model_id: str,
    revision: str = "rev-1",
    engine: FakeEngine | None = None,
    installed: bool = True,
    runtime: tuple[bool, str] = (True, "ok"),
) -> tuple[AsrEngineDescriptor, FakeEngine, Tracker]:
    engine = engine or FakeEngine()
    tracker = Tracker()

    def factory(_settings: Settings, _device: str) -> FakeEngine:
        tracker.factory_calls += 1
        return engine

    def installed_check(_settings: Settings) -> bool:
        tracker.installed_calls += 1
        return installed

    def runtime_check() -> tuple[bool, str]:
        tracker.runtime_calls += 1
        return runtime

    descriptor = AsrEngineDescriptor(
        id=engine_id,
        model_id=model_id,
        revision=revision,
        display_name=engine_id,
        factory=factory,
        installed=installed_check,
        runtime=runtime_check,
    )
    return descriptor, engine, tracker


def test_default_registry_exposes_whisper_default_and_optional_tinyasr(settings: Settings) -> None:
    registry = default_asr_registry(settings)
    assert DEFAULT_ASR_ENGINE_ID == "whisper-small"
    assert registry.default_id == "whisper-small"
    assert [descriptor.id for descriptor in registry.all()] == [
        "whisper-small",
        "tinyasr-zh-traditional",
    ]

    descriptor = registry.resolve()
    assert descriptor is registry.default
    assert descriptor.model_id == "openai/whisper-small"
    assert descriptor.revision == settings.asr_revision
    assert descriptor.display_name == "Whisper Small"
    assert registry.resolve("whisper-small") is descriptor
    assert registry.resolve("") is descriptor
    assert registry.resolve("  ") is descriptor
    assert registry.get("not-an-engine") is None

    engine = descriptor.factory(settings, "cpu")
    assert isinstance(engine, WhisperAsrEngine)
    assert LocalWhisperAsr is WhisperAsrEngine

    tinyasr = registry.resolve("tinyasr-zh-traditional")
    assert tinyasr.model_id == "TelegramMessenger/TinyASR"
    assert tinyasr.revision == "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
    assert tinyasr.display_name == "TinyASR Chinese (Traditional)"
    assert tinyasr.setup_command == "python -m linguatw.setup_models --with-tinyasr"
    assert isinstance(tinyasr.factory(settings, "cpu"), TinyAsrEngine)


def test_default_registry_tinyasr_readiness_uses_manager_module_hooks(
    settings: Settings, monkeypatch
) -> None:
    monkeypatch.setattr(manager_module, "is_tinyasr_installed", lambda _cache: True)
    monkeypatch.setattr(
        manager_module, "check_tinyasr_runtime", lambda _settings: (False, "not built")
    )
    manager = ModelManager(settings)
    status = manager.asr_status("tinyasr-zh-traditional")
    assert status.installed is True
    assert status.dependencies_available is False
    assert status.ready is False
    assert status.state == "runtime_unavailable"
    with pytest.raises(AppError) as excinfo:
        manager.get_asr("tinyasr-zh-traditional")
    assert excinfo.value.code == "runtime_unavailable"
    assert excinfo.value.status_code == 503

    monkeypatch.setattr(manager_module, "check_tinyasr_runtime", lambda _settings: (True, "ok"))
    monkeypatch.setattr(manager_module, "is_tinyasr_installed", lambda _cache: False)
    manager = ModelManager(settings)
    status = manager.asr_status("tinyasr-zh-traditional")
    assert status.state == "not_installed"
    with pytest.raises(AppError) as excinfo:
        manager.get_asr("tinyasr-zh-traditional")
    assert excinfo.value.code == "model_not_installed"
    assert "--with-tinyasr" in excinfo.value.message


def test_registry_unknown_engine_is_structured_422_without_echo(settings: Settings) -> None:
    registry = default_asr_registry(settings)
    submitted = "secret-engine-id"
    with pytest.raises(AppError) as excinfo:
        registry.resolve(submitted)
    assert excinfo.value.code == "unknown_asr_model"
    assert excinfo.value.status_code == 422
    assert excinfo.value.retryable is False
    assert submitted not in excinfo.value.message


def test_registry_rejects_duplicate_ids_and_missing_default(settings: Settings) -> None:
    first, _, _ = make_descriptor("duplicate", model_id="fake/one")
    second, _, _ = make_descriptor("duplicate", model_id="fake/two")
    with pytest.raises(ValueError, match="Duplicate"):
        AsrEngineRegistry([first, second], default_id="duplicate")

    other, _, _ = make_descriptor("other", model_id="fake/other")
    with pytest.raises(ValueError, match="Default"):
        AsrEngineRegistry([other], default_id="missing")


def test_default_registry_checks_follow_manager_module_hooks(
    settings: Settings, monkeypatch
) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    monkeypatch.setattr(manager_module, "check_runtime", lambda: (True, "ok"))
    descriptor = default_asr_registry(settings).default
    assert descriptor.installed(settings) is True
    assert descriptor.runtime() == (True, "ok")


def test_manager_resolves_registered_engines_and_keeps_one_active(settings: Settings) -> None:
    whisper = FakeEngine("whisper text")
    custom = FakeEngine("custom text")
    whisper_descriptor, whisper_engine, _ = make_descriptor(
        "whisper-small",
        model_id=settings.asr_model_id,
        revision=settings.asr_revision,
        engine=whisper,
    )
    custom_descriptor, custom_engine, custom_tracker = make_descriptor(
        "custom-asr", model_id="fake/custom-asr", revision="rev-custom", engine=custom
    )
    registry = AsrEngineRegistry(
        [whisper_descriptor, custom_descriptor], default_id="whisper-small"
    )
    manager = ModelManager(settings, asr_registry=registry)

    assert manager.models_status().asr.id == settings.asr_model_id
    assert manager.asr_status("custom-asr").id == "fake/custom-asr"
    assert manager.asr_status("custom-asr").state == "ready"
    # Status checks inspect metadata/cache only and never construct or load an engine.
    assert custom_tracker.factory_calls == 0
    assert custom_engine.load_calls == 0

    first = manager.get_asr()
    assert first is whisper_engine
    assert whisper_engine.load_calls == 1
    assert manager.models_status().asr.loaded is True
    assert manager.asr_status("custom-asr").loaded is False

    second = manager.get_asr("custom-asr")
    assert second is custom_engine
    assert custom_engine.load_calls == 1
    assert manager.models_status().asr.loaded is False
    assert manager.asr_status("custom-asr").loaded is True
    assert manager.get_asr("custom-asr") is second
    assert custom_engine.load_calls == 1

    # Blank resolves to the default Whisper engine and re-loads it after the switch.
    assert manager.get_asr("") is whisper_engine
    assert whisper_engine.load_calls == 2
    assert manager.asr_status("custom-asr").loaded is False


def test_manager_unknown_engine_rejected_before_factory(settings: Settings) -> None:
    descriptor, _, tracker = make_descriptor("whisper-small", model_id=settings.asr_model_id)
    manager = ModelManager(
        settings,
        asr_registry=AsrEngineRegistry([descriptor], default_id="whisper-small"),
    )
    with pytest.raises(AppError) as excinfo:
        manager.get_asr("unknown-engine")
    assert excinfo.value.code == "unknown_asr_model"
    assert excinfo.value.status_code == 422
    assert tracker.factory_calls == 0


def test_manager_custom_engine_readiness_precedence(settings: Settings) -> None:
    missing, _, missing_tracker = make_descriptor(
        "missing-asr", model_id="fake/missing", installed=False, runtime=(True, "ok")
    )
    no_runtime, _, runtime_tracker = make_descriptor(
        "no-runtime-asr", model_id="fake/no-runtime", installed=True, runtime=(False, "lib:DLL")
    )
    default, _, _ = make_descriptor("whisper-small", model_id=settings.asr_model_id)
    manager = ModelManager(
        settings,
        asr_registry=AsrEngineRegistry(
            [default, missing, no_runtime], default_id="whisper-small"
        ),
    )

    assert manager.asr_status("missing-asr").state == "not_installed"
    assert manager.asr_status("missing-asr").ready is False
    with pytest.raises(AppError) as excinfo:
        manager.get_asr("missing-asr")
    assert excinfo.value.code == "model_not_installed"
    assert excinfo.value.status_code == 503
    assert missing_tracker.factory_calls == 0

    assert manager.asr_status("no-runtime-asr").state == "runtime_unavailable"
    assert manager.asr_status("no-runtime-asr").dependencies_available is False
    with pytest.raises(AppError) as excinfo:
        manager.get_asr("no-runtime-asr")
    assert excinfo.value.code == "runtime_unavailable"
    assert excinfo.value.status_code == 503
    assert runtime_tracker.factory_calls == 0


def test_manager_rejects_registry_and_factory_together(settings: Settings) -> None:
    descriptor, _, _ = make_descriptor("whisper-small", model_id=settings.asr_model_id)
    registry = AsrEngineRegistry([descriptor], default_id="whisper-small")
    with pytest.raises(ValueError, match="either"):
        ModelManager(settings, asr_registry=registry, asr_factory=lambda _s, _d: FakeEngine())
