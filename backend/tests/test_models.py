"""Model manager tests: lazy, load-once, offline-by-default, honest states."""

from __future__ import annotations

import threading
import time

import pytest

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.services import manager as manager_module
from linguatw.services.engines import LocalMarianTranslator, LocalWhisperAsr
from linguatw.services.manager import ModelManager, is_model_installed
from linguatw.services.text import IdentityConverter, build_converter


class FakeEngine:
    def __init__(self) -> None:
        self.load_calls = 0

    def load(self) -> None:
        self.load_calls += 1

    def transcribe(self, samples, sample_rate) -> str:
        return "你好"

    def translate(self, text) -> str:
        return "Hello"


class FailingLoadEngine(FakeEngine):
    def load(self) -> None:
        super().load()
        raise RuntimeError("cannot load weights")


@pytest.fixture
def ready_runtime(monkeypatch):
    monkeypatch.setattr(manager_module, "check_runtime", lambda: (True, "ok"))
    monkeypatch.setattr(manager_module, "resolve_device", lambda requested: "cpu")


def test_status_runtime_unavailable_precedence(settings: Settings, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "check_runtime", lambda: (False, "torch:DLL"))
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: False)
    status = ModelManager(settings).models_status()
    assert status.asr.state == "runtime_unavailable"
    assert status.asr.ready is False
    assert status.asr.dependencies_available is False
    assert status.translation.state == "runtime_unavailable"


def test_status_not_installed_when_runtime_ok(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: False)
    status = ModelManager(settings).models_status()
    assert status.asr.state == "not_installed"
    assert status.asr.installed is False
    assert status.asr.dependencies_available is True
    assert status.asr.ready is False


def test_status_ready_when_installed_and_runtime_ok(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    manager = ModelManager(
        settings,
        asr_factory=lambda _s, _d: FakeEngine(),
        translator_factory=lambda _s, _d: FakeEngine(),
    )
    status = manager.models_status()
    assert status.asr.state == "ready"
    assert status.asr.ready is True
    assert status.asr.loaded is False
    manager.get_asr()
    assert manager.models_status().asr.loaded is True
    assert manager.models_status().translation.loaded is False


def test_get_asr_loads_once_and_reuses(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    created: list[FakeEngine] = []
    factory_devices: list[str] = []

    def factory(_settings, device):
        factory_devices.append(device)
        engine = FakeEngine()
        created.append(engine)
        return engine

    manager = ModelManager(settings, asr_factory=factory)
    first = manager.get_asr()
    second = manager.get_asr()
    assert first is second
    assert len(created) == 1
    assert created[0].load_calls == 1
    assert factory_devices == ["cpu"]


def test_get_translator_loads_once(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    created: list[FakeEngine] = []

    def factory(_settings, _device):
        engine = FakeEngine()
        created.append(engine)
        return engine

    manager = ModelManager(settings, translator_factory=factory)
    assert manager.get_translator() is manager.get_translator()
    assert len(created) == 1
    assert created[0].load_calls == 1


def test_concurrent_first_requests_load_only_once(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    calls: list[str] = []

    class SlowEngine(FakeEngine):
        def load(self) -> None:
            calls.append("load")
            time.sleep(0.05)
            super().load()

    manager = ModelManager(settings, asr_factory=lambda _s, _d: SlowEngine())
    results: list[object] = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(manager.get_asr())

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 8
    assert len({id(result) for result in results}) == 1
    assert calls == ["load"]


def test_get_asr_rejects_when_runtime_unavailable(settings: Settings, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "check_runtime", lambda: (False, "torch:DLL"))
    called = False

    def factory(_s, _d):
        nonlocal called
        called = True
        return FakeEngine()

    manager = ModelManager(settings, asr_factory=factory)
    with pytest.raises(AppError) as excinfo:
        manager.get_asr()
    assert excinfo.value.code == "runtime_unavailable"
    assert excinfo.value.status_code == 503
    assert called is False


def test_get_translator_rejects_when_not_installed(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: False)
    called = False

    def factory(_s, _d):
        nonlocal called
        called = True
        return FakeEngine()

    manager = ModelManager(settings, translator_factory=factory)
    with pytest.raises(AppError) as excinfo:
        manager.get_translator()
    assert excinfo.value.code == "model_not_installed"
    assert excinfo.value.status_code == 503
    assert "setup_models" in excinfo.value.message
    assert called is False


def test_load_failure_is_reported_and_retryable(settings: Settings, ready_runtime, monkeypatch) -> None:
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: True)
    attempts = {"count": 0}

    def factory(_s, _d):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return FailingLoadEngine()
        return FakeEngine()

    manager = ModelManager(settings, asr_factory=factory)
    with pytest.raises(AppError) as excinfo:
        manager.get_asr()
    assert excinfo.value.code == "model_load_failed"
    assert excinfo.value.status_code == 503
    # A failed load is not cached; a later attempt can succeed.
    engine = manager.get_asr()
    assert engine.load_calls == 1
    assert attempts["count"] == 2


def test_is_model_installed_is_false_for_empty_cache(tmp_path) -> None:
    assert is_model_installed("asr", tmp_path, "openai/whisper-small", "0" * 40) is False
    assert is_model_installed("translation", tmp_path, "agentlans/zhtw-en", "0" * 40) is False


def test_local_engines_are_lazy_and_require_load(settings: Settings) -> None:
    asr = LocalWhisperAsr(settings, "cpu")
    translator = LocalMarianTranslator(settings, "cpu")
    with pytest.raises(RuntimeError):
        asr.transcribe([0.0] * 160, 16000)
    with pytest.raises(RuntimeError):
        translator.translate("你好")


def test_asr_lock_times_out_with_structured_backend_busy(settings: Settings) -> None:
    fast_timeout = Settings(
        model_cache_dir=settings.model_cache_dir,
        asr_lock_timeout_s=0.01,
    )
    asr = LocalWhisperAsr(fast_timeout, "cpu")
    assert asr._lock.acquire(blocking=False)
    try:
        with pytest.raises(AppError) as excinfo:
            asr.transcribe([0.0] * 160, 16000)
    finally:
        asr._lock.release()
    assert excinfo.value.code == "backend_busy"
    assert excinfo.value.status_code == 503
    assert excinfo.value.retryable is True


def test_build_converter_falls_back_to_identity_when_disabled() -> None:
    converter = build_converter(False)
    assert isinstance(converter, IdentityConverter)
    assert converter.name == "none"
    assert converter.convert("测试") == "测试"


def test_build_converter_handles_missing_opencc(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "opencc":
            raise ImportError("no opencc here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    converter = build_converter(True)
    assert converter.name == "none"
    assert converter.convert("abc") == "abc"


def test_opencc_conversion_produces_traditional_taiwan_usage() -> None:
    pytest.importorskip("opencc")
    converter = build_converter(True)
    assert converter.name == "opencc-s2twp"
    assert converter.convert("请问，捷运站怎么走？") == "請問，捷運站怎麼走？"
    assert converter.convert("這裡是軟體") == "這裡是軟體"
