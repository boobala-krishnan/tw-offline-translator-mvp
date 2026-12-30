"""Loader for the optional, separately built TinyASR native bridge."""

from __future__ import annotations

import ctypes
import sys
import threading
from pathlib import Path

from ..config import Settings

BRIDGE_ABI_VERSION = 1
TINYASR_UPSTREAM_API_VERSION = 10

_ERROR_BUFFER_BYTES = 1024
_LIBRARY_NAMES = {
    "win32": "tinyasr_bridge.dll",
    "darwin": "libtinyasr_bridge.dylib",
}
_DEFAULT_LIBRARY_NAME = "libtinyasr_bridge.so"


class TinyAsrBridgeError(RuntimeError):
    """Safe-to-surface reason the TinyASR native bridge cannot be used."""


def _library_name() -> str:
    return _LIBRARY_NAMES.get(sys.platform, _DEFAULT_LIBRARY_NAME)


def default_bridge_library_path() -> Path:
    native_root = Path(__file__).resolve().parents[2] / "native" / "tinyasr-bridge"
    return native_root / "target" / "release" / _library_name()


def resolve_bridge_library_path(settings: Settings) -> Path:
    configured = settings.tinyasr_library_path
    if configured is None:
        return default_bridge_library_path()
    path = Path(configured).expanduser()
    if path.is_dir():
        return path / _library_name()
    return path


def _error_text(buffer: ctypes.Array[ctypes.c_char]) -> str:
    raw = bytes(buffer.value)
    text = raw.decode("utf-8", errors="replace").strip()
    return text or "unknown error"


class TinyAsrBridge:
    """Thin ``ctypes`` binding around the pinned C ABI bridge library."""

    def __init__(self, path: Path) -> None:
        try:
            library = ctypes.CDLL(str(path))
        except OSError as exc:
            raise TinyAsrBridgeError("TinyASR native bridge could not be loaded.") from exc
        try:
            library.ltw_tinyasr_bridge_abi_version.argtypes = []
            library.ltw_tinyasr_bridge_abi_version.restype = ctypes.c_uint32
            library.ltw_tinyasr_upstream_version.argtypes = []
            library.ltw_tinyasr_upstream_version.restype = ctypes.c_uint32
            library.ltw_tinyasr_load_file.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_size_t,
            ]
            library.ltw_tinyasr_load_file.restype = ctypes.c_void_p
            library.ltw_tinyasr_free.argtypes = [ctypes.c_void_p]
            library.ltw_tinyasr_free.restype = None
            library.ltw_tinyasr_transcribe.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.c_void_p,
                ctypes.c_size_t,
            ]
            library.ltw_tinyasr_transcribe.restype = ctypes.c_void_p
            library.ltw_tinyasr_free_string.argtypes = [ctypes.c_void_p]
            library.ltw_tinyasr_free_string.restype = None
        except AttributeError as exc:
            raise TinyAsrBridgeError(
                "TinyASR native bridge is missing required symbols."
            ) from exc

        abi_version = int(library.ltw_tinyasr_bridge_abi_version())
        if abi_version != BRIDGE_ABI_VERSION:
            raise TinyAsrBridgeError("TinyASR native bridge ABI version is not supported.")
        upstream_version = int(library.ltw_tinyasr_upstream_version())
        if upstream_version != TINYASR_UPSTREAM_API_VERSION:
            raise TinyAsrBridgeError("TinyASR upstream API version is not supported.")
        self._library = library

    def load_file(self, asr_path: Path, vad_path: Path, *, threads: int) -> int:
        error = ctypes.create_string_buffer(_ERROR_BUFFER_BYTES)
        handle = self._library.ltw_tinyasr_load_file(
            str(asr_path).encode("utf-8"),
            str(vad_path).encode("utf-8"),
            max(1, int(threads)),
            ctypes.cast(error, ctypes.c_void_p),
            len(error),
        )
        if not handle:
            raise TinyAsrBridgeError(f"TinyASR model load failed: {_error_text(error)}")
        return int(handle)

    def free_models(self, handle: int) -> None:
        if handle:
            self._library.ltw_tinyasr_free(ctypes.c_void_p(handle))

    def transcribe(
        self,
        handle: int,
        language: str,
        beam: int,
        pcm_address: int,
        sample_count: int,
    ) -> str:
        error = ctypes.create_string_buffer(_ERROR_BUFFER_BYTES)
        pcm_pointer = ctypes.c_void_p(pcm_address) if sample_count > 0 else None
        result = self._library.ltw_tinyasr_transcribe(
            ctypes.c_void_p(handle),
            language.encode("utf-8"),
            max(1, int(beam)),
            pcm_pointer,
            sample_count,
            ctypes.cast(error, ctypes.c_void_p),
            len(error),
        )
        if not result:
            raise TinyAsrBridgeError(f"TinyASR inference failed: {_error_text(error)}")
        try:
            raw = ctypes.string_at(result)
        finally:
            self._library.ltw_tinyasr_free_string(ctypes.c_void_p(result))
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TinyAsrBridgeError("TinyASR returned invalid UTF-8 text.") from exc


_bridge_cache: dict[tuple[str, int, int], TinyAsrBridge] = {}
_bridge_cache_lock = threading.Lock()


def clear_bridge_cache() -> None:
    with _bridge_cache_lock:
        _bridge_cache.clear()


def load_tinyasr_bridge(path: Path) -> TinyAsrBridge:
    try:
        stat = path.stat()
    except OSError as exc:
        raise TinyAsrBridgeError("TinyASR native bridge is not built for this host.") from exc
    if not stat.st_size:
        raise TinyAsrBridgeError("TinyASR native bridge is not built for this host.")
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _bridge_cache_lock:
        cached = _bridge_cache.get(key)
        if cached is not None:
            return cached
    bridge = TinyAsrBridge(path)
    with _bridge_cache_lock:
        _bridge_cache[key] = bridge
    return bridge


def check_tinyasr_runtime(settings: Settings) -> tuple[bool, str]:
    """Return ``(available, reason)`` without loading any model weights."""
    path = resolve_bridge_library_path(settings)
    if not path.is_file():
        return (
            False,
            "TinyASR native bridge is not built. See docs/TINYASR_INTEGRATION_PLAN.md.",
        )
    try:
        load_tinyasr_bridge(path)
    except TinyAsrBridgeError as exc:
        return False, str(exc)
    except Exception:
        return False, "TinyASR native bridge could not be loaded."
    return True, "ok"
