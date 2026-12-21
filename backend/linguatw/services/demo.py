"""Deterministic phrasebook used by the clearly-labelled demo mode.

Demo responses never touch the microphone, audio decoding, or any model.
The same phrases are mirrored in ``web/src/demo/phrasebook.ts`` so the web UI
can run its demo mode with the backend switched off.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoPhrase:
    transcript_zh_tw: str
    translation_en: str


DEMO_PHRASES: tuple[DemoPhrase, ...] = (
    DemoPhrase("請問，捷運站怎麼走？", "Excuse me, how do I get to the MRT station?"),
    DemoPhrase("我要一杯冰美式，謝謝。", "I'd like an iced Americano, please."),
    DemoPhrase("這個多少錢？", "How much is this?"),
    DemoPhrase("可以幫我叫計程車嗎？", "Could you call a taxi for me?"),
    DemoPhrase("不好意思，我聽不太懂。", "Sorry, I don't quite understand."),
    DemoPhrase("請問附近有好吃的牛肉麵嗎？", "Excuse me, is there a good beef noodle place nearby?"),
    DemoPhrase("廁所在哪裡？", "Where is the restroom?"),
    DemoPhrase("謝謝你的幫忙。", "Thank you for your help."),
)

DEMO_NOTE = "Demo phrasebook only. No microphone audio was captured and no model was used."


def demo_phrase(index: int) -> tuple[DemoPhrase, int]:
    """Return the phrase at ``index`` (wrapping around) and its resolved index."""
    resolved = index % len(DEMO_PHRASES)
    return DEMO_PHRASES[resolved], resolved
