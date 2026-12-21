"""Audio endpoint contract tests (multipart validation, errors, orchestration)."""

from __future__ import annotations

import logging

import pytest
from conftest import FakeAsr, FakeManager, FakeTranslator, assert_error, make_wav, post_audio
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.main import create_app


def test_audio_disconnect_before_inference_skips_models(
    client: TestClient, fake_manager: FakeManager, monkeypatch
) -> None:
    async def disconnected(_self) -> bool:
        return True

    monkeypatch.setattr("starlette.requests.Request.is_disconnected", disconnected)
    error = assert_error(post_audio(client, make_wav(1.0)), status=499, code="client_disconnected")
    assert error["retryable"] is True
    assert fake_manager.asr.calls == []
    assert fake_manager.translator.calls == []


def test_audio_echoes_optional_live_fields(client: TestClient) -> None:
    response = post_audio(
        client,
        make_wav(1.0),
        form_data={"client_segment_id": "live-sess_1-0", "sequence": "0"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["client_segment_id"] == "live-sess_1-0"
    assert body["sequence"] == 0


@pytest.mark.parametrize(
    "form_data",
    [
        {"client_segment_id": "live-0"},
        {"sequence": "0"},
        {"client_segment_id": "bad id", "sequence": "0"},
        {"client_segment_id": "bad.id", "sequence": "0"},
        {"client_segment_id": "x" * 65, "sequence": "0"},
        {"client_segment_id": "", "sequence": "0"},
        {"client_segment_id": "live-0", "sequence": "-1"},
        {"client_segment_id": "live-0", "sequence": "100001"},
    ],
)
def test_audio_rejects_invalid_live_fields_with_validation_code(
    client: TestClient, fake_manager: FakeManager, form_data: dict[str, str]
) -> None:
    response = post_audio(client, make_wav(1.0), form_data=form_data)
    assert_error(response, status=422, code="invalid_request")
    assert fake_manager.asr.calls == []
    assert fake_manager.translator.calls == []


def test_audio_success_orchestrates_asr_conversion_translation(
    client: TestClient, fake_manager: FakeManager
) -> None:
    response = post_audio(client, make_wav(1.0))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "local"
    assert body["transcript_zh_tw"] == "請問，捷運站怎麼走？"
    assert body["translation_en"] == "Excuse me, how do I get to the MRT station?"
    assert body["asr_model"] == "openai/whisper-small"
    assert body["translation_model"] == "agentlans/zhtw-en"
    assert body["audio_duration_ms"] == 1000
    assert body["traditional_conversion"] == "opencc-s2twp"
    assert body["client_segment_id"] is None
    assert body["sequence"] is None
    timing = body["timing_ms"]
    assert set(timing) == {"decode", "asr", "translation", "total"}
    assert all(isinstance(value, int) and value >= 0 for value in timing.values())

    assert len(fake_manager.asr.calls) == 1
    sample_count, sample_rate = fake_manager.asr.calls[0]
    assert sample_rate == 16000
    assert sample_count == 16000
    # The converter output (Traditional Chinese), not the raw Simplified text, is translated.
    assert fake_manager.translator.calls == ["請問，捷運站怎麼走？"]


def test_audio_identity_conversion_is_reported_honestly(identity_client: TestClient, fake_manager: FakeManager) -> None:
    response = post_audio(identity_client, make_wav(0.5))
    assert response.status_code == 200
    body = response.json()
    assert body["traditional_conversion"] == "none"
    assert fake_manager.translator.calls == ["请问，捷运站怎么走？"]


def test_audio_real_opencc_conversion(settings: Settings, fake_manager: FakeManager) -> None:
    pytest.importorskip("opencc")
    app = create_app(settings=settings, manager=fake_manager)  # default converter = OpenCC
    response = post_audio(TestClient(app), make_wav(0.5))
    assert response.status_code == 200
    body = response.json()
    assert body["traditional_conversion"] == "opencc-s2twp"
    assert body["transcript_zh_tw"] == "請問，捷運站怎麼走？"
    assert fake_manager.translator.calls == ["請問，捷運站怎麼走？"]


def test_audio_stereo_44k_is_accepted(client: TestClient, fake_manager: FakeManager) -> None:
    response = post_audio(client, make_wav(0.5, rate=44100, channels=2))
    assert response.status_code == 200
    sample_count, sample_rate = fake_manager.asr.calls[0]
    assert sample_rate == 16000
    assert abs(sample_count - 8000) <= 2


def test_audio_missing_file(client: TestClient) -> None:
    response = client.post("/audio")
    assert_error(response, status=422, code="invalid_request")


def test_audio_unsupported_media_type(client: TestClient, fake_manager: FakeManager) -> None:
    response = post_audio(client, b"not even audio", content_type="audio/webm")
    error = assert_error(response, status=415, code="unsupported_media_type")
    assert "WAV" in error["message"]
    assert fake_manager.asr.calls == []
    assert fake_manager.translator.calls == []


def test_audio_missing_content_type(client: TestClient) -> None:
    response = client.post("/audio", files={"file": ("clip.wav", make_wav(0.5), "")})
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_audio_declared_wav_but_not_wav_bytes(client: TestClient) -> None:
    assert_error(post_audio(client, b"this is not a wav file"), status=400, code="invalid_audio")


def test_audio_empty_upload(client: TestClient) -> None:
    assert_error(post_audio(client, b""), status=400, code="invalid_audio")


def test_audio_malformed_wav_header(client: TestClient) -> None:
    assert_error(post_audio(client, b"RIFF\x24\x00\x00\x00WAVEfmt "), status=400, code="invalid_audio")


def test_audio_too_short(client: TestClient, fake_manager: FakeManager) -> None:
    error = assert_error(
        post_audio(client, make_wav(0.1, rate=16000)), status=400, code="audio_too_short"
    )
    assert error["retryable"] is True
    assert fake_manager.asr.calls == []


def test_audio_too_long(settings: Settings, fake_manager: FakeManager) -> None:
    small_limit = Settings(model_cache_dir=settings.model_cache_dir, max_audio_duration_s=1.0)
    client = TestClient(create_app(settings=small_limit, manager=fake_manager))
    error = assert_error(post_audio(client, make_wav(1.5)), status=400, code="audio_too_long")
    assert error["retryable"] is True
    assert fake_manager.asr.calls == []


def test_audio_too_large(settings: Settings, fake_manager: FakeManager) -> None:
    tiny_limit = Settings(model_cache_dir=settings.model_cache_dir, max_audio_bytes=2000)
    client = TestClient(create_app(settings=tiny_limit, manager=fake_manager))
    error = assert_error(post_audio(client, make_wav(1.0)), status=413, code="audio_too_large")
    assert error["retryable"] is False
    assert fake_manager.asr.calls == []


def test_audio_unsupported_bit_depth(client: TestClient) -> None:
    assert_error(post_audio(client, make_wav(0.5, sample_width=1)), status=400, code="invalid_audio")


def test_audio_no_speech(settings: Settings) -> None:
    manager = FakeManager(asr=FakeAsr(text="   。。。  "))
    client = TestClient(create_app(settings=settings, manager=manager))
    error = assert_error(post_audio(client, make_wav(1.0)), status=422, code="no_speech")
    assert error["retryable"] is True
    assert manager.translator.calls == []


def test_audio_empty_transcript(settings: Settings) -> None:
    manager = FakeManager(asr=FakeAsr(text=""))
    client = TestClient(create_app(settings=settings, manager=manager))
    assert_error(post_audio(client, make_wav(1.0)), status=422, code="no_speech")


def test_audio_digital_silence_is_rejected_before_model_use(settings: Settings) -> None:
    # Whisper can hallucinate text on pure digital silence; gate it before ASR runs.
    manager = FakeManager(asr=FakeAsr(text="hallucinated words"))
    client = TestClient(create_app(settings=settings, manager=manager))
    error = assert_error(
        post_audio(client, make_wav(1.0, amplitude=0.0)), status=422, code="no_speech"
    )
    assert error["retryable"] is True
    assert manager.asr.calls == []
    assert manager.translator.calls == []


def test_audio_quiet_but_audible_signal_still_reaches_asr(settings: Settings) -> None:
    manager = FakeManager()
    client = TestClient(create_app(settings=settings, manager=manager))
    response = post_audio(client, make_wav(1.0, amplitude=0.001))
    assert response.status_code == 200, response.text
    assert len(manager.asr.calls) == 1
    assert manager.translator.calls == ["請問，捷運站怎麼走？"]


def test_audio_asr_failure_is_safe(settings: Settings, caplog) -> None:
    manager = FakeManager(asr=FakeAsr(error=RuntimeError("audio-bytes-secret")))
    client = TestClient(create_app(settings=settings, manager=manager))
    with caplog.at_level(logging.DEBUG):
        response = post_audio(client, make_wav(1.0))
    error = assert_error(response, status=500, code="inference_failed")
    assert error["retryable"] is True
    assert "audio-bytes-secret" not in response.text
    assert "audio-bytes-secret" not in caplog.text
    assert manager.translator.calls == []


def test_audio_translation_failure_does_not_leak_transcript(settings: Settings, caplog) -> None:
    transcript = "這是私人對話內容"
    manager = FakeManager(
        asr=FakeAsr(text=transcript),
        translator=FakeTranslator(error=RuntimeError(f"failed on {transcript}")),
    )
    client = TestClient(create_app(settings=settings, manager=manager))
    with caplog.at_level(logging.DEBUG):
        response = post_audio(client, make_wav(1.0))
    error = assert_error(response, status=500, code="inference_failed")
    assert error["retryable"] is True
    assert transcript not in response.text
    assert transcript not in caplog.text


def test_audio_empty_translation(settings: Settings) -> None:
    manager = FakeManager(translator=FakeTranslator(text="  "))
    client = TestClient(create_app(settings=settings, manager=manager))
    assert_error(post_audio(client, make_wav(1.0)), status=500, code="inference_failed")


@pytest.mark.parametrize(
    ("state", "code"),
    [("not_installed", "model_not_installed"), ("runtime_unavailable", "runtime_unavailable")],
)
def test_audio_unavailable_backend_states(settings: Settings, state: str, code: str) -> None:
    manager = FakeManager(state=state)
    client = TestClient(create_app(settings=settings, manager=manager))
    error = assert_error(post_audio(client, make_wav(1.0)), status=503, code=code)
    assert error["retryable"] is False
    assert manager.asr.calls == []
    assert manager.translator.calls == []


def test_audio_app_error_from_engine_propagates(settings: Settings) -> None:
    manager = FakeManager(asr=FakeAsr(error=AppError("inference_failed", "engine exploded safely", 500, retryable=True)))
    client = TestClient(create_app(settings=settings, manager=manager))
    error = assert_error(post_audio(client, make_wav(1.0)), status=500, code="inference_failed")
    assert error["message"] == "engine exploded safely"


def test_audio_unexpected_route_exception_is_handled(settings: Settings, fake_manager: FakeManager, monkeypatch) -> None:
    def explode(*_args, **_kwargs):
        raise RuntimeError("unexpected path-less failure")

    monkeypatch.setattr(fake_manager, "models_status", explode)
    app = create_app(settings=settings, manager=fake_manager)
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/health")
    error = assert_error(response, status=500, code="internal_error")
    assert error["retryable"] is True
    assert "unexpected path-less failure" not in response.text
