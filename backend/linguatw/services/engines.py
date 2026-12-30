"""Local model adapters.

These classes are intentionally small wrappers around Hugging Face
Transformers. Heavy imports happen inside ``load`` so the core API and its
unit tests run without PyTorch installed. Serving never downloads weights:
``local_files_only`` is true unless ``LINGUATW_ALLOW_MODEL_DOWNLOAD=1``.
"""

from __future__ import annotations

import threading
from array import array
from collections.abc import Sequence
from typing import Any, Protocol

from ..config import TINYASR_LANGUAGE, Settings
from ..errors import AppError
from ..tinyasr_assets import is_tinyasr_installed, tinyasr_asset_paths
from .asr import AsrEngine
from .tinyasr_bridge import load_tinyasr_bridge, resolve_bridge_library_path

__all__ = [
    "AsrEngine",
    "LoadableEngine",
    "LocalMarianTranslator",
    "LocalWhisperAsr",
    "TinyAsrEngine",
    "TranslatorEngine",
    "WhisperAsrEngine",
]

TINYASR_SAMPLE_RATE = 16000


class TranslatorEngine(Protocol):
    def translate(self, text: str) -> str: ...


class LoadableEngine(Protocol):
    def load(self) -> None: ...


class WhisperAsrEngine:
    """Whisper speech recognition configured for Mandarin, transcribed as-is."""

    def __init__(self, settings: Settings, device: str) -> None:
        self._settings = settings
        self._device = device
        self._torch: Any = None
        self._processor: Any = None
        self._model: Any = None
        # Serialize generate() calls. The model is not guaranteed to be safe for
        # concurrent generation, and live mode can overlap with a single clip.
        self._lock = threading.Lock()

    def load(self) -> None:
        import torch
        from transformers import AutoProcessor, WhisperForConditionalGeneration

        settings = self._settings
        local_only = not settings.allow_model_download
        self._processor = AutoProcessor.from_pretrained(
            settings.asr_model_id,
            revision=settings.asr_revision,
            local_files_only=local_only,
        )
        self._model = WhisperForConditionalGeneration.from_pretrained(
            settings.asr_model_id,
            revision=settings.asr_revision,
            local_files_only=local_only,
        )
        self._model.to(self._device)
        self._model.eval()
        self._torch = torch

    def transcribe(self, samples: Sequence[float], sample_rate: int) -> str:
        if not self._lock.acquire(timeout=self._settings.asr_lock_timeout_s):
            raise AppError(
                "backend_busy",
                "The local speech recognizer is busy. Try again shortly.",
                503,
                retryable=True,
            )
        try:
            if self._model is None or self._processor is None or self._torch is None:
                raise RuntimeError("ASR model is not loaded")
            import numpy as np

            settings = self._settings
            audio = np.asarray(samples, dtype=np.float32)
            inputs = self._processor(audio, sampling_rate=sample_rate, return_tensors="pt")
            input_features = inputs.input_features.to(self._device)
            with self._torch.inference_mode():
                generated = self._model.generate(
                    input_features,
                    language=settings.asr_language,
                    task=settings.asr_task,
                    max_new_tokens=settings.asr_max_new_tokens,
                )
            text = self._processor.batch_decode(generated, skip_special_tokens=True)[0]
            return " ".join(str(text).split()).strip()
        finally:
            self._lock.release()


# Backward-compatible name used by existing callers and tests.
LocalWhisperAsr = WhisperAsrEngine


class TinyAsrEngine:
    """Optional TinyASR file-mode adapter backed by the pinned native bridge."""

    def __init__(self, settings: Settings, device: str) -> None:
        # The native engine is CPU-only; ``device`` keeps the shared factory shape.
        self._settings = settings
        self._device = device
        self._bridge: Any = None
        self._handle: int | None = None
        self._lock = threading.Lock()

    def load(self) -> None:
        settings = self._settings
        if self._handle is not None:
            self.unload()
        if not is_tinyasr_installed(settings.model_cache_dir):
            raise RuntimeError("TinyASR model files are not installed")
        bridge = load_tinyasr_bridge(resolve_bridge_library_path(settings))
        asr_path, vad_path = tinyasr_asset_paths(settings.model_cache_dir)
        handle = bridge.load_file(
            asr_path,
            vad_path,
            threads=settings.tinyasr_threads,
        )
        self._bridge = bridge
        self._handle = handle

    def transcribe(self, samples: Sequence[float], sample_rate: int) -> str:
        if not self._lock.acquire(timeout=self._settings.asr_lock_timeout_s):
            raise AppError(
                "backend_busy",
                "The local speech recognizer is busy. Try again shortly.",
                503,
                retryable=True,
            )
        try:
            if self._bridge is None or self._handle is None:
                raise RuntimeError("ASR model is not loaded")
            if sample_rate != TINYASR_SAMPLE_RATE:
                raise RuntimeError("TinyASR requires 16 kHz mono audio")
            pcm = array("f", samples)
            sample_count = len(pcm)
            address = pcm.buffer_info()[0] if sample_count else 0
            text = self._bridge.transcribe(
                self._handle,
                TINYASR_LANGUAGE,
                self._settings.tinyasr_beam,
                address,
                sample_count,
            )
            return " ".join(text.split()).strip()
        finally:
            self._lock.release()

    def unload(self) -> None:
        with self._lock:
            self._release_locked()

    def _release_locked(self) -> None:
        handle, self._handle = self._handle, None
        bridge, self._bridge = self._bridge, None
        if handle is not None and bridge is not None:
            try:
                bridge.free_models(handle)
            except Exception:
                pass

    def __del__(self) -> None:  # pragma: no cover - last-resort native cleanup
        try:
            self._release_locked()
        except Exception:
            pass


class LocalMarianTranslator:
    """Seq2seq translation with the configured Marian model (zh-TW -> en)."""

    def __init__(self, settings: Settings, device: str) -> None:
        self._settings = settings
        self._device = device
        self._torch: Any = None
        self._tokenizer: Any = None
        self._model: Any = None
        self._lock = threading.Lock()

    def load(self) -> None:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        settings = self._settings
        local_only = not settings.allow_model_download
        self._tokenizer = AutoTokenizer.from_pretrained(
            settings.translation_model_id,
            revision=settings.translation_revision,
            local_files_only=local_only,
        )
        self._model = AutoModelForSeq2SeqLM.from_pretrained(
            settings.translation_model_id,
            revision=settings.translation_revision,
            local_files_only=local_only,
        )
        self._model.to(self._device)
        self._model.eval()
        self._torch = torch

    def translate(self, text: str) -> str:
        if self._model is None or self._tokenizer is None or self._torch is None:
            raise RuntimeError("Translation model is not loaded")
        settings = self._settings
        encoded = self._tokenizer(
            [text],
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=512,
        )
        encoded = {key: value.to(self._device) for key, value in encoded.items()}
        beam_count = getattr(self._model.generation_config, "num_beams", None) or 4
        with self._torch.inference_mode():
            generated = self._model.generate(
                **encoded,
                max_new_tokens=settings.translation_max_new_tokens,
                num_beams=beam_count,
            )
        decoded = self._tokenizer.batch_decode(generated, skip_special_tokens=True)[0]
        return " ".join(str(decoded).split()).strip()
