# LinguaTW Release Notes

## Live translation (beta) — unreleased, behind feature flag (2026-12-21)

**Status:** Implemented and covered by automated tests on 2026-12-21, but **not enabled by default** and
not signed off for release. `VITE_LINGUATW_LIVE_MODE` defaults to `false`; enable it only in explicit
beta/E2E builds (`VITE_LINGUATW_LIVE_MODE=true`). Single clip and Demo mode remain unchanged defaults.
Real-model re-execution and real-microphone testing on this host are still pending (see below).

### What is included

- **Live (beta) local sub-mode** in the web UI under Local backend, next to Single clip. It performs
  **near-live, utterance-level translation, not word-by-word streaming**: a 20 ms-frame `AudioWorklet` +
  pure `VadSegmenter` cuts utterances (400 ms min active speech, 300 ms pre-roll, 500 ms end silence
  trimmed to 200 ms tail, 6 s soft cap with 250 ms pause, 8 s hard WAV cap with ~200 ms carryover) and
  resamples/encodes each to 16 kHz mono 16-bit PCM WAV.
- **Bounded sequential queue** (`SegmentQueue`): one in-flight `/audio` request at a time, pending depth 4
  with a backlog badge at depth 2. One retry with backoff for transient network/502/503/504 (including
  `backend_busy`); timeouts never retried; `422 no_speech` skipped silently without gaps and without
  counting toward the 60-card cap; other validation errors stop the session. Per-request timeout is 30 s
  for segment 1 (cold load, with a warming-up notice) and 12 s afterwards. Limits: 10 minutes / 60 accepted
  segments; overflow stops capture and lets the in-flight item finish.
- **Cards and controls:** `Local model · live segment N` (1-based accepted-card number; internal
  `sequence` remains 0-based), elapsed timer, accepted/skipped counts, cold-start notice, sticky
  microphone-active bar, `aria-live` announcements, near-bottom auto-scroll with a "New translation"
  button/count otherwise. **Stop listening** releases the mic synchronously, flushes the current utterance
  if active speech ≥400 ms, and drains; **Cancel** aborts in-flight and queued work and releases blobs.
  Mode/sub-mode switch, unmount, and tab hide abort; tab hide keeps a persistent return banner; unexpected
  mic disconnect stops capture. Segment blobs are released after upload or discard.
- **Backend `/audio` contract (backward compatible):** optional paired multipart fields
  `client_segment_id` (`^[A-Za-z0-9_-]{1,64}$`) and `sequence` (0–100000); partial pairs and invalid
  values return `422 invalid_request`; both are echoed as nullable fields in `AudioResponse`. ASR calls
  are serialised by a lock with `LINGUATW_ASR_LOCK_TIMEOUT_S` (default 5 s) and return `503 backend_busy`
  on timeout; `request.is_disconnected()` pre-checks return `499 client_disconnected`. `no_speech` remains
  distinct from validation `422`. No server-side session state, persistence, or logging of IDs/content.
- **Privacy/offline:** still only `/health` and `/audio` on the configured local backend; no cloud
  inference/fallback, telemetry, persistence, or logging of audio/transcripts/IDs; Demo mode still makes
  zero requests. Live mode requires a secure context for `AudioWorklet`; Android remains responsive web
  only (no background/screen-lock recording, no APK). Privacy copy and `web/.env.example` updated.
- **Documentation:** new `docs/adr/0006-live-translation-client-vad.md`; updated `docs/DEEPWIKI.md`,
  `docs/EVALS.md`, `README.md`, `FIRST_RELEASE_CHECKLIST.md`, `docs/live-translation-plan-v2.md` status
  and `web/.env.example`.

### Verification summary

- Backend: **101 tests passed** (`pytest -q`, 4.07 s), `ruff check .` clean (11 new tests for the live
  contract, lock timeout and disconnect paths).
- Frontend: `npm run typecheck`, `npm run lint`, `npm run build` clean; **128 tests passed across 9 files**
  (82 new tests vs. the 46 baseline: VAD 20, live capture 18, queue 19, live App flows 20, plus live
  client/error cases). Web Audio and API calls are mocked in these tests.
- Phase 0 latency gate: **not freshly measured / not signed off.** Native Windows `import torch` is
  blocked by an Application Control policy on this host (`runtime_unavailable`). A Linux CPU container
  (Docker Desktop) loaded the real pinned weights (`/health` `models_ready: true`) and served `/audio`
  HTTP 200 with a 5 s English SAPI smoke clip at ~2.3–3.5 s warm total (ASR ~2.0–2.3 s, translation
  ~0.3–0.5 s); the model-cache named volume is ~5x faster than a Windows 9p bind mount. Mandarin speech,
  browser capture/encode timings, AGC/room noise, the 10-minute soak, physical Android, and the live
  end-of-speech → card gate still need a real run. Derived from the prior 20-clip real-model run
  (`eval-20.json`): warm `timing_ms.total` p50 1,731 ms / p95 1,993 ms / max 2,336 ms; adding the normal
  500 ms end-silence wait gives derived end-of-speech→backend p95 ≈ 2.49 s (max ≈ 2.84 s). Details in
  `docs/EVALS.md` §9.
- Not yet verified for Live: real desktop microphone speech, AGC false-trigger/hallucination observations
  in room noise, real 10-minute memory/stability soak, physical Android browser, and a fresh real-model
  live latency run. Keep the flag off until these pass.

## v0.1.0 — MVP developer preview (prototype)

**Status:** Prototype / developer preview, verified on a Windows CPU build host on 2026-12-20. Not a
production or Android release. Maintainers should set the public publication date and tag when publishing
(no git repository existed on the build host, so nothing was committed or tagged).

### What is included

- **Local FastAPI backend (`backend/`)** with `GET /health`, `POST /demo`, `POST /translate`,
  `POST /audio` (multipart PCM WAV), and `GET /openapi.json`. Interactive `/docs` and `/redoc` are
  disabled to avoid CDN assets.
- **Local inference pipeline:** stdlib WAV validation/decoding, digital-silence gate, local
  `openai/whisper-small` (`language="zh"`, `task="transcribe"`), OpenCC `s2twp` conversion to Traditional
  Chinese with honest `traditional_conversion: "opencc-s2twp" | "none"` reporting, and local
  `agentlans/zhtw-en` MarianMT translation. Models load lazily at most once and stay resident.
- **Offline-locked serving by default:** pinned model revisions; only
  `python -m linguatw.setup_models` downloads weights. Serving uses `HF_HUB_OFFLINE=1`,
  `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1` and `local_files_only=True`, and returns structured
  503 errors when models or runtime are unavailable.
- **Truthful readiness and errors:** per-model `installed` / `dependencies_available` / `loaded` /
  `ready` / `state` in `/health`; `{"error": {"code", "message", "retryable"}}` envelope with stable codes
  for invalid audio, limits, unsupported media, no speech, inference failures and missing models/runtime.
- **Mobile-first React 19 + TypeScript (strict) + Vite 8 web UI (`web/`)** with Local backend and
  Demo (offline) modes, browser Web Audio recording (16 kHz mono 16-bit PCM WAV, max 12 s, timer,
  auto-stop), typed API client, error hints, copy buttons, in-memory newest-first conversation history and
  Clear conversation.
- **Honest Demo mode:** 8 hand-written phrases mirrored from backend `services/demo.py`; works with the
  backend and network down; cards labelled "Demo · canned phrase" / "not produced by a model".
- **Privacy posture:** no cloud inference or fallback, no telemetry/analytics/ads, no remote fonts or
  assets, no logging of audio/transcripts/request bodies, explicit CORS allowlist, local-only service
  worker caching of same-origin static shell assets in production.
- **PWA basics:** manifest, locally generated icons from the supplied branding icon, and a production-only
  service worker (`linguatw-shell-v2`) so the app shell and Demo mode load offline after the first visit.
- **Documentation and project hygiene:** rewritten README, `docs/AUDIT.md`, `docs/DEEPWIKI.md`,
  `docs/EVALS.md`, reconstructed `docs/DEVELOPMENT_IMPLEMENTATION.md`, five ADRs, MIT `LICENSE`,
  `.gitignore`, branding README and new vector wordmark, updated first-release checklist, pinned
  requirements and `package-lock.json`.

### Verification summary (see `docs/EVALS.md` for commands and raw results)

- Backend: **90 tests passed**; `ruff check .` clean.
- Frontend: clean `npm ci` (0 vulnerabilities), `npm run typecheck` clean, `npm run lint` clean,
  **46 tests passed** across 5 files, `npm run build` succeeds (JS 254.51 kB / gzip 79.45 kB, CSS 12.88 kB /
  gzip 3.55 kB). The unreachable-backend hint now names the venv interpreter
  (`.\.venv\Scripts\python.exe app.py` in `backend/`).
- Real models: pinned revisions downloaded (~1.2 GiB); `/translate` and `/audio` returned HTTP 200 on CPU;
  OpenCC conversion confirmed; digital silence now returns 422 `no_speech` before ASR.
- 20-clip Taiwan Mandarin smoke evaluation (CC0-1.0 sample derived from Common Voice 22.0 zh-TW):
  corpus CER **0.128**, mean CER 0.131, exact 9/20, mean ASR 1,588 ms, mean total 1,797 ms. This is a
  convenience smoke check, **not** a benchmark.
- Headless Chrome 159 (390 px mobile viewport, fake microphone): production preview recorded, uploaded to
  `/audio`, and rendered a Local result card; Demo mode made **0** network requests; network capture
  showed only local shell assets and `127.0.0.1:8000`; service worker served the shell + Demo mode with
  network emulated offline and backend unreachable.
- Offline serving simulation: backend with outbound proxy env vars pointed at a dead port still returned
  HTTP 200 for `/audio` using cached models. No audio/transcript content appeared in backend logs.

### Known limitations and issues

- **Not an Android app.** Responsive web UI + PWA shell only; no Capacitor wrapper, APK/AAB, on-device
  inference, or airplane-mode phone translation. Physical Android/device testing was not performed.
- **Phone networking is operator-managed.** A phone cannot use the PC's `127.0.0.1`; users need
  `adb reverse` or LAN configuration plus CORS, and microphone capture needs HTTPS or localhost. No TLS
  terminator is bundled. See README.
- **Not streaming.** One clip per recording (12 s client cap); no partial results, VAD, overlap or
  deduplication.
- **ASR/translation quality is unproven.** The 20-clip smoke run exposed homophone/name/number errors and
  literal or wrong translations (e.g. `基隆出發兩天一夜` → "Keelung set out for two bottles of one page.").
  Translation accuracy has no reference metric or human review; the translation model card publishes only
  `eval_loss` 0.9878.
- **Whisper hallucinations on non-speech audio.** Digital silence is gated; tones/noise still produced
  invented English/Chinese captions in headless fake-microphone tests (`字幕製作人Zither Harp`,
  `掌聲` / "applause").
- **Clip boundaries matter.** Headless browser capture fed with a real 3.36 s clip produced different
  transcripts depending on capture timing.
- **Unmeasured:** RAM, GPU/CUDA, battery, concurrency, long sessions. Headless clipboard copy showed
  "Copy failed" (unit tests cover the mocked success path; desktop copy not manually verified).
- **Model/data licensing:** original code/docs are MIT; `openai/whisper-small` is Apache-2.0 and
  `agentlans/zhtw-en` is CC-BY-4.0 (attribution required). Legal review is pending; weights are not
  bundled or committed.
- **No git/CI in the build environment:** no commit, tag, archive, or CI run was produced.

### Upgrade / setup notes

- Run `python -m linguatw.setup_models` once inside `backend/` after installing
  `requirements-models.txt`; otherwise the API reports `not_installed`/`runtime_unavailable` and returns
  503 for inference.
- Default CORS origins cover `localhost`/`127.0.0.1` ports 5173 and 4173. Set `LINGUATW_CORS_ORIGINS` for
  any other origin.

### Next recommended steps

1. Build a committed, reproducible evaluation harness on a lawful, representative Taiwan Mandarin set;
   add translation metrics and human review.
2. Run human desktop and physical Android browser acceptance tests (microphone, `adb reverse`/HTTPS, CORS,
   clipboard, errors).
3. Measure RAM/latency on target hardware, then decide Capacitor vs WASM/on-device runtime before any
   Android release.
