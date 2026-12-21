"""Model installation checks and lazy, load-once model management."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import CACHE_FILES, Settings
from ..errors import AppError
from ..schemas import DeviceStatus, ModelsStatus, ModelStatus
from .engines import LocalMarianTranslator, LocalWhisperAsr
from .runtime import check_runtime, resolve_device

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


class ModelManager:
    """Owns the two local engines and guarantees each is loaded at most once."""

    def __init__(
        self,
        settings: Settings,
        *,
        asr_factory: EngineFactory | None = None,
        translator_factory: EngineFactory | None = None,
    ) -> None:
        self._settings = settings
        self._asr_factory: EngineFactory = asr_factory or (
            lambda s, device: LocalWhisperAsr(s, device)
        )
        self._translator_factory: EngineFactory = translator_factory or (
            lambda s, device: LocalMarianTranslator(s, device)
        )
        self._asr_lock = threading.Lock()
        self._translator_lock = threading.Lock()
        self._asr: Any = None
        self._translator: Any = None
        self._installed_cache: dict[str, bool] = {}

    # -- status ---------------------------------------------------------
    def _model_id(self, kind: str) -> tuple[str, str]:
        if kind == "asr":
            return self._settings.asr_model_id, self._settings.asr_revision
        return self._settings.translation_model_id, self._settings.translation_revision

    def _is_installed(self, kind: str) -> bool:
        if self._installed_cache.get(kind):
            return True
        model_id, revision = self._model_id(kind)
        installed = is_model_installed(kind, self._settings.model_cache_dir, model_id, revision)
        if installed:
            self._installed_cache[kind] = True
        return installed

    def _status(self, kind: str) -> ModelStatus:
        model_id, revision = self._model_id(kind)
        installed = self._is_installed(kind)
        dependencies_available, _reason = check_runtime()
        loaded = (self._asr if kind == "asr" else self._translator) is not None
        if not dependencies_available:
            state = "runtime_unavailable"
        elif not installed:
            state = "not_installed"
        else:
            state = "ready"
        return ModelStatus(
            id=model_id,
            revision=revision,
            installed=installed,
            dependencies_available=dependencies_available,
            loaded=loaded,
            ready=state == "ready",
            state=state,
        )

    def models_status(self) -> ModelsStatus:
        return ModelsStatus(asr=self._status("asr"), translation=self._status("translation"))

    def device_status(self) -> DeviceStatus:
        return DeviceStatus(
            requested=self._settings.device,
            resolved=resolve_device(self._settings.device),
        )

    # -- engines --------------------------------------------------------
    def get_asr(self) -> Any:
        if self._asr is not None:
            return self._asr
        with self._asr_lock:
            if self._asr is not None:
                return self._asr
            self._require_ready("asr")
            engine = self._asr_factory(self._settings, resolve_device(self._settings.device))
            try:
                engine.load()
            except Exception as exc:
                raise AppError(
                    "model_load_failed",
                    "The speech recognition model could not be loaded. Check that the model files are complete and the runtime is healthy.",
                    503,
                ) from exc
            self._asr = engine
            return engine

    def get_translator(self) -> Any:
        if self._translator is not None:
            return self._translator
        with self._translator_lock:
            if self._translator is not None:
                return self._translator
            self._require_ready("translation")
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

    def _require_ready(self, kind: str) -> None:
        status = self._status(kind)
        if status.state == "runtime_unavailable":
            raise AppError(
                "runtime_unavailable",
                "Local inference runtime is not available on the backend host. Install backend/requirements-models.txt and verify PyTorch loads.",
                503,
            )
        if status.state == "not_installed":
            raise AppError(
                "model_not_installed",
                f"The {kind} model is not installed on the backend. Run '{SETUP_COMMAND}' in backend/ to download it once.",
                503,
            )
