"""Text translation endpoint contract tests using fake engines."""

from __future__ import annotations

import logging

from conftest import FakeManager, FakeTranslator, assert_error
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.main import create_app


def test_translate_success(client: TestClient, fake_manager: FakeManager) -> None:
    response = client.post("/translate", json={"text": "  請問捷運站怎麼走？  "})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "local"
    assert body["input_text"] == "請問捷運站怎麼走？"
    assert body["translation_en"] == "Excuse me, how do I get to the MRT station?"
    assert body["model"] == "agentlans/zhtw-en"
    assert isinstance(body["timing_ms"]["total"], int) and body["timing_ms"]["total"] >= 0
    assert fake_manager.translator.calls == ["請問捷運站怎麼走？"]


def test_translate_rejects_blank_text(client: TestClient) -> None:
    error = assert_error(client.post("/translate", json={"text": "   "}), status=422, code="invalid_request")
    assert error["retryable"] is False


def test_translate_rejects_missing_text(client: TestClient) -> None:
    assert_error(client.post("/translate", json={}), status=422, code="invalid_request")


def test_translate_rejects_overlong_text(client: TestClient) -> None:
    assert_error(client.post("/translate", json={"text": "好" * 501}), status=422, code="invalid_request")


def test_translate_validation_error_does_not_echo_input(client: TestClient) -> None:
    secret = "私人文字" * 200
    response = client.post("/translate", json={"text": secret})
    assert response.status_code == 422
    assert secret not in response.text


def test_translate_model_not_installed(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(state="not_installed"))
    response = TestClient(app).post("/translate", json={"text": "你好"})
    error = assert_error(response, status=503, code="model_not_installed")
    assert error["retryable"] is False
    assert "setup_models" in error["message"]


def test_translate_runtime_unavailable(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(state="runtime_unavailable"))
    error = assert_error(
        TestClient(app).post("/translate", json={"text": "你好"}),
        status=503,
        code="runtime_unavailable",
    )
    assert error["retryable"] is False


def test_translate_engine_failure_is_safe(settings: Settings, caplog) -> None:
    secret = "這是不能外洩的句子"
    translator = FakeTranslator(error=RuntimeError(f"boom {secret}"))
    app = create_app(settings=settings, manager=FakeManager(translator=translator))
    with caplog.at_level(logging.DEBUG):
        response = TestClient(app).post("/translate", json={"text": secret})
    error = assert_error(response, status=500, code="inference_failed")
    assert error["retryable"] is True
    assert secret not in response.text
    assert secret not in caplog.text


def test_translate_empty_engine_result_is_error(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(translator=FakeTranslator(text="   ")))
    error = assert_error(
        TestClient(app).post("/translate", json={"text": "你好"}),
        status=500,
        code="inference_failed",
    )
    assert error["retryable"] is True


def test_app_error_from_engine_propagates(settings: Settings) -> None:
    translator = FakeTranslator(error=AppError("inference_failed", "custom-safe-message", 500, retryable=True))
    app = create_app(settings=settings, manager=FakeManager(translator=translator))
    error = assert_error(
        TestClient(app).post("/translate", json={"text": "你好"}),
        status=500,
        code="inference_failed",
    )
    assert error["message"] == "custom-safe-message"
