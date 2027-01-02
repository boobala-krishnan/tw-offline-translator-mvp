"""Phase 3 API tests: ASR discovery and explicit engine selection."""

from __future__ import annotations

import json
import urllib.request
from dataclasses import replace

import pytest
from conftest import FakeConverter, FakeTranslator, assert_error, make_wav, post_audio
from fastapi.testclient import TestClient

from linguatw.config import Settings
from linguatw.errors import AppError
from linguatw.main import create_app
from linguatw.services import manager as manager_module
from linguatw.services.asr import AsrEngineRegistry
from linguatw.services.manager import ModelManager, default_asr_registry


class FakeAsrEngine:
    def __init__(self, text: str, *, fail_load: bool = False) -> None:
        self.text = text
        self.fail_load = fail_load
        self.load_calls = 0
        self.calls: list[tuple[int, int]] = []

    def load(self) -> None:
        self.load_calls += 1
        if self.fail_load:
            raise RuntimeError("boom load path secret")

    def transcribe(self, samples, sample_rate) -> str:
        self.calls.append((len(samples), sample_rate))
        return self.text


def make_manager(
    monkeypatch,
    settings: Settings,
    *,
    engines: dict[str, FakeAsrEngine] | None = None,
    whisper_installed: bool = True,
    tiny_installed: bool = False,
    tiny_runtime: tuple[bool, str] = (True, "ok"),
    runtime: tuple[bool, str] = (True, "ok"),
    translation_installed: bool = True,
) -> tuple[ModelManager, dict[str, FakeAsrEngine], FakeTranslator, dict[str, int]]:
    monkeypatch.setattr(manager_module, "check_runtime", lambda: runtime)
    monkeypatch.setattr(manager_module, "resolve_device", lambda _requested: "cpu")

    def fake_installed(kind: str, _cache_dir, _model_id: str, _revision: str) -> bool:
        if kind == "translation":
            return translation_installed
        return whisper_installed

    monkeypatch.setattr(manager_module, "is_model_installed", fake_installed)
    monkeypatch.setattr(manager_module, "is_tinyasr_installed", lambda _cache: tiny_installed)
    monkeypatch.setattr(manager_module, "check_tinyasr_runtime", lambda _settings: tiny_runtime)

    fake_engines = engines or {
        "whisper-small": FakeAsrEngine("请问，捷运站怎么走？"),
        "tinyasr-zh-traditional": FakeAsrEngine("你好世界"),
    }
    factory_counts = {engine_id: 0 for engine_id in fake_engines}
    base = default_asr_registry(settings)
    descriptors = []
    for descriptor in base.all():

        def factory(_settings, _device, _id=descriptor.id):
            factory_counts[_id] += 1
            return fake_engines[_id]

        descriptors.append(replace(descriptor, factory=factory))
    registry = AsrEngineRegistry(descriptors, default_id=base.default_id)
    translator = FakeTranslator()
    manager = ModelManager(
        settings,
        asr_registry=registry,
        translator_factory=lambda _settings, _device: translator,
    )
    return manager, fake_engines, translator, factory_counts


def make_client(settings: Settings, manager: ModelManager) -> TestClient:
    return TestClient(
        create_app(settings=settings, manager=manager, converter=FakeConverter())
    )


def test_models_asr_lists_metadata_and_readiness_without_loading(
    settings: Settings, monkeypatch
) -> None:
    import huggingface_hub

    def fail_network(*_args, **_kwargs):
        raise AssertionError("network access is not allowed for model discovery")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fail_network)
    monkeypatch.setattr(urllib.request, "urlopen", fail_network)

    manager, engines, _translator, factory_counts = make_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=False, tiny_runtime=(True, "ok")
    )
    client = make_client(settings, manager)
    response = client.get("/models/asr")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["default"] == "whisper-small"
    assert [engine["id"] for engine in body["engines"]] == [
        "whisper-small",
        "tinyasr-zh-traditional",
    ]

    whisper, tiny = body["engines"]
    assert whisper["name"] == "Whisper Small"
    assert whisper["family"] == "Whisper"
    assert whisper["runtime"] == "PyTorch + Transformers"
    assert whisper["script"] == "Traditional Chinese (Taiwan) after normalization"
    assert whisper["offline"] is True
    assert whisper["download_bytes"] == 966_995_080
    assert "967 MB" in whisper["download_label"]
    assert "Not measured locally" in whisper["ram_note"]
    assert whisper["source"] == (
        "openai/whisper-small@973afd24965f72e36ca33b3055d56a652f456b4d"
    )
    assert whisper["license"] == "Apache-2.0"
    assert whisper["attribution"] == "OpenAI Whisper"
    assert whisper["installed"] is True
    assert whisper["dependencies_available"] is True
    assert whisper["loaded"] is False
    assert whisper["ready"] is True
    assert whisper["state"] == "ready"
    assert whisper["setup"] == "python -m linguatw.setup_models"

    assert tiny["name"] == "TinyASR Chinese (Traditional)"
    assert tiny["family"] == "TinyASR (Zipformer INT4)"
    assert tiny["runtime"] == "TinyASR native library (pinned C API)"
    assert "zh-Hant" in tiny["language"]
    assert tiny["script"] == "Traditional Chinese"
    assert tiny["offline"] is True
    assert tiny["download_bytes"] == 39_185_289
    assert "37.4 MiB" in tiny["download_label"]
    assert "Observed" in tiny["ram_note"]
    assert tiny["source"] == (
        "TelegramMessenger/TinyASR@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239 "
        "models/zh.tzf.gz + models/silero_vad.onnx.gz"
    )
    assert "Apache-2.0" in tiny["license"] and "MIT" in tiny["license"]
    assert "TinyASR" in tiny["attribution"]
    assert tiny["installed"] is False
    assert tiny["dependencies_available"] is True
    assert tiny["loaded"] is False
    assert tiny["ready"] is False
    assert tiny["state"] == "not_installed"
    assert tiny["setup"] == "python -m linguatw.setup_models --with-tinyasr"

    # Discovery never constructs or loads model engines and never leaks cache paths.
    assert all(count == 0 for count in factory_counts.values())
    assert all(engine.load_calls == 0 for engine in engines.values())
    serialized = json.dumps(body)
    assert str(settings.model_cache_dir) not in serialized
    assert "C:\\\\" not in serialized and "Users" not in serialized


def test_models_asr_reports_runtime_unavailable_and_health_stays_default(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, _translator, factory_counts = make_manager(
        monkeypatch,
        settings,
        whisper_installed=False,
        tiny_installed=True,
        tiny_runtime=(False, "runtime detail with C:\\secret\\path"),
    )
    client = make_client(settings, manager)

    body = client.get("/models/asr").json()
    whisper, tiny = body["engines"]
    assert whisper["state"] == "not_installed"
    assert whisper["installed"] is False
    assert tiny["state"] == "runtime_unavailable"
    assert tiny["installed"] is True
    assert tiny["dependencies_available"] is False
    assert tiny["ready"] is False
    assert "secret" not in json.dumps(body)

    health = client.get("/health")
    assert health.status_code == 200
    health_body = health.json()
    assert health_body["status"] == "degraded"
    assert health_body["models_ready"] is False
    assert health_body["models"]["asr"]["id"] == "openai/whisper-small"
    assert health_body["models"]["asr"]["state"] == "not_installed"
    assert "engines" not in health_body["models"]
    assert all(count == 0 for count in factory_counts.values())
    assert all(engine.load_calls == 0 for engine in engines.values())


@pytest.mark.parametrize(
    "form_data",
    [
        None,
        {"asr_model": ""},
        {"asr_model": "   "},
        {"asr_model": "whisper-small"},
        {"asr_model": " whisper-small "},
    ],
)
def test_audio_defaults_to_whisper_when_asr_model_is_omitted_blank_or_default(
    settings: Settings, monkeypatch, form_data: dict[str, str] | None
) -> None:
    manager, engines, translator, _factory_counts = make_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)

    response = post_audio(client, make_wav(1.0), form_data=form_data)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["asr_model"] == "openai/whisper-small"
    assert body["asr_engine"] == "whisper-small"
    assert body["asr_engine_name"] == "Whisper Small"
    assert body["asr_runtime"] == "PyTorch + Transformers"
    assert body["traditional_conversion"] == "opencc-s2twp"
    assert len(engines["whisper-small"].calls) == 1
    assert engines["tinyasr-zh-traditional"].calls == []
    assert translator.calls == ["請問，捷運站怎麼走？"]


def test_audio_selects_tinyasr_explicitly_and_reports_engine_metadata(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, translator, _factory_counts = make_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)

    response = post_audio(
        client,
        make_wav(1.0),
        form_data={"asr_model": " tinyasr-zh-traditional "},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["transcript_zh_tw"] == "你好世界"
    assert body["asr_model"] == "TelegramMessenger/TinyASR"
    assert body["asr_engine"] == "tinyasr-zh-traditional"
    assert body["asr_engine_name"] == "TinyASR Chinese (Traditional)"
    assert body["asr_runtime"] == "TinyASR native library (pinned C API)"
    assert body["translation_model"] == "agentlans/zhtw-en"
    assert engines["whisper-small"].calls == []
    assert len(engines["tinyasr-zh-traditional"].calls) == 1
    assert engines["tinyasr-zh-traditional"].load_calls == 1
    assert translator.calls == ["你好世界"]


@pytest.mark.parametrize(
    "submitted",
    [
        "does-not-exist",
        "Whisper-Small",
        "whisper_small",
        "../whisper-small",
        "x" * 65,
        "祕密模型",
    ],
)
def test_audio_unknown_asr_model_is_structured_422_without_echo(
    settings: Settings, monkeypatch, submitted: str
) -> None:
    manager, engines, translator, factory_counts = make_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)

    response = post_audio(client, make_wav(1.0), form_data={"asr_model": submitted})
    error = assert_error(response, status=422, code="unknown_asr_model")
    assert error["retryable"] is False
    assert submitted not in response.text
    assert all(count == 0 for count in factory_counts.values())
    assert all(engine.calls == [] for engine in engines.values())
    assert translator.calls == []


def test_audio_validates_asr_model_before_audio_content(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, translator, _factory_counts = make_manager(monkeypatch, settings)
    client = make_client(settings, manager)

    response = post_audio(
        client,
        b"not a wav file",
        form_data={"asr_model": "unknown-engine"},
    )
    assert_error(response, status=422, code="unknown_asr_model")
    assert all(engine.calls == [] for engine in engines.values())
    assert translator.calls == []


def test_audio_known_uninstalled_engine_is_503_without_fallback(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, translator, factory_counts = make_manager(
        monkeypatch,
        settings,
        whisper_installed=True,
        tiny_installed=False,
        tiny_runtime=(True, "ok"),
    )
    client = make_client(settings, manager)

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=503, code="model_not_installed")
    assert error["retryable"] is False
    assert "--with-tinyasr" in error["message"]
    assert engines["whisper-small"].calls == []
    assert engines["tinyasr-zh-traditional"].load_calls == 0
    assert all(count == 0 for count in factory_counts.values())
    assert translator.calls == []


def test_audio_known_unavailable_runtime_is_503_without_fallback(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, translator, factory_counts = make_manager(
        monkeypatch,
        settings,
        whisper_installed=True,
        tiny_installed=True,
        tiny_runtime=(False, "not built"),
    )
    client = make_client(settings, manager)

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=503, code="runtime_unavailable")
    assert error["retryable"] is False
    assert engines["whisper-small"].calls == []
    assert engines["tinyasr-zh-traditional"].load_calls == 0
    assert all(count == 0 for count in factory_counts.values())
    assert translator.calls == []


def test_audio_selected_engine_load_failure_is_503_without_fallback(
    settings: Settings, monkeypatch
) -> None:
    engines = {
        "whisper-small": FakeAsrEngine("请问，捷运站怎么走？"),
        "tinyasr-zh-traditional": FakeAsrEngine("你好世界", fail_load=True),
    }
    manager, _engines, translator, _factory_counts = make_manager(
        monkeypatch,
        settings,
        engines=engines,
        whisper_installed=True,
        tiny_installed=True,
    )
    client = make_client(settings, manager)

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=503, code="model_load_failed")
    assert error["retryable"] is False
    assert "secret" not in response.text
    assert engines["whisper-small"].calls == []
    assert engines["tinyasr-zh-traditional"].calls == []
    assert translator.calls == []

    # The caller can still explicitly choose Whisper; nothing switched automatically.
    explicit = post_audio(client, make_wav(1.0), form_data={"asr_model": "whisper-small"})
    assert explicit.status_code == 200, explicit.text
    assert explicit.json()["asr_engine"] == "whisper-small"
    assert len(engines["whisper-small"].calls) == 1


def test_audio_selected_engine_inference_failure_is_500_without_fallback(
    settings: Settings, monkeypatch
) -> None:
    class FailingAsr(FakeAsrEngine):
        def transcribe(self, samples, sample_rate) -> str:
            super().transcribe(samples, sample_rate)
            raise RuntimeError("secret inference failure")

    engines = {
        "whisper-small": FakeAsrEngine("请问，捷运站怎么走？"),
        "tinyasr-zh-traditional": FailingAsr("unused"),
    }
    manager, _engines, translator, _factory_counts = make_manager(
        monkeypatch, settings, engines=engines, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=500, code="inference_failed")
    assert error["retryable"] is True
    assert "secret" not in response.text
    assert engines["whisper-small"].calls == []
    assert translator.calls == []


def test_audio_selected_engine_empty_transcript_is_422_no_speech(
    settings: Settings, monkeypatch
) -> None:
    engines = {
        "whisper-small": FakeAsrEngine("请问，捷运站怎么走？"),
        "tinyasr-zh-traditional": FakeAsrEngine(" \n "),
    }
    manager, _engines, translator, _factory_counts = make_manager(
        monkeypatch, settings, engines=engines, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)

    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    error = assert_error(response, status=422, code="no_speech")
    assert error["retryable"] is True
    assert engines["whisper-small"].calls == []
    assert translator.calls == []


def test_models_asr_reports_loaded_selected_engine_and_no_load_on_read(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, _translator, factory_counts = make_manager(
        monkeypatch, settings, whisper_installed=True, tiny_installed=True
    )
    client = make_client(settings, manager)
    response = post_audio(
        client, make_wav(1.0), form_data={"asr_model": "tinyasr-zh-traditional"}
    )
    assert response.status_code == 200, response.text
    assert factory_counts["tinyasr-zh-traditional"] == 1
    loads_before = {key: engine.load_calls for key, engine in engines.items()}

    body = client.get("/models/asr").json()
    states = {engine["id"]: engine for engine in body["engines"]}
    assert states["whisper-small"]["loaded"] is False
    assert states["whisper-small"]["ready"] is True
    assert states["tinyasr-zh-traditional"]["loaded"] is True
    assert states["tinyasr-zh-traditional"]["ready"] is True
    assert {key: engine.load_calls for key, engine in engines.items()} == loads_before
    assert factory_counts["whisper-small"] == 0
    assert factory_counts["tinyasr-zh-traditional"] == 1


def test_translate_stays_independent_of_asr_availability(
    settings: Settings, monkeypatch
) -> None:
    manager, engines, translator, factory_counts = make_manager(
        monkeypatch,
        settings,
        whisper_installed=False,
        tiny_installed=False,
        translation_installed=True,
    )
    client = make_client(settings, manager)

    response = client.post("/translate", json={"text": "請問捷運站怎麼走？"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["translation_en"] == "Excuse me, how do I get to the MRT station?"
    assert translator.calls == ["請問捷運站怎麼走？"]
    assert all(count == 0 for count in factory_counts.values())
    assert all(engine.calls == [] for engine in engines.values())

    models = client.get("/models/asr").json()
    assert [engine["state"] for engine in models["engines"]] == [
        "not_installed",
        "not_installed",
    ]


def test_openapi_documents_asr_selection_and_discovery(
    settings: Settings, monkeypatch
) -> None:
    manager, _engines, _translator, _factory_counts = make_manager(monkeypatch, settings)
    client = make_client(settings, manager)
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/models/asr" in paths

    audio_path = paths["/audio"]["post"]
    form_ref = audio_path["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
    form_name = form_ref.rsplit("/", 1)[-1]
    form_schema = schema["components"]["schemas"][form_name]
    assert "asr_model" in form_schema["properties"]
    assert "asr_model" not in form_schema.get("required", [])
    form_description = form_schema["properties"]["asr_model"]["description"]
    assert "whisper-small" in form_description
    assert "tinyasr-zh-traditional" in form_description
    assert "never silently" in form_description
    assert "No cloud inference" in schema["info"]["description"]

    response_ref = audio_path["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    response_name = response_ref.rsplit("/", 1)[-1]
    response_props = schema["components"]["schemas"][response_name]["properties"]
    assert {"asr_model", "asr_engine", "asr_engine_name", "asr_runtime"} <= set(response_props)

    models_ref = paths["/models/asr"]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    models_name = models_ref.rsplit("/", 1)[-1]
    models_schema = schema["components"]["schemas"][models_name]
    assert {"default", "engines"} <= set(models_schema["properties"])
    engine_ref = models_schema["properties"]["engines"]["items"]["$ref"]
    engine_schema = schema["components"]["schemas"][engine_ref.rsplit("/", 1)[-1]]
    for field in ("license", "attribution", "source", "download_label"):
        assert engine_schema["properties"][field].get("description")


@pytest.mark.parametrize("submitted", ["../x", "Upper", "a" * 65, "with space"])
def test_registry_rejects_malformed_engine_ids(settings: Settings, submitted: str) -> None:
    registry = default_asr_registry(settings)
    with pytest.raises(AppError) as excinfo:
        registry.resolve(submitted)
    assert excinfo.value.code == "unknown_asr_model"
    assert excinfo.value.status_code == 422
    assert submitted not in excinfo.value.message
