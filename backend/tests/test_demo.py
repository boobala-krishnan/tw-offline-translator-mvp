"""Demo endpoint tests: deterministic, clearly labelled, and model-free."""

from __future__ import annotations

from conftest import FakeManager, assert_error
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.main import create_app
from linguatw.services.demo import DEMO_PHRASES, demo_phrase


def test_demo_default_phrase(client: TestClient) -> None:
    response = client.post("/demo")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "demo"
    assert body["demo"] is True
    assert body["index"] == 0
    assert body["total_phrases"] == len(DEMO_PHRASES)
    assert body["transcript_zh_tw"] == DEMO_PHRASES[0].transcript_zh_tw
    assert body["translation_en"] == DEMO_PHRASES[0].translation_en
    assert "no model" in body["note"].lower()


def test_demo_is_deterministic_and_ignores_models(client: TestClient, fake_manager: FakeManager) -> None:
    first = client.post("/demo", json={"index": 3}).json()
    second = client.post("/demo", json={"index": 3}).json()
    assert first == second
    assert first["index"] == 3
    assert fake_manager.asr_requests == 0
    assert fake_manager.translator_requests == 0
    assert fake_manager.asr.calls == []
    assert fake_manager.translator.calls == []


def test_demo_index_wraps_around(client: TestClient) -> None:
    wrapped = client.post("/demo", json={"index": len(DEMO_PHRASES)}).json()
    first = client.post("/demo", json={"index": 0}).json()
    assert wrapped["index"] == 0
    assert wrapped["transcript_zh_tw"] == first["transcript_zh_tw"]
    assert wrapped["translation_en"] == first["translation_en"]


def test_demo_works_without_models_or_runtime(settings: Settings) -> None:
    app = create_app(settings=settings, manager=FakeManager(state="runtime_unavailable"))
    response = TestClient(app).post("/demo", json={"index": 1})
    assert response.status_code == 200
    assert response.json()["demo"] is True


def test_demo_rejects_negative_index(client: TestClient) -> None:
    error = assert_error(client.post("/demo", json={"index": -1}), status=422, code="invalid_request")
    assert error["retryable"] is False


def test_demo_phrase_has_traditional_chinese_and_english() -> None:
    for phrase in DEMO_PHRASES:
        assert phrase.transcript_zh_tw.strip()
        assert phrase.translation_en.strip()
    assert demo_phrase(0) == (DEMO_PHRASES[0], 0)
