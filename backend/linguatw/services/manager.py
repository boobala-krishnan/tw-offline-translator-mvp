"""Model installation checks and lazy, load-once model management."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import (
    CACHE_FILES,
    TINYASR_ASSETS,
    TINYASR_ENGINE_ID,
    TINYASR_LICENSE_NOTICE,
    TINYASR_MODEL_ID,
    TINYASR_MODEL_REVISION,
    Settings,
)
from ..errors import AppError
from ..schemas import AsrEngineInfo, AsrModelsResponse, DeviceStatus, ModelsStatus, ModelStatus
from ..tinyasr_assets import is_tinyasr_installed
from .asr import DEFAULT_ASR_ENGINE_ID, AsrEngineDescriptor, AsrEngineRegistry
from .engines import LocalMarianTranslator, TinyAsrEngine, WhisperAsrEngine
from .runtime import check_runtime, resolve_device
from .tinyasr_bridge import check_tinyasr_runtime

EngineFactory = Callable[[Settings, str], Any]

SETUP_COMMAND = "python -m linguatw.setup_models"


def is_model_installed(kind: str, cache_dir: Path, model_id: str, revision: str) -> bool:
    """Check the local Hugging Face cache only; never performs network access."""
    try:
        from huggingface_hub import try_to_load_from_cache
    except Exception:
        return False

    spec = CACHE_FILES[kind]
    hub_cache = str(Path(cache_dir) / "hub")

    def cached(filename: str) -> bool:
        try:
            result = try_to_load_from_cache(model_id, filename, revision=revision, cache_dir=hub_cache)
        except Exception:
            return False
        return isinstance(result, str) and bool(result)

    try:
        required_ok = all(cached(name) for name in spec["required"])
        weights_ok = any(cached(name) for name in spec["weights_any"])
    except Exception:
        return False
    return required_ok and weights_ok


def default_asr_registry(
    settings: Settings, *, asr_factory: EngineFactory | None = None
) -> AsrEngineRegistry:
    """Build the enabled ASR registry; Whisper remains the default engine."""
    whisper_factory: EngineFactory = asr_factory or (
        lambda s, device: WhisperAsrEngine(s, device)
    )
    return AsrEngineRegistry(
        [
            AsrEngineDescriptor(
                id=DEFAULT_ASR_ENGINE_ID,
                model_id=settings.asr_model_id,
                revision=settings.asr_revision,
                display_name="Whisper Small",
                factory=whisper_factory,
                # Lambdas resolve module globals at call time so existing tests and
                # future runtime probes can monkeypatch/replace these checks.
                installed=lambda s: is_model_installed(
                    "asr", s.model_cache_dir, s.asr_model_id, s.asr_revision
                ),
                runtime=lambda: check_runtime(),
                setup_command=SETUP_COMMAND,
                family="Whisper",
                runtime_label="PyTorch + Transformers",
                language="zh (Mandarin), converted to zh-TW with OpenCC s2twp",
                script="Traditional Chinese (Taiwan) after normalization",
                offline=True,
                download_bytes=966_995_080,
                download_label="~967 MB model weights (plus tokenizer/config files)",
                ram_note="Not measured locally; RAM depends on runtime and device.",
                source=f"{settings.asr_model_id}@{settings.asr_revision}",
                license="Apache-2.0",
                attribution="OpenAI Whisper",
            ),
            AsrEngineDescriptor(
                id=TINYASR_ENGINE_ID,
                model_id=TINYASR_MODEL_ID,
                revision=TINYASR_MODEL_REVISION,
                display_name="TinyASR Chinese (Traditional)",
                factory=lambda s, device: TinyAsrEngine(s, device),
                installed=lambda s: is_tinyasr_installed(s.model_cache_dir),
                runtime=lambda: check_tinyasr_runtime(settings),
                setup_command=f"{SETUP_COMMAND} --with-tinyasr",
                family="TinyASR (Zipformer INT4)",
                runtime_label="TinyASR native library (pinned C API)",
                language="zh-Hant (Mandarin; preliminary Taiwan Mandarin smoke only)",
                script="Traditional Chinese",
                offline=True,
                download_bytes=sum(asset.compressed_bytes for asset in TINYASR_ASSETS),
                download_label="~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)",
                ram_note=(
                    "Observed ~129 MB peak process RSS in a 10-clip Linux container smoke "
                    "(includes Python backend); upstream estimate ~120 MiB."
                ),
                source=(
                    f"{TINYASR_MODEL_ID}@{TINYASR_MODEL_REVISION} "
                    "models/zh.tzf.gz + models/silero_vad.onnx.gz"
                ),
                license=TINYASR_LICENSE_NOTICE,
                attribution=(
                    "TinyASR (dkaraush/tinyasr), TelegramMessenger/TinyASR, Silero VAD, YODAS v3"
                ),
            ),
        ],
        default_id=DEFAULT_ASR_ENGINE_ID,
    )


class ModelManager:
    """Own the local engines, load lazily, and keep one ASR active at a time."""

    def __init__(
        self,
        settings: Settings,
        *,
        asr_factory: EngineFactory | None = None,
        translator_factory: EngineFactory | None = None,
        asr_registry: AsrEngineRegistry | None = None,
    ) -> None:
        if asr_registry is not None and asr_factory is not None:
            raise ValueError("Pass either asr_registry or asr_factory, not both")
        self._settings = settings
        self._asr_registry = asr_registry or default_asr_registry(
            settings, asr_factory=asr_factory
        )
        self._translator_factory: EngineFactory = translator_factory or (
            lambda s, device: LocalMarianTranslator(s, device)
        )
        self._asr_lock = threading.Lock()
        self._translator_lock = threading.Lock()
        self._asr: Any = None
        self._asr_engine_id: str | None = None
        self._translator: Any = None
        self._installed_cache: dict[str, bool] = {}

    # -- status ---------------------------------------------------------
    def _is_translation_installed(self) -> bool:
        if self._installed_cache.get("translation"):
            return True
        settings = self._settings
        installed = is_model_installed(
            "translation",
            settings.model_cache_dir,
            settings.translation_model_id,
            settings.translation_revision,
        )
        if installed:
            self._installed_cache["translation"] = True
        return installed

    def _is_asr_installed(self, descriptor: AsrEngineDescriptor) -> bool:
        key = f"asr:{descriptor.id}"
        if self._installed_cache.get(key):
            return True
        installed = descriptor.installed(self._settings)
        if installed:
            self._installed_cache[key] = True
        return installed

    def _asr_status(self, descriptor: AsrEngineDescriptor) -> ModelStatus:
        installed = self._is_asr_installed(descriptor)
        dependencies_available, _reason = descriptor.runtime()
        loaded = self._asr is not None and self._asr_engine_id == descriptor.id
        if not dependencies_available:
            state = "runtime_unavailable"
        elif not installed:
            state = "not_installed"
        else:
            state = "ready"
        return ModelStatus(
            id=descriptor.model_id,
            revision=descriptor.revision,
            installed=installed,
            dependencies_available=dependencies_available,
            loaded=loaded,
            ready=state == "ready",
            state=state,
        )

    def asr_status(self, engine_id: str | None = None) -> ModelStatus:
        """Inspect cache/runtime readiness for one engine without loading it."""
        return self._asr_status(self._asr_registry.resolve(engine_id))

    def _translation_status(self) -> ModelStatus:
        settings = self._settings
        installed = self._is_translation_installed()
        dependencies_available, _reason = check_runtime()
        loaded = self._translator is not None
        if not dependencies_available:
            state = "runtime_unavailable"
        elif not installed:
            state = "not_installed"
        else:
            state = "ready"
        return ModelStatus(
            id=settings.translation_model_id,
            revision=settings.translation_revision,
            installed=installed,
            dependencies_available=dependencies_available,
            loaded=loaded,
            ready=state == "ready",
            state=state,
        )

    def models_status(self) -> ModelsStatus:
        # /health keeps reporting the default Whisper ASR model.
        return ModelsStatus(asr=self.asr_status(), translation=self._translation_status())

    def describe_asr(self, engine_id: str | None = None) -> AsrEngineDescriptor:
        """Resolve one registered engine without loading it."""
        return self._asr_registry.resolve(engine_id)

    def list_asr_models(self) -> AsrModelsResponse:
        """List all ASR engines with metadata and cache/runtime readiness only."""
        engines: list[AsrEngineInfo] = []
        for descriptor in self._asr_registry.all():
            status = self._asr_status(descriptor)
            engines.append(
                AsrEngineInfo(
                    id=descriptor.id,
                    name=descriptor.display_name,
                    family=descriptor.family,
                    runtime=descriptor.runtime_label,
                    language=descriptor.language,
                    script=descriptor.script,
                    offline=descriptor.offline,
                    download_bytes=descriptor.download_bytes,
                    download_label=descriptor.download_label,
                    ram_note=descriptor.ram_note,
                    source=descriptor.source,
                    license=descriptor.license,
                    attribution=descriptor.attribution,
                    installed=status.installed,
                    dependencies_available=status.dependencies_available,
                    loaded=status.loaded,
                    ready=status.ready,
                    state=status.state,
                    setup=descriptor.setup_command or SETUP_COMMAND,
                )
            )
        return AsrModelsResponse(default=self._asr_registry.default_id, engines=engines)

    def device_status(self) -> DeviceStatus:
        return DeviceStatus(
            requested=self._settings.device,
            resolved=resolve_device(self._settings.device),
        )

    # -- engines --------------------------------------------------------
    def get_asr(self, engine_id: str | None = None) -> Any:
        descriptor = self._asr_registry.resolve(engine_id)
        if self._asr is not None and self._asr_engine_id == descriptor.id:
            return self._asr
        with self._asr_lock:
            if self._asr is not None and self._asr_engine_id == descriptor.id:
                return self._asr
            self._require_asr_ready(descriptor)
            # Only one ASR engine is kept active. Drop the previous reference
            # before loading the replacement so both do not stay resident.
            self._asr = None
            self._asr_engine_id = None
            engine = descriptor.factory(
                self._settings, resolve_device(self._settings.device)
            )
            try:
                engine.load()
            except Exception as exc:
                raise AppError(
                    "model_load_failed",
                    "The speech recognition model could not be loaded. Check that the model files are complete and the runtime is healthy.",
                    503,
                ) from exc
            self._asr = engine
            self._asr_engine_id = descriptor.id
            return engine

    def get_translator(self) -> Any:
        if self._translator is not None:
            return self._translator
        with self._translator_lock:
            if self._translator is not None:
                return self._translator
            self._require_translation_ready()
            engine = self._translator_factory(
                self._settings, resolve_device(self._settings.device)
            )
            try:
                engine.load()
            except Exception as exc:
                raise AppError(
                    "model_load_failed",
                    "The translation model could not be loaded. Check that the model files are complete and the runtime is healthy.",
                    503,
                ) from exc
            self._translator = engine
            return engine

    def _require_asr_ready(self, descriptor: AsrEngineDescriptor) -> None:
        status = self._asr_status(descriptor)
        if status.state == "runtime_unavailable":
            raise AppError(
                "runtime_unavailable",
                "The local runtime required by this speech recognition model is not available on the backend host.",
                503,
            )
        if status.state == "not_installed":
            command = descriptor.setup_command or SETUP_COMMAND
            raise AppError(
                "model_not_installed",
                "The speech recognition model is not installed on the backend. "
                f"Run '{command}' in backend/ to download it once.",
                503,
            )

    def _require_translation_ready(self) -> None:
        status = self._translation_status()
        if status.state == "runtime_unavailable":
            raise AppError(
                "runtime_unavailable",
                "Local inference runtime is not available on the backend host. Install backend/requirements-models.txt and verify PyTorch loads.",
                503,
            )
        if status.state == "not_installed":
            raise AppError(
                "model_not_installed",
                f"The translation model is not installed on the backend. Run '{SETUP_COMMAND}' in backend/ to download it once.",
                503,
            )
