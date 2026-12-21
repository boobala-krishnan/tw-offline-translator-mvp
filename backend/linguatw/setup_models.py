"""Explicit one-time model download for offline serving.

Usage (run inside ``backend/`` with the project venv active):

    python -m linguatw.setup_models

This is the only LinguaTW backend command that contacts the network. It fetches
the pinned ASR and translation model files into the local Hugging Face cache.
Normal serving (``python app.py``) never downloads weights.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from .config import CACHE_FILES, Settings

SETUP_PATTERNS: dict[str, tuple[str, ...]] = {
    "asr": (
        "config.json",
        "preprocessor_config.json",
        "tokenizer_config.json",
        "tokenizer.json",
        "vocab.json",
        "merges.txt",
        "added_tokens.json",
        "normalizer.json",
        "special_tokens_map.json",
        "generation_config.json",
        "model.safetensors",
    ),
    "translation": (
        "config.json",
        "generation_config.json",
        "source.spm",
        "target.spm",
        "vocab.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "model.safetensors",
    ),
}

MODEL_NOTES = {
    "asr": "openai/whisper-small (Apache-2.0) - multilingual ASR, ~967 MB weights",
    "translation": "agentlans/zhtw-en (CC-BY-4.0) - Marian zh-TW->en, ~310 MB weights",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download LinguaTW model weights for local offline serving.")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Override the model cache directory (defaults to LINGUATW_MODEL_CACHE_DIR or ~/.cache/linguatw/models).",
    )
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.cache_dir is not None:
        settings = replace(settings, model_cache_dir=args.cache_dir.expanduser())

    try:
        from huggingface_hub import snapshot_download
    except Exception:
        print(
            "huggingface_hub is not installed. Install the model runtime first:\n"
            "  pip install -r requirements-models.txt",
            file=sys.stderr,
        )
        return 1

    # Setup is allowed to use the network; serving is not.
    os.environ["HF_HOME"] = str(settings.model_cache_dir)
    for variable in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.pop(variable, None)

    hub_cache = str(settings.model_cache_dir / "hub")
    targets = (
        ("asr", settings.asr_model_id, settings.asr_revision),
        ("translation", settings.translation_model_id, settings.translation_revision),
    )

    print("LinguaTW model setup: this command downloads model weights from huggingface.co.")
    print(f"Cache directory: {settings.model_cache_dir}")
    for kind, model_id, revision in targets:
        patterns = list(dict.fromkeys((*CACHE_FILES[kind]["required"], *SETUP_PATTERNS[kind])))
        print(f"\n[{kind}] {MODEL_NOTES.get(kind, model_id)}")
        print(f"       repo={model_id} revision={revision}")
        try:
            snapshot_download(
                repo_id=model_id,
                revision=revision,
                allow_patterns=patterns,
                cache_dir=hub_cache,
            )
        except Exception as exc:
            print(f"[error] Download failed for {model_id}: {type(exc).__name__}", file=sys.stderr)
            print("        Check your network connection and retry the same command.", file=sys.stderr)
            return 1

    from .services.manager import is_model_installed

    failed = False
    for kind, model_id, revision in targets:
        installed = is_model_installed(kind, settings.model_cache_dir, model_id, revision)
        print(f"[{'ok' if installed else 'missing'}] {kind}: {model_id} @ {revision[:12]}")
        failed = failed or not installed

    if failed:
        print("Some model files are missing from the cache. Re-run the command.", file=sys.stderr)
        return 1
    print("\nModels installed. Start the backend with `python app.py`; serving runs without downloads.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
