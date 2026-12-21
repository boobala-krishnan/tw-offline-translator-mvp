# Plan: Live translation for LinguaTW

Status: Proposed — not implemented. This document is a plan only; no live-translation code exists yet.

## 1. What “live” should mean

Recommended first release: **near-live, utterance-level translation**.

The user taps **Start listening** once, keeps speaking naturally, and the app:

1. Keeps the microphone open.
2. Detects speech/silence boundaries in the browser.
3. Automatically cuts each utterance into a WAV segment.
4. Sends segments to the existing local `/audio` endpoint one at a time.
5. Appends Chinese/English cards as each result arrives.

This removes the “press Stop for every phrase” step, but it is **not** word-by-word or simultaneous
interpretation. Whisper is a full-utterance model; claiming token streaming would be inaccurate.

**Non-goals for the first cut:** partial captions while speaking, speaker diarization, overlapping
speakers, TTS playback, cloud fallback, background recording on Android.

## 2. Options considered

| Option | Description | Verdict |
|---|---|---|
| **A. Browser VAD + existing `/audio`** | Client detects utterance boundaries, sends one WAV per segment sequentially. | **Recommended.** Small backend change, reuses tested pipeline, stays offline. |
| B. WebSocket/SSE streaming | Server receives PCM continuously and emits partial/final results. | Defer. Requires streaming ASR or repeated partial Whisper decoding; higher complexity and unstable partial text. |
| C. On-device WASM | Run ASR/MT entirely in the browser/Android app. | Separate Android phase; much larger scope. |

Option A is the only one that fits the current architecture without replacing the inference stack.

## 3. Target user experience

- Local mode gets two sub-modes: **Single clip** (existing behavior) and **Live (beta)**.
- Live panel: Start listening, Stop, elapsed time, segment count, current status.
- Status examples: “Listening…”, “Translating segment 3…”, “Waiting for backend…”, “2 silent segments
  skipped”.
- Cards appear only when a real result exists. No fake partial text.
- Card label: `Local model · live segment 3`.
- Stop, mode switch, tab hidden, or unmount releases the microphone immediately.
- Session limits: 10 minutes, 60 segments, queue depth 6. On limit, stop cleanly with an explicit message
  rather than silently dropping audio.
- Existing Single clip mode and Demo mode remain unchanged.

## 4. Architecture

```text
Microphone
   │ 20 ms PCM frames
   ▼
LiveCapture (Web Audio / AudioWorklet)
   │ pre-roll + VAD + max-segment cut
   ▼
VadSegmenter → WAV encoder (16 kHz mono PCM)
   │ LiveSegment {id, sequence, blob, duration}
   ▼
SegmentQueue (sequential, bounded)
   │ POST /audio  (one at a time)
   ▼
Local FastAPI → Whisper → OpenCC → Marian
   │ AudioResponse + echoed segment id/sequence
   ▼
Conversation list (ordered by sequence, deduped by id)
```

The microphone stays open while uploads happen, but **uploads are sequential**. This avoids CPU contention
and out-of-order cards. Capture and upload overlap naturally: segment N uploads while segment N+1 is being
recorded.

## 5. Work breakdown

### Phase 0 — Spike and latency gate (no user-facing UI)

**Goal:** prove the approach is usable before building the full UI.

- Implement a pure `VadSegmenter` with synthetic tests.
- Feed real zh-TW clips separated by silence through the existing backend.
- Measure end-of-speech → rendered result latency on the build host.
- Test false triggers on silence/noise and hallucination behavior on short segments.

**Gate:** warm 3–6 s utterances should reach a card in roughly 4 s or less at p95. If not, reduce max
segment length or evaluate a faster ASR runtime before continuing.

**Files:** new spike module under `web/src/audio/` or a temp script; results recorded in `docs/EVALS.md`.

---

### Phase 1 — Backend contract and safety

Keep `/audio` as the inference endpoint; make it live-friendly.

- Add optional multipart fields to `POST /audio`:
  - `client_segment_id`: string, 1–64 chars.
  - `sequence`: integer, 0–100000.
- Echo both in `AudioResponse` as nullable fields.
- No server-side session state, no persistence, no logging of IDs or content.
- Add an ASR engine lock so concurrent requests cannot call the Whisper model simultaneously. The
  translator already has a lock.
- Keep the 30 s backend limit; the live client will cap segments at 8 s.
- Treat `422 no_speech` as “skip this segment” on the client, not a fatal session error.

**Files:**
- `backend/linguatw/schemas.py`
- `backend/linguatw/main.py`
- `backend/linguatw/services/pipeline.py`
- `backend/linguatw/services/engines.py`
- `backend/tests/test_audio.py`
- `backend/tests/test_models.py` if lock behavior is testable

**Acceptance:** existing 90 backend tests still pass; new tests cover echo fields, invalid IDs/sequences,
and backward compatibility when fields are omitted.

---

### Phase 2 — Live capture and segmentation

Add a separate capture path rather than modifying the existing single-clip recorder contract.

- Extract shared microphone/context setup from `web/src/audio/recorder.ts` if useful.
- Add a live AudioWorklet processor that posts fixed-size frames (e.g. 20 ms) and optionally RMS.
- Implement `VadSegmenter`:
  - Adaptive noise floor.
  - Speech start after 3 consecutive frames above threshold.
  - Speech end after ~500 ms below threshold.
  - 300 ms pre-roll so the first phoneme is not clipped.
  - 200 ms tail padding.
  - Minimum utterance 0.5 s; maximum 8 s; force-cut at maximum.
- Encode each segment to 16 kHz mono 16-bit PCM WAV using existing `wav.ts` helpers.
- Release the stream, nodes, and `AudioContext` on stop/cancel/unmount.

**Files:**
- `web/src/audio/live.ts` or `live-session.ts` (new)
- `web/src/audio/vad.ts` (new, pure and testable)
- `web/src/audio/audio-worklet.js` (new processor or extended module)
- `web/src/audio/recorder.ts` (shared helpers only if needed)
- Tests: `vad.test.ts`, `live.test.ts`

**Acceptance:** synthetic silence/speech/silence input produces the expected segments; stop/cancel releases
the mic; no segment exceeds 8 s.

---

### Phase 3 — Segment queue and UI state

- Add `SegmentQueue`:
  - Sequential worker.
  - Bounded pending queue (6).
  - One retry for retryable network/5xx errors with a short backoff.
  - No retry for 4xx except skipping `no_speech`.
  - Abort all pending work on stop.
  - Deduplicate by `client_segment_id`.
- Add `LivePanel` and a Local sub-mode switch.
- Extend `ConversationEntry`:
  - `EntrySource` becomes `'local' | 'live' | 'demo'`.
  - Live metadata: sequence, session elapsed time, duration.
- Update `EntryCard` label to distinguish live segments from single clips.
- Add live-specific errors:
  - Queue full → stop session with “Backend is falling behind”.
  - Backend lost mid-session → stop, release mic, offer Retry / Open Demo.
  - Mic ended → stop and explain.
  - No speech → skip silently and show a small skipped count.
- Stop on `visibilitychange` when the tab becomes hidden.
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

**Acceptance:** App tests cover start → multiple segments → ordered cards, stop cleanup, mode switch,
unmount, queue overflow, retry, backend loss, and Demo mode still making zero requests.

---

### Phase 4 — End-to-end and quality evaluation

- Use headless Chrome with a pre-recorded WAV containing 3 phrases separated by silence.
- Capture network traffic: only local shell assets, `/health`, and `/audio`.
- Test backend-down at start and mid-session.
- Test 10-minute / 60-segment session for memory and queue stability.
- Run a small real-speech live evaluation:
  - Segment-boundary accuracy.
  - End-of-speech → card latency p50/p95.
  - CER on segmented clips versus the existing whole-clip smoke run.
  - `no_speech` skip rate and hallucination observations.
- Record results in `docs/EVALS.md` as a smoke evaluation, not a benchmark.

**Acceptance:** the feature works on desktop with a real microphone; no external requests; no mic leak; no
duplicate or out-of-order cards.

---

### Phase 5 — Docs and rollout

- New ADR: `docs/adr/0006-live-translation-client-vad.md`.
- Update `docs/DEEPWIKI.md`, `docs/EVALS.md`, `README.md`, `RELEASE_NOTES.md`,
  `FIRST_RELEASE_CHECKLIST.md`.
- Update UI copy:
  - Single clip: “One WAV clip per recording.”
  - Live: “Automatic utterance segments; near-live, not word-by-word streaming.”
- Add a feature flag, e.g. `VITE_LINGUATW_LIVE_MODE`, default off until the latency gate and manual speech
  test pass.
- Keep the Android statement honest: live microphone capture in a mobile browser is still responsive web
  only; background/screen-lock recording is not supported; no APK.

## 6. Backend contract changes

`POST /audio` remains backward compatible:

```text
multipart/form-data
  file: WAV (required)
  client_segment_id: string 1–64 (optional)
  sequence: integer 0–100000 (optional)
```

`AudioResponse` gains:

```json
{
  "client_segment_id": "live-abc-3",
  "sequence": 3
}
```

Both are nullable and echoed only. The server keeps no session, stores no audio, and logs no content.

## 7. Testing plan

| Layer | Tests |
|---|---|
| Backend | Existing 90 tests; optional echo fields; invalid IDs/sequences; omitted fields; ASR lock if practical. |
| VAD | Synthetic silence/speech boundaries; pre-roll; minimum length; force-cut at 8 s; adaptive noise floor. |
| Queue | Sequential ordering; bounded queue; retry once; abort; dedupe; `no_speech` skip. |
| App | Live start/stop; multiple cards; stop releases capture; mode switch; unmount; backend loss; queue full; Demo unaffected. |
| E2E | Fake mic with 3-utterance WAV; network capture; offline shell unaffected; mobile viewport. |
| Manual | Real human zh-TW speech on desktop; optional physical Android browser via `adb reverse`/HTTPS. |

## 8. Privacy and offline impact

- Microphone stays open only during an explicit live session; visible recording indicator and stop control.
- Audio segments exist only in browser memory and the local backend request buffer.
- No persistence, no `localStorage`, no analytics, no cloud fallback.
- Segment blobs are released after upload or discard.
- Stop on tab hidden, mode switch, or unmount.
- The only network calls remain `/health` and `/audio` on the configured local backend.
- Demo mode remains fully offline and unchanged.

## 9. Main risks

| Risk | Mitigation |
|---|---|
| Whisper is not streaming | Position as near-live utterance translation; no partial-caption claims. |
| CPU latency causes queue backlog | Sequential uploads, 8 s max segment, bounded queue, latency gate before UI work. |
| VAD cuts words | 300 ms pre-roll, 500 ms silence window, 200 ms tail, tune with recorded samples. |
| Noise triggers false segments | Adaptive threshold; treat `no_speech` as skip; document that non-speech sound can still hallucinate. |
| Duplicate/lost results on retry | Client segment IDs, UI dedupe, no server state. |
| Mobile background restrictions | Stop on hidden; document that background recording is unsupported. |
| Memory growth in long sessions | 10 min / 60 segment cap; release blobs; stop on queue overflow. |

## 10. Recommended defaults / decisions to confirm

1. **Scope:** near-live utterance translation, not word-by-word streaming. *(Recommended.)*
2. **Keep Single clip mode:** yes, as a fallback and regression baseline. *(Recommended.)*
3. **First-cut controls:** Start/Stop only; pause/resume later. *(Recommended to keep scope small.)*
4. **Limits:** 8 s per utterance, 10 min / 60 segments per session, queue depth 6. *(Starting values, tune
   after measurement.)*
5. **Rollout:** feature flag off by default until Phase 0 latency gate and manual speech test pass.
6. **No backend warmup endpoint** in the first cut; the first live segment may be slower while models load,
   and the UI will say so. If first-segment latency is unacceptable, add a `/warmup` endpoint later.

**Estimated effort:** roughly 1.5–2.5 developer-weeks for one developer, with Phase 0 deciding whether the
latency is acceptable before the UI investment.
