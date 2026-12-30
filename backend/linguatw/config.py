"""Runtime configuration for the LinguaTW local backend.

Every value can be supplied through ``LINGUATW_*`` environment variables (or a
``.env`` file loaded by the launcher). No paths, model IDs, or secrets are
hard-coded in request handlers.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

# Verified on Hugging Face during the Phase 0 audit (see docs/AUDIT.md).
DEFAULT_ASR_MODEL_ID = "openai/whisper-small"
DEFAULT_ASR_REVISION = "973afd24965f72e36ca33b3055d56a652f456b4d"
DEFAULT_TRANSLATION_MODEL_ID = "agentlans/zhtw-en"
DEFAULT_TRANSLATION_REVISION = "b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a"

# TinyASR is optional and uses explicit, pinned assets from the 2026-12-29 audit.
TINYASR_ENGINE_ID = "tinyasr-zh-traditional"
TINYASR_MODEL_ID = "TelegramMessenger/TinyASR"
TINYASR_MODEL_REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
TINYASR_LANGUAGE = "zh-Hant"
TINYASR_BEAM = 4
TINYASR_THREADS = 1
TINYASR_LICENSE_NOTICE = (
    "TinyASR engine and models: Apache-2.0; Silero VAD: MIT; "
    "trained primarily on YODAS v3 (CC BY 3.0; see the dataset card for per-source attribution)."
)


@dataclass(frozen=True)
class TinyAsrAsset:
    remote_name: str
    installed_name: str
    compressed_bytes: int
    sha256: str
    license: str


TINYASR_ASSETS: tuple[TinyAsrAsset, ...] = (
    TinyAsrAsset(
        remote_name="models/zh.tzf.gz",
        installed_name="zh.tzf",
        compressed_bytes=37_248_428,
        sha256="533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59",
        license="Apache-2.0",
    ),
    TinyAsrAsset(
        remote_name="models/silero_vad.onnx.gz",
        installed_name="silero_vad.onnx",
        compressed_bytes=1_936_861,
        sha256="4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
        license="MIT (Silero VAD)",
    ),
)


def tinyasr_asset_dir(cache_dir: Path) -> Path:
    """Directory holding uncompressed TinyASR assets for the pinned HF revision."""
    return Path(cache_dir) / "tinyasr" / TINYASR_MODEL_REVISION

# Vite dev server (5173) and `vite preview` of the production build (4173).
DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
)
TRUTHY = {"1", "true", "yes", "on"}


def _env(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _env(env, name)
    if raw is None:
        return default
    return raw.lower() in TRUTHY


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _env(env, name)
    if raw is None:
        return default
    return int(raw)


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = _env(env, name)
    if raw is None:
        return default
    return float(raw)


def _env_path(env: Mapping[str, str], name: str) -> Path | None:
    raw = _env(env, name)
    return Path(raw).expanduser() if raw is not None else None


def _env_origins(env: Mapping[str, str]) -> tuple[str, ...]:
    raw = _env(env, "LINGUATW_CORS_ORIGINS")
    if raw is None:
        return DEFAULT_CORS_ORIGINS
    origins = tuple(item.strip().rstrip("/") for item in raw.split(",") if item.strip())
    return origins or DEFAULT_CORS_ORIGINS


def _default_cache_dir(env: Mapping[str, str]) -> Path:
    explicit = _env(env, "LINGUATW_MODEL_CACHE_DIR")
    if explicit:
        return Path(explicit).expanduser()
    hf_home = _env(env, "HF_HOME")
    if hf_home:
        return Path(hf_home).expanduser()
    return Path.home() / ".cache" / "linguatw" / "models"


@dataclass(frozen=True)
class Settings:
    """Immutable settings snapshot for one backend process."""

    asr_model_id: str = DEFAULT_ASR_MODEL_ID
    asr_revision: str = DEFAULT_ASR_REVISION
    translation_model_id: str = DEFAULT_TRANSLATION_MODEL_ID
    translation_revision: str = DEFAULT_TRANSLATION_REVISION
    model_cache_dir: Path = field(default_factory=lambda: Path.home() / ".cache" / "linguatw" / "models")

    # "auto" picks CUDA when PyTorch reports it as available, otherwise CPU.
    device: str = "auto"

    # Serving is offline-only by default: weights must already be cached by
    # ``python -m linguatw.setup_models``. This keeps the request path free of
    # outbound network calls.
    allow_model_download: bool = False

    asr_language: str = "zh"  # Whisper has no zh-TW token; "zh" is the closest match.
    asr_task: str = "transcribe"
    asr_max_new_tokens: int = 224
    # Live mode may queue behind a warm transcription; fail fast instead of piling up.
    asr_lock_timeout_s: float = 5.0
    translation_max_new_tokens: int = 256
    traditional_conversion: bool = True

    # Optional TinyASR native bridge (built separately; never downloaded by serving).
    tinyasr_library_path: Path | None = None
    tinyasr_threads: int = TINYASR_THREADS
    tinyasr_beam: int = TINYASR_BEAM

    max_audio_bytes: int = 10 * 1024 * 1024
    max_audio_duration_s: float = 30.0
    min_audio_duration_s: float = 0.25
    target_sample_rate: int = 16000

    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from ``LINGUATW_*`` environment variables."""
        source: Mapping[str, str] = os.environ if env is None else env
        return cls(
            asr_model_id=_env(source, "LINGUATW_ASR_MODEL_ID") or DEFAULT_ASR_MODEL_ID,
            asr_revision=_env(source, "LINGUATW_ASR_REVISION") or DEFAULT_ASR_REVISION,
            translation_model_id=(
                _env(source, "LINGUATW_TRANSLATION_MODEL_ID") or DEFAULT_TRANSLATION_MODEL_ID
            ),
            translation_revision=(
                _env(source, "LINGUATW_TRANSLATION_REVISION") or DEFAULT_TRANSLATION_REVISION
            ),
            model_cache_dir=_default_cache_dir(source),
            device=(_env(source, "LINGUATW_DEVICE") or "auto").lower(),
            allow_model_download=_env_bool(source, "LINGUATW_ALLOW_MODEL_DOWNLOAD", False),
            asr_language=_env(source, "LINGUATW_ASR_LANGUAGE") or "zh",
            asr_task=_env(source, "LINGUATW_ASR_TASK") or "transcribe",
            asr_max_new_tokens=_env_int(source, "LINGUATW_ASR_MAX_NEW_TOKENS", 224),
            asr_lock_timeout_s=_env_float(source, "LINGUATW_ASR_LOCK_TIMEOUT_S", 5.0),
            translation_max_new_tokens=_env_int(source, "LINGUATW_TRANSLATION_MAX_NEW_TOKENS", 256),
            traditional_conversion=_env_bool(source, "LINGUATW_TRADITIONAL_CONVERSION", True),
            tinyasr_library_path=_env_path(source, "LINGUATW_TINYASR_LIBRARY"),
            tinyasr_threads=_env_int(source, "LINGUATW_TINYASR_THREADS", TINYASR_THREADS),
            tinyasr_beam=_env_int(source, "LINGUATW_TINYASR_BEAM", TINYASR_BEAM),
            max_audio_bytes=_env_int(source, "LINGUATW_MAX_AUDIO_BYTES", 10 * 1024 * 1024),
            max_audio_duration_s=_env_float(source, "LINGUATW_MAX_AUDIO_DURATION_S", 30.0),
            min_audio_duration_s=_env_float(source, "LINGUATW_MIN_AUDIO_DURATION_S", 0.25),
            target_sample_rate=_env_int(source, "LINGUATW_TARGET_SAMPLE_RATE", 16000),
            cors_origins=_env_origins(source),
            host=_env(source, "LINGUATW_HOST") or "127.0.0.1",
            port=_env_int(source, "LINGUATW_PORT", 8000),
        )

    def apply_offline_environment(self) -> None:
        """Point Hugging Face tooling at our cache and lock it offline.

        Must run before ``transformers``/``huggingface_hub`` are imported so
        that the serving process never reaches the network for weights.
        """
        os.environ["HF_HOME"] = str(self.model_cache_dir)
        if not self.allow_model_download:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
            os.environ["HF_DATASETS_OFFLINE"] = "1"


CACHE_FILES: dict[str, dict[str, tuple[str, ...]]] = {
    "asr": {
        "required": ("config.json", "preprocessor_config.json", "tokenizer_config.json"),
        "weights_any": ("model.safetensors", "pytorch_model.bin"),
    },
    "translation": {
        "required": (
            "config.json",
            "source.spm",
            "target.spm",
            "vocab.json",
            "tokenizer_config.json",
        ),
        "weights_any": ("model.safetensors", "pytorch_model.bin"),
    },
}
