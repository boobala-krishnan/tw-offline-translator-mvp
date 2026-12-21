# ADR 0006 — Live translation with browser-side VAD and sequential `/audio` requests

- Status: Accepted (beta, behind build-time feature flag; Phase 0 gate and manual speech test pending)
- Date: 2026-12-21

## Context

Users asked for continuous, hands-free translation while a Taiwan Mandarin speaker talks. Whisper is a
full-utterance model, and the existing backend exposes one request/response `/audio` endpoint that rejects
uploads longer than 30 s and loads models lazily. Streaming partial captions would require a different
inference stack and would risk unstable or invented text. The offline/privacy constraints from
`AGENTS.md` (no cloud inference or fallback, no telemetry, no persistence or logging of audio/transcripts)
still apply, and Android remains a responsive mobile web target.

The v2 plan (`docs/live-translation-plan-v2.md`) evaluated three options: browser VAD + existing `/audio`,
WebSocket/SSE streaming, and on-device WASM. Streaming was deferred (higher complexity, unstable partial
text); WASM belongs to a later Android phase. Option A keeps the tested local pipeline and adds only the
contract needed to drive it safely from a live client.

## Decision

1. **Near-live, utterance-level translation — not word-by-word streaming.** A pure, deterministic
   `VadSegmenter` (`web/src/audio/vad.ts`) consumes 20 ms frames and emits complete utterances. Capture
   uses an `AudioWorklet` (`audio-worklet.js`) at the actual `AudioContext.sampleRate`; the client resamples
   to 16 kHz mono 16-bit PCM WAV. Defaults: 400 ms minimum active speech, 300 ms pre-roll, 500 ms end
   silence trimmed to a 200 ms tail, 6 s soft cap with a 250 ms pause window, 8 s hard WAV cap with
   ~200 ms carryover, asymmetric noise floor updated only while idle, and 3-frame onset hysteresis.
   `getUserMedia` requests `echoCancellation: true`, `noiseSuppression: true`, `autoGainControl: false`.
2. **Single clip and Demo remain the defaults and regression baseline.** Local mode gains a `Single clip` /
   `Live (beta)` sub-mode switch. The live panel is labelled "Automatic utterance segments; near-live, not
   word-by-word streaming." Live cards read `Local model · live segment N`, where `N` is the 1-based
   count of accepted cards; skipped `no_speech` segments leave no gaps. Internal `sequence` stays 0-based.
3. **`POST /audio` stays backward compatible.** Two optional paired multipart fields are added:
   `client_segment_id` (`^[A-Za-z0-9_-]{1,64}$`) and `sequence` (0–100000). Supplying only one, an
   invalid charset, or an out-of-range sequence returns HTTP `422 invalid_request`. Both fields are echoed
   as nullable fields in `AudioResponse`. The server keeps no session state, does not persist or log IDs or
   content, and accepts single-clip requests without either field.
4. **Backend safety for overlapping callers.** The ASR engine serialises `transcribe()` with a bounded lock
   (`LINGUATW_ASR_LOCK_TIMEOUT_S`, default 5 s) and returns `503 backend_busy` when the lock cannot be
   acquired. `/audio` checks `request.is_disconnected()` before decoding and before inference and returns
   `499 client_disconnected` instead of burning CPU for a cancelled caller. `no_speech` remains a distinct
   422 code from validation `invalid_request`.
5. **Bounded sequential client queue.** `SegmentQueue` (`web/src/live/segment-queue.ts`) keeps at most one
   request in flight and a pending queue of depth 4, showing a backlog badge from depth 2. A sixth
   outstanding segment overflows: the new and queued blobs are released, capture stops, the in-flight
   request finishes (Cancel can abort it), and the UI explains "Backend is falling behind."
   - Retries: at most one retry with short backoff for transient network/connection failures and HTTP
     `502`/`503`/`504` (including `backend_busy`). Client timeouts are **never** retried, since the prior
     Whisper call may still hold the ASR lock.
   - `422 no_speech`: skip, release the blob, increment the skipped count, and do not count toward the
     60-segment cap. Any other `422`: stop the session with a non-retryable error. Contract mismatches
     in echoed IDs/sequence are fatal for the segment.
   - Per-request timeout: 30 s for sequence 0 (cold model load, with a "warming up" notice) and 12 s for
     later segments. No `/warmup` endpoint was added in this cut.
   - Session limits: 10 minutes and 60 accepted segments. Reaching either stops capture cleanly, releases
     the microphone, and drains in-flight work. Snapshot blobs are released immediately after upload or
     discard; entries are deduplicated by `client_segment_id`.
6. **Lifecycle and microphone release.** Manual Stop releases the microphone synchronously, flushes the
   current utterance if active speech is at least 400 ms, then drains queued/in-flight work sequentially;
   Cancel aborts the in-flight request, clears pending work, and releases blobs. Mode switch, sub-mode
   switch, unmount, and tab hide (`visibilitychange`) abort capture and queued work immediately; tab hide
   leaves a persistent "Listening stopped because this tab was hidden" banner until dismissed. An
   unexpected microphone `ended` event stops capture and keeps a banner. A sticky microphone-active bar
   stays visible while scrolled up.
7. **Offline, privacy, and accessibility constraints.** The only network calls remain `GET /health` and
   `POST /audio` on the configured local backend; Demo mode still makes zero requests. There is no
   telemetry, persistence, `localStorage`, cloud fallback, or logging of audio, transcripts, or segment
   IDs. Conversation history remains tab memory only. New status transitions and cards are announced in a
   polite live region; auto-scroll only follows new cards when the user is near the bottom, otherwise a
   "New translation" button/count appears. The phone story is unchanged: responsive web only, secure
   context required for `AudioWorklet`, no background/screen-lock recording, no APK.
8. **Rollout flag.** `VITE_LINGUATW_LIVE_MODE` is a build-time Vite flag, parsed as `true` only for
   `true` or `1` (case-insensitive, trimmed); it defaults to `false`. Single clip is still selected on
   load even when compiled in. The flag must stay off in default builds until the Phase 0 latency gate
   and a manual real-speech test pass; CI/E2E and beta builds opt in explicitly (for example
   `VITE_LINGUATW_LIVE_MODE=true npm run build`).

## Evidence and verification status

- Automated (executed 2026-12-21): backend `101 passed`, `ruff check` clean; frontend
  `typecheck`/`lint`/`build` clean and `128 passed` across 9 files, including 20 VAD tests, 18 live-capture
  tests, 19 segment-queue tests, and 20 live App integration tests. These cover the automated Phase 3/4
  acceptance list with mocked Web Audio and fake API responses.
- Phase 0 latency gate: **not freshly measured and not signed off.** Real local model execution was
  blocked natively on the build host on 2026-12-21 because `import torch` failed with a Windows
  Application Control policy block. A Linux CPU Docker container bypasses that block: the pinned models
  report ready and serve real `/audio` requests (English 5 s smoke clip warm ~2.3–3.5 s; no Mandarin TTS
  available headlessly). A derived analysis from the prior real-model 20-clip run (`eval-20.json`,
  2026-12-20) gives warm backend `timing_ms.total` p50 1,731 ms / p95 1,993 ms / max 2,336 ms with clip
  durations p50 3.1 s / p95 4.37 s / max 4.61 s. Adding the normal 500 ms end-silence wait gives a
  derived end-of-speech→backend p95 of ~2.49 s and max ~2.84 s, leaving headroom under the 4.0 s gate for
  encode/HTTP/render. This is a derived estimate from short read-speech clips, not a fresh
  VAD/encode/card measurement. Full details and caveats are in `docs/EVALS.md`.
- Pending manual checks: real microphone Mandarin speech on desktop, `getUserMedia` AGC behaviour,
  false-trigger and hallucination observations in ambient noise, real 10-minute memory/stability soak,
  physical Android browser over `adb reverse`/HTTPS, and a real-model end-to-end live latency run.

## Consequences

- Hands-free phrase-level translation works with the existing local pipeline, and Single clip/Demo remain
  unchanged fallbacks.
- Live mode is explicitly near-live; it does not claim partial captions, diarization, overlap handling,
  TTS, or background recording.
- Server-side echo fields do not deduplicate retries; the client's `client_segment_id` dedupe prevents
  duplicate cards, but a retried upload can still be executed twice by the backend (hence the no-timeout-
  retry rule and the ASR lock bound).
- The feature stays behind `VITE_LINGUATW_LIVE_MODE=false` until the latency gate and manual speech test
  are evidenced; enabling it by default is a follow-up decision, not part of this ADR's acceptance.
