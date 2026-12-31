"""Offline evaluation runner for LinguaTW ASR engines.

Reads a user-supplied JSON manifest describing local WAV clips and reference
transcripts, calls only the configured local LinguaTW backend (``/health``,
``/models/asr``, ``/audio``), and writes an aggregate JSON report (plus an
optional Markdown summary). It never downloads models or datasets, never
collects audio, and never includes transcripts or audio paths in the default
report. Protocol and metric definitions: ``docs/EVALUATION_PROTOCOL.md``.

Usage (from ``backend/`` with the project venv active)::

    python -m linguatw.evaluate --manifest eval/manifest.json --validate-only
    python -m linguatw.evaluate --manifest eval/manifest.json --output eval/report.json --markdown eval/report.md
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from . import __version__
from .evaluation_metrics import (
    ItemAccuracy,
    cer_tokens,
    chrf_score,
    round_metric,
    score_transcript,
    summarize_accuracy,
    summarize_values,
)
from .evaluation_report import render_markdown

DEFAULT_BACKEND_URL = "http://127.0.0.1:8000"
DEFAULT_ASR_ENGINE_ID = "whisper-small"
PROTOCOL_VERSION = "1.0"
DEFAULT_TIMEOUT_S = 180.0
PREFLIGHT_TIMEOUT_S = 20.0
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MIN_CLIP_SECONDS = 0.25
MAX_CLIP_SECONDS = 30.0
MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 96000
SUPPORTED_CHANNELS = (1, 2)
WAV_SAMPLE_WIDTH = 2

_ENGINE_REPORT_FIELDS = (
    "id",
    "name",
    "family",
    "runtime",
    "language",
    "script",
    "offline",
    "download_bytes",
    "download_label",
    "ram_note",
    "source",
    "license",
    "attribution",
    "installed",
    "dependencies_available",
    "loaded",
    "ready",
    "state",
    "setup",
)


class EvaluationError(RuntimeError):
    """User-facing configuration, manifest, or preflight error."""


class ManifestError(EvaluationError):
    """The dataset manifest is missing required fields or invalid."""


class BackendError(EvaluationError):
    """A backend request failed or returned an unusable response."""

    def __init__(self, code: str, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class TransportError(RuntimeError):
    """Lower-level connection or timeout failure before an HTTP response."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Transport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> tuple[int, bytes]: ...


@dataclass(frozen=True)
class ManifestItem:
    item_id: str
    audio_path: Path
    duration_s: float
    reference_zh: str
    reference_en: str | None
    speaker: str
    conditions: dict[str, str]


@dataclass(frozen=True)
class EvaluationManifest:
    path: Path
    license: str
    name: str | None
    items: tuple[ManifestItem, ...]

    @property
    def total_duration_s(self) -> float:
        return sum(item.duration_s for item in self.items)

    @property
    def speakers(self) -> tuple[str, ...]:
        return tuple(sorted({item.speaker for item in self.items}))


def _validate_wav_bytes(data: bytes, label: str) -> float:
    if not data:
        raise ManifestError(f"{label}: audio file is empty.")
    if len(data) > MAX_AUDIO_BYTES:
        raise ManifestError(
            f"{label}: audio file exceeds the {MAX_AUDIO_BYTES // (1024 * 1024)} MB product limit."
        )
    if data[:4] not in (b"RIFF", b"RIFX") or data[8:12] != b"WAVE":
        raise ManifestError(f"{label}: audio file is not a RIFF/WAVE file.")
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            channels = reader.getnchannels()
            sample_width = reader.getsampwidth()
            sample_rate = reader.getframerate()
            frame_count = reader.getnframes()
            compression = reader.getcomptype()
    except (wave.Error, EOFError, ValueError, RuntimeError) as exc:
        raise ManifestError(f"{label}: WAV file could not be decoded.") from exc
    if compression != "NONE":
        raise ManifestError(f"{label}: only uncompressed PCM WAV is supported.")
    if channels not in SUPPORTED_CHANNELS:
        raise ManifestError(f"{label}: only mono or stereo WAV is supported.")
    if sample_width != WAV_SAMPLE_WIDTH:
        raise ManifestError(f"{label}: only 16-bit PCM WAV is supported.")
    if not (MIN_SAMPLE_RATE <= sample_rate <= MAX_SAMPLE_RATE):
        raise ManifestError(
            f"{label}: WAV sample rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE} Hz."
        )
    if frame_count <= 0:
        raise ManifestError(f"{label}: WAV file contains no samples.")
    duration = frame_count / sample_rate
    if duration < MIN_CLIP_SECONDS or duration > MAX_CLIP_SECONDS:
        raise ManifestError(
            f"{label}: clip duration {duration:.3f} s is outside the product limits "
            f"({MIN_CLIP_SECONDS:g}-{MAX_CLIP_SECONDS:g} s)."
        )
    return duration


def _require_text(value: Any, label: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ManifestError(f"{label} must be a string.")
    stripped = value.strip()
    if not stripped and not allow_empty:
        raise ManifestError(f"{label} must be a non-empty string.")
    return value if allow_empty else stripped


def _load_manifest_item(entry: Any, index: int, base_dir: Path, seen_ids: set[str]) -> ManifestItem:
    label = f"items[{index}]"
    if not isinstance(entry, dict):
        raise ManifestError(f"{label} must be a JSON object.")
    item_id = _require_text(entry.get("id"), f"{label}.id")
    if item_id in seen_ids:
        raise ManifestError(f"{label}.id: duplicate item id {item_id!r}.")
    seen_ids.add(item_id)
    audio_value = _require_text(entry.get("audio"), f"{label}.audio")
    transcript = _require_text(entry.get("transcript_zh_tw"), f"{label}.transcript_zh_tw", allow_empty=True)
    translation_raw = entry.get("translation_en")
    translation = (
        None
        if translation_raw is None
        else _require_text(translation_raw, f"{label}.translation_en", allow_empty=True)
    )
    speaker = _require_text(entry.get("speaker"), f"{label}.speaker")
    conditions_raw = entry.get("conditions")
    if not isinstance(conditions_raw, dict) or not conditions_raw:
        raise ManifestError(f"{label}.conditions must be a non-empty object of axis -> value strings.")
    conditions: dict[str, str] = {}
    for axis, value in conditions_raw.items():
        axis_text = _require_text(axis, f"{label}.conditions key")
        if axis_text in conditions:
            raise ManifestError(f"{label}.conditions: duplicate axis {axis_text!r}.")
        value_text = _require_text(value, f"{label}.conditions[{axis_text!r}]")
        conditions[axis_text] = value_text

    audio_path = Path(audio_value)
    if not audio_path.is_absolute():
        audio_path = (base_dir / audio_path).resolve()
    try:
        audio_bytes = audio_path.read_bytes()
    except OSError as exc:
        raise ManifestError(f"{label}.audio: cannot read audio file {audio_value!r}.") from exc
    duration_s = _validate_wav_bytes(audio_bytes, f"{label}.audio")
    return ManifestItem(
        item_id=item_id,
        audio_path=audio_path,
        duration_s=duration_s,
        reference_zh=transcript,
        reference_en=translation,
        speaker=speaker,
        conditions=conditions,
    )


def load_manifest(path: Path) -> EvaluationManifest:
    """Load and validate a consent-confirmed evaluation manifest."""

    manifest_path = Path(path)
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError(f"Cannot read manifest file: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"Manifest is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ManifestError("Manifest root must be a JSON object.")
    if raw.get("consent_confirmed") is not True:
        raise ManifestError(
            "Manifest must set consent_confirmed to true; use only consented or appropriately "
            "licensed local audio (see docs/EVALUATION_PROTOCOL.md)."
        )
    license_name = _require_text(raw.get("license"), "license")
    version = raw.get("protocol_version", PROTOCOL_VERSION)
    if version != PROTOCOL_VERSION:
        raise ManifestError(
            f"Unsupported protocol_version {version!r}; expected {PROTOCOL_VERSION!r}."
        )
    name_raw = raw.get("name")
    name = None if name_raw is None else _require_text(name_raw, "name")
    items_raw = raw.get("items")
    if not isinstance(items_raw, list) or not items_raw:
        raise ManifestError("Manifest must contain a non-empty 'items' array.")
    seen_ids: set[str] = set()
    items = tuple(
        _load_manifest_item(entry, index, manifest_path.parent, seen_ids)
        for index, entry in enumerate(items_raw)
    )
    return EvaluationManifest(path=manifest_path, license=license_name, name=name, items=items)


class UrlLibTransport:
    """Standard-library HTTP transport that never uses system/network proxies."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, headers=dict(headers or {}), method=method)
        try:
            with self._opener.open(req, timeout=timeout_s) as response:
                return int(getattr(response, "status", 200)), response.read()
        except urllib.error.HTTPError as exc:
            try:
                return int(exc.code), exc.read()
            finally:
                exc.close()
        except (TimeoutError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
                raise TransportError("timeout", f"Request timed out after {timeout_s:g} s.") from exc
            raise TransportError("connection_error", f"Could not reach the local backend: {reason}") from exc
        except OSError as exc:
            raise TransportError("connection_error", f"Could not reach the local backend: {exc}") from exc


def encode_multipart_audio(
    wav_bytes: bytes,
    *,
    asr_model: str,
    filename: str,
    boundary: str | None = None,
) -> tuple[bytes, str]:
    """Build the multipart body for ``POST /audio`` with explicit ``asr_model``."""

    boundary_value = boundary or f"----linguatw-eval-{uuid.uuid4().hex}"
    safe_filename = filename.replace('"', "_").replace("\r", "_").replace("\n", "_")
    chunks: list[bytes] = [
        f"--{boundary_value}\r\n".encode(),
        b'Content-Disposition: form-data; name="asr_model"\r\n\r\n',
        asr_model.encode("utf-8"),
        b"\r\n",
        f"--{boundary_value}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{safe_filename}"\r\n'.encode(),
        b"Content-Type: audio/wav\r\n\r\n",
        wav_bytes,
        b"\r\n",
        f"--{boundary_value}--\r\n".encode(),
    ]
    return b"".join(chunks), f"multipart/form-data; boundary={boundary_value}"


def _parse_json_object(body: bytes, path: str) -> dict[str, Any]:
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackendError("invalid_response", f"Backend returned non-JSON content for {path}.") from exc
    if not isinstance(parsed, dict):
        raise BackendError("invalid_response", f"Backend returned a non-object JSON body for {path}.")
    return parsed


def _error_from_body(body: bytes, status: int) -> tuple[str, str]:
    fallback_code = f"http_{status}"
    fallback_message = f"Backend returned HTTP {status}."
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return fallback_code, fallback_message
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
        error = parsed["error"]
        code = error.get("code")
        message = error.get("message")
        if isinstance(code, str) and code.strip():
            code_text = code.strip()
            message_text = message if isinstance(message, str) and message else f"Backend returned HTTP {status} ({code_text})."
            return code_text, message_text
    return fallback_code, fallback_message


@dataclass(frozen=True)
class AudioCall:
    payload: dict[str, Any]
    wall_ms: float


class BackendClient:
    def __init__(
        self,
        base_url: str,
        *,
        transport: Transport | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._transport = transport or UrlLibTransport()
        self._timeout_s = timeout_s

    def _get_json(self, path: str) -> dict[str, Any]:
        try:
            status, body = self._transport.request(
                "GET", self.base_url + path, timeout_s=min(PREFLIGHT_TIMEOUT_S, self._timeout_s)
            )
        except TransportError as exc:
            raise BackendError(exc.code, str(exc)) from exc
        if status != 200:
            code, message = _error_from_body(body, status)
            raise BackendError(code, message, status=status)
        return _parse_json_object(body, path)

    def health(self) -> dict[str, Any]:
        return self._get_json("/health")

    def asr_models(self) -> dict[str, Any]:
        try:
            return self._get_json("/models/asr")
        except BackendError as exc:
            if exc.status == 404:
                raise BackendError(
                    "models_asr_unavailable",
                    "Backend does not expose GET /models/asr (HTTP 404); update the backend to "
                    "evaluate selectable ASR engines.",
                    status=404,
                ) from exc
            raise

    def analyze_audio(self, wav_bytes: bytes, *, asr_model: str, filename: str) -> AudioCall:
        body, content_type = encode_multipart_audio(wav_bytes, asr_model=asr_model, filename=filename)
        headers = {"Content-Type": content_type, "Accept": "application/json"}
        started = time.perf_counter()
        try:
            status, response_body = self._transport.request(
                "POST",
                self.base_url + "/audio",
                body=body,
                headers=headers,
                timeout_s=self._timeout_s,
            )
        except TransportError as exc:
            raise BackendError(exc.code, str(exc)) from exc
        wall_ms = (time.perf_counter() - started) * 1000.0
        if status != 200:
            code, message = _error_from_body(response_body, status)
            raise BackendError(code, message, status=status)
        payload = _parse_json_object(response_body, "/audio")
        if not isinstance(payload.get("transcript_zh_tw"), str) or not isinstance(
            payload.get("translation_en"), str
        ):
            raise BackendError(
                "invalid_response",
                "Backend /audio response is missing transcript_zh_tw or translation_en.",
            )
        return AudioCall(payload=payload, wall_ms=wall_ms)


def _catalog_engines(catalog: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    engines_raw = catalog.get("engines")
    if not isinstance(engines_raw, list):
        raise BackendError("invalid_models_asr", "Backend /models/asr response is missing the engines array.")
    result: dict[str, dict[str, Any]] = {}
    for entry in engines_raw:
        if not isinstance(entry, dict):
            raise BackendError("invalid_models_asr", "Backend /models/asr engine entries must be objects.")
        engine_id = entry.get("id")
        if not isinstance(engine_id, str) or not engine_id.strip():
            raise BackendError("invalid_models_asr", "Backend /models/asr returned an engine without an id.")
        if engine_id in result:
            raise BackendError(
                "invalid_models_asr",
                f"Backend /models/asr returned duplicate engine id {engine_id!r}.",
            )
        result[engine_id] = entry
    return result


def _resolve_engines(
    catalog: Mapping[str, Any],
    engine_ids: Sequence[str] | None,
    *,
    skip_unready: bool,
) -> tuple[list[str], list[dict[str, str]]]:
    engines = _catalog_engines(catalog)
    if engine_ids is None:
        selected = [engine_id for engine_id, entry in engines.items() if entry.get("ready") is True]
        skipped = [
            {
                "id": engine_id,
                "state": entry.get("state") if isinstance(entry.get("state"), str) else "not_ready",
            }
            for engine_id, entry in engines.items()
            if entry.get("ready") is not True
        ]
        if not selected:
            raise BackendError(
                "no_ready_engines",
                "No ASR engines are ready for evaluation; run the explicit setup command for an engine first.",
            )
        return selected, skipped

    requested: list[str] = []
    for raw in engine_ids:
        engine_id = raw.strip()
        if engine_id and engine_id not in requested:
            requested.append(engine_id)
    if not requested:
        raise EvaluationError("At least one ASR engine ID is required.")
    selected: list[str] = []
    skipped: list[dict[str, str]] = []
    for engine_id in requested:
        entry = engines.get(engine_id)
        if entry is None:
            available = ", ".join(engines) or "none"
            raise BackendError(
                "unknown_asr_engine",
                f"Engine {engine_id!r} is not listed by GET /models/asr (available: {available}).",
            )
        if entry.get("ready") is True:
            selected.append(engine_id)
            continue
        state = entry.get("state") if isinstance(entry.get("state"), str) else "not_ready"
        if not skip_unready:
            setup = entry.get("setup") if isinstance(entry.get("setup"), str) and entry.get("setup") else "see README"
            raise BackendError(
                "engine_not_ready",
                f"Engine {engine_id!r} is not ready (state={state}); install it explicitly first: {setup}",
            )
        skipped.append({"id": engine_id, "state": state})
    if not selected:
        raise BackendError("no_ready_engines", "No requested ASR engines are ready for evaluation.")
    return selected, skipped


def _translation_ready(health: Mapping[str, Any]) -> bool:
    models = health.get("models")
    if not isinstance(models, Mapping):
        return False
    translation = models.get("translation")
    return isinstance(translation, Mapping) and translation.get("ready") is True


def _health_summary(health: Mapping[str, Any]) -> dict[str, Any]:
    device = health.get("device")
    device_summary: dict[str, Any] | None = None
    if isinstance(device, Mapping):
        device_summary = {
            key: device.get(key) for key in ("requested", "resolved") if isinstance(device.get(key), str)
        }
    return {
        "status": health.get("status") if isinstance(health.get("status"), str) else None,
        "models_ready": health.get("models_ready") if isinstance(health.get("models_ready"), bool) else None,
        "setup_required": health.get("setup_required") if isinstance(health.get("setup_required"), bool) else None,
        "device": device_summary,
    }


def _health_after(client: BackendClient) -> dict[str, Any]:
    try:
        health = client.health()
    except BackendError as exc:
        return {"reachable": False, "error_code": exc.code, "status": None, "models_ready": None}
    return {"reachable": True, **_health_summary(health)}


def _engine_metadata(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {key: entry.get(key) for key in _ENGINE_REPORT_FIELDS if key in entry}


def _manifest_axis_values(manifest: EvaluationManifest) -> dict[str, list[str]]:
    axes: dict[str, set[str]] = {}
    for item in manifest.items:
        for axis, value in item.conditions.items():
            axes.setdefault(axis, set()).add(value)
    return {axis: sorted(values) for axis, values in axes.items()}


def _manifest_summary(manifest: EvaluationManifest) -> dict[str, Any]:
    condition_counts: dict[str, Counter[str]] = {}
    for item in manifest.items:
        for axis, value in item.conditions.items():
            condition_counts.setdefault(axis, Counter())[value] += 1
    conditions = {
        axis: {value: condition_counts[axis][value] for value in sorted(condition_counts[axis])}
        for axis in sorted(condition_counts)
    }
    return {
        "file": manifest.path.name,
        "name": manifest.name,
        "license": manifest.license,
        "consent_confirmed": True,
        "protocol_version": PROTOCOL_VERSION,
        "items": len(manifest.items),
        "total_audio_s": round(manifest.total_duration_s, 3),
        "speakers": len(manifest.speakers),
        "reference_translations": sum(1 for item in manifest.items if item.reference_en is not None),
        "empty_reference_items": sum(1 for item in manifest.items if not cer_tokens(item.reference_zh)),
        "conditions": conditions,
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not (0.0 <= number < float("inf")):
        return None
    return number


def _timing_fields(payload: Mapping[str, Any]) -> dict[str, float | None]:
    timing = payload.get("timing_ms")
    if not isinstance(timing, Mapping):
        return {"total": None, "asr": None, "translation": None}
    return {
        "total": _number(timing.get("total")),
        "asr": _number(timing.get("asr")),
        "translation": _number(timing.get("translation")),
    }


def _response_duration_ms(payload: Mapping[str, Any], fallback_s: float) -> float:
    value = _number(payload.get("audio_duration_ms"))
    if value is not None and value > 0:
        return value
    return fallback_s * 1000.0


@dataclass(frozen=True)
class SuccessRecord:
    item: ManifestItem
    accuracy: ItemAccuracy
    chrf: float | None
    wall_ms: float
    duration_ms: float
    server_total_ms: float | None
    server_asr_ms: float | None
    server_translation_ms: float | None
    engine_echo: str | None


@dataclass(frozen=True)
class FailureRecord:
    item_id: str
    conditions: Mapping[str, str]
    code: str


def _condition_breakdown(
    axis_values: Mapping[str, Sequence[str]],
    successes: Sequence[SuccessRecord],
    failures: Sequence[FailureRecord],
) -> dict[str, dict[str, Any]]:
    breakdown: dict[str, dict[str, Any]] = {}
    for axis in sorted(axis_values):
        buckets: dict[str, Any] = {}
        for value in sorted(axis_values[axis]):
            bucket_successes = [record for record in successes if record.item.conditions.get(axis) == value]
            bucket_failures = [record for record in failures if record.conditions.get(axis) == value]
            chrf_values = [record.chrf for record in bucket_successes if record.chrf is not None]
            summary = summarize_accuracy([record.accuracy for record in bucket_successes], chrf_values)
            summary["failures"] = len(bucket_failures)
            buckets[value] = summary
        breakdown[axis] = buckets
    return breakdown


def _latency_stats(records: Sequence[SuccessRecord]) -> dict[str, Any]:
    return {
        "wall_ms": summarize_values([record.wall_ms for record in records], 2),
        "server_total_ms": summarize_values(
            [record.server_total_ms for record in records if record.server_total_ms is not None], 2
        ),
        "server_asr_ms": summarize_values(
            [record.server_asr_ms for record in records if record.server_asr_ms is not None], 2
        ),
        "server_translation_ms": summarize_values(
            [record.server_translation_ms for record in records if record.server_translation_ms is not None], 2
        ),
        "wall_rtf": summarize_values(
            [record.wall_ms / record.duration_ms for record in records if record.duration_ms > 0], 4
        ),
        "server_rtf": summarize_values(
            [
                record.server_total_ms / record.duration_ms
                for record in records
                if record.server_total_ms is not None and record.duration_ms > 0
            ],
            4,
        ),
    }


def _first_success_summary(record: SuccessRecord) -> dict[str, Any]:
    return {
        "ok": True,
        "wall_ms": round(record.wall_ms, 2),
        "wall_rtf": round_metric(record.wall_ms / record.duration_ms) if record.duration_ms > 0 else None,
        "audio_duration_ms": round(record.duration_ms, 2),
        "server_total_ms": round_metric(record.server_total_ms, 2),
        "server_asr_ms": round_metric(record.server_asr_ms, 2),
        "server_translation_ms": round_metric(record.server_translation_ms, 2),
        "server_rtf": (
            round_metric(record.server_total_ms / record.duration_ms)
            if record.server_total_ms is not None and record.duration_ms > 0
            else None
        ),
        "error_code": None,
    }


def _first_failure_summary(failure: FailureRecord) -> dict[str, Any]:
    return {
        "ok": False,
        "wall_ms": None,
        "wall_rtf": None,
        "audio_duration_ms": None,
        "server_total_ms": None,
        "server_asr_ms": None,
        "server_translation_ms": None,
        "server_rtf": None,
        "error_code": failure.code,
    }


def _evaluate_engine(
    engine_id: str,
    engine_entry: Mapping[str, Any],
    manifest: EvaluationManifest,
    client: BackendClient,
    *,
    include_items: bool,
    max_consecutive_failures: int,
) -> dict[str, Any]:
    loaded_before = engine_entry.get("loaded") is True
    successes: list[SuccessRecord] = []
    failures: list[FailureRecord] = []
    item_details: list[dict[str, Any]] = []
    first_request: dict[str, Any] | None = None
    first_attempted = False
    first_succeeded = False
    consecutive_failures = 0
    processed = 0
    for item in manifest.items:
        processed += 1
        is_first_attempt = not first_attempted
        first_attempted = True
        failure_code: str | None = None
        call: AudioCall | None = None
        try:
            wav_bytes = item.audio_path.read_bytes()
        except OSError:
            failure_code = "audio_read_error"
        else:
            try:
                call = client.analyze_audio(
                    wav_bytes, asr_model=engine_id, filename=f"{item.item_id}.wav"
                )
            except BackendError as exc:
                failure_code = exc.code
        if call is None:
            failure = FailureRecord(
                item_id=item.item_id,
                conditions=dict(item.conditions),
                code=failure_code or "unknown_error",
            )
            failures.append(failure)
            consecutive_failures += 1
            if is_first_attempt:
                first_request = _first_failure_summary(failure)
            if include_items:
                item_details.append({"id": item.item_id, "ok": False, "error_code": failure.code})
            if max_consecutive_failures > 0 and consecutive_failures >= max_consecutive_failures:
                break
            continue
        consecutive_failures = 0
        payload = call.payload
        accuracy = score_transcript(item.reference_zh, payload["transcript_zh_tw"])
        chrf = (
            chrf_score(item.reference_en, payload["translation_en"])
            if item.reference_en is not None
            else None
        )
        duration_ms = _response_duration_ms(payload, item.duration_s)
        timings = _timing_fields(payload)
        echo_raw = payload.get("asr_engine")
        engine_echo = echo_raw if isinstance(echo_raw, str) and echo_raw else None
        record = SuccessRecord(
            item=item,
            accuracy=accuracy,
            chrf=chrf,
            wall_ms=call.wall_ms,
            duration_ms=duration_ms,
            server_total_ms=timings["total"],
            server_asr_ms=timings["asr"],
            server_translation_ms=timings["translation"],
            engine_echo=engine_echo,
        )
        successes.append(record)
        if is_first_attempt:
            first_succeeded = True
            first_request = _first_success_summary(record)
        if include_items:
            item_details.append(
                {
                    "id": item.item_id,
                    "ok": True,
                    "cer": round_metric(accuracy.cer),
                    "wer": round_metric(accuracy.wer),
                    "exact_match": accuracy.exact_match,
                    "translation_chrf": round_metric(chrf) if chrf is not None else None,
                    "wall_ms": round(call.wall_ms, 2),
                    "audio_duration_ms": round(duration_ms, 2),
                }
            )
    warm_successes = successes[1:] if first_succeeded else successes
    chrf_values = [record.chrf for record in successes if record.chrf is not None]
    echo_mismatches = sum(
        1 for record in successes if record.engine_echo is not None and record.engine_echo != engine_id
    )
    echo_missing = sum(1 for record in successes if record.engine_echo is None)
    error_counts = Counter(failure.code for failure in failures)
    cold_wall: float | None = None
    cold_asr: float | None = None
    if not loaded_before and first_request is not None and first_request["ok"]:
        cold_wall = first_request["wall_ms"]
        cold_asr = first_request["server_asr_ms"]
    engine_report: dict[str, Any] = {
        "metadata": _engine_metadata(engine_entry),
        "loaded_before_run": loaded_before,
        "accuracy": summarize_accuracy([record.accuracy for record in successes], chrf_values),
        "conditions": _condition_breakdown(_manifest_axis_values(manifest), successes, failures),
        "latency": {
            "loaded_before_run": loaded_before,
            "first_request": first_request,
            "cold_first_request_wall_ms": cold_wall,
            "cold_first_request_server_asr_ms": cold_asr,
            "subsequent": _latency_stats(warm_successes),
            "all_successful": _latency_stats(successes),
        },
        "stability": {
            "requests": processed,
            "successes": len(successes),
            "failures": len(failures),
            "success_rate": round_metric(len(successes) / processed) if processed else None,
            "failure_rate": round_metric(len(failures) / processed) if processed else None,
            "error_codes": dict(sorted(error_counts.items())),
            "connection_or_timeout_failures": sum(
                1 for failure in failures if failure.code in ("connection_error", "timeout")
            ),
            "engine_echo_mismatches": echo_mismatches,
            "engine_echo_missing": echo_missing,
            "aborted_early": processed < len(manifest.items),
        },
    }
    if include_items:
        engine_report["items"] = item_details
    return engine_report


def parse_proc_status_rss_kb(text: str) -> int | None:
    """Parse ``VmRSS`` (KiB) from Linux ``/proc/<pid>/status`` text."""

    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
    return None


def _read_windows_rss_bytes(pid: int) -> int | None:
    try:
        import ctypes
        from ctypes import wintypes
    except (ImportError, ValueError):
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    except OSError:
        return None

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    try:
        open_process = kernel32.OpenProcess
        open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_process.restype = wintypes.HANDLE
        get_info = kernel32.K32GetProcessMemoryInfo
        get_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        get_info.restype = wintypes.BOOL
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL
        handle = open_process(0x0400 | 0x0010, False, pid)
        if not handle:
            return None
        try:
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            if not get_info(handle, ctypes.byref(counters), counters.cb):
                return None
            return int(counters.WorkingSetSize)
        finally:
            close_handle(handle)
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return None


def read_process_rss_bytes(pid: int) -> int | None:
    """Return current process RSS bytes on Linux/Windows, or ``None`` if unavailable."""

    if pid <= 0:
        return None
    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/status", encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            return None
        rss_kb = parse_proc_status_rss_kb(text)
        return rss_kb * 1024 if rss_kb is not None else None
    if sys.platform == "win32":
        return _read_windows_rss_bytes(pid)
    return None


class PeakRssSampler:
    """Polls a backend PID in a daemon thread and remembers its peak RSS."""

    def __init__(
        self,
        pid: int,
        *,
        interval_s: float = 0.1,
        reader: Callable[[int], int | None] | None = None,
    ) -> None:
        self._pid = pid
        self._interval_s = interval_s
        self._reader = reader or read_process_rss_bytes
        self._peak_bytes: int | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def sample_once(self) -> int | None:
        value = self._reader(self._pid)
        if value is None or value < 0:
            return None
        with self._lock:
            if self._peak_bytes is None or value > self._peak_bytes:
                self._peak_bytes = value
        return value

    def peak_bytes(self) -> int | None:
        with self._lock:
            return self._peak_bytes

    def _run(self) -> None:
        while not self._stop.is_set():
            self.sample_once()
            self._stop.wait(self._interval_s)

    def start(self) -> None:
        self.sample_once()
        self._thread = threading.Thread(
            target=self._run, name="linguatw-rss-sampler", daemon=True
        )
        self._thread.start()

    def stop(self) -> float | None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self._interval_s * 5))
            self._thread = None
        peak = self.peak_bytes()
        return round(peak / (1024 * 1024), 2) if peak is not None else None


def run_evaluation(
    manifest: EvaluationManifest,
    *,
    backend_url: str = DEFAULT_BACKEND_URL,
    engine_ids: Sequence[str] | None = None,
    skip_unready: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    transport: Transport | None = None,
    rss_sampler: PeakRssSampler | None = None,
    include_items: bool = False,
    max_consecutive_failures: int = 3,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Run the configured engines against a local backend and return a report dict."""

    if timeout_s <= 0:
        raise EvaluationError("timeout must be greater than zero.")
    if max_consecutive_failures < 0:
        raise EvaluationError("max_consecutive_failures must be >= 0 (0 disables early abort).")
    client = BackendClient(backend_url, transport=transport, timeout_s=timeout_s)
    health_before = client.health()
    if not _translation_ready(health_before):
        raise BackendError(
            "translation_not_ready",
            "Backend /health reports the translation model is not ready; /audio cannot be "
            "evaluated until the backend is ready.",
        )
    catalog = client.asr_models()
    catalog_engines = _catalog_engines(catalog)
    selected_ids, skipped = _resolve_engines(
        catalog, engine_ids, skip_unready=skip_unready
    )
    peak_rss_mb: float | None = None
    if rss_sampler is not None:
        rss_sampler.start()
    engines_report: dict[str, Any] = {}
    try:
        for engine_id in selected_ids:
            engines_report[engine_id] = _evaluate_engine(
                engine_id,
                catalog_engines[engine_id],
                manifest,
                client,
                include_items=include_items,
                max_consecutive_failures=max_consecutive_failures,
            )
    finally:
        if rss_sampler is not None:
            peak_rss_mb = rss_sampler.stop()
    health_after = _health_after(client)
    generated = (generated_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z")
    return {
        "protocol_version": PROTOCOL_VERSION,
        "generated_at": generated,
        "runner": {"name": "linguatw.evaluate", "version": __version__},
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "manifest": _manifest_summary(manifest),
        "backend": {
            "base_url": client.base_url,
            "health_before": _health_summary(health_before),
            "health_after": health_after,
            "peak_rss_mb": peak_rss_mb,
            "peak_rss_note": (
                "Peak backend process RSS sampled every 100 ms via --rss-pid."
                if rss_sampler is not None
                else None
            ),
        },
        "catalog": {
            "default": catalog.get("default") if isinstance(catalog.get("default"), str) else None,
            "engines": [_engine_metadata(entry) for entry in catalog_engines.values()],
        },
        "evaluated_engines": selected_ids,
        "skipped_engines": skipped,
        "engines": engines_report,
        "recommendation": "none",
        "notes": [
            "No engine is marked recommended by this report; see docs/EVALUATION_PROTOCOL.md for release gates.",
            "CER/WER are proportions (0..1); chrF is 0..100; RTF = latency seconds / audio duration seconds.",
            "Compressed download_bytes from /models/asr is model download size, not installed app size or peak RAM.",
            "Per-item transcripts and audio paths are never included in the report.",
        ],
    }


def _parse_engine_ids(value: str | None) -> list[str] | None:
    if value is None:
        return None
    ids: list[str] = []
    for part in value.split(","):
        engine_id = part.strip()
        if not engine_id:
            raise EvaluationError(
                "--engines must be a comma-separated list of engine IDs without empty entries."
            )
        if engine_id not in ids:
            ids.append(engine_id)
    if not ids:
        raise EvaluationError("--engines must contain at least one engine ID.")
    return ids


def _validation_line(manifest: EvaluationManifest) -> str:
    return (
        f"valid manifest: {len(manifest.items)} clips, {manifest.total_duration_s:.2f} s audio, "
        f"{len(manifest.speakers)} speakers, license={manifest.license}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m linguatw.evaluate",
        description=(
            "Run an offline LinguaTW ASR evaluation against a local backend using a consented "
            "manifest of local WAV clips and references."
        ),
    )
    parser.add_argument("--manifest", type=Path, required=True, help="Path to the evaluation manifest JSON.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write the JSON report here (required unless --validate-only is used).",
    )
    parser.add_argument("--markdown", type=Path, default=None, help="Optionally write a Markdown summary here.")
    parser.add_argument(
        "--backend-url",
        default=DEFAULT_BACKEND_URL,
        help=f"Local backend base URL (default: {DEFAULT_BACKEND_URL}).",
    )
    parser.add_argument(
        "--engines",
        default=None,
        help=(
            "Comma-separated ASR engine IDs to evaluate (default: all ready engines reported by "
            "GET /models/asr)."
        ),
    )
    parser.add_argument(
        "--skip-unready",
        action="store_true",
        help="Skip explicitly requested engines that are not ready instead of failing.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"Per-request /audio timeout in seconds (default: {DEFAULT_TIMEOUT_S:g}).",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate the manifest and exit without contacting the backend.",
    )
    parser.add_argument(
        "--include-items",
        action="store_true",
        help="Include per-item IDs and numeric scores in the report (never transcripts or paths).",
    )
    parser.add_argument(
        "--rss-pid",
        type=int,
        default=None,
        help="Sample peak RSS for this backend PID (Linux /proc or Windows process counters).",
    )
    parser.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=3,
        help="Stop an engine early after this many consecutive request failures; 0 disables early stop (default: 3).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
    except EvaluationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.validate_only:
        print(_validation_line(manifest))
        return 0
    if args.output is None:
        parser.error("--output is required unless --validate-only is used")
    try:
        engine_ids = _parse_engine_ids(args.engines)
        sampler = PeakRssSampler(args.rss_pid) if args.rss_pid is not None else None
        report = run_evaluation(
            manifest,
            backend_url=args.backend_url,
            engine_ids=engine_ids,
            skip_unready=args.skip_unready,
            timeout_s=args.timeout,
            transport=UrlLibTransport(),
            rss_sampler=sampler,
            include_items=args.include_items,
            max_consecutive_failures=args.max_consecutive_failures,
        )
    except EvaluationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if args.markdown is not None:
            args.markdown.parent.mkdir(parents=True, exist_ok=True)
            args.markdown.write_text(render_markdown(report), encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot write report: {exc}", file=sys.stderr)
        return 1
    print(f"report: {args.output}")
    for engine_id in report["evaluated_engines"]:
        engine = report["engines"][engine_id]
        accuracy = engine["accuracy"]
        stability = engine["stability"]
        cer = "n/a" if accuracy["cer"] is None else f"{accuracy['cer'] * 100:.2f}%"
        wer = "n/a" if accuracy["wer"] is None else f"{accuracy['wer'] * 100:.2f}%"
        print(
            f"{engine_id}: items={accuracy['items']} CER={cer} WER={wer} "
            f"success={stability['successes']}/{stability['requests']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

