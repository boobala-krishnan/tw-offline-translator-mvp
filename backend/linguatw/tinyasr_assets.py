"""Explicit, checksum-verified TinyASR asset installation and local cache checks.

Only ``python -m linguatw.setup_models --with-tinyasr`` invokes the installer.
Serving only checks local files and never performs network access.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import tempfile
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import (
    TINYASR_ASSETS,
    TINYASR_ENGINE_ID,
    TINYASR_LANGUAGE,
    TINYASR_LICENSE_NOTICE,
    TINYASR_MODEL_ID,
    TINYASR_MODEL_REVISION,
    TinyAsrAsset,
    tinyasr_asset_dir,
)

MANIFEST_SCHEMA = 1
MANIFEST_NAME = "manifest.json"
MAX_INSTALLED_ASSET_BYTES = 512 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
HTTP_TIMEOUT_SECONDS = 60
MAX_REDIRECTS = 10

# Initial URLs are pinned to huggingface.co. Hugging Face LFS downloads may
# redirect to its CDN domains (*.hf.co / *.huggingface.co); every hop must stay
# on HTTPS and one of these hosts.
ALLOWED_DOWNLOAD_HOSTS = frozenset({"huggingface.co"})
ALLOWED_DOWNLOAD_SUFFIXES = (".huggingface.co", ".hf.co")

Echo = Callable[[str], None]
UrlOpener = Callable[[str, float], Any]


def tinyasr_asset_url(asset: TinyAsrAsset) -> str:
    return (
        f"https://huggingface.co/{TINYASR_MODEL_ID}/resolve/"
        f"{TINYASR_MODEL_REVISION}/{asset.remote_name}"
    )


def tinyasr_asset_paths(cache_dir: Path) -> tuple[Path, Path]:
    """Return the local ``(recognizer, vad)`` paths for the pinned revision."""
    destination = tinyasr_asset_dir(cache_dir)
    paths = tuple(destination / asset.installed_name for asset in TINYASR_ASSETS)
    if len(paths) != 2:
        raise RuntimeError("TinyASR requires exactly the recognizer and VAD assets")
    return paths[0], paths[1]


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _read_manifest(cache_dir: Path) -> dict[str, Any] | None:
    manifest_path = tinyasr_asset_dir(cache_dir) / MANIFEST_NAME
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def is_tinyasr_installed(cache_dir: Path, *, deep: bool = False) -> bool:
    """True when the pinned TinyASR assets and manifest exist locally.

    ``deep=False`` uses file metadata only (cheap status checks); ``deep=True``
    hashes the decompressed files too (used before skipping a reinstall).
    """
    manifest = _read_manifest(cache_dir)
    if manifest is None:
        return False
    if manifest.get("schema") != MANIFEST_SCHEMA:
        return False
    if manifest.get("engine_id") != TINYASR_ENGINE_ID:
        return False
    if manifest.get("model_id") != TINYASR_MODEL_ID:
        return False
    if manifest.get("revision") != TINYASR_MODEL_REVISION:
        return False
    if manifest.get("language") != TINYASR_LANGUAGE:
        return False

    entries = manifest.get("assets")
    if not isinstance(entries, list) or len(entries) != len(TINYASR_ASSETS):
        return False
    by_name: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            return False
        name = entry.get("installed_name")
        if not isinstance(name, str):
            return False
        by_name[name] = entry

    destination = tinyasr_asset_dir(cache_dir)
    for asset in TINYASR_ASSETS:
        entry = by_name.get(asset.installed_name)
        if entry is None:
            return False
        if entry.get("remote_name") != asset.remote_name:
            return False
        if entry.get("compressed_bytes") != asset.compressed_bytes:
            return False
        if entry.get("compressed_sha256") != asset.sha256:
            return False
        installed_bytes = entry.get("installed_bytes")
        installed_sha256 = entry.get("installed_sha256")
        if not isinstance(installed_bytes, int) or isinstance(installed_bytes, bool):
            return False
        if installed_bytes <= 0:
            return False
        if not isinstance(installed_sha256, str) or len(installed_sha256) != 64:
            return False
        path = destination / asset.installed_name
        try:
            if not path.is_file() or path.stat().st_size != installed_bytes:
                return False
            if deep and _sha256_file(path) != installed_sha256:
                return False
        except OSError:
            return False
    return True


def _validate_download_url(url: str) -> None:
    """Allow only HTTPS downloads from Hugging Face or its CDN domains."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        raise ValueError("TinyASR assets must be downloaded over HTTPS")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS and not host.endswith(ALLOWED_DOWNLOAD_SUFFIXES):
        raise ValueError("TinyASR assets must come from huggingface.co or its CDN")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("TinyASR asset URL must not contain credentials")
    if parsed.port not in (None, 443):
        raise ValueError("TinyASR asset URL must use the default HTTPS port")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects that leave the pinned HTTPS Hugging Face hosts."""

    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_OPENER = urllib.request.build_opener(_SafeRedirectHandler())


def _urlopen(url: str, timeout: float) -> Any:
    _validate_download_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "LinguaTW-model-setup"})
    return _SAFE_OPENER.open(request, timeout=timeout)


def _download_verified(
    asset: TinyAsrAsset, destination: Path, echo: Echo, opener: UrlOpener
) -> None:
    url = tinyasr_asset_url(asset)
    _validate_download_url(url)
    echo(f"[download] {asset.remote_name} ({asset.compressed_bytes} bytes compressed)")
    hasher = hashlib.sha256()
    written = 0
    with opener(url, HTTP_TIMEOUT_SECONDS) as response, destination.open("wb") as out:
        while True:
            chunk = response.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            written += len(chunk)
            if written > asset.compressed_bytes:
                raise ValueError("downloaded asset is larger than the pinned size")
            hasher.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    if written != asset.compressed_bytes:
        raise ValueError("downloaded asset size does not match the pinned size")
    digest = hasher.hexdigest()
    if digest != asset.sha256:
        raise ValueError("downloaded asset SHA-256 does not match the pinned checksum")
    echo(f"[verify] {asset.remote_name} sha256={digest} ok")


def _decompress_verified(
    compressed: Path, installed_name: str, destination: Path, echo: Echo
) -> tuple[int, str]:
    hasher = hashlib.sha256()
    size = 0
    with gzip.open(compressed, "rb") as source, destination.open("wb") as out:
        while True:
            chunk = source.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_INSTALLED_ASSET_BYTES:
                raise ValueError("decompressed asset exceeds the safety limit")
            hasher.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    if size <= 0:
        raise ValueError("decompressed asset is empty")
    digest = hasher.hexdigest()
    echo(f"[decompress] {installed_name} ({size} bytes) ok")
    return size, digest


def install_tinyasr_assets(
    cache_dir: Path,
    *,
    echo: Echo = print,
    opener: UrlOpener | None = None,
) -> bool:
    """Download, verify, decompress, and atomically install the pinned assets.

    Returns ``True`` on success. Partial files are removed on failure; a valid
    existing installation is verified and skipped on repeated runs.
    """
    cache_dir = Path(cache_dir)
    destination = tinyasr_asset_dir(cache_dir)
    if is_tinyasr_installed(cache_dir, deep=True):
        echo("[skip] TinyASR Chinese (Traditional) assets are already installed and verified.")
        return True

    parent = destination.parent
    staging: Path | None = None
    open_url = opener or _urlopen
    try:
        parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=parent))
        entries: list[dict[str, Any]] = []
        for asset in TINYASR_ASSETS:
            compressed = staging / f"{asset.installed_name}.gz"
            _download_verified(asset, compressed, echo, open_url)
            installed = staging / asset.installed_name
            installed_bytes, installed_sha256 = _decompress_verified(
                compressed, asset.installed_name, installed, echo
            )
            compressed.unlink(missing_ok=True)
            entries.append(
                {
                    "remote_name": asset.remote_name,
                    "installed_name": asset.installed_name,
                    "url": tinyasr_asset_url(asset),
                    "compressed_bytes": asset.compressed_bytes,
                    "compressed_sha256": asset.sha256,
                    "installed_bytes": installed_bytes,
                    "installed_sha256": installed_sha256,
                    "license": asset.license,
                }
            )
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "engine_id": TINYASR_ENGINE_ID,
            "model_id": TINYASR_MODEL_ID,
            "revision": TINYASR_MODEL_REVISION,
            "language": TINYASR_LANGUAGE,
            "license_notice": TINYASR_LICENSE_NOTICE,
            "assets": entries,
        }
        manifest_path = staging / MANIFEST_NAME
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with manifest_path.open("r+b") as handle:
            os.fsync(handle.fileno())
        backup: Path | None = None
        if destination.exists() or destination.is_symlink():
            backup = parent / f".backup-{uuid.uuid4().hex}"
            os.replace(destination, backup)
        try:
            os.replace(staging, destination)
        except Exception:
            if backup is not None and backup.exists() and not destination.exists():
                try:
                    os.replace(backup, destination)
                except OSError:
                    pass
            raise
        staging = None
        if backup is not None:
            if backup.is_dir() and not backup.is_symlink():
                shutil.rmtree(backup, ignore_errors=True)
            else:
                backup.unlink(missing_ok=True)
        echo(f"[ok] TinyASR assets installed at {destination}")
        return True
    except Exception as exc:
        echo(f"[error] TinyASR asset installation failed: {type(exc).__name__}: {exc}")
        return False
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if not destination.exists():
            try:
                parent.rmdir()
            except OSError:
                pass
