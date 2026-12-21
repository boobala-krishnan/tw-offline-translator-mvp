# Plan: Live translation for LinguaTW (v2)

Status: Implemented behind the build-time `VITE_LINGUATW_LIVE_MODE` flag (default off) as of 2026-12-21;
see ADR 0006 for the shipped decisions and remaining manual checks. The Phase 0 latency gate has not been
freshly signed off on the build host, so the flag stays off in default builds. This document is retained as
the design plan.

## 1. What “live” should mean

Recommended first release: **near-live, utterance-level translation**.

The user taps **Start listening** once, keeps speaking naturally, and the app:

1. Keeps the microphone open.
2. Detects speech/silence boundaries in the browser.
3. Automatically cuts each utterance into a WAV segment.
4. Sends segments to the existing local `/audio` endpoint one at a time.
5. Appends Chinese/English cards as each result arrives.

This removes the “press Stop for every phrase” step, but it is **not** word-by-word or simultaneous interpretation. Whisper is a full-utterance model; claiming token streaming would be inaccurate.

**Non-goals for the first cut:** partial captions while speaking, speaker diarization, overlapping speakers, TTS playback, cloud fallback, background recording on Android.

## 2. Options considered

| Option | Description | Verdict |
|---|---|---|
| **A. Browser VAD + existing `/audio`** | Client detects utterance boundaries, sends one WAV per segment sequentially. | **Recommended.** Small backend change, reuses tested pipeline, stays offline. |
| B. WebSocket/SSE streaming | Server receives PCM continuously and emits partial/final results. | Defer. Requires streaming ASR or repeated partial Whisper decoding; higher complexity and unstable partial text. |
| C. On-device WASM | Run ASR/MT entirely in the browser/Android app. | Separate Android phase; much larger scope. |

Option A is the only one that fits the current architecture without replacing the inference stack.

## 3. Target user experience

- Local mode gets two sub-modes: **Single clip** (existing behavior) and **Live (beta)**.
- Live panel: **Start listening**, **Stop** (plus optional **Cancel** while finishing), elapsed time, accepted-card count, pending-queue badge (shown at depth `≥ 2`), and current status.
- Status examples: “Listening…”, “Warming up models — pause briefly after your first phrase…”, “Translating segment 3…”, “2 queued — backend is busy”, “Waiting for backend…”, “2 silent segments skipped”.
- Cards appear only when a real result exists. No fake partial text.
- Card label: `Local model · live segment N` where `N` is a monotonic 1-based counter of **accepted cards** (skipped `no_speech` segments do not leave numbering gaps; internal `sequence` remains 0-based for ordering/debugging).
- **Release and stop semantics:**
  - **Manual Stop:** releases the microphone immediately, flushes the in-progress utterance if active speech `≥ 400 ms`, and lets the single in-flight request finish (user can click **Cancel** to abort waiting).
  - **Mode switch / unmount:** releases the microphone immediately and aborts pending/in-flight client work.
  - **Tab hidden (`visibilitychange`):** releases the microphone immediately, aborts queued work, and displays a persistent banner when the user returns (“Listening stopped because this tab was hidden”).
- Session limits: **10 minutes**, **60 accepted segments** (`no_speech` skips do not count toward this cap), **queue depth 4**. On limit, stop cleanly with an explicit message rather than silently dropping audio.
- Accessibility: `aria-live="polite"` region for status transitions and newly appended cards; sticky mic-active indicator stays visible when scrolled up.
- Existing Single clip mode and Demo mode remain unchanged.

## 4. Architecture

```text
Microphone (actual AudioContext.sampleRate, e.g. 44.1/48 kHz)
   │ 20 ms PCM frames (AudioWorklet)
   ▼
LiveCapture
   │ asymmetric noise floor + VAD + soft/hard cut
   ▼
VadSegmenter → resample to 16 kHz mono 16-bit PCM WAV
   │ LiveSegment {id, sequence, blob, activeSpeechMs, durationMs}
   ▼
SegmentQueue (sequential, bounded depth 4)
   │ POST /audio  (one at a time, code-aware 422, no timeout retry)
   ▼
Local FastAPI → disconnect check → ASR lock (503 on wait timeout) → Whisper → OpenCC → Marian
   │ AudioResponse + echoed client_segment_id / sequence
   ▼
Conversation list (ordered by sequence, deduped by id, labeled by accepted-card index)
```

The microphone stays open while uploads happen, but **uploads are sequential**. Capture and upload overlap naturally: segment N uploads while segment N+1 is being recorded.

## 5. Work breakdown

### Phase 0 — Spike and latency gate (no user-facing UI)

**Goal:** prove the approach is usable before building the full UI.

- Implement a pure `VadSegmenter` with synthetic tests.
- Feed real zh-TW clips separated by silence through the existing backend (back-to-back sequential calls, cold first run + warm subsequent runs).
- Measure latency separately:
  - VAD end-of-speech wait (`≤ 500 ms`, or `≤ 250 ms` after 6 s soft cap).
  - Encode + HTTP + Whisper + OpenCC + Marian.
  - Combined end-of-speech → rendered result (p50/p95).
- Measure cold-start time on segment 1 (to size the cold-start client timeout).
- Test false triggers on silence/room noise, Whisper hallucination phrases on near-silence/short clips (not just `no_speech`), and `getUserMedia` `autoGainControl: false` vs. `true`.
- Verify sequential back-to-back calls show no memory growth or lock issues.

**Gate:**
- Warm 3–6 s utterances reach a card in `≤ 4.0 s` at p95 (**`≤ 500 ms` VAD wait + `≤ 3.5 s` encode/backend/render**). If backend time alone exceeds `~3.5 s` p95, reduce max segment length or evaluate a faster ASR runtime before continuing.
- Fallback trigger for VAD: if RMS energy VAD produces excessive false triggers or clipped speech in typical ambient noise (fan/TV/cafe/typing), evaluate a lightweight neural VAD (e.g. Silero or WebRTC VAD WASM) before Phase 3.

**Files:** new spike module under `web/src/audio/` or a temp script; results recorded in `docs/EVALS.md`.

---

### Phase 1 — Backend contract and safety

Keep `/audio` as the inference endpoint; make it live-friendly.

- Add optional multipart fields to `POST /audio`:
  - `client_segment_id`: optional ASCII string matching `^[A-Za-z0-9_-]{1,64}$`.
  - `sequence`: optional integer, `0–100000`.
  - **Pairing rule:** either omit both or supply both; reject a partial pair with HTTP `422`.
- Echo both in `AudioResponse` as nullable fields (for client UI sanity-checking/ordering; note that echoing **does not** prevent duplicate server execution on retry).
- No server-side session state, no persistence, no logging of IDs or content.
- Add an ASR engine lock (the translator already has a lock):
  - Check `await request.is_disconnected()` before acquiring the lock so aborted requests don't burn CPU.
  - Acquire with a short timeout (or fail fast) and return HTTP `503` with a structured error code (e.g. `backend_busy`) instead of piling up unboundedly behind Whisper.
- Ensure `no_speech` and validation `422` errors return distinct structured error codes in the JSON body (client must key off error code, never HTTP `422` alone).
- Keep the 30 s backend limit; the live client caps total WAV duration at 8 s.

**Files:**
- `backend/linguatw/schemas.py`
- `backend/linguatw/main.py`
- `backend/linguatw/services/pipeline.py`
- `backend/linguatw/services/engines.py`
- `backend/tests/test_audio.py`
- `backend/tests/test_models.py` (if lock behavior is testable)

**Acceptance:** existing 90 backend tests still pass; new tests cover echo fields, invalid charset/range/partial pair `422`s, `no_speech` vs. validation error code distinction, omitted fields backward compatibility, and lock timeout / `503 backend_busy` behavior.

---

### Phase 2 — Live capture and segmentation

Add a separate capture path rather than modifying the existing single-clip recorder contract.

- Extract shared microphone/context setup from `web/src/audio/recorder.ts` if useful.
- **AudioContext & capture constraints:**
  - Call `audioContext.resume()` inside the **Start listening** click handler (mobile autoplay policy).
  - Do **not** assume `new AudioContext({ sampleRate: 16000 })` is honored; drive 20 ms frame sizes from the actual `audioContext.sampleRate` and resample explicitly to 16 kHz mono 16-bit PCM using/extending `wav.ts`.
  - Default `getUserMedia` audio constraints: `echoCancellation: true`, `noiseSuppression: true`, `autoGainControl: false` (validate in Phase 0; AGC can pump silence floor and mislead RMS VAD).
  - Document secure-context requirement (`https://`, `localhost`, or `127.0.0.1`) for `AudioWorklet`, and ensure worklet bundling works with Vite and any offline CSP rules.
- Implement `VadSegmenter` (pure, deterministic, testable):
  - **20 ms frames.**
  - **Asymmetric adaptive noise floor:** seed with a clamped default; update **only** during non-speech (`IDLE`); decay down faster than rising up; clamp to `[minFloor, maxFloor]` so speaking immediately after Start does not poison calibration.
  - **Speech start:** 3 consecutive frames (`60 ms`) above threshold.
  - **Pre-roll:** `300 ms` circular buffer prepended at utterance start.
  - **Speech end (normal):** `500 ms` below threshold.
  - **Soft cap at `6 s` active speech:** shorten end-of-speech window to `250 ms` to prefer a natural pause before the hard cut.
  - **Tail handling:** **trim** the trailing silence window (`500 ms` or `250 ms`) down to `200 ms`—do **not** wait an additional `200 ms`.
  - **Minimum utterance:** **`400 ms` of active speech** (measured independently of pre-roll and tail so a `60 ms` blip + `300 ms` pre-roll + `200 ms` tail is rejected).
  - **Hard cap:** **`8 s` total WAV duration** (~`7.5 s` active speech after `300 ms` pre-roll + `200 ms` tail). On hard cut, emit the segment and carry the trailing `~200 ms` into the next segment's pre-roll.
  - **Manual Stop flush:** if active speech `≥ 400 ms`, emit the current segment with available tail; otherwise discard.
- Release the stream, nodes, and `AudioContext` on stop/cancel/hidden/unmount.

**Files:**
- `web/src/audio/live.ts` or `live-session.ts` (new)
- `web/src/audio/vad.ts` (new, pure and testable)
- `web/src/audio/audio-worklet.ts` (or `.js`, bundled cleanly for Vite/CSP)
- `web/src/audio/recorder.ts` (shared helpers only if needed)
- Tests: `vad.test.ts`, `live.test.ts`

**Acceptance:** synthetic silence/speech/silence tests cover pre-roll, noise-blip rejection (`activeSpeechMs < 400`), trailing-silence trim to `200 ms`, soft-cap pause detection at `6 s`, hard cut at `8 s` total with `200 ms` carryover, immediate speech on Start (noise-floor protection), and Stop flush vs. discard. Stop/cancel/unmount releases the mic; no segment exceeds 8 s.

---

### Phase 3 — Segment queue and UI state

- Add `SegmentQueue`:
  - Sequential worker, bounded pending queue (**depth 4**), soft backlog warning/badge starting at **depth 2**.
  - Per-request client timeout (longer grace timeout for segment 1 while models cold-load).
  - **Retry policy:** at most **1 retry** with short backoff for transient connection errors and HTTP `502`/`503`/`504` (including `backend_busy`). **Do not retry client timeouts** (the previous Whisper call may still hold the ASR lock).
  - **Error handling on `422`:** inspect structured body error code—skip `no_speech` silently (increment skipped count, do **not** count toward 60-segment cap); surface any validation/contract `422` as a non-retryable error.
  - Abort queued work on Stop; abort queued **and** in-flight work on Cancel, mode switch, or unmount.
  - Deduplicate rendered entries by `client_segment_id`.
- Add `LivePanel` and a Local sub-mode switch.
- Extend `ConversationEntry`:
  - `EntrySource` becomes `'local' | 'live' | 'demo'`.
  - Live metadata: `sequence` (0-based), accepted-card `liveNumber` (1-based), session elapsed time, segment duration.
- Update `EntryCard` label to `Local model · live segment N`.
- Add live-specific errors/banners:
  - Queue full (depth 4 exceeded) → stop session with “Backend is falling behind”.
  - Backend lost mid-session → stop immediately (don't wait for queue to fill), release mic, offer Retry / Open Demo.
  - Mic ended → stop and explain.
  - Tab hidden → stop immediately, release mic, persist banner when tab returns.
  - No speech → skip silently and show small skipped count.
- Add `aria-live="polite"` for status/new cards and sticky mic-active indicator when scrolled up.
- Auto-scroll only when the user is already near the bottom; otherwise show a “New translation” button.

**Files:**
- `web/src/live/segment-queue.ts` (new)
- `web/src/components/LivePanel.tsx` (new)
- `web/src/App.tsx`
- `web/src/mode.ts`
- `web/src/conversation.ts`
- `web/src/components/EntryCard.tsx`
- `web/src/components/ConversationList.tsx`
- `web/src/errors.ts`
- `web/src/styles.css`
- Tests: `segment-queue.test.ts`, expanded `App.test.tsx`

**Acceptance:** tests cover start → multiple ordered cards, skipped `no_speech` not leaving card-number gaps or consuming the 60-segment cap, `422` validation error vs. `no_speech`, timeout not retrying, `503` retrying once, cold-start grace state on segment 1, manual Stop flush vs. Cancel abort, mode switch, unmount, `visibilitychange` banner, queue overflow at depth 4, backend loss, and Demo mode making zero requests.

---

### Phase 4 — End-to-end and quality evaluation

- Use headless Chrome with a pre-recorded WAV containing 3 phrases separated by silence (`--use-fake-device-for-media-stream --use-file-for-fake-audio-capture=...`). Note Chromium **loops the fake WAV by default**—stop or assert after the expected 3 utterances so extra loops don't flake the test.
- Capture network traffic: only local shell assets, `/health`, and `/audio`.
- Test backend-down at start, backend-down mid-session, Stop mid-sentence, Stop → immediate Restart (lock handoff), and `visibilitychange` banner.
- Split session-limit testing into:
  - Fast automated test (fake timers / accelerated segment feed) covering 10-minute / 60-accepted-segment stop and queue depth 4 overflow.
  - Manual real-time 10-minute memory/stability soak check.
- Run a small real-speech live evaluation:
  - Segment-boundary accuracy (clipped starts/ends, soft/hard cuts).
  - End-of-speech → card latency p50/p95 (warm) and segment 1 cold start.
  - CER on segmented clips versus the existing whole-clip smoke run.
  - `no_speech` skip rate and hallucination observations.
- Record results in `docs/EVALS.md` as a smoke evaluation, not a benchmark.

**Acceptance:** works on desktop with a real microphone; no external requests; no mic leak; no duplicate or out-of-order cards.

---

### Phase 5 — Docs and rollout

- New ADR: `docs/adr/0006-live-translation-client-vad.md`.
- Update `docs/DEEPWIKI.md`, `docs/EVALS.md`, `README.md`, `RELEASE_NOTES.md`, `FIRST_RELEASE_CHECKLIST.md`.
- Update UI copy:
  - Single clip: “One WAV clip per recording.”
  - Live: “Automatic utterance segments; near-live, not word-by-word streaming.”
- Feature flag: `VITE_LINGUATW_LIVE_MODE` (**build-time** Vite flag; default `false` until Phase 0 latency gate and manual speech test pass). Document how CI/E2E and beta builds set it.
- Keep the Android statement honest: live microphone capture in a mobile browser is responsive web only, requires HTTPS or `adb reverse` (`AudioWorklet` secure context), background/screen-lock recording is unsupported, and there is no APK.

## 6. Backend contract changes

`POST /audio` remains backward compatible:

```text
multipart/form-data
  file: WAV (required)
  client_segment_id: string matching ^[A-Za-z0-9_-]{1,64}$ (optional; pair with sequence)
  sequence: integer 0–100000 (optional; pair with client_segment_id)
```

`AudioResponse` gains:

```json
{
  "client_segment_id": "live-abc-3",
  "sequence": 3
}
```

Both are nullable and echoed only. Errors must carry distinct structured codes (e.g. `no_speech` vs. validation `422` vs. `503 backend_busy`). The server keeps no session, stores no audio, and logs no content or IDs.

## 7. Testing plan

| Layer | Tests |
|---|---|
| Backend | Existing 90 tests; optional paired echo fields; invalid charset/range/partial-pair `422`; `no_speech` vs. validation error codes; omitted fields; ASR lock timeout / `503 backend_busy`. |
| VAD | Synthetic silence/speech boundaries; active-speech min (`400 ms`) rejecting short blips; trailing-silence trim to `200 ms`; pre-roll; soft cap (`6 s` → `250 ms` pause); hard cut (`8 s` total + `200 ms` carryover); asymmetric noise floor; Stop flush vs. discard. |
| Queue | Sequential ordering; depth-4 cap + depth-2 warning; retry once on network/`5xx`, **no** retry on timeout; cold-start timeout on segment 1; `422` code dispatch; Stop flush vs. Cancel abort; dedupe. |
| App | Live start/stop; accepted-card numbering vs. skipped `no_speech`; stop releases capture; Stop → immediate Restart; mode switch; unmount; `visibilitychange` banner; backend loss; queue full; Demo unaffected; `aria-live` announcements. |
| E2E | Fake mic with 3-utterance WAV (looping handled); network capture; offline shell unaffected; mobile viewport; accelerated 10-min / 60-segment test. |
| Manual | Real human zh-TW speech on desktop; 10-min soak memory check; optional physical Android browser via `adb reverse`/HTTPS. |

## 8. Privacy and offline impact

- Microphone stays open only during an explicit live session; sticky visible recording indicator and stop control.
- Audio segments exist only in browser memory and the local backend request buffer.
- No persistence, no `localStorage`, no analytics, no cloud fallback.
- Segment blobs are released immediately after upload or discard.
- Stop and release mic immediately on manual Stop, tab hidden, mode switch, or unmount.
- The only network calls remain `/health` and `/audio` on the configured local backend.
- Demo mode remains fully offline and unchanged.

## 9. Main risks

| Risk | Mitigation |
|---|---|
| Whisper is not streaming | Position as near-live utterance translation; no partial-caption claims. |
| CPU latency causes queue backlog | Sequential uploads, `6 s` soft / `8 s` hard cap, depth `4` queue with warning at `2`, latency gate before UI work. |
| Timeout retry piles onto ASR lock | Never retry client timeouts; check `is_disconnected()` before lock; fail fast with `503 backend_busy`. |
| Cold start trips queue-full on segment 1 | Longer cold-start timeout and “pause briefly after first phrase” prompt. |
| VAD clips words or triggers on blips | `300 ms` pre-roll, `400 ms` min **active** speech, trim silence to `200 ms`, asymmetric floor, `autoGainControl: false`. |
| Noise triggers false segments / hallucinations | Adaptive threshold; `no_speech` skip (excluded from 60-cap); Phase 0 neural-VAD fallback criterion. |
| Duplicate/stale UI entries on retry | Client segment IDs, echoed sanity check, UI dedupe, no server state. |
| Mobile background / secure-context limits | Stop on hidden with return banner; document `https://` / `localhost` / `adb reverse` requirement and no background recording. |
| Memory growth in long sessions | `10 min` / `60 accepted segment` cap; release blobs; stop on queue overflow. |

## 10. Defaults to confirm

1. **Scope:** near-live utterance translation, not word-by-word streaming. *(Recommended.)*
2. **Keep Single clip mode:** yes, as a fallback and regression baseline. *(Recommended.)*
3. **First-cut controls:** Start/Stop (plus Cancel during post-Stop drain); pause/resume later. *(Recommended.)*
4. **Limits & VAD defaults:** `400 ms` min active speech, `300 ms` pre-roll, `500 ms` silence window trimmed to `200 ms` tail, `6 s` soft cap (`250 ms` pause) / `8 s` hard cap (total WAV), `10 min` / `60 accepted segments`, queue depth `4` (warning at `≥ 2`). *(Starting values; tune in Phase 0.)*
5. **Rollout:** build-time flag `VITE_LINGUATW_LIVE_MODE` off by default until Phase 0 gate and manual speech test pass.
6. **No `/warmup` endpoint in first cut:** handle segment 1 cold start with a longer timeout and UI notice; add `/warmup` later only if first-segment wait hurts UX.
7. **Manual Stop semantics:** release mic immediately, flush the current utterance if active speech `≥ 400 ms`, and let the single in-flight request finish (Cancel aborts it).

**Estimated effort:** roughly 1.5–2.5 developer-weeks for one developer, with Phase 0 deciding whether the latency is acceptable before the UI investment.

---

## Appendix A — `VadSegmenter` state machine

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> ONSET : frame RMS > startThreshold
    ONSET --> IDLE : frame RMS <= startThreshold (reset counter)
    ONSET --> SPEECH : 3 consecutive speech frames (60 ms)
    SPEECH --> TRAILING : frame RMS <= holdThreshold
    TRAILING --> SPEECH : frame RMS > holdThreshold (restore active)
    TRAILING --> EMIT : "silence >= endWindow (500 ms, or 250 ms if active >= 6 s)"
    SPEECH --> EMIT : "totalBuffered >= 8.0 s (hard cut)"
    TRAILING --> EMIT : "totalBuffered >= 8.0 s (hard cut)"
    SPEECH --> EMIT : "stop() with active >= 400 ms"
    TRAILING --> EMIT : "stop() with active >= 400 ms"
    ONSET --> IDLE : "stop() (discard)"
    SPEECH --> IDLE : "stop() with active < 400 ms (discard)"
    TRAILING --> IDLE : "stop() with active < 400 ms (discard)"
    EMIT --> SPEECH : "hard cut (carry ~200 ms into next pre-roll)"
    EMIT --> IDLE : "normal end or stop()"
```

### Key rules & edge cases

- **Hysteresis thresholds:** use `startThreshold = noiseFloor * startFactor` and a slightly lower `holdThreshold = noiseFloor * holdFactor` to avoid chatter between `SPEECH` and `TRAILING`.
- **Frame math:** `frameSamples = Math.round(actualSampleRate * 0.020)`. All buffers store raw samples (or already-resampled 16 kHz frames) consistently; convert to 16 kHz mono 16-bit PCM WAV once on `EMIT`.
- **Noise floor update (only in `IDLE`):**
  - If `rms < noiseFloor`: fast decay (`alphaDown`, e.g. `0.15`).
  - Else: slow rise (`alphaUp`, e.g. `0.02`).
  - Clamp to `[minFloor, maxFloor]` so dead-digital silence doesn't make the threshold zero and immediate speech doesn't raise it out of range.
- **Pre-roll:** ring buffer holding `15` frames (`300 ms`). On `ONSET → SPEECH`, prepend the pre-roll frames that precede the `3` onset frames (don't duplicate the onset frames).
- **Duration accounting:** track `activeSpeechMs` separately (frames counted in `SPEECH`, optionally including the `3` onset frames). On `EMIT`:
  - If `activeSpeechMs < 400 ms`: discard and return to `IDLE`.
  - On normal end (`silence >= endWindow`): slice off excess trailing silence so at most **`200 ms`** remains after the last speech frame.
  - On hard cut (`totalBuffered >= 8.0 s`): emit the `8.0 s` buffer immediately and seed the next segment's pre-roll with the last `~200 ms` so split syllables aren't completely dropped.
- **Monotonic IDs:** assign `client_segment_id` (`live-<sessionId>-<sequence>`) and `sequence` (`0, 1, 2…`) only when emitting a valid segment (never on discarded blips).

---

## Appendix B — `SegmentQueue` retry & error rules

| Outcome | Retry? | Counts toward 60-cap? | Queue / Session action |
|---|---|---|---|
| `200 OK` | No | Yes | Dedupe by `client_segment_id`, assign `liveNumber`, append ordered by `sequence`, release blob. |
| `422` (`code: "no_speech"`) | No | **No** | Increment `skippedCount`, release blob, continue session. |
| `422` (validation / other code) | No | No | Release blob, stop session, surface contract/request error (non-retryable). |
| `502` / `503` (incl. `backend_busy`) / `504` | **Once** (e.g. `750 ms` backoff) | Only if retry returns `200` | If retry also fails → stop session immediately, release mic, show Retry / Open Demo. |
| Transient network/connection failure | **Once** (e.g. `500 ms` backoff) | Only if retry returns `200` | If retry also fails → stop session immediately, release mic, show Retry / Open Demo. |
| Client request timeout | **No** | No | Assume Whisper may still hold the ASR lock. Release blob, stop session with “Backend timed out — try again shortly” (do not pile another request onto the lock). |
| Queue reaches depth `4` (+ 1 new segment arrives) | No | No | Release new blob, stop mic immediately, show “Backend is falling behind” (let user see/finish or cancel the in-flight item). |
| Manual **Stop** | N/A | N/A | Stop mic, flush last valid segment, drain queued/in-flight sequentially (transition to `Draining` state; **Cancel** aborts remaining). |
| **Cancel** / mode switch / unmount | N/A | N/A | `AbortController.abort()`, clear pending queue, release all blobs immediately, ignore late responses. |
| Tab hidden (`visibilitychange`) | N/A | N/A | Stop mic, clear pending queue, abort or release blobs, persist “stopped because tab was hidden” banner. |

**Timeout sizing guideline:**
- `segment 1` (cold-start grace): `max(30 s, 2 × measured Phase 0 cold-start)` capped sensibly.
- Subsequent segments (warm): `max(12 s, 2.5 × measured Phase 0 p95 warm backend time)`.
- Backlog warning badge appears in the UI whenever `pending.length >= 2` (even before the hard stop at `4`).
