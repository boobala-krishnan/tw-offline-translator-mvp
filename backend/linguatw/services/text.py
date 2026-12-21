"""Traditional Chinese normalisation for Taiwan Mandarin output.

Whisper exposes a single Chinese language token (``zh``) and frequently emits
Simplified characters for Mandarin audio. The local OpenCC ``s2twp`` profile
converts Simplified text to Traditional Chinese with Taiwan phrase usage. It
also leaves already-Traditional text readable. When OpenCC is not installed
the raw transcript is returned and the API reports ``traditional_conversion:
"none"`` so the UI never claims a conversion that did not happen.
"""

from __future__ import annotations

from typing import Protocol

OPENCC_CONFIG = "s2twp"


class TraditionalConverter(Protocol):
    name: str

    def convert(self, text: str) -> str: ...


class IdentityConverter:
    name = "none"

    def convert(self, text: str) -> str:
        return text


class OpenCCTraditionalConverter:
    def __init__(self) -> None:
        import opencc

        self.name = f"opencc-{OPENCC_CONFIG}"
        self._converter = opencc.OpenCC(OPENCC_CONFIG)

    def convert(self, text: str) -> str:
        return str(self._converter.convert(text))


def build_converter(enabled: bool) -> TraditionalConverter:
    if not enabled:
        return IdentityConverter()
    try:
        return OpenCCTraditionalConverter()
    except Exception:
        # Optional dependency: degrade honestly instead of failing requests.
        return IdentityConverter()
