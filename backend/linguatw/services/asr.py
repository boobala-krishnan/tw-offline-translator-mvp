"""ASR engine contract, descriptors, and registry.

Only engine metadata and lifecycle hooks live here. Heavy runtimes and model
files are owned by concrete adapters in ``engines`` and are loaded lazily.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from ..config import Settings
from ..errors import AppError

DEFAULT_ASR_ENGINE_ID = "whisper-small"


class AsrEngine(Protocol):
    """Minimal contract shared by local speech-recognition adapters."""

    def transcribe(self, samples: Sequence[float], sample_rate: int) -> str: ...


AsrEngineFactory = Callable[[Settings, str], AsrEngine]
AsrInstallCheck = Callable[[Settings], bool]
AsrRuntimeCheck = Callable[[], tuple[bool, str]]


@dataclass(frozen=True)
class AsrEngineDescriptor:
    """Registry entry for one selectable ASR engine.

    ``model_id`` and ``revision`` describe the underlying local model asset,
    while ``id`` is the stable user-facing engine identifier.
    """

    id: str
    model_id: str
    revision: str
    display_name: str
    factory: AsrEngineFactory
    installed: AsrInstallCheck
    runtime: AsrRuntimeCheck
    setup_command: str | None = None


class AsrEngineRegistry:
    """Ordered collection of enabled ASR engines with one explicit default."""

    def __init__(
        self,
        descriptors: Iterable[AsrEngineDescriptor],
        *,
        default_id: str = DEFAULT_ASR_ENGINE_ID,
    ) -> None:
        by_id: dict[str, AsrEngineDescriptor] = {}
        for descriptor in descriptors:
            if descriptor.id in by_id:
                raise ValueError(f"Duplicate ASR engine id: {descriptor.id}")
            by_id[descriptor.id] = descriptor
        if default_id not in by_id:
            raise ValueError(f"Default ASR engine is not registered: {default_id}")
        self._by_id = by_id
        self._default_id = default_id

    @property
    def default_id(self) -> str:
        return self._default_id

    @property
    def default(self) -> AsrEngineDescriptor:
        return self._by_id[self._default_id]

    def all(self) -> tuple[AsrEngineDescriptor, ...]:
        return tuple(self._by_id.values())

    def get(self, engine_id: str | None = None) -> AsrEngineDescriptor | None:
        key = (engine_id or "").strip() or self._default_id
        return self._by_id.get(key)

    def resolve(self, engine_id: str | None = None) -> AsrEngineDescriptor:
        descriptor = self.get(engine_id)
        if descriptor is None:
            # Never echo the submitted value; it is request input.
            raise AppError(
                "unknown_asr_model",
                "Unknown speech recognition model. Choose one of the locally supported engines.",
                422,
            )
        return descriptor
