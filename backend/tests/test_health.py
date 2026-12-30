"""Health endpoint and configuration tests."""

from __future__ import annotations

import json

import pytest
from conftest import FakeManager
from fastapi.testclient import TestClient

from linguatw.config import (
    DEFAULT_ASR_MODEL_ID,
    DEFAULT_ASR_REVISION,
    DEFAULT_TRANSLATION_MODEL_ID,
    DEFAULT_TRANSLATION_REVISION,
    Settings,
)
from linguatw.main import create_app
from linguatw.services.manager import SETUP_COMMAND


def test_health_ok_with_ready_models(client: TestClient, settings: Settings) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "linguatw-backend"
    assert body["mode"] == "local"
    assert body["models_ready"] is True
    assert body["setup_required"] is False
    assert body["download_allowed"] is False
    assert body["setup_command"] == SETUP_COMMAND
    assert body["models"]["asr"]["ready"] is True
    assert body["models"]["asr"]["state"] == "ready"
    assert body["models"]["translation"]["ready"] is True
    assert body["device"] == {"requested": "auto", "resolved": "cpu"}
    # The health response must not leak cache paths or local filesystem details.
    serialized = json.dumps(body)
    assert str(settings.model_cache_dir) not in serialized
    assert "C:\\" not in serialized and "Users" not in serialized


def test_health_degraded_when_models_not_installed(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(state="not_installed"))
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["models_ready"] is False
    assert body["setup_required"] is True
    assert body["models"]["asr"]["state"] == "not_installed"
    assert body["models"]["asr"]["installed"] is False
    assert body["models"]["asr"]["dependencies_available"] is True


def test_health_degraded_when_runtime_unavailable(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(state="runtime_unavailable"))
    body = TestClient(app).get("/health").json()
    assert body["status"] == "degraded"
    assert body["models_ready"] is False
    assert body["models"]["asr"]["state"] == "runtime_unavailable"
    assert body["models"]["asr"]["dependencies_available"] is False
    assert body["models"]["translation"]["state"] == "runtime_unavailable"


def test_health_with_real_manager_never_downloads(settings: Settings, monkeypatch) -> None:
    """The real manager on an empty cache reports not-ready without raising."""
    from linguatw.services import manager as manager_module

    monkeypatch.setattr(manager_module, "check_runtime", lambda: (True, "ok"))
    monkeypatch.setattr(manager_module, "is_model_installed", lambda *a, **k: False)
    app = create_app(settings=settings)
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["models"]["asr"]["state"] == "not_installed"
    assert body["download_allowed"] is False


def test_openapi_schema_is_served_without_remote_docs_assets(client: TestClient) -> None:
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert {"/health", "/demo", "/translate", "/audio"} <= set(paths)
    # Interactive Swagger/Redoc UIs pull CDN assets, so they are intentionally disabled.
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_unknown_route_returns_structured_error(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_wrong_method_returns_structured_error(client: TestClient) -> None:
    response = client.get("/translate")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_cors_allows_configured_origin_only(client: TestClient) -> None:
    allowed = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in blocked.headers


def test_cors_preflight(client: TestClient) -> None:
    response = client.options(
        "/audio",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code in (200, 204)
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_default_model_ids_and_revisions_are_pinned() -> None:
    settings = Settings()
    assert settings.asr_model_id == DEFAULT_ASR_MODEL_ID == "openai/whisper-small"
    assert settings.asr_revision == DEFAULT_ASR_REVISION
    assert len(settings.asr_revision) == 40
    assert settings.translation_model_id == DEFAULT_TRANSLATION_MODEL_ID == "agentlans/zhtw-en"
    assert settings.translation_revision == DEFAULT_TRANSLATION_REVISION
    assert len(settings.translation_revision) == 40
    assert settings.allow_model_download is False
    assert settings.device == "auto"
    assert settings.asr_language == "zh"
    assert settings.asr_task == "transcribe"
    assert "http://localhost:4173" in settings.cors_origins
    assert "http://127.0.0.1:4173" in settings.cors_origins


def test_settings_from_env(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("HF_HOME", raising=False)
    env = {
        "LINGUATW_ASR_MODEL_ID": "custom/asr",
        "LINGUATW_DEVICE": "CPU",
        "LINGUATW_ALLOW_MODEL_DOWNLOAD": "true",
        "LINGUATW_MAX_AUDIO_BYTES": "123456",
        "LINGUATW_MAX_AUDIO_DURATION_S": "12.5",
        "LINGUATW_TRADITIONAL_CONVERSION": "off",
        "LINGUATW_CORS_ORIGINS": "http://localhost:5173/, http://192.168.1.20:5173",
        "LINGUATW_PORT": "9001",
        "LINGUATW_MODEL_CACHE_DIR": str(tmp_path / "cache"),
    }
    settings = Settings.from_env(env)
    assert settings.asr_model_id == "custom/asr"
    assert settings.device == "cpu"
    assert settings.allow_model_download is True
    assert settings.max_audio_bytes == 123456
    assert settings.max_audio_duration_s == 12.5
    assert settings.traditional_conversion is False
    assert settings.cors_origins == ("http://localhost:5173", "http://192.168.1.20:5173")
    assert settings.port == 9001
    assert settings.model_cache_dir == tmp_path / "cache"


def test_apply_offline_environment_locks_hub_by_default(monkeypatch, tmp_path) -> None:
    for name in ("HF_HOME", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(model_cache_dir=tmp_path / "cache")
    settings.apply_offline_environment()
    assert __import__("os").environ["HF_HOME"] == str(tmp_path / "cache")
    assert __import__("os").environ["HF_HUB_OFFLINE"] == "1"
    assert __import__("os").environ["TRANSFORMERS_OFFLINE"] == "1"
    assert __import__("os").environ["HF_DATASETS_OFFLINE"] == "1"


def test_apply_offline_environment_respects_download_opt_in(monkeypatch, tmp_path) -> None:
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(model_cache_dir=tmp_path / "cache", allow_model_download=True)
    settings.apply_offline_environment()
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        assert name not in __import__("os").environ


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("true", True), ("YES", True), ("on", True), ("0", False), ("false", False)],
)
def test_env_bool_parsing(value: str, expected: bool) -> None:
    assert Settings.from_env({"LINGUATW_ALLOW_MODEL_DOWNLOAD": value}).allow_model_download is expected
