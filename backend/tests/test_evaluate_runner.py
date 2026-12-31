"""Deterministic tests for the offline evaluation runner, report, and CLI."""

from __future__ import annotations

import io
import json
import os
import sys
import wave
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from linguatw import evaluate
from linguatw.evaluate import (
    BackendError,
    EvaluationError,
    PeakRssSampler,
    TransportError,
    load_manifest,
    parse_proc_status_rss_kb,
    read_process_rss_bytes,
    run_evaluation,
)
from linguatw.evaluation_report import render_markdown


def make_wav(duration_s: float = 0.5, *, rate: int = 16000) -> bytes:
    frame_count = max(1, int(round(duration_s * rate)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(b"\x00" * (frame_count * 2))
    return buffer.getvalue()


def base_item(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "clip-1",
        "audio": "audio/clip-1.wav",
        "transcript_zh_tw": "你好",
        "speaker": "speaker-a",
        "conditions": {"domain": "food", "speed": "normal"},
    }
    item.update(overrides)
    return item


def base_manifest(
    items: list[dict[str, Any]] | None = None, **overrides: Any
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "protocol_version": "1.0",
        "name": "unit-test-manifest",
        "license": "consented-local",
        "consent_confirmed": True,
        "items": items if items is not None else [base_item()],
    }
    manifest.update(overrides)
    return manifest


def write_dataset(
    tmp_path: Path,
    data: dict[str, Any],
    audio_files: Mapping[str, bytes] | None = None,
) -> Path:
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
        self.posted_engines: list[str] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout_s: float = 180.0,
    ) -> tuple[int, bytes]:
        payload = body or b""
        self.requests.append(
            {
                "method": method,
                "url": url,
                "body": payload,
                "headers": dict(headers or {}),
                "timeout_s": timeout_s,
            }
        )
        if method == "POST" and url.endswith("/audio"):
            self.posted_engines.append(_posted_engine(payload))
        return self.handler(method, url, payload, headers or {})


def _posted_engine(body: bytes) -> str:
    marker = b'name="asr_model"\r\n\r\n'
    start = body.index(marker) + len(marker)
    end = body.index(b"\r\n", start)
    return body[start:end].decode("utf-8")


def json_response(payload: Any, status: int = 200) -> tuple[int, bytes]:
    return status, json.dumps(payload, ensure_ascii=False).encode("utf-8")


def engine_entry(engine_id: str, **overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": engine_id,
        "name": f"{engine_id} display",
        "family": "test-family",
        "runtime": "test-runtime",
        "language": "zh",
        "script": "Hant",
        "offline": True,
        "download_bytes": 1000,
        "download_label": "1 kB",
        "ram_note": "unmeasured",
        "source": "local-test-source",
        "license": "test-license",
        "attribution": "test-attribution",
        "installed": True,
        "dependencies_available": True,
        "loaded": False,
        "ready": True,
        "state": "ready",
        "setup": "python -m linguatw.setup_models --with-tinyasr",
    }
    entry.update(overrides)
    return entry


def health_payload(*, translation_ready: bool = True, models_ready: bool = True) -> dict[str, Any]:
    return {
        "status": "ok" if models_ready else "degraded",
        "service": "linguatw-backend",
        "version": "test",
        "mode": "local",
        "models_ready": models_ready,
        "setup_required": not models_ready,
        "download_allowed": False,
        "setup_command": "python -m linguatw.setup_models",
        "models": {
            "asr": {
                "id": "openai/whisper-small",
                "revision": "r",
                "installed": True,
                "dependencies_available": True,
                "loaded": False,
                "ready": True,
                "state": "ready",
            },
            "translation": {
                "id": "agentlans/zhtw-en",
                "revision": "r",
                "installed": translation_ready,
                "dependencies_available": True,
                "loaded": translation_ready,
                "ready": translation_ready,
                "state": "ready" if translation_ready else "not_installed",
            },
        },
        "device": {"requested": "auto", "resolved": "cpu"},
    }


def audio_payload(
    engine_id: str,
    transcript: str,
    translation: str = "hello",
    *,
    duration_ms: int = 500,
    asr_ms: int = 100,
    translation_ms: int = 20,
    echo: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mode": "local",
        "transcript_zh_tw": transcript,
        "translation_en": translation,
        "asr_model": engine_id,
        "asr_engine_name": f"{engine_id} display",
        "asr_runtime": "test-runtime",
        "translation_model": "agentlans/zhtw-en",
        "audio_duration_ms": duration_ms,
        "traditional_conversion": "opencc-s2twp",
        "timing_ms": {
            "decode": 1,
            "asr": asr_ms,
            "translation": translation_ms,
            "total": asr_ms + translation_ms + 1,
        },
    }
    if echo:
        payload["asr_engine"] = engine_id
    return payload


def standard_catalog(
    *,
    whisper_overrides: Mapping[str, Any] | None = None,
    tiny_overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    whisper = engine_entry("whisper-small", name="Whisper Small")
    tiny = engine_entry("tinyasr-zh", name="TinyASR Chinese (Traditional)")
    if whisper_overrides:
        whisper.update(whisper_overrides)
    if tiny_overrides:
        tiny.update(tiny_overrides)
    return {"default": "whisper-small", "engines": [whisper, tiny]}


def standard_handler(
    *responses: tuple[int, bytes] | dict[str, Any],
    catalog: dict[str, Any] | None = None,
    health_before: dict[str, Any] | None = None,
    health_after: Any = None,
) -> Callable[[str, str, bytes, Mapping[str, str]], tuple[int, bytes]]:
    queue = list(responses)
    state = {"audio_index": 0, "health_calls": 0}

    def handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.endswith("/health"):
            state["health_calls"] += 1
            if state["health_calls"] > 1 and health_after is not None:
                if isinstance(health_after, BaseException):
                    raise health_after
                if callable(health_after):
                    return health_after()
                return json_response(health_after)
            return json_response(health_before or health_payload())
        if url.endswith("/models/asr"):
            return json_response(catalog if catalog is not None else standard_catalog())
        if url.endswith("/audio"):
            index = state["audio_index"]
            state["audio_index"] += 1
            item = queue[index]
            if isinstance(item, BaseException):
                raise item
            if callable(item):
                return item()  # type: ignore[no-any-return]
            if isinstance(item, dict):
                return json_response(item)
            return item
        raise AssertionError(f"Unexpected URL {url}")

    return handler


def test_run_evaluation_success_accuracy_conditions_latency_stability(tmp_path: Path) -> None:
    manifest_data = base_manifest(
        items=[
            base_item(
                id="clip-1",
                transcript_zh_tw="你好世界",
                translation_en="hello world",
                speaker="speaker-a",
                conditions={"domain": "food", "speed": "normal"},
            ),
            base_item(
                id="clip-2",
                audio="audio/clip-2.wav",
                transcript_zh_tw="",
                speaker="speaker-b",
                conditions={"domain": "shopping", "speed": "fast"},
            ),
            base_item(
                id="clip-3",
                audio="audio/clip-3.wav",
                transcript_zh_tw="再見",
                translation_en="goodbye",
                speaker="speaker-a",
                conditions={"domain": "food", "speed": "fast"},
            ),
        ]
    )
    audio_files = {
        "audio/clip-1.wav": make_wav(0.5),
        "audio/clip-2.wav": make_wav(0.5),
        "audio/clip-3.wav": make_wav(0.5),
    }
    handler = standard_handler(
        audio_payload("whisper-small", "你好是界", "hello world"),
        audio_payload("whisper-small", "嗯", "hmm", duration_ms=400),
        audio_payload("whisper-small", "再見", "goodbye", duration_ms=600, echo=False),
    )
    transport = FakeTransport(handler)
    manifest = load_manifest(write_dataset(tmp_path, manifest_data, audio_files))
    report = run_evaluation(
        manifest,
        transport=transport,
        engine_ids=["whisper-small"],
        generated_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
    )

    assert report["protocol_version"] == "1.0"
    assert report["generated_at"] == "2026-12-31T12:00:00Z"
    assert report["runner"] == {"name": "linguatw.evaluate", "version": evaluate.__version__}
    assert report["recommendation"] == "none"
    assert report["evaluated_engines"] == ["whisper-small"]
    assert report["skipped_engines"] == []
    assert report["backend"]["health_before"]["status"] == "ok"
    assert report["backend"]["health_after"]["reachable"] is True
    assert report["backend"]["peak_rss_mb"] is None
    assert report["backend"]["peak_rss_note"] is None
    assert report["catalog"]["default"] == "whisper-small"
    assert [entry["id"] for entry in report["catalog"]["engines"]] == [
        "whisper-small",
        "tinyasr-zh",
    ]
    assert transport.posted_engines == ["whisper-small"] * 3
    assert [request["url"].split("/")[-1] for request in transport.requests] == [
        "health",
        "asr",
        "audio",
        "audio",
        "audio",
        "health",
    ]

    manifest_summary = report["manifest"]
    assert manifest_summary["file"] == "manifest.json"
    assert manifest_summary["name"] == "unit-test-manifest"
    assert manifest_summary["license"] == "consented-local"
    assert manifest_summary["consent_confirmed"] is True
    assert manifest_summary["items"] == 3
    assert manifest_summary["total_audio_s"] == 1.5
    assert manifest_summary["speakers"] == 2
    assert manifest_summary["reference_translations"] == 2
    assert manifest_summary["empty_reference_items"] == 1
    assert manifest_summary["conditions"] == {
        "domain": {"food": 2, "shopping": 1},
        "speed": {"fast": 2, "normal": 1},
    }

    engine = report["engines"]["whisper-small"]
    assert engine["metadata"]["id"] == "whisper-small"
    assert engine["metadata"]["name"] == "Whisper Small"
    assert engine["metadata"]["download_bytes"] == 1000
    assert "items" not in engine
    assert engine["loaded_before_run"] is False

    accuracy = engine["accuracy"]
    assert accuracy["items"] == 3
    assert accuracy["exact_matches"] == 1
    assert accuracy["exact_match_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert accuracy["reference_chars"] == 6
    assert accuracy["cer"] == pytest.approx(1 / 6, abs=1e-4)
    assert accuracy["mean_cer"] == pytest.approx(0.125)
    assert accuracy["reference_words"] == 6
    assert accuracy["wer"] == pytest.approx(1 / 6, abs=1e-4)
    assert accuracy["mean_wer"] == pytest.approx(0.125)
    assert accuracy["empty_reference_items"] == 1
    assert accuracy["empty_reference_nonempty_outputs"] == 1
    assert accuracy["empty_reference_activation_rate"] == 1.0
    assert accuracy["translation_chrf_items"] == 2
    assert accuracy["translation_chrf"] == 100.0

    domain = engine["conditions"]["domain"]
    assert domain["food"]["items"] == 2
    assert domain["food"]["failures"] == 0
    assert domain["food"]["cer"] == pytest.approx(1 / 6, abs=1e-4)
    assert domain["food"]["exact_match_rate"] == 0.5
    assert domain["food"]["translation_chrf"] == 100.0
    assert domain["shopping"]["items"] == 1
    assert domain["shopping"]["cer"] is None
    assert domain["shopping"]["empty_reference_items"] == 1
    assert domain["shopping"]["empty_reference_activation_rate"] == 1.0
    assert domain["shopping"]["translation_chrf"] is None
    speed = engine["conditions"]["speed"]
    assert speed["fast"]["items"] == 2
    assert speed["fast"]["cer"] == 0.0
    assert speed["fast"]["exact_match_rate"] == 0.5
    assert speed["fast"]["translation_chrf_items"] == 1
    assert speed["normal"]["cer"] == 0.25

    latency = engine["latency"]
    assert latency["loaded_before_run"] is False
    first = latency["first_request"]
    assert first["ok"] is True
    assert first["wall_ms"] >= 0.0
    assert first["server_total_ms"] == 121.0
    assert first["server_asr_ms"] == 100.0
    assert first["server_translation_ms"] == 20.0
    assert first["server_rtf"] == pytest.approx(121 / 500, abs=1e-4)
    assert latency["cold_first_request_wall_ms"] == first["wall_ms"]
    assert latency["cold_first_request_server_asr_ms"] == 100.0
    assert latency["subsequent"]["wall_ms"]["n"] == 2
    assert latency["subsequent"]["server_asr_ms"]["mean"] == 100.0
    assert latency["all_successful"]["wall_ms"]["n"] == 3
    assert latency["all_successful"]["wall_rtf"]["n"] == 3

    stability = engine["stability"]
    assert stability["requests"] == 3
    assert stability["successes"] == 3
    assert stability["failures"] == 0
    assert stability["success_rate"] == 1.0
    assert stability["failure_rate"] == 0.0
    assert stability["error_codes"] == {}
    assert stability["connection_or_timeout_failures"] == 0
    assert stability["engine_echo_mismatches"] == 0
    assert stability["engine_echo_missing"] == 1
    assert stability["aborted_early"] is False

    serialized = json.dumps(report, ensure_ascii=False)
    assert "你好是界" not in serialized
    assert "hello world" not in serialized
    assert "audio/clip" not in serialized
    assert str(tmp_path) not in serialized


def test_run_evaluation_default_selects_ready_and_reports_skipped(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    catalog = standard_catalog(
        tiny_overrides={"installed": False, "ready": False, "state": "not_installed"}
    )
    handler = standard_handler(audio_payload("whisper-small", "你好"), catalog=catalog)
    report = run_evaluation(manifest, transport=FakeTransport(handler))
    assert report["evaluated_engines"] == ["whisper-small"]
    assert report["skipped_engines"] == [{"id": "tinyasr-zh", "state": "not_installed"}]

    handler_explicit = standard_handler(audio_payload("whisper-small", "你好"), catalog=catalog)
    transport_explicit = FakeTransport(handler_explicit)
    with pytest.raises(BackendError) as error:
        run_evaluation(
            manifest,
            transport=transport_explicit,
            engine_ids=["tinyasr-zh"],
        )
    assert error.value.code == "engine_not_ready"
    assert "install it explicitly" in str(error.value)
    assert transport_explicit.posted_engines == []

    report_skip = run_evaluation(
        manifest,
        transport=FakeTransport(standard_handler(audio_payload("whisper-small", "你好"), catalog=catalog)),
        engine_ids=["whisper-small", "tinyasr-zh"],
        skip_unready=True,
    )
    assert report_skip["evaluated_engines"] == ["whisper-small"]
    assert report_skip["skipped_engines"] == [{"id": "tinyasr-zh", "state": "not_installed"}]

    handler_none = standard_handler(catalog=standard_catalog(
        whisper_overrides={"ready": False, "state": "not_installed", "installed": False},
        tiny_overrides={"ready": False, "state": "not_installed", "installed": False},
    ))
    with pytest.raises(BackendError) as none_error:
        run_evaluation(manifest, transport=FakeTransport(handler_none))
    assert none_error.value.code == "no_ready_engines"

    handler_only_unready = standard_handler(catalog=standard_catalog(
        tiny_overrides={"ready": False, "state": "not_installed", "installed": False}
    ))
    with pytest.raises(BackendError) as skip_none_error:
        run_evaluation(
            manifest,
            transport=FakeTransport(handler_only_unready),
            engine_ids=["tinyasr-zh"],
            skip_unready=True,
        )
    assert skip_none_error.value.code == "no_ready_engines"


def test_run_evaluation_tinyasr_works_when_only_tinyasr_ready(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    catalog = standard_catalog(
        whisper_overrides={"ready": False, "state": "not_installed", "installed": False}
    )
    handler = standard_handler(
        audio_payload("tinyasr-zh", "你好"),
        catalog=catalog,
        health_before=health_payload(translation_ready=True, models_ready=False),
    )
    transport = FakeTransport(handler)
    report = run_evaluation(manifest, transport=transport)
    assert report["evaluated_engines"] == ["tinyasr-zh"]
    assert report["skipped_engines"] == [{"id": "whisper-small", "state": "not_installed"}]
    assert report["backend"]["health_before"]["status"] == "degraded"
    assert report["backend"]["health_before"]["models_ready"] is False
    assert report["engines"]["tinyasr-zh"]["accuracy"]["cer"] == 0.0
    assert transport.posted_engines == ["tinyasr-zh"]


def test_run_evaluation_rejects_unknown_engine_and_old_backend(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    transport = FakeTransport(standard_handler(audio_payload("whisper-small", "你好")))
    with pytest.raises(BackendError) as unknown_error:
        run_evaluation(manifest, transport=transport, engine_ids=["does-not-exist"])
    assert unknown_error.value.code == "unknown_asr_engine"
    assert "whisper-small" in str(unknown_error.value)
    assert transport.posted_engines == []

    def old_handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.endswith("/health"):
            return json_response(health_payload())
        return json_response({"error": {"code": "not_found", "message": "Not Found"}}, status=404)

    old_transport = FakeTransport(old_handler)
    with pytest.raises(BackendError) as old_error:
        run_evaluation(manifest, transport=old_transport)
    assert old_error.value.code == "models_asr_unavailable"
    assert old_error.value.status == 404
    assert old_transport.posted_engines == []


@pytest.mark.parametrize(
    "catalog_response",
    [
        {"default": "whisper-small"},
        {"engines": "not-a-list"},
        {"engines": [{"id": ""}]},
        {"engines": [{"id": "whisper-small"}, {"id": "whisper-small"}]},
        {"engines": ["not-an-object"]},
    ],
)
def test_run_evaluation_rejects_malformed_catalog(
    tmp_path: Path, catalog_response: dict[str, Any]
) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))

    def handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        if url.endswith("/health"):
            return json_response(health_payload())
        return json_response(catalog_response)

    with pytest.raises(BackendError) as error:
        run_evaluation(manifest, transport=FakeTransport(handler))
    assert error.value.code == "invalid_models_asr"


def test_run_evaluation_requires_translation_ready(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    handler = standard_handler(health_before=health_payload(translation_ready=False))
    transport = FakeTransport(handler)
    with pytest.raises(BackendError) as error:
        run_evaluation(manifest, transport=transport)
    assert error.value.code == "translation_not_ready"
    assert len(transport.requests) == 1
    assert transport.requests[0]["url"].endswith("/health")
    assert transport.posted_engines == []


def test_run_evaluation_rejects_invalid_timeout_and_failure_limit(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    transport = FakeTransport(standard_handler(audio_payload("whisper-small", "你好")))
    with pytest.raises(EvaluationError, match="timeout"):
        run_evaluation(manifest, transport=transport, timeout_s=0)
    with pytest.raises(EvaluationError, match="max_consecutive_failures"):
        run_evaluation(manifest, transport=transport, max_consecutive_failures=-1)
    assert transport.requests == []


def test_run_evaluation_records_failures_and_aborts_after_consecutive_failures(
    tmp_path: Path,
) -> None:
    items = [
        base_item(id=f"clip-{index}", audio=f"audio/clip-{index}.wav", conditions={"domain": "food"})
        for index in range(1, 4)
    ]
    manifest_data = base_manifest(items=items)
    audio_files = {f"audio/clip-{index}.wav": make_wav(0.5) for index in range(1, 4)}
    manifest = load_manifest(write_dataset(tmp_path, manifest_data, audio_files))
    error_response = (
        503,
        json.dumps({"error": {"code": "model_not_installed", "message": "missing"}}).encode(),
    )
    transport = FakeTransport(standard_handler(error_response, error_response, error_response))
    report = run_evaluation(
        manifest,
        transport=transport,
        engine_ids=["whisper-small"],
        max_consecutive_failures=2,
    )
    assert transport.posted_engines == ["whisper-small", "whisper-small"]
    assert len([r for r in transport.requests if r["method"] == "POST"]) == 2
    engine = report["engines"]["whisper-small"]
    assert engine["accuracy"]["items"] == 0
    assert engine["accuracy"]["cer"] is None
    first = engine["latency"]["first_request"]
    assert first["ok"] is False
    assert first["error_code"] == "model_not_installed"
    assert engine["latency"]["cold_first_request_wall_ms"] is None
    assert engine["latency"]["cold_first_request_server_asr_ms"] is None
    assert engine["latency"]["subsequent"]["wall_ms"] is None
    assert engine["latency"]["all_successful"]["wall_ms"] is None
    stability = engine["stability"]
    assert stability["requests"] == 2
    assert stability["successes"] == 0
    assert stability["failures"] == 2
    assert stability["success_rate"] == 0.0
    assert stability["failure_rate"] == 1.0
    assert stability["error_codes"] == {"model_not_installed": 2}
    assert stability["aborted_early"] is True
    assert engine["conditions"]["domain"]["food"]["failures"] == 2
    assert engine["conditions"]["domain"]["food"]["items"] == 0

    transport_all = FakeTransport(standard_handler(error_response, error_response, error_response))
    report_all = run_evaluation(
        manifest,
        transport=transport_all,
        engine_ids=["whisper-small"],
        max_consecutive_failures=0,
    )
    stability_all = report_all["engines"]["whisper-small"]["stability"]
    assert stability_all["requests"] == 3
    assert stability_all["failures"] == 3
    assert stability_all["aborted_early"] is False


def test_run_evaluation_continues_after_isolated_failure(tmp_path: Path) -> None:
    items = [
        base_item(id="clip-1", transcript_zh_tw="你好", conditions={"domain": "food"}),
        base_item(
            id="clip-2",
            audio="audio/clip-2.wav",
            transcript_zh_tw="再見",
            conditions={"domain": "shopping"},
        ),
        base_item(
            id="clip-3",
            audio="audio/clip-3.wav",
            transcript_zh_tw="你好",
            conditions={"domain": "food"},
        ),
    ]
    audio_files = {f"audio/clip-{index}.wav": make_wav(0.5) for index in range(1, 4)}
    manifest = load_manifest(write_dataset(tmp_path, base_manifest(items=items), audio_files))
    error_response = (
        422,
        json.dumps({"error": {"code": "no_speech", "message": "No speech"}}).encode(),
    )
    transport = FakeTransport(
        standard_handler(
            error_response,
            audio_payload("whisper-small", "再建", duration_ms=500),
            audio_payload("whisper-small", "你好", duration_ms=500),
        )
    )
    report = run_evaluation(
        manifest, transport=transport, engine_ids=["whisper-small"], max_consecutive_failures=3
    )
    engine = report["engines"]["whisper-small"]
    assert transport.posted_engines == ["whisper-small"] * 3
    stability = engine["stability"]
    assert stability["requests"] == 3
    assert stability["successes"] == 2
    assert stability["failures"] == 1
    assert stability["success_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert stability["failure_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert stability["error_codes"] == {"no_speech": 1}
    assert stability["aborted_early"] is False
    accuracy = engine["accuracy"]
    assert accuracy["items"] == 2
    assert accuracy["reference_chars"] == 4
    assert accuracy["cer"] == 0.25
    assert accuracy["exact_match_rate"] == 0.5
    assert engine["latency"]["first_request"]["ok"] is False
    assert engine["latency"]["first_request"]["error_code"] == "no_speech"
    assert engine["latency"]["cold_first_request_wall_ms"] is None
    assert engine["latency"]["subsequent"]["wall_ms"]["n"] == 2
    assert engine["latency"]["all_successful"]["wall_ms"]["n"] == 2
    assert engine["conditions"]["domain"]["shopping"]["failures"] == 0
    assert engine["conditions"]["domain"]["shopping"]["items"] == 1
    assert engine["conditions"]["domain"]["shopping"]["cer"] == 0.5
    assert engine["conditions"]["domain"]["food"]["items"] == 1
    assert engine["conditions"]["domain"]["food"]["failures"] == 1
    assert engine["conditions"]["domain"]["food"]["cer"] == 0.0


def test_run_evaluation_records_timeout_and_engine_echo_mismatch(tmp_path: Path) -> None:
    items = [
        base_item(id="clip-1"),
        base_item(id="clip-2", audio="audio/clip-2.wav"),
    ]
    audio_files = {f"audio/clip-{index}.wav": make_wav(0.5) for index in range(1, 3)}
    manifest = load_manifest(write_dataset(tmp_path, base_manifest(items=items), audio_files))
    transport = FakeTransport(
        standard_handler(
            TransportError("timeout", "timed out"),
            audio_payload("tinyasr-zh", "你好", duration_ms=500),
        )
    )
    report = run_evaluation(manifest, transport=transport, engine_ids=["whisper-small"])
    engine = report["engines"]["whisper-small"]
    stability = engine["stability"]
    assert stability["requests"] == 2
    assert stability["successes"] == 1
    assert stability["failures"] == 1
    assert stability["error_codes"] == {"timeout": 1}
    assert stability["connection_or_timeout_failures"] == 1
    assert stability["engine_echo_mismatches"] == 1
    assert stability["engine_echo_missing"] == 0
    assert stability["aborted_early"] is False
    assert engine["accuracy"]["items"] == 1
    assert engine["accuracy"]["cer"] == 0.0


def test_run_evaluation_minimal_response_uses_manifest_duration(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    minimal = {"transcript_zh_tw": "你好", "translation_en": "hello"}
    transport = FakeTransport(standard_handler(minimal))
    report = run_evaluation(manifest, transport=transport, engine_ids=["whisper-small"])
    engine = report["engines"]["whisper-small"]
    assert engine["accuracy"]["cer"] == 0.0
    assert engine["accuracy"]["translation_chrf_items"] == 0
    first = engine["latency"]["first_request"]
    assert first["audio_duration_ms"] == 500.0
    assert first["server_total_ms"] is None
    assert first["server_asr_ms"] is None
    assert first["server_translation_ms"] is None
    assert first["server_rtf"] is None
    assert first["wall_ms"] >= 0.0
    assert first["wall_rtf"] >= 0.0
    assert engine["latency"]["all_successful"]["server_total_ms"] is None
    assert engine["stability"]["engine_echo_missing"] == 1
    assert engine["stability"]["engine_echo_mismatches"] == 0


def test_run_evaluation_loaded_before_run_skips_cold_sample(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    catalog = standard_catalog(whisper_overrides={"loaded": True})
    transport = FakeTransport(standard_handler(audio_payload("whisper-small", "你好"), catalog=catalog))
    report = run_evaluation(manifest, transport=transport, engine_ids=["whisper-small"])
    engine = report["engines"]["whisper-small"]
    assert engine["loaded_before_run"] is True
    assert engine["latency"]["loaded_before_run"] is True
    assert engine["latency"]["first_request"]["ok"] is True
    assert engine["latency"]["cold_first_request_wall_ms"] is None
    assert engine["latency"]["cold_first_request_server_asr_ms"] is None
    assert engine["latency"]["subsequent"]["wall_ms"] is None
    assert engine["latency"]["all_successful"]["wall_ms"]["n"] == 1


def test_run_evaluation_include_items_contains_numeric_details_only(tmp_path: Path) -> None:
    items = [
        base_item(
            id="clip-1",
            transcript_zh_tw="你好",
            translation_en="hello",
            conditions={"domain": "food"},
        ),
        base_item(
            id="clip-2",
            audio="audio/clip-2.wav",
            transcript_zh_tw="再見",
            conditions={"domain": "food"},
        ),
    ]
    audio_files = {f"audio/clip-{index}.wav": make_wav(0.5) for index in range(1, 3)}
    manifest = load_manifest(write_dataset(tmp_path, base_manifest(items=items), audio_files))
    error_response = (
        422,
        json.dumps({"error": {"code": "no_speech", "message": "No speech"}}).encode(),
    )
    transport = FakeTransport(
        standard_handler(
            audio_payload("whisper-small", "你好", "hello", duration_ms=500),
            error_response,
        )
    )
    report = run_evaluation(
        manifest, transport=transport, engine_ids=["whisper-small"], include_items=True
    )
    item_details = report["engines"]["whisper-small"]["items"]
    assert len(item_details) == 2
    first_detail, second_detail = item_details
    assert first_detail["id"] == "clip-1"
    assert first_detail["ok"] is True
    assert first_detail["cer"] == 0.0
    assert first_detail["wer"] == 0.0
    assert first_detail["exact_match"] is True
    assert first_detail["translation_chrf"] == 100.0
    assert first_detail["wall_ms"] >= 0.0
    assert first_detail["audio_duration_ms"] == 500.0
    assert second_detail == {"id": "clip-2", "ok": False, "error_code": "no_speech"}
    serialized = json.dumps(report, ensure_ascii=False)
    assert "audio/clip-1.wav" not in serialized
    assert "你好" not in serialized
    assert "hello" not in serialized


def test_run_evaluation_health_after_failure_is_reported(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    transport = FakeTransport(
        standard_handler(
            audio_payload("whisper-small", "你好"),
            health_after=TransportError("connection_error", "backend exited"),
        )
    )
    report = run_evaluation(manifest, transport=transport, engine_ids=["whisper-small"])
    assert report["backend"]["health_after"] == {
        "reachable": False,
        "error_code": "connection_error",
        "status": None,
        "models_ready": None,
    }
    assert report["engines"]["whisper-small"]["stability"]["successes"] == 1


def test_parse_proc_status_rss_kb_and_missing_lines() -> None:
    text = "Name:\tpython\nVmRSS:\t  12345 kB\nThreads:\t1\n"
    assert parse_proc_status_rss_kb(text) == 12345
    assert parse_proc_status_rss_kb("Name:\tpython\n") is None
    assert parse_proc_status_rss_kb("VmRSS:\tnot-a-number kB\n") is None


def test_peak_rss_sampler_tracks_maximum_with_fake_reader() -> None:
    readings = iter([1024 * 1024, 5 * 1024 * 1024, 2 * 1024 * 1024, None, 4 * 1024 * 1024])
    seen_pids: list[int] = []

    def reader(pid: int) -> int | None:
        seen_pids.append(pid)
        return next(readings)

    sampler = PeakRssSampler(4321, interval_s=0.01, reader=reader)
    for _ in range(5):
        sampler.sample_once()
    assert seen_pids == [4321] * 5
    assert sampler.peak_bytes() == 5 * 1024 * 1024
    assert sampler.stop() == 5.0

    constant = PeakRssSampler(99, interval_s=0.01, reader=lambda pid: 2 * 1024 * 1024)
    constant.start()
    assert constant.stop() == 2.0
    empty = PeakRssSampler(1, interval_s=0.01, reader=lambda pid: None)
    empty.start()
    assert empty.stop() is None


def test_read_process_rss_bytes_for_current_process() -> None:
    rss = read_process_rss_bytes(os.getpid())
    if sys.platform.startswith("linux") or sys.platform == "win32":
        assert isinstance(rss, int)
        assert rss > 0
    else:
        assert rss is None


def test_run_evaluation_with_rss_sampler_reports_peak(tmp_path: Path) -> None:
    manifest = load_manifest(write_dataset(tmp_path, base_manifest()))
    sampled_pids: list[int] = []

    def reader(pid: int) -> int:
        sampled_pids.append(pid)
        return 3 * 1024 * 1024

    sampler = PeakRssSampler(2468, interval_s=0.01, reader=reader)
    handler = standard_handler(audio_payload("whisper-small", "你好"))
    report = run_evaluation(
        manifest,
        transport=FakeTransport(handler),
        engine_ids=["whisper-small"],
        rss_sampler=sampler,
    )
    assert report["backend"]["peak_rss_mb"] == 3.0
    assert report["backend"]["peak_rss_note"] == (
        "Peak backend process RSS sampled every 100 ms via --rss-pid."
    )
    assert 2468 in sampled_pids


def test_render_markdown_contains_sections_and_no_transcripts(tmp_path: Path) -> None:
    manifest_data = base_manifest(
        items=[
            base_item(
                id="clip-1",
                transcript_zh_tw="你好",
                translation_en="hello",
                conditions={"domain": "food"},
            )
        ]
    )
    manifest = load_manifest(write_dataset(tmp_path, manifest_data))
    handler = standard_handler(audio_payload("whisper-small", "你好", "hello", duration_ms=500))
    report = run_evaluation(
        manifest, transport=FakeTransport(handler), engine_ids=["whisper-small"]
    )
    markdown = render_markdown(report)
    assert "# LinguaTW ASR Evaluation Report" in markdown
    assert "## Manifest coverage" in markdown
    assert "## Engine: `whisper-small`" in markdown
    assert "### Accuracy" in markdown
    assert "### Condition-wise accuracy" in markdown
    assert "### Latency and RTF" in markdown
    assert "### Stability" in markdown
    assert 'No engine is marked "recommended"' in markdown
    assert "Pooled CER" in markdown
    assert "0.00%" in markdown
    assert "100.00" in markdown
    assert "unit-test-manifest" in markdown
    assert "你好" not in markdown
    assert "hello" not in markdown
    assert "audio/clip" not in markdown
    assert str(tmp_path) not in markdown


def test_render_markdown_handles_minimal_report_and_skipped_engines() -> None:
    minimal = render_markdown({})
    assert "# LinguaTW ASR Evaluation Report" in minimal
    skipped_report = {
        "evaluated_engines": [],
        "engines": {},
        "skipped_engines": [{"id": "tinyasr-zh", "state": "not_installed"}],
    }
    skipped_markdown = render_markdown(skipped_report)
    assert "Skipped engines (not ready): `tinyasr-zh` (not_installed)" in skipped_markdown


def test_main_validate_only_and_manifest_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest_path = write_dataset(tmp_path, base_manifest())
    assert evaluate.main(["--manifest", str(manifest_path), "--validate-only"]) == 0
    captured = capsys.readouterr()
    assert "valid manifest: 1 clips, 0.50 s audio, 1 speakers, license=consented-local" in captured.out
    assert captured.err == ""

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"license": "CC0-1.0", "items": []}), encoding="utf-8")
    assert evaluate.main(["--manifest", str(bad_path), "--validate-only"]) == 1
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert "consent_confirmed" in captured.err


def test_main_requires_output_and_rejects_invalid_engines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest_path = write_dataset(tmp_path, base_manifest())
    with pytest.raises(SystemExit) as exit_error:
        evaluate.main(["--manifest", str(manifest_path)])
    assert exit_error.value.code == 2
    captured = capsys.readouterr()
    assert "--output is required" in captured.err

    output_path = tmp_path / "report.json"
    assert (
        evaluate.main(
            [
                "--manifest",
                str(manifest_path),
                "--output",
                str(output_path),
                "--engines",
                ",",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert "--engines" in captured.err
    assert not output_path.exists()


def test_main_writes_json_and_markdown_and_reports_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_path = write_dataset(tmp_path, base_manifest())
    handler = standard_handler(audio_payload("whisper-small", "你好", "hello", duration_ms=500))
    transport = FakeTransport(handler)
    monkeypatch.setattr(evaluate, "UrlLibTransport", lambda: transport)
    output_path = tmp_path / "nested" / "report.json"
    markdown_path = tmp_path / "nested" / "report.md"

    exit_code = evaluate.main(
        [
            "--manifest",
            str(manifest_path),
            "--output",
            str(output_path),
            "--markdown",
            str(markdown_path),
            "--engines",
            "whisper-small",
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert f"report: {output_path}" in captured.out
    assert "whisper-small: items=1 CER=0.00% WER=0.00% success=1/1" in captured.out
    assert output_path.exists()
    assert markdown_path.exists()
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["evaluated_engines"] == ["whisper-small"]
    assert payload["engines"]["whisper-small"]["accuracy"]["cer"] == 0.0
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# LinguaTW ASR Evaluation Report" in markdown
    assert "## Engine: `whisper-small`" in markdown
    assert transport.posted_engines == ["whisper-small"]


def test_main_backend_failure_returns_1_without_writing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_path = write_dataset(tmp_path, base_manifest())

    def failing_handler(method: str, url: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
        return json_response(
            {"error": {"code": "service_unavailable", "message": "backend down"}}, status=503
        )

    monkeypatch.setattr(evaluate, "UrlLibTransport", lambda: FakeTransport(failing_handler))
    output_path = tmp_path / "report.json"
    markdown_path = tmp_path / "report.md"
    exit_code = evaluate.main(
        [
            "--manifest",
            str(manifest_path),
            "--output",
            str(output_path),
            "--markdown",
            str(markdown_path),
        ]
    )
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "error: backend down" in captured.err
    assert not output_path.exists()
    assert not markdown_path.exists()
