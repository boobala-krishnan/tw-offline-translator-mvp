# ADR 0003 — Explicit Traditional Chinese (Taiwan) normalisation after ASR

- Status: Accepted
- Date: 2026-12-20

## Context

Whisper exposes a single Chinese language token (`zh`) and no `zh-TW` token. During verification its
transcripts for Taiwan Mandarin speech frequently contained Simplified characters or Mainland wording
choices, while the product promises Traditional Chinese (`zh-TW`) paired with English. The translation
model `agentlans/zhtw-en` is a MarianMT fine-tune intended for Traditional Chinese input.

## Decision

1. Run Whisper with `language="zh"` and `task="transcribe"` (both configurable via `LINGUATW_ASR_LANGUAGE`
   and `LINGUATW_ASR_TASK`). Do not claim a `zh-TW` Whisper token exists.
2. After ASR and before translation, convert the raw transcript with local OpenCC using the `s2twp`
   configuration (Simplified → Traditional with Taiwan phrase usage). OpenCC runs fully offline.
3. Degrade honestly if the optional OpenCC integration cannot be imported or initialised: return the raw
   model transcript and report `"traditional_conversion": "none"` in the API response. The UI only shows
   "converted to Traditional Chinese (OpenCC)" when the response says `opencc-s2twp`.
4. `POST /translate` accepts text directly and does not run ASR or conversion; its contract expects
   Traditional Chinese input.
5. After conversion, whitespace-only / no-letter-or-digit transcripts are rejected as `422 no_speech`.

## Consequences

- Whisper's output is normalised deterministically; OpenCC 1.4.2 is pinned in `requirements-models.txt`.
- This is orthographic/phrase normalisation, not accent adaptation or Taiwan-specific vocabulary tuning.
  It cannot fix mis-recognised homophones (e.g. `廣十` → `廣石`, `兩天一夜` → `兩瓶一頁` seen in smoke
  evaluation).
- If a transcript is already Traditional, `s2twp` is effectively pass-through in most cases, though it
  may adjust wording to Taiwan usage.
- Tests cover both conversion-enabled and fallback behaviour without requiring the OpenCC model; a real
  conversion check was run against cached OpenCC as part of smoke validation.
