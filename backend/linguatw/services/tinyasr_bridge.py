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
_PE_RELOC_DIRECTORY_INDEX = 5
_PE_BASED_HIGHLOW = 3
_PE_SECTION_MEM_EXECUTE = 0x2000_0000
_PE_PAGE_READWRITE = 0x04
_PE_MAX_TLS_RELOC_VALUE = 0xFFFF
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


def _read_u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def _read_u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def _windows_text_higlow_relocations_with_values(data: bytes) -> list[tuple[int, int]]:
    """Return ``(RVA, stored value)`` for 32-bit relocations in executable sections.

    Rust 1.101 enabled native TLS for ``*-windows-gnu``; its GNU-ld output can
    contain ``IMAGE_REL_BASED_HIGHLOW`` entries for TLS offsets inside code.
    Windows then adds the image-base delta to those displacements at load time,
    corrupting them and crashing on the first thread-local access. A healthy
    x86-64 Windows bridge has no such relocations in executable sections.
    """
    if len(data) < 0x40 or data[:2] != b"MZ":
        return []
    pe_offset = _read_u32(data, 0x3C)
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\0\0":
        return []
    coff = pe_offset + 4
    section_count = _read_u16(data, coff + 2)
    optional_size = _read_u16(data, coff + 16)
    optional = coff + 20
    if optional + optional_size > len(data) or optional_size < 2:
        return []
    magic = _read_u16(data, optional)
    if magic == 0x20B:
        data_dirs = optional + 112
    elif magic == 0x10B:
        data_dirs = optional + 96
    else:
        return []
    reloc_entry = data_dirs + _PE_RELOC_DIRECTORY_INDEX * 8
    if reloc_entry + 8 > optional + optional_size or reloc_entry + 8 > len(data):
        return []
    reloc_rva = _read_u32(data, reloc_entry)
    reloc_size = _read_u32(data, reloc_entry + 4)
    if not reloc_rva or reloc_size < 8:
        return []

    sections: list[tuple[int, int, int, int, int]] = []
    section_table = optional + optional_size
    for index in range(section_count):
        entry = section_table + index * 40
        if entry + 40 > len(data):
            return []
        virtual_size = _read_u32(data, entry + 8)
        virtual_address = _read_u32(data, entry + 12)
        raw_size = _read_u32(data, entry + 16)
        raw_pointer = _read_u32(data, entry + 20)
        characteristics = _read_u32(data, entry + 36)
        sections.append(
            (virtual_address, max(virtual_size, raw_size), raw_pointer, raw_size, characteristics)
        )

    def rva_to_offset(rva: int) -> int | None:
        for virtual_address, span, raw_pointer, raw_size, _chars in sections:
            if virtual_address <= rva < virtual_address + span:
                if rva - virtual_address >= raw_size:
                    return None
                offset = raw_pointer + (rva - virtual_address)
                return offset if offset < len(data) else None
        return None

    def is_executable(rva: int) -> bool:
        return any(
            virtual_address <= rva < virtual_address + span
            and bool(characteristics & _PE_SECTION_MEM_EXECUTE)
            for virtual_address, span, _raw_pointer, _raw_size, characteristics in sections
        )

    hits: list[tuple[int, int]] = []
    cursor = 0
    while cursor + 8 <= reloc_size:
        block_offset = rva_to_offset(reloc_rva + cursor)
        if block_offset is None or block_offset + 8 > len(data):
            break
        page_rva = _read_u32(data, block_offset)
        block_size = _read_u32(data, block_offset + 4)
        if block_size < 8 or cursor + block_size > reloc_size:
            break
        if block_offset + block_size > len(data):
            break
        for index in range((block_size - 8) // 2):
            entry = _read_u16(data, block_offset + 8 + index * 2)
            if entry >> 12 != _PE_BASED_HIGHLOW:
                continue
            rva = page_rva + (entry & 0x0FFF)
            if not is_executable(rva):
                continue
            target = rva_to_offset(rva)
            if target is None or target + 4 > len(data):
                continue
            hits.append((rva, _read_u32(data, target)))
        cursor += block_size
    return hits


def _windows_text_higlow_relocations(data: bytes) -> list[int]:
    return [rva for rva, _value in _windows_text_higlow_relocations_with_values(data)]


def _windows_image_base(data: bytes) -> int | None:
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    pe_offset = _read_u32(data, 0x3C)
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\0\0":
        return None
    coff = pe_offset + 4
    optional_size = _read_u16(data, coff + 16)
    optional = coff + 20
    if optional + optional_size > len(data) or optional_size < 32:
        return None
    magic = _read_u16(data, optional)
    if magic == 0x20B:
        return int.from_bytes(data[optional + 24 : optional + 32], "little")
    if magic == 0x10B:
        return _read_u32(data, optional + 28)
    return None


def _windows_bridge_repair_plan(data: bytes) -> tuple[int, list[int]] | None:
    relocations = _windows_text_higlow_relocations_with_values(data)
    if not relocations:
        return None
    if any(value > _PE_MAX_TLS_RELOC_VALUE for _rva, value in relocations):
        raise TinyAsrBridgeError(
            "TinyASR native bridge has unsupported executable relocations; "
            "rebuild it with Rust 1.100.1 (see backend/native/tinyasr-bridge/README.md)."
        )
    image_base = _windows_image_base(data)
    if not image_base:
        raise TinyAsrBridgeError(
            "TinyASR native bridge PE image base could not be read; "
            "rebuild it with Rust 1.100.1 (see backend/native/tinyasr-bridge/README.md)."
        )
    return image_base, [rva for rva, _value in relocations]


def _undo_highlow(value: int, delta: int) -> int:
    return (value - delta) & 0xFFFFFFFF


_windows_repaired_modules: set[int] = set()
_windows_repair_lock = threading.Lock()


def _repair_windows_bridge_relocations(
    library: ctypes.CDLL, image_base: int, relocations: list[int]
) -> None:
    """Undo the Windows loader's erroneous 32-bit ASLR delta on TLS offsets."""
    base = int(library._handle)
    delta = (base - image_base) & 0xFFFFFFFF
    with _windows_repair_lock:
        if base in _windows_repaired_modules:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        virtual_protect = kernel32.VirtualProtect
        virtual_protect.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        virtual_protect.restype = ctypes.c_int
        for rva in relocations:
            address = base + rva
            old_protect = ctypes.c_uint32()
            if not virtual_protect(
                address, 4, _PE_PAGE_READWRITE, ctypes.byref(old_protect)
            ):
                raise TinyAsrBridgeError(
                    "TinyASR native bridge relocations could not be repaired on Windows."
                )
            try:
                value = int.from_bytes(ctypes.string_at(address, 4), "little")
                fixed = _undo_highlow(value, delta)
                ctypes.memmove(address, fixed.to_bytes(4, "little"), 4)
            finally:
                restored = ctypes.c_uint32()
                if not virtual_protect(
                    address, 4, old_protect.value, ctypes.byref(restored)
                ):
                    raise TinyAsrBridgeError(
                        "TinyASR native bridge memory protection could not be restored."
                    )
        _windows_repaired_modules.add(base)


def _error_text(buffer: ctypes.Array[ctypes.c_char]) -> str:
    raw = bytes(buffer.value)
    text = raw.decode("utf-8", errors="replace").strip()
    return text or "unknown error"


class TinyAsrBridge:
    """Thin ``ctypes`` binding around the pinned C ABI bridge library."""

    def __init__(
        self, path: Path, *, windows_repair: tuple[int, list[int]] | None = None
    ) -> None:
        try:
            library = ctypes.CDLL(str(path))
        except OSError as exc:
            raise TinyAsrBridgeError("TinyASR native bridge could not be loaded.") from exc
        if windows_repair is not None:
            _repair_windows_bridge_relocations(
                library, windows_repair[0], windows_repair[1]
            )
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
    windows_repair = None
    if sys.platform == "win32":
        try:
            windows_repair = _windows_bridge_repair_plan(path.read_bytes())
        except OSError as exc:
            raise TinyAsrBridgeError("TinyASR native bridge could not be read.") from exc
    bridge = TinyAsrBridge(path, windows_repair=windows_repair)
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
