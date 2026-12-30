"""Local model adapters.

These classes are intentionally small wrappers around Hugging Face
Transformers. Heavy imports happen inside ``load`` so the core API and its
unit tests run without PyTorch installed. Serving never downloads weights:
``local_files_only`` is true unless ``LINGUATW_ALLOW_MODEL_DOWNLOAD=1``.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any, Protocol

from ..config import Settings
from ..errors import AppError
from .asr import AsrEngine

__all__ = [
    "AsrEngine",
    "LoadableEngine",
    "LocalMarianTranslator",
    "LocalWhisperAsr",
    "TranslatorEngine",
    "WhisperAsrEngine",
]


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
