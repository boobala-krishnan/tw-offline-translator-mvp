"""TinyASR asset installer, bridge runtime contract, and adapter tests.

No network access, native build, or model weights are needed: the installer is
tested with small in-memory gzip payloads and the engine with a fake bridge.
"""

from __future__ import annotations

import ctypes
import gzip
import hashlib
import io
import json
import os
import shutil
import struct
from array import array
from pathlib import Path

import pytest

from linguatw import setup_models, tinyasr_assets
from linguatw.config import (
    TINYASR_ENGINE_ID,
    TINYASR_LICENSE_NOTICE,
    TINYASR_MODEL_ID,
    TINYASR_MODEL_REVISION,
    Settings,
    TinyAsrAsset,
    tinyasr_asset_dir,
)
from linguatw.errors import AppError
from linguatw.services import engines as engines_module
from linguatw.services import tinyasr_bridge
from linguatw.services.asr import AsrEngineDescriptor, AsrEngineRegistry
from linguatw.services.engines import TinyAsrEngine
from linguatw.services.manager import ModelManager
from linguatw.services.tinyasr_bridge import (
    TinyAsrBridge,
    TinyAsrBridgeError,
    check_tinyasr_runtime,
    load_tinyasr_bridge,
)

FAKE_ASR_BYTES = b"fake-tinyasr-recognizer-bytes"
FAKE_VAD_BYTES = b"fake-silero-vad-bytes"


def install_fake_assets(monkeypatch, cache_dir: Path, *, contents=(FAKE_ASR_BYTES, FAKE_VAD_BYTES)):
    compressed = [gzip.compress(content, mtime=0) for content in contents]
    assets = tuple(
        TinyAsrAsset(
            remote_name=remote,
            installed_name=installed,
            compressed_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            license=license_name,
        )
        for remote, installed, payload, license_name in zip(
            ("models/zh.tzf.gz", "models/silero_vad.onnx.gz"),
            ("zh.tzf", "silero_vad.onnx"),
            compressed,
            ("Apache-2.0", "MIT (Silero VAD)"),
            strict=True,
        )
    )
    monkeypatch.setattr(tinyasr_assets, "TINYASR_ASSETS", assets)
    payloads = {
        tinyasr_assets.tinyasr_asset_url(asset): payload
        for asset, payload in zip(assets, compressed, strict=True)
    }
    calls: list[str] = []

    def opener(url: str, timeout: float):
        calls.append(url)
        return io.BytesIO(payloads[url])

    messages: list[str] = []
    assert tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append, opener=opener) is True
    return assets, payloads, calls, messages


def test_tinyasr_pins_and_assets_are_stable() -> None:
    assert TINYASR_ENGINE_ID == "tinyasr-zh-traditional"
    assert TINYASR_MODEL_ID == "TelegramMessenger/TinyASR"
    assert TINYASR_MODEL_REVISION == "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
    assets = {asset.installed_name: asset for asset in tinyasr_assets.TINYASR_ASSETS}
    assert set(assets) == {"zh.tzf", "silero_vad.onnx"}
    assert assets["zh.tzf"].compressed_bytes == 37_248_428
    assert assets["zh.tzf"].sha256 == "533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59"
    assert assets["silero_vad.onnx"].compressed_bytes == 1_936_861
    assert (
        assets["silero_vad.onnx"].sha256
        == "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13"
    )
    assert "Apache-2.0" in TINYASR_LICENSE_NOTICE
    assert "MIT" in TINYASR_LICENSE_NOTICE


def test_install_tinyasr_assets_verifies_decompresses_and_is_repeatable(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    assert tinyasr_assets.is_tinyasr_installed(cache_dir) is False

    assets, _payloads, calls, messages = install_fake_assets(monkeypatch, cache_dir)
    assert len(calls) == 2
    assert tinyasr_assets.is_tinyasr_installed(cache_dir) is True
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is True

    asr_path, vad_path = tinyasr_assets.tinyasr_asset_paths(cache_dir)
    assert asr_path == tinyasr_asset_dir(cache_dir) / "zh.tzf"
    assert vad_path == tinyasr_asset_dir(cache_dir) / "silero_vad.onnx"
    assert asr_path.read_bytes() == FAKE_ASR_BYTES
    assert vad_path.read_bytes() == FAKE_VAD_BYTES

    manifest = json.loads((tinyasr_asset_dir(cache_dir) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine_id"] == TINYASR_ENGINE_ID
    assert manifest["model_id"] == TINYASR_MODEL_ID
    assert manifest["revision"] == TINYASR_MODEL_REVISION
    assert manifest["language"] == "zh-Hant"
    assert manifest["license_notice"] == TINYASR_LICENSE_NOTICE
    assert [entry["installed_name"] for entry in manifest["assets"]] == ["zh.tzf", "silero_vad.onnx"]
    for asset, entry in zip(assets, manifest["assets"], strict=True):
        assert entry["url"] == tinyasr_assets.tinyasr_asset_url(asset)
        assert entry["compressed_bytes"] == asset.compressed_bytes
        assert entry["compressed_sha256"] == asset.sha256
        assert entry["installed_bytes"] > 0
        assert len(entry["installed_sha256"]) == 64
    assert any("[verify]" in message for message in messages)
    assert any("[decompress]" in message for message in messages)

    # A second run verifies and skips without downloading again.
    repeat_calls: list[str] = []
    repeat_messages: list[str] = []

    def fail_if_called(url: str, timeout: float):
        repeat_calls.append(url)
        raise AssertionError("network should not be used for a verified install")

    assert (
        tinyasr_assets.install_tinyasr_assets(
            cache_dir, echo=repeat_messages.append, opener=fail_if_called
        )
        is True
    )
    assert repeat_calls == []
    assert any("[skip]" in message for message in repeat_messages)


def test_install_tinyasr_assets_rejects_checksum_mismatch_and_cleans_up(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    assets = []
    payloads: dict[str, bytes] = {}
    for remote, installed, content, license_name in (
        ("models/zh.tzf.gz", "zh.tzf", FAKE_ASR_BYTES, "Apache-2.0"),
        ("models/silero_vad.onnx.gz", "silero_vad.onnx", FAKE_VAD_BYTES, "MIT (Silero VAD)"),
    ):
        payload = gzip.compress(content, mtime=0)
        assets.append(
            TinyAsrAsset(
                remote_name=remote,
                installed_name=installed,
                compressed_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
                license=license_name,
            )
        )
        payloads[remote] = payload
    monkeypatch.setattr(tinyasr_assets, "TINYASR_ASSETS", tuple(assets))

    bad_payload = bytearray(payloads["models/silero_vad.onnx.gz"])
    bad_payload[-1] ^= 0xFF
    responses = {
        tinyasr_assets.tinyasr_asset_url(assets[0]): payloads["models/zh.tzf.gz"],
        tinyasr_assets.tinyasr_asset_url(assets[1]): bytes(bad_payload),
    }

    def opener(url: str, timeout: float):
        return io.BytesIO(responses[url])

    messages: list[str] = []
    assert (
        tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append, opener=opener)
        is False
    )
    assert any("[error]" in message and "SHA-256" in message for message in messages)
    assert not tinyasr_asset_dir(cache_dir).exists()
    assert not (cache_dir / "tinyasr").exists()
    assert list(tinyasr_asset_dir(cache_dir).parent.glob(".staging-*")) == []
    assert tinyasr_assets.is_tinyasr_installed(cache_dir) is False


def test_install_tinyasr_assets_reports_cache_path_errors(tmp_path: Path, monkeypatch) -> None:
    cache_dir = tmp_path / "models"

    def deny_staging(*_args, **_kwargs):
        raise PermissionError("cache path is not writable")

    monkeypatch.setattr(tinyasr_assets.tempfile, "mkdtemp", deny_staging)
    messages: list[str] = []
    assert (
        tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append) is False
    )
    assert any("PermissionError" in message and "not writable" in message for message in messages)
    assert not tinyasr_asset_dir(cache_dir).exists()
    assert not (cache_dir / "tinyasr").exists()


def test_install_tinyasr_assets_cleans_up_on_download_error(tmp_path: Path, monkeypatch) -> None:
    cache_dir = tmp_path / "models"
    assets = []
    for remote, installed, content in (
        ("models/zh.tzf.gz", "zh.tzf", FAKE_ASR_BYTES),
        ("models/silero_vad.onnx.gz", "silero_vad.onnx", FAKE_VAD_BYTES),
    ):
        payload = gzip.compress(content, mtime=0)
        assets.append(
            TinyAsrAsset(
                remote_name=remote,
                installed_name=installed,
                compressed_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
                license="test",
            )
        )
    monkeypatch.setattr(tinyasr_assets, "TINYASR_ASSETS", tuple(assets))

    def offline_opener(url: str, timeout: float):
        raise ConnectionError("offline")

    messages: list[str] = []
    assert (
        tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append, opener=offline_opener)
        is False
    )
    assert any("ConnectionError" in message for message in messages)
    assert not tinyasr_asset_dir(cache_dir).exists()
    assert list(tinyasr_asset_dir(cache_dir).parent.glob(".staging-*")) == []


def test_tinyasr_deep_check_detects_same_size_corruption_and_reinstalls(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    install_fake_assets(monkeypatch, cache_dir)
    asr_path = tinyasr_asset_dir(cache_dir) / "zh.tzf"
    corrupted = bytes([asr_path.read_bytes()[0] ^ 0xFF]) + asr_path.read_bytes()[1:]
    asr_path.write_bytes(corrupted)
    assert asr_path.stat().st_size == len(FAKE_ASR_BYTES)
    assert tinyasr_assets.is_tinyasr_installed(cache_dir) is True
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is False

    payloads = {
        tinyasr_assets.tinyasr_asset_url(asset): gzip.compress(content, mtime=0)
        for asset, content in zip(
            tinyasr_assets.TINYASR_ASSETS, (FAKE_ASR_BYTES, FAKE_VAD_BYTES), strict=True
        )
    }

    def opener(url: str, timeout: float):
        return io.BytesIO(payloads[url])

    assert (
        tinyasr_assets.install_tinyasr_assets(
            cache_dir, echo=lambda _message: None, opener=opener
        )
        is True
    )
    assert asr_path.read_bytes() == FAKE_ASR_BYTES
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is True


def test_install_tinyasr_assets_preserves_unrelated_cache_and_swaps_stale_dir(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    hub_file = cache_dir / "hub" / "models--openai--whisper-small" / "keep.txt"
    hub_file.parent.mkdir(parents=True)
    hub_file.write_text("whisper cache stays", encoding="utf-8")
    sibling = cache_dir / "tinyasr" / "other-revision" / "keep.txt"
    sibling.parent.mkdir(parents=True)
    sibling.write_text("other revision stays", encoding="utf-8")
    stale_destination = tinyasr_asset_dir(cache_dir)
    stale_destination.mkdir(parents=True)
    (stale_destination / "stale.tmp").write_text("stale", encoding="utf-8")

    install_fake_assets(monkeypatch, cache_dir)
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is True
    assert hub_file.read_text(encoding="utf-8") == "whisper cache stays"
    assert sibling.read_text(encoding="utf-8") == "other revision stays"
    assert not (stale_destination / "stale.tmp").exists()
    parent = stale_destination.parent
    assert list(parent.glob(".staging-*")) == []
    assert list(parent.glob(".backup-*")) == []


def test_install_tinyasr_assets_restores_previous_dir_when_swap_fails(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    destination = tinyasr_asset_dir(cache_dir)
    destination.mkdir(parents=True)
    sentinel = destination / "sentinel.txt"
    sentinel.write_text("previous state", encoding="utf-8")
    hub_file = cache_dir / "hub" / "keep.txt"
    hub_file.parent.mkdir(parents=True)
    hub_file.write_text("hub stays", encoding="utf-8")

    assets = []
    payloads = {}
    for remote, installed, content in (
        ("models/zh.tzf.gz", "zh.tzf", FAKE_ASR_BYTES),
        ("models/silero_vad.onnx.gz", "silero_vad.onnx", FAKE_VAD_BYTES),
    ):
        payload = gzip.compress(content, mtime=0)
        assets.append(
            TinyAsrAsset(
                remote_name=remote,
                installed_name=installed,
                compressed_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
                license="test",
            )
        )
        payloads[remote] = payload
    monkeypatch.setattr(tinyasr_assets, "TINYASR_ASSETS", tuple(assets))

    def opener(url: str, timeout: float):
        for asset, payload in zip(assets, payloads.values(), strict=True):
            if tinyasr_assets.tinyasr_asset_url(asset) == url:
                return io.BytesIO(payload)
        raise AssertionError(f"unexpected URL: {url}")

    real_replace = os.replace

    def flaky_replace(source, target):
        if Path(source).name.startswith(".staging-") and Path(target) == destination:
            raise OSError("simulated swap failure")
        return real_replace(source, target)

    monkeypatch.setattr(tinyasr_assets.os, "replace", flaky_replace)
    messages: list[str] = []
    assert (
        tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append, opener=opener)
        is False
    )
    assert sentinel.read_text(encoding="utf-8") == "previous state"
    assert hub_file.read_text(encoding="utf-8") == "hub stays"
    assert list(destination.parent.glob(".staging-*")) == []
    assert list(destination.parent.glob(".backup-*")) == []
    assert any("simulated swap failure" in message for message in messages)


def test_uninstall_tinyasr_directory_preserves_hub_and_other_cache(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    hub_file = cache_dir / "hub" / "keep.txt"
    hub_file.parent.mkdir(parents=True)
    hub_file.write_text("hub stays", encoding="utf-8")
    install_fake_assets(monkeypatch, cache_dir)
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is True

    shutil.rmtree(cache_dir / "tinyasr")
    assert tinyasr_assets.is_tinyasr_installed(cache_dir) is False
    assert tinyasr_assets.is_tinyasr_installed(cache_dir, deep=True) is False
    assert hub_file.read_text(encoding="utf-8") == "hub stays"


class FakeFunction:
    def __init__(self, func) -> None:
        self._func = func
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._func(*args)


class FakeLibrary:
    def __init__(
        self,
        *,
        abi: int = tinyasr_bridge.BRIDGE_ABI_VERSION,
        upstream: int = tinyasr_bridge.TINYASR_UPSTREAM_API_VERSION,
        transcript: str = "你好世界",
        load_handle: int | None = 123,
        transcribe_ok: bool = True,
    ) -> None:
        self.abi = abi
        self.upstream = upstream
        self.transcript = transcript
        self.load_handle = load_handle
        self.transcribe_ok = transcribe_ok
        self.load_calls: list[tuple[bytes, bytes, int]] = []
        self.transcribe_calls: list[tuple[int, bytes, int, object, int]] = []
        self.freed_models: list[int] = []
        self.freed_strings: list[int] = []
        self._buffers: list[ctypes.Array] = []
        self.ltw_tinyasr_bridge_abi_version = FakeFunction(lambda: self.abi)
        self.ltw_tinyasr_upstream_version = FakeFunction(lambda: self.upstream)
        self.ltw_tinyasr_load_file = FakeFunction(self._load_file)
        self.ltw_tinyasr_free = FakeFunction(self._free_models)
        self.ltw_tinyasr_transcribe = FakeFunction(self._transcribe)
        self.ltw_tinyasr_free_string = FakeFunction(self._free_string)

    def _load_file(self, asr_path, vad_path, threads, err, err_len):
        self.load_calls.append((asr_path, vad_path, threads))
        return self.load_handle

    def _transcribe(self, handle, language, beam, pcm, n, err, err_len):
        handle_value = handle.value if isinstance(handle, ctypes.c_void_p) else handle
        pcm_value = pcm.value if isinstance(pcm, ctypes.c_void_p) else pcm
        pcm_bytes = (
            ctypes.string_at(pcm_value, n * ctypes.sizeof(ctypes.c_float))
            if n > 0 and pcm_value
            else b""
        )
        self.transcribe_calls.append((handle_value, language, beam, pcm_bytes, n))
        if not self.transcribe_ok:
            return None
        buffer = ctypes.create_string_buffer(self.transcript.encode("utf-8"))
        self._buffers.append(buffer)
        return ctypes.addressof(buffer)

    def _free_models(self, handle) -> None:
        self.freed_models.append(handle.value if isinstance(handle, ctypes.c_void_p) else handle)

    def _free_string(self, pointer) -> None:
        self.freed_strings.append(pointer.value if isinstance(pointer, ctypes.c_void_p) else pointer)


def patch_bridge(monkeypatch, library: FakeLibrary) -> TinyAsrBridge:
    monkeypatch.setattr(tinyasr_bridge.ctypes, "CDLL", lambda _path: library)
    tinyasr_bridge.clear_bridge_cache()
    bridge = TinyAsrBridge(Path("fake-bridge"))
    return bridge


def test_tinyasr_bridge_checks_abi_and_upstream_versions(monkeypatch) -> None:
    with pytest.raises(TinyAsrBridgeError, match="ABI"):
        patch_bridge(monkeypatch, FakeLibrary(abi=999))
    tinyasr_bridge.clear_bridge_cache()
    with pytest.raises(TinyAsrBridgeError, match="upstream"):
        patch_bridge(monkeypatch, FakeLibrary(upstream=9))


def test_tinyasr_bridge_load_transcribe_and_free(monkeypatch) -> None:
    library = FakeLibrary()
    bridge = patch_bridge(monkeypatch, library)
    handle = bridge.load_file(Path("zh.tzf"), Path("silero_vad.onnx"), threads=2)
    assert handle == 123
    assert library.load_calls == [(b"zh.tzf", b"silero_vad.onnx", 2)]

    samples = array("f", [0.25, -0.5, 0.75])
    text = bridge.transcribe(handle, "zh-Hant", 4, samples.buffer_info()[0], len(samples))
    assert text == "你好世界"
    assert library.transcribe_calls[0][:3] == (123, b"zh-Hant", 4)
    assert library.transcribe_calls[0][4] == 3
    assert len(library.freed_strings) == 1

    bridge.free_models(handle)
    assert library.freed_models == [123]


def test_check_tinyasr_runtime_reports_missing_and_bad_bridge(
    tmp_path: Path, monkeypatch
) -> None:
    settings = Settings(model_cache_dir=tmp_path)
    missing = tmp_path / "missing-bridge.dll"
    monkeypatch.setattr(
        tinyasr_bridge, "resolve_bridge_library_path", lambda _settings: missing
    )
    available, reason = check_tinyasr_runtime(settings)
    assert available is False
    assert "not built" in reason

    present = tmp_path / "bridge.dll"
    present.write_bytes(b"fake")
    monkeypatch.setattr(
        tinyasr_bridge, "resolve_bridge_library_path", lambda _settings: present
    )
    monkeypatch.setattr(tinyasr_bridge, "load_tinyasr_bridge", lambda _path: object())
    assert check_tinyasr_runtime(settings) == (True, "ok")

    def reject(_path: Path):
        raise TinyAsrBridgeError("TinyASR upstream API version is not supported.")

    monkeypatch.setattr(tinyasr_bridge, "load_tinyasr_bridge", reject)
    assert check_tinyasr_runtime(settings) == (
        False,
        "TinyASR upstream API version is not supported.",
    )


def test_tinyasr_engine_loads_from_cache_and_transcribes(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    install_fake_assets(monkeypatch, cache_dir)
    library = FakeLibrary()
    bridge = patch_bridge(monkeypatch, library)
    monkeypatch.setattr(engines_module, "load_tinyasr_bridge", lambda _path: bridge)
    monkeypatch.setattr(
        engines_module, "resolve_bridge_library_path", lambda _settings: Path("fake-bridge")
    )
    settings = Settings(model_cache_dir=cache_dir)
    engine = TinyAsrEngine(settings, "cpu")

    with pytest.raises(RuntimeError):
        engine.transcribe([0.1], 16000)

    engine.load()
    asr_path, vad_path = tinyasr_assets.tinyasr_asset_paths(cache_dir)
    assert library.load_calls == [(str(asr_path).encode(), str(vad_path).encode(), 1)]

    result = engine.transcribe([0.25, -0.5, 0.75], 16000)
    assert result == "你好世界"
    handle, language, beam, pcm_bytes, count = library.transcribe_calls[0]
    assert (handle, language, beam, count) == (123, b"zh-Hant", 4, 3)
    converted = array("f")
    converted.frombytes(pcm_bytes)
    assert list(converted) == pytest.approx([0.25, -0.5, 0.75])
    assert len(library.freed_strings) == 1

    with pytest.raises(RuntimeError, match="16 kHz"):
        engine.transcribe([0.1], 8000)
    assert len(library.transcribe_calls) == 1

    engine.unload()
    assert library.freed_models == [123]
    with pytest.raises(RuntimeError):
        engine.transcribe([0.1], 16000)


def test_tinyasr_engine_lock_times_out_with_structured_backend_busy(tmp_path: Path) -> None:
    settings = Settings(model_cache_dir=tmp_path, asr_lock_timeout_s=0.01)
    engine = TinyAsrEngine(settings, "cpu")
    assert engine._lock.acquire(blocking=False)
    try:
        with pytest.raises(AppError) as excinfo:
            engine.transcribe([0.1], 16000)
    finally:
        engine._lock.release()
    assert excinfo.value.code == "backend_busy"
    assert excinfo.value.status_code == 503
    assert excinfo.value.retryable is True


def test_tinyasr_engine_load_errors_are_safe_bridge_errors(
    tmp_path: Path, monkeypatch
) -> None:
    settings = Settings(model_cache_dir=tmp_path)
    engine = TinyAsrEngine(settings, "cpu")
    with pytest.raises(RuntimeError, match="not installed"):
        engine.load()

    cache_dir = tmp_path / "models"
    install_fake_assets(monkeypatch, cache_dir)
    library = FakeLibrary(load_handle=None)
    bridge = patch_bridge(monkeypatch, library)
    monkeypatch.setattr(engines_module, "load_tinyasr_bridge", lambda _path: bridge)
    monkeypatch.setattr(
        engines_module, "resolve_bridge_library_path", lambda _settings: Path("fake-bridge")
    )
    engine = TinyAsrEngine(Settings(model_cache_dir=cache_dir), "cpu")
    with pytest.raises(TinyAsrBridgeError, match="load failed"):
        engine.load()

    library = FakeLibrary(transcribe_ok=False)
    bridge = patch_bridge(monkeypatch, library)
    monkeypatch.setattr(engines_module, "load_tinyasr_bridge", lambda _path: bridge)
    engine.load()
    with pytest.raises(TinyAsrBridgeError, match="inference failed"):
        engine.transcribe([0.1], 16000)


def test_manager_switch_releases_tinyasr_native_handle_only_when_unreferenced(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    install_fake_assets(monkeypatch, cache_dir)
    library = FakeLibrary()
    bridge = patch_bridge(monkeypatch, library)
    monkeypatch.setattr(engines_module, "load_tinyasr_bridge", lambda _path: bridge)
    monkeypatch.setattr(
        engines_module, "resolve_bridge_library_path", lambda _settings: Path("fake-bridge")
    )

    class OtherEngine:
        def load(self) -> None:
            pass

        def transcribe(self, samples, sample_rate) -> str:
            return "other"

    tiny_descriptor = AsrEngineDescriptor(
        id="tinyasr-zh-traditional",
        model_id=TINYASR_MODEL_ID,
        revision=TINYASR_MODEL_REVISION,
        display_name="TinyASR Chinese (Traditional)",
        factory=lambda s, d: TinyAsrEngine(s, d),
        installed=lambda _s: True,
        runtime=lambda: (True, "ok"),
    )
    other_descriptor = AsrEngineDescriptor(
        id="whisper-small",
        model_id="openai/whisper-small",
        revision="rev",
        display_name="Whisper Small",
        factory=lambda _s, _d: OtherEngine(),
        installed=lambda _s: True,
        runtime=lambda: (True, "ok"),
    )
    settings = Settings(model_cache_dir=cache_dir)
    manager = ModelManager(
        settings,
        asr_registry=AsrEngineRegistry(
            [other_descriptor, tiny_descriptor], default_id="whisper-small"
        ),
    )

    held = manager.get_asr("tinyasr-zh-traditional")
    assert library.freed_models == []
    manager.get_asr()  # switch away while the caller still references the old engine
    assert library.freed_models == []
    del held
    assert library.freed_models == [123]

    manager.get_asr("tinyasr-zh-traditional")
    assert library.freed_models == [123]
    manager.get_asr()  # no other reference: freed during the switch
    assert library.freed_models == [123, 123]


def test_load_tinyasr_bridge_rejects_missing_or_empty_file(tmp_path: Path) -> None:
    tinyasr_bridge.clear_bridge_cache()
    with pytest.raises(TinyAsrBridgeError, match="not built"):
        load_tinyasr_bridge(tmp_path / "missing.dll")
    empty = tmp_path / "empty.dll"
    empty.write_bytes(b"")
    with pytest.raises(TinyAsrBridgeError, match="not built"):
        load_tinyasr_bridge(empty)


@pytest.fixture
def fake_hub(monkeypatch):
    calls: list[dict[str, object]] = []

    def snapshot_download(**kwargs):
        calls.append(kwargs)
        return "/fake/cache"

    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot_download)
    monkeypatch.setattr(
        "linguatw.services.manager.is_model_installed", lambda *args, **kwargs: True
    )
    return calls


@pytest.fixture
def restore_hf_env():
    keys = (
        "HF_HOME",
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
        "HF_DATASETS_OFFLINE",
    )
    saved = {key: os.environ.get(key) for key in keys}
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_setup_models_default_does_not_touch_tinyasr(
    tmp_path: Path, fake_hub, restore_hf_env, monkeypatch, capsys
) -> None:
    tinyasr_calls: list[Path] = []
    monkeypatch.setattr(
        setup_models,
        "install_tinyasr_assets",
        lambda cache_dir, **_kwargs: tinyasr_calls.append(cache_dir) or True,
    )
    assert setup_models.main(["--cache-dir", str(tmp_path)]) == 0
    assert len(fake_hub) == 2
    assert tinyasr_calls == []
    assert "--with-tinyasr" not in capsys.readouterr().out


def test_setup_models_with_tinyasr_is_explicit_and_reports_metadata(
    tmp_path: Path, fake_hub, restore_hf_env, monkeypatch, capsys
) -> None:
    tinyasr_calls: list[Path] = []

    def fake_install(cache_dir, **_kwargs):
        tinyasr_calls.append(cache_dir)
        return True

    monkeypatch.setattr(setup_models, "install_tinyasr_assets", fake_install)
    assert setup_models.main(["--cache-dir", str(tmp_path), "--with-tinyasr"]) == 0
    assert len(fake_hub) == 2
    assert tinyasr_calls == [tmp_path]
    output = capsys.readouterr().out
    assert "TinyASR Chinese (Traditional)" in output
    assert TINYASR_MODEL_REVISION in output
    assert "533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59" in output
    assert "37248428" in output
    assert "Apache-2.0" in output

    monkeypatch.setattr(setup_models, "install_tinyasr_assets", lambda _cache, **_kwargs: False)
    assert setup_models.main(["--cache-dir", str(tmp_path), "--with-tinyasr"]) == 1
    captured = capsys.readouterr()
    assert "TinyASR assets could not be installed" in captured.err


def test_setup_models_clears_serving_offline_locks_and_uses_cache(
    tmp_path: Path, restore_hf_env, monkeypatch
) -> None:
    import huggingface_hub

    for name, value in (
        ("HF_HOME", str(tmp_path / "old-home")),
        ("HF_HUB_OFFLINE", "1"),
        ("TRANSFORMERS_OFFLINE", "1"),
        ("HF_DATASETS_OFFLINE", "1"),
    ):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        "linguatw.services.manager.is_model_installed", lambda *args, **kwargs: True
    )
    recorded: list[dict[str, object]] = []

    def snapshot_download(**kwargs):
        recorded.append(
            {
                "kwargs": kwargs,
                "HF_HOME": os.environ.get("HF_HOME"),
                "HF_HUB_OFFLINE": os.environ.get("HF_HUB_OFFLINE"),
                "TRANSFORMERS_OFFLINE": os.environ.get("TRANSFORMERS_OFFLINE"),
                "HF_DATASETS_OFFLINE": os.environ.get("HF_DATASETS_OFFLINE"),
            }
        )
        return str(tmp_path / "hub")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot_download)
    assert setup_models.main(["--cache-dir", str(tmp_path / "models")]) == 0
    assert len(recorded) == 2
    for entry in recorded:
        assert entry["HF_HOME"] == str(tmp_path / "models")
        assert entry["HF_HUB_OFFLINE"] is None
        assert entry["TRANSFORMERS_OFFLINE"] is None
        assert entry["HF_DATASETS_OFFLINE"] is None
        kwargs = entry["kwargs"]
        assert kwargs["cache_dir"] == str(tmp_path / "models" / "hub")
        assert kwargs["revision"] in (
            Settings.from_env().asr_revision,
            Settings.from_env().translation_revision,
        )
    # tmp_path is not a model cache and no TinyASR assets were written by default.
    assert not (tmp_path / "models" / "tinyasr").exists()
def _tiny_pe_image(*, text_relocs=((10, 0x10),), data_relocs=((10, 0x20),)) -> bytes:
    pe_offset = 0x40
    optional_size = 0xF0
    section_table = pe_offset + 24 + optional_size
    raw_base = 0x200
    sections = [
        (b".text", 0x1000, raw_base, 0x100, 0x60000020),
        (b".rdata", 0x2000, raw_base + 0x100, 0x100, 0x40000040),
        (b".reloc", 0x3000, raw_base + 0x200, 0x100, 0x42000040),
    ]
    data = bytearray(raw_base + 0x300)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe_offset)
    data[pe_offset : pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, pe_offset + 4, 0x8664, len(sections), 0, 0, 0, optional_size, 0x2022)
    optional = pe_offset + 24
    struct.pack_into("<H", data, optional, 0x20B)
    struct.pack_into("<Q", data, optional + 24, 0x180000000)
    struct.pack_into("<I", data, optional + 108, 16)
    reloc_blocks = []
    for page_rva, entries in ((0x1000, text_relocs), (0x2000, data_relocs)):
        if not entries:
            continue
        block = struct.pack("<II", page_rva, 8 + len(entries) * 2)
        block += b"".join(struct.pack("<H", (kind << 12) | offset) for kind, offset in entries)
        block += b"\0" * (-len(block) % 4)
        reloc_blocks.append(block)
    reloc_blob = b"".join(reloc_blocks)
    struct.pack_into("<II", data, optional + 112 + 5 * 8, 0x3000, len(reloc_blob))
    for index, (name, rva, raw_pointer, size, chars) in enumerate(sections):
        entry = section_table + index * 40
        data[entry : entry + 8] = name.ljust(8, b"\0")
        struct.pack_into("<IIII", data, entry + 8, size, rva, size, raw_pointer)
        struct.pack_into("<I", data, entry + 36, chars)
    data[0x400 : 0x400 + len(reloc_blob)] = reloc_blob
    return bytes(data)


def test_windows_bridge_image_plans_known_text_higlow_repair() -> None:
    valid = _tiny_pe_image()
    assert tinyasr_bridge._windows_text_higlow_relocations(valid) == []
    assert tinyasr_bridge._windows_bridge_repair_plan(valid) is None
    data_only = _tiny_pe_image(text_relocs=((10, 0x10),), data_relocs=((3, 0x20),))
    assert tinyasr_bridge._windows_text_higlow_relocations(data_only) == []
    assert tinyasr_bridge._windows_bridge_repair_plan(data_only) is None
    bad = _tiny_pe_image(text_relocs=((10, 0x10), (3, 0x20)), data_relocs=((10, 0x20),))
    assert tinyasr_bridge._windows_text_higlow_relocations(bad) == [0x1020]
    assert tinyasr_bridge._windows_bridge_repair_plan(bad) == (0x180000000, [0x1020])
    assert tinyasr_bridge._windows_text_higlow_relocations(b"not a pe") == []
    assert tinyasr_bridge._windows_bridge_repair_plan(b"not a pe") is None
    assert tinyasr_bridge._undo_highlow(0x91070080, 0x91070000) == 0x80


def test_windows_bridge_repair_plan_rejects_non_tls_executable_relocation() -> None:
    bad = bytearray(_tiny_pe_image(text_relocs=((3, 0x20),)))
    struct.pack_into("<I", bad, 0x220, 0x12345678)
    with pytest.raises(TinyAsrBridgeError, match="unsupported executable relocations"):
        tinyasr_bridge._windows_bridge_repair_plan(bytes(bad))


def test_load_tinyasr_bridge_passes_windows_repair_plan(
    tmp_path: Path, monkeypatch
) -> None:
    bad = _tiny_pe_image(text_relocs=((10, 0x10), (3, 0x20)))
    path = tmp_path / "bad-bridge.dll"
    path.write_bytes(bad)
    seen: list[object] = []

    class DummyBridge:
        def __init__(self, bridge_path: Path, *, windows_repair=None) -> None:
            seen.append((bridge_path, windows_repair))

    monkeypatch.setattr(tinyasr_bridge, "TinyAsrBridge", DummyBridge)
    monkeypatch.setattr(tinyasr_bridge.sys, "platform", "win32")
    tinyasr_bridge.clear_bridge_cache()
    try:
        load_tinyasr_bridge(path)
    finally:
        tinyasr_bridge.clear_bridge_cache()
    assert seen == [(path, (0x180000000, [0x1020]))]


def test_windows_bridge_repairs_loaded_library_before_abi_checks(
    monkeypatch,
) -> None:
    library = FakeLibrary()
    calls: list[tuple[object, int, list[int]]] = []
    monkeypatch.setattr(tinyasr_bridge.ctypes, "CDLL", lambda _path: library)
    monkeypatch.setattr(
        tinyasr_bridge,
        "_repair_windows_bridge_relocations",
        lambda lib, base, relocs: calls.append((lib, base, relocs)),
    )
    TinyAsrBridge(Path("fake-bridge"), windows_repair=(0x180000000, [0x1020]))
    assert calls == [(library, 0x180000000, [0x1020])]
