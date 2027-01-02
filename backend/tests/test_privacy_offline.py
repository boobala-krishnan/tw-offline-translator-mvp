"""Phase 7 privacy, offline, and download-safety regression tests.

No test downloads weights or touches the network: guard fixtures fail on any
socket/urllib/HF/installer call, and engines are deterministic fakes.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import socket
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FakeConverter, FakeManager, FakeTranslator, assert_error, make_wav, post_audio
from fastapi.testclient import TestClient

from linguatw import setup_models, tinyasr_assets
from linguatw.config import (
    TINYASR_ASSETS,
    TINYASR_MODEL_ID,
    TINYASR_MODEL_REVISION,
    Settings,
    TinyAsrAsset,
    tinyasr_asset_dir,
)
from linguatw.main import create_app
from linguatw.services import manager as manager_module
from linguatw.services.asr import AsrEngineRegistry
from linguatw.services.manager import ModelManager, default_asr_registry


class FakeAsrEngine:
    def __init__(self, text: str) -> None:
        self.text = text
        self.load_calls = 0
        self.calls: list[tuple[int, int]] = []

    def load(self) -> None:
        self.load_calls += 1

    def transcribe(self, samples, sample_rate) -> str:
        self.calls.append((len(samples), sample_rate))
        return self.text


@pytest.fixture
def blocked_network(monkeypatch) -> list[str]:
    """Fail on any network, Hugging Face download, or installer invocation."""
    calls: list[str] = []

    def fail(name: str):
        def _fail(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"network/install call attempted: {name}")

        return _fail

    monkeypatch.setattr(urllib.request, "urlopen", fail("urlopen"))
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fail("opener.open"))
    monkeypatch.setattr(socket, "create_connection", fail("create_connection"))
    monkeypatch.setattr(setup_models, "install_tinyasr_assets", fail("setup install"))
    monkeypatch.setattr(tinyasr_assets, "install_tinyasr_assets", fail("install"))
    try:
        import huggingface_hub
    except Exception:
        pass
    else:
        monkeypatch.setattr(huggingface_hub, "snapshot_download", fail("snapshot_download"))
    return calls


def build_real_manager(
    monkeypatch,
    settings: Settings,
    *,
    whisper_installed: bool = True,
    tiny_installed: bool = True,
    tiny_runtime: tuple[bool, str] = (True, "ok"),
) -> tuple[ModelManager, dict[str, FakeAsrEngine], FakeTranslator]:
    """Real registry/manager/app path with only heavy checks and engines faked."""
    monkeypatch.setattr(manager_module, "check_runtime", lambda: (True, "ok"))
    monkeypatch.setattr(manager_module, "resolve_device", lambda _requested: "cpu")

    def fake_installed(kind: str, _cache_dir, _model_id: str, _revision: str) -> bool:
        return whisper_installed if kind == "asr" else True

    monkeypatch.setattr(manager_module, "is_model_installed", fake_installed)
    monkeypatch.setattr(manager_module, "is_tinyasr_installed", lambda _cache: tiny_installed)
    monkeypatch.setattr(manager_module, "check_tinyasr_runtime", lambda _settings: tiny_runtime)

    fake_engines = {
        "whisper-small": FakeAsrEngine("请问，捷运站怎么走？"),
        "tinyasr-zh-traditional": FakeAsrEngine("你好世界"),
    }
    base = default_asr_registry(settings)
    descriptors = []
    for descriptor in base.all():
        engine = fake_engines[descriptor.id]
        descriptors.append(replace(descriptor, factory=lambda _settings, _device, engine=engine: engine))
    registry = AsrEngineRegistry(descriptors, default_id=base.default_id)
    translator = FakeTranslator()
    manager = ModelManager(
        settings,
        asr_registry=registry,
        translator_factory=lambda _settings, _device: translator,
    )
    return manager, fake_engines, translator


def test_startup_discovery_and_both_engines_work_without_network_or_installer(
    settings: Settings, monkeypatch, blocked_network: list[str]
) -> None:
    manager, engines, translator = build_real_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=True
    )
    client = TestClient(create_app(settings=settings, manager=manager, converter=FakeConverter()))

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["models_ready"] is True

    catalog = client.get("/models/asr")
    assert catalog.status_code == 200
    catalog_body = catalog.json()
    assert [engine["state"] for engine in catalog_body["engines"]] == ["ready", "ready"]
    assert all(engine["offline"] is True for engine in catalog_body["engines"])

    whisper = post_audio(client, make_wav(1.0))
    assert whisper.status_code == 200, whisper.text
    assert whisper.json()["asr_engine"] == "whisper-small"
    assert whisper.json()["asr_model"] == "openai/whisper-small"

    tiny = post_audio(client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"})
    assert tiny.status_code == 200, tiny.text
    assert tiny.json()["asr_engine"] == "tinyasr-zh-traditional"
    assert tiny.json()["asr_model"] == "TelegramMessenger/TinyASR"

    assert len(engines["whisper-small"].calls) == 1
    assert len(engines["tinyasr-zh-traditional"].calls) == 1
    assert len(translator.calls) == 2
    assert blocked_network == []
    assert not (settings.model_cache_dir / "tinyasr").exists()


def test_missing_tinyasr_is_not_ready_and_never_fetches_or_falls_back(
    settings: Settings, monkeypatch, blocked_network: list[str]
) -> None:
    manager, engines, translator = build_real_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=False
    )
    client = TestClient(create_app(settings=settings, manager=manager, converter=FakeConverter()))

    catalog = client.get("/models/asr")
    assert catalog.status_code == 200
    tiny = next(engine for engine in catalog.json()["engines"] if engine["id"] == "tinyasr-zh-traditional")
    assert tiny["installed"] is False
    assert tiny["ready"] is False
    assert tiny["state"] == "not_installed"
    assert str(settings.model_cache_dir) not in json.dumps(catalog.json())

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=503, code="model_not_installed")
    assert error["retryable"] is False
    assert "--with-tinyasr" in error["message"]
    assert str(settings.model_cache_dir) not in response.text
    assert engines["whisper-small"].calls == []
    assert engines["whisper-small"].load_calls == 0
    assert engines["tinyasr-zh-traditional"].load_calls == 0
    assert translator.calls == []
    assert blocked_network == []
    assert not (settings.model_cache_dir / "tinyasr").exists()


class ExplodingManager(FakeManager):
    def models_status(self):
        raise RuntimeError("secret transcript at C:\\private\\cache\\model.bin")


def test_unhandled_error_logs_only_type_and_never_message_path_or_content(
    settings: Settings, caplog
) -> None:
    app = create_app(settings=settings, manager=ExplodingManager(), converter=FakeConverter())
    with caplog.at_level(logging.DEBUG):
        response = TestClient(app, raise_server_exceptions=False).get("/health")
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert "secret" not in response.text
    assert r"C:\private" not in response.text and "private" not in response.text
    assert "Unhandled backend error type=RuntimeError" in caplog.text
    assert "secret transcript" not in caplog.text
    assert r"C:\private" not in caplog.text


@pytest.mark.parametrize(
    "url",
    [
        f"https://huggingface.co/{TINYASR_MODEL_ID}/resolve/{TINYASR_MODEL_REVISION}/models/zh.tzf.gz",
        "https://cas-bridge.xethub.hf.co/blob/abc",
        "https://cdn-lfs-us-1.hf.co/repo/asset",
        "https://cdn.huggingface.co/asset",
    ],
)
def test_download_url_policy_accepts_only_https_huggingface_hosts(url: str) -> None:
    tinyasr_assets._validate_download_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://huggingface.co/TelegramMessenger/TinyASR/resolve/rev/models/zh.tzf.gz",
        "https://evil.example/models/zh.tzf.gz",
        "https://huggingface.co.evil.example/models/zh.tzf.gz",
        "https://huggingface.co@evil.example/models/zh.tzf.gz",
        "https://user:pass@huggingface.co/models/zh.tzf.gz",
        "https://huggingface.co:8443/models/zh.tzf.gz",
        "https://evil-hf.co/models/zh.tzf.gz",
        "file:///C:/models/zh.tzf.gz",
    ],
)
def test_download_url_policy_rejects_other_hosts_schemes_credentials_or_ports(url: str) -> None:
    with pytest.raises(ValueError):
        tinyasr_assets._validate_download_url(url)


def test_tinyasr_asset_urls_and_local_names_are_pinned_and_safe() -> None:
    for asset in TINYASR_ASSETS:
        url = tinyasr_assets.tinyasr_asset_url(asset)
        tinyasr_assets._validate_download_url(url)
        assert url == (
            f"https://huggingface.co/{TINYASR_MODEL_ID}/resolve/"
            f"{TINYASR_MODEL_REVISION}/{asset.remote_name}"
        )
        assert asset.remote_name.startswith("models/") and ".." not in asset.remote_name
        assert asset.installed_name not in {".", ".."}
        assert "/" not in asset.installed_name and "\\" not in asset.installed_name
        assert ".." not in asset.installed_name
        assert not Path(asset.installed_name).is_absolute()


def test_redirect_handler_blocks_unapproved_hops_and_caps_redirects() -> None:
    handler = tinyasr_assets._SafeRedirectHandler()
    request = urllib.request.Request(
        f"https://huggingface.co/{TINYASR_MODEL_ID}/resolve/"
        f"{TINYASR_MODEL_REVISION}/models/zh.tzf.gz"
    )
    with pytest.raises(ValueError, match="huggingface.co"):
        handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/asset")
    with pytest.raises(ValueError, match="HTTPS"):
        handler.redirect_request(request, None, 302, "Found", {}, "http://huggingface.co/asset")
    allowed = handler.redirect_request(
        request, None, 302, "Found", {}, "https://cas-bridge.xethub.hf.co/blob/abc"
    )
    assert allowed.full_url == "https://cas-bridge.xethub.hf.co/blob/abc"
    assert handler.max_redirections == 10


def test_urlopen_rejects_unapproved_url_before_opening(monkeypatch) -> None:
    def fail_if_opened(*_args, **_kwargs):
        raise AssertionError("opener must not run for rejected URLs")

    monkeypatch.setattr(tinyasr_assets._SAFE_OPENER, "open", fail_if_opened)
    with pytest.raises(ValueError, match="huggingface.co"):
        tinyasr_assets._urlopen("https://evil.example/zh.tzf.gz", 1.0)
    with pytest.raises(ValueError, match="HTTPS"):
        tinyasr_assets._urlopen("http://huggingface.co/zh.tzf.gz", 1.0)


def test_decompressed_asset_safety_cap_rejects_oversized_payload_and_cleans_up(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / "models"
    payload = gzip.compress(b"12345", mtime=0)
    asset = TinyAsrAsset(
        remote_name="models/zh.tzf.gz",
        installed_name="zh.tzf",
        compressed_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
        license="test",
    )
    monkeypatch.setattr(tinyasr_assets, "TINYASR_ASSETS", (asset,))
    monkeypatch.setattr(tinyasr_assets, "MAX_INSTALLED_ASSET_BYTES", 4)
    messages: list[str] = []

    def opener(_url: str, _timeout: float):
        return io.BytesIO(payload)

    assert (
        tinyasr_assets.install_tinyasr_assets(cache_dir, echo=messages.append, opener=opener)
        is False
    )
    assert any("safety limit" in message for message in messages)
    assert not tinyasr_asset_dir(cache_dir).exists()
    assert not (cache_dir / "tinyasr").exists()
