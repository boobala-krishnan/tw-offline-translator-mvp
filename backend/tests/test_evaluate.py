"""Deterministic tests for evaluation manifest validation and backend transport."""

from __future__ import annotations

import io
import json
import urllib.error
import wave
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from linguatw import evaluate
from linguatw.evaluate import (
    BackendClient,
    BackendError,
    ManifestError,
    TransportError,
    UrlLibTransport,
    encode_multipart_audio,
    load_manifest,
)


def make_wav(
    duration_s: float = 0.5,
    *,
    rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    frame_count = max(1, int(round(duration_s * rate)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width)
        writer.setframerate(rate)
        writer.writeframes(b"\x00" * (frame_count * channels * sample_width))
    return buffer.getvalue()


def base_item(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "clip-1",
        "audio": "audio/clip-1.wav",
        "transcript_zh_tw": "你好世界",
        "speaker": "speaker-a",
        "conditions": {"domain": "daily-conversation", "speed": "normal"},
    }
    item.update(overrides)
    return item


def base_manifest(items: list[dict[str, Any]] | None = None, **overrides: Any) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "protocol_version": "1.0",
        "name": "unit-test-manifest",
        "license": "consented-local",
        "consent_confirmed": True,
        "items": items if items is not None else [base_item()],
    }
    manifest.update(overrides)
    return manifest


def write_dataset(tmp_path: Path, data: dict[str, Any], audio_files: Mapping[str, bytes] | None = None) -> Path:
    files = audio_files or {"audio/clip-1.wav": make_wav(0.5)}
    for relative, payload in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return manifest_path


class FakeTransport:
    def __init__(
        self,
        handler: Callable[[str, str, bytes, Mapping[str, str]], tuple[int, bytes]],
    ) -> None:
        self.handler = handler
        self.requests: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout_s: float = 180.0,
    ) -> tuple[int, bytes]:
        request_headers = dict(headers or {})
        self.requests.append(
            {
                "method": method,
                "url": url,
                "body": body or b"",
                "headers": request_headers,
                "timeout_s": timeout_s,
            }
        )
        return self.handler(method, url, body or b"", request_headers)


class FakeOpener:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    def open(self, request: Any, timeout: float) -> Any:
        raise self.exc


def test_load_manifest_valid_with_multiple_items(tmp_path: Path) -> None:
    data = base_manifest(
        items=[
            base_item(),
            base_item(
                id="clip-2",
                audio="audio/clip-2.wav",
                transcript_zh_tw="",
                translation_en="",
                speaker="speaker-b",
                conditions={"domain": "food", "speed": "fast", "code_switch": "no"},
            ),
        ]
    )
    manifest_path = write_dataset(
        tmp_path,
        data,
        {
            "audio/clip-1.wav": make_wav(0.5),
            "audio/clip-2.wav": make_wav(1.25, channels=2),
        },
    )
    manifest = load_manifest(manifest_path)
    assert manifest.name == "unit-test-manifest"
    assert manifest.license == "consented-local"
    assert len(manifest.items) == 2
    assert manifest.total_duration_s == pytest.approx(1.75)
    assert manifest.speakers == ("speaker-a", "speaker-b")
    first, second = manifest.items
    assert first.item_id == "clip-1"
    assert first.audio_path == (tmp_path / "audio" / "clip-1.wav").resolve()
    assert first.reference_zh == "你好世界"
    assert first.reference_en is None
    assert first.conditions == {"domain": "daily-conversation", "speed": "normal"}
    assert second.duration_s == pytest.approx(1.25)
    assert second.reference_zh == ""
    assert second.reference_en == ""


def test_load_manifest_defaults_protocol_version_when_omitted(tmp_path: Path) -> None:
    data = base_manifest()
    del data["protocol_version"]
    manifest = load_manifest(write_dataset(tmp_path, data))
    assert len(manifest.items) == 1


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"consent_confirmed": False}, "consent_confirmed"),
        ({"consent_confirmed": "true"}, "consent_confirmed"),
        ({"license": ""}, "license"),
        ({"license": None}, "license"),
        ({"protocol_version": "2.0"}, "protocol_version"),
        ({"items": []}, "items"),
        ({"items": "not-a-list"}, "items"),
    ],
)
def test_load_manifest_rejects_missing_top_level_requirements(
    tmp_path: Path, override: dict[str, Any], expected: str
) -> None:
    data = base_manifest(**override)
    manifest_path = write_dataset(tmp_path, data)
    with pytest.raises(ManifestError, match=expected):
        load_manifest(manifest_path)


def test_load_manifest_rejects_non_object_root_and_invalid_json(tmp_path: Path) -> None:
    bad_root = tmp_path / "bad-root.json"
    bad_root.write_text("[]", encoding="utf-8")
    with pytest.raises(ManifestError, match="root"):
        load_manifest(bad_root)

    bad_json = tmp_path / "bad-json.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ManifestError, match="not valid JSON"):
        load_manifest(bad_json)

    with pytest.raises(ManifestError, match="Cannot read manifest"):
        load_manifest(tmp_path / "missing.json")


@pytest.mark.parametrize(
    ("item_override", "expected"),
    [
        ({"id": ""}, "id"),
        ({"id": 123}, "id"),
        ({"audio": ""}, "audio"),
        ({"transcript_zh_tw": None}, "transcript_zh_tw"),
        ({"translation_en": 5}, "translation_en"),
        ({"speaker": ""}, "speaker"),
        ({"speaker": None}, "speaker"),
        ({"conditions": {}}, "conditions"),
        ({"conditions": "food"}, "conditions"),
        ({"conditions": {"domain": 1}}, "conditions"),
        ({"conditions": {"": "food"}}, "conditions"),
    ],
)
def test_load_manifest_rejects_invalid_items(
    tmp_path: Path, item_override: dict[str, Any], expected: str
) -> None:
    data = base_manifest(items=[base_item(**item_override)])
    manifest_path = write_dataset(tmp_path, data)
    with pytest.raises(ManifestError, match=expected):
        load_manifest(manifest_path)


def test_load_manifest_rejects_duplicate_condition_axis_after_trim(tmp_path: Path) -> None:
    data = base_manifest(
        items=[base_item(conditions={"domain": "food", " domain ": "shopping"})]
    )
    manifest_path = write_dataset(tmp_path, data)
    with pytest.raises(ManifestError, match="duplicate axis"):
        load_manifest(manifest_path)


def test_load_manifest_rejects_duplicate_ids_and_missing_audio(tmp_path: Path) -> None:
    duplicate = base_manifest(items=[base_item(), base_item()])
    duplicate_path = write_dataset(tmp_path, duplicate)
    with pytest.raises(ManifestError, match="duplicate"):
        load_manifest(duplicate_path)

    missing_audio = base_manifest(items=[base_item(audio="audio/missing.wav")])
    missing_path = write_dataset(tmp_path, missing_audio)
    with pytest.raises(ManifestError, match="cannot read audio"):
        load_manifest(missing_path)


@pytest.mark.parametrize(
    ("audio", "expected"),
    [
        (b"", "empty"),
        (b"not a wav file at all", "RIFF/WAVE"),
        (make_wav(0.5, sample_width=1), "16-bit"),
        (make_wav(0.5, channels=3), "mono or stereo"),
        (make_wav(0.5, rate=4000), "sample rate"),
        (make_wav(0.1), "outside the product limits"),
        (make_wav(30.5, rate=8000), "outside the product limits"),
    ],
)
def test_load_manifest_validates_wav_product_limits(
    tmp_path: Path, audio: bytes, expected: str
) -> None:
    manifest_path = write_dataset(tmp_path, base_manifest(), {"audio/clip-1.wav": audio})
    with pytest.raises(ManifestError, match=expected):
        load_manifest(manifest_path)


def test_load_manifest_rejects_oversized_audio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluate, "MAX_AUDIO_BYTES", 64)
    manifest_path = write_dataset(tmp_path, base_manifest())
    with pytest.raises(ManifestError, match="exceeds"):
        load_manifest(manifest_path)


def test_load_manifest_rejects_non_wave_error_from_wave_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = bytearray(make_wav(0.5))
    # Keep RIFF/WAVE magic but corrupt the fmt chunk so wave.open raises.
    data[12:36] = b"broken" * 4
    manifest_path = write_dataset(tmp_path, base_manifest(), {"audio/clip-1.wav": bytes(data)})
    with pytest.raises(ManifestError, match="could not be decoded"):
        load_manifest(manifest_path)


def test_encode_multipart_audio_has_explicit_asr_model_and_wav() -> None:
    wav_bytes = b"RIFF....WAVEfmt "
    body, content_type = encode_multipart_audio(
        wav_bytes,
        asr_model="tinyasr-zh",
        filename='bad"name\r\n.wav',
        boundary="BOUNDARY",
    )
    assert content_type == "multipart/form-data; boundary=BOUNDARY"
    assert b'name="asr_model"\r\n\r\ntinyasr-zh\r\n' in body
    assert b'name="file"; filename="bad_name__.wav"' in body
    assert b"Content-Type: audio/wav\r\n\r\n" + wav_bytes + b"\r\n" in body
    assert body.startswith(b"--BOUNDARY\r\n")
    assert body.endswith(b"--BOUNDARY--\r\n")


def test_backend_client_parses_health_catalog_and_audio() -> None:
    audio_payload = {
        "transcript_zh_tw": "你好",
        "translation_en": "hello",
        "asr_engine": "tinyasr-zh",
    }
    transport = FakeTransport(
        lambda method, url, body, headers: (
            (200, json.dumps({"status": "ok"}).encode())
            if url.endswith("/health")
            else (200, json.dumps({"default": "whisper-small", "engines": []}).encode())
            if url.endswith("/models/asr")
            else (200, json.dumps(audio_payload, ensure_ascii=False).encode())
        )
    )
    client = BackendClient("http://127.0.0.1:8000/", transport=transport, timeout_s=30.0)
    assert client.health() == {"status": "ok"}
    assert client.asr_models()["default"] == "whisper-small"
    call = client.analyze_audio(make_wav(0.5), asr_model="tinyasr-zh", filename="clip-1.wav")
    assert call.payload == audio_payload
    assert call.wall_ms >= 0.0
    assert [request["method"] for request in transport.requests] == ["GET", "GET", "POST"]
    assert transport.requests[0]["url"] == "http://127.0.0.1:8000/health"
    assert transport.requests[1]["url"] == "http://127.0.0.1:8000/models/asr"
    post = transport.requests[2]
    assert post["url"] == "http://127.0.0.1:8000/audio"
    assert post["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b"tinyasr-zh" in post["body"]
    assert post["timeout_s"] == 30.0


def test_backend_client_maps_structured_http_errors() -> None:
    def handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.endswith("/health"):
            return 503, json.dumps(
                {"error": {"code": "service_unavailable", "message": "offline"}}
            ).encode()
        if url.endswith("/models/asr"):
            return 404, b"not found"
        return 422, json.dumps({"error": {"code": "no_speech", "message": "silent"}}).encode()

    client = BackendClient("http://127.0.0.1:8000", transport=FakeTransport(handler))
    with pytest.raises(BackendError) as health_error:
        client.health()
    assert health_error.value.code == "service_unavailable"
    assert health_error.value.status == 503

    with pytest.raises(BackendError) as catalog_error:
        client.asr_models()
    assert catalog_error.value.code == "models_asr_unavailable"
    assert catalog_error.value.status == 404

    with pytest.raises(BackendError) as audio_error:
        client.analyze_audio(make_wav(0.5), asr_model="whisper-small", filename="clip.wav")
    assert audio_error.value.code == "no_speech"
    assert audio_error.value.status == 422
    assert "silent" in str(audio_error.value)


def test_backend_client_rejects_invalid_json_and_incomplete_audio_response() -> None:
    def handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.endswith("/health"):
            return 200, b"not-json"
        if url.endswith("/models/asr"):
            return 200, b"[]"
        return 200, json.dumps({"transcript_zh_tw": "你好"}).encode()

    client = BackendClient("http://127.0.0.1:8000", transport=FakeTransport(handler))
    with pytest.raises(BackendError, match="non-JSON") as invalid_health:
        client.health()
    assert invalid_health.value.code == "invalid_response"
    with pytest.raises(BackendError, match="non-object"):
        client.asr_models()
    with pytest.raises(BackendError, match="missing transcript_zh_tw or translation_en") as invalid_audio:
        client.analyze_audio(make_wav(0.5), asr_model="whisper-small", filename="clip.wav")
    assert invalid_audio.value.code == "invalid_response"


def test_backend_client_wraps_transport_errors() -> None:
    def handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        raise TransportError("timeout", "timed out")

    client = BackendClient("http://127.0.0.1:8000", transport=FakeTransport(handler))
    with pytest.raises(BackendError) as error:
        client.health()
    assert error.value.code == "timeout"


@pytest.mark.parametrize(
    ("exc", "expected_code"),
    [
        (urllib.error.URLError(TimeoutError("timed out")), "timeout"),
        (TimeoutError("direct timeout"), "timeout"),
        (urllib.error.URLError(OSError("connection refused")), "connection_error"),
        (OSError("socket closed"), "connection_error"),
    ],
)
def test_urllib_transport_maps_timeouts_and_connection_failures(
    exc: BaseException, expected_code: str
) -> None:
    transport = UrlLibTransport()
    transport._opener = FakeOpener(exc)  # type: ignore[attr-defined]
    with pytest.raises(TransportError) as error:
        transport.request("GET", "http://127.0.0.1:9/health", timeout_s=1.0)
    assert error.value.code == expected_code
