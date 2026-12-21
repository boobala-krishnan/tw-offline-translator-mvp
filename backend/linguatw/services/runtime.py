"""Local inference runtime checks (PyTorch / Transformers / SentencePiece)."""

from __future__ import annotations

import functools
import importlib

REQUIRED_RUNTIME_MODULES = ("torch", "transformers", "sentencepiece")


@functools.lru_cache(maxsize=1)
def check_runtime() -> tuple[bool, str]:
    """Return ``(available, reason)``; the import check runs once per process.

    Import failures are intentionally reduced to ``module:ExceptionType`` so
    no local paths or system details leak into health responses.
    """
    for module_name in REQUIRED_RUNTIME_MODULES:
        try:
            importlib.import_module(module_name)
        except Exception as exc:  # pragma: no cover - depends on host runtime
            return False, f"{module_name}:{type(exc).__name__}"
    return True, "ok"


@functools.lru_cache(maxsize=4)
def resolve_device(requested: str) -> str:
    """Resolve ``auto``/``cuda`` to a concrete device, falling back to CPU."""
    try:
        import torch
    except Exception:
        return "cpu"
    if requested in ("auto", "cuda") and torch.cuda.is_available():
        return "cuda"
    return "cpu"
