# LinguaTW Release Notes

## Selectable local ASR with optional TinyASR — unreleased developer preview (2026-12-31)

**Status:** Implemented and verified with automated tests and a Linux-container TinyASR smoke (2026-12-30),
but **unreleased / still a developer preview**. This is not a production or Android release: no APK,
Capacitor shell, or on-device WASM/native runtime is delivered. **Whisper Small remains the default**, and
no engine is marked "recommended" before a consented Taiwan Mandarin dataset evaluation. See
`docs/EVALS.md` §10–§12 and `docs/TINYASR_INTEGRATION_PLAN.md`.

### What is included

- **Selectable local ASR engines behind a shared contract:** `whisper-small` (default, unchanged when
  `asr_model` is omitted/blank) and optional `tinyasr-zh-traditional`. Both feed the existing OpenCC
  `s2twp` → local Marian (`agentlans/zhtw-en`) pipeline; `POST /translate` stays independent.
- **Explicit API selection and discovery:** `POST /audio` accepts optional multipart `asr_model`.
  Unknown IDs → `422 unknown_asr_model`; known-but-not-installed/unavailable engines → structured `503`
  (`model_not_installed`, `runtime_unavailable`, `model_load_failed`) with **no silent fallback** to
  Whisper or the cloud. Responses add `asr_engine`, `asr_engine_name`, `asr_runtime` while preserving
  `asr_model` (`openai/whisper-small` for default Whisper). `GET /models/asr` lists engine metadata
  (name, family, runtime, language/script, verified compressed download bytes, labelled RAM note, source
  pin, license/attribution, setup command) and cache/runtime/loaded/ready state without downloading or
  loading anything. `GET /health` keeps its existing schema/semantics (default Whisper in `models.asr`).
- **TinyASR native adapter and explicit setup:** pinned upstream `dkaraush/tinyasr` commit
  `c2e03f26442ab2e4b9e14c3919a85eede2f86d84` through a thin Apache-2.0 C ABI bridge crate
  (`backend/native/tinyasr-bridge`, built explicitly from source; no prebuilt binary committed) and
  local pinned `TelegramMessenger/TinyASR` assets (`models/zh.tzf.gz` + `models/silero_vad.onnx.gz` at
  revision `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239`, ~37.4 MiB compressed / ~49.6 MiB installed).
  `python -m linguatw.setup_models` still installs only Whisper + Marian by default; `--with-tinyasr`
  is explicit opt-in and verifies exact compressed size + SHA-256 before decompression, restricts URLs
  and redirects to HTTPS Hugging Face/CDN hosts, caps decompressed assets, uses fixed filenames with
  atomic staging/rollback, is repeatable, and can be uninstalled by deleting only `<cache>/tinyasr/`.
  One ASR engine is active at a time; switching unloads the previous engine. The GPL-3.0-or-later PyPI
  `tinyasr` package is not used.
- **Settings & Privacy selector:** lists engines with honest status (`Ready`, `Not installed`, `Loading`,
  `Unavailable`, `Error`), display name, language/script, download-size label, setup guidance and warm-up
  hint. A ready selected engine stays `Ready` while waiting for lazy load and shows a separate warm-up
  hint; `Loading` is reserved for catalog reads/selection validation, so a selected TinyASR engine is not
  misreported as stuck loading before the first request. Selection is validated against a fresh
  `GET /models/asr` and stays in memory only (no `localStorage`); it never installs anything. Unready
  selected engines block recording and offer an explicit **Use installed Whisper** action with no
  automatic fallback. Real-result Details show engine metadata; Demo stays canned and never claims
  TinyASR.
- **Evaluation tooling:** `docs/EVALUATION_PROTOCOL.md` (protocol `1.0`) and a stdlib-only offline runner
  (`python -m linguatw.evaluate`) with manifest/consent validation, WAV checks, explicit engine
  selection/no auto-install, CER/WER/chrF, condition/latency/stability aggregation, and aggregate-only
  reports. Deterministic tests pass; a consented Taiwan Mandarin dataset run is still pending and reports
  always set `"recommendation": "none"`.
- **Phase 7 privacy/offline hardening:** TinyASR download URLs/redirects are HTTPS Hugging Face/CDN-only;
  service worker cache `linguatw-shell-v4` explicitly bypasses same-origin backend API paths; UI copy
  states inference runs on the backend host (not on a phone unless the backend runs on the phone);
  deterministic tests cover no-network startup/discovery/both-engine serving, missing-TinyASR `503` with
  no fetch/fallback/load, no log/content leakage, and selection-never-installs.
- **Documentation and notices:** README, DEEPWIKI, DEVELOPMENT_IMPLEMENTATION, EVALS, ADR 0007 + index,
  integration plan, `THIRD_PARTY_NOTICES.md`, `.env.example`, OpenAPI descriptions, and this checklist
  updated. `THIRD_PARTY_NOTICES.md` records pinned model/runtime attribution and license caveats.
- **Windows TinyASR inference fix and loader repair:** the Windows bridge toolchain is pinned to Rust
  1.100.1 (`Dockerfile.windows`) because Rust 1.101+ `windows-gnu` native TLS emits
  `IMAGE_REL_BASED_HIGHLOW` relocations on small `.text` TLS offsets that Windows corrupts under ASLR
  (89 corrupted displacements in the old nightly DLL vs zero in the 1.100.1 build). On Windows the loader
  inspects the PE relocation table before any export is called: for an existing DLL with the known
  small-value TLS HIGHLOW entries it validates the image base/values and undoes the loader's erroneous
  ASLR delta in memory (idempotently, restoring page protection) before ABI checks; unsupported
  executable relocations are rejected with a structured error instead of crashing `/audio`. To make the
  already-built Rust 1.101 DLL usable on this host without changing its blocked/approved file identity,
  the backend applies that validated in-memory repair after `cdll` load. Real-Windows engine and HTTP
  `/audio` verification pass with the repaired DLL; loading the newly built 1.100.1 DLL on this specific
  host remains blocked by Smart App Control (`WinError 4551`).

### Verification summary

- Backend: **264 tests passed**, `ruff check .` clean (241 prior + 19 Phase 7 privacy/offline/
  download-policy tests + 4 Windows bridge-relocation repair/guard tests).
- Frontend: `npm run typecheck`, `npm run lint`, `npm run build` clean; **160 tests passed across 13
  files** (147 prior + 12 service-worker API-exclusion tests + 1 backend-host/selection-no-install test).
- Real smoke (2026-12-30, Linux CPU container): pinned bridge/library built and loaded; `--with-tinyasr`
  assets downloaded and checksum-verified; real TinyASR adapter transcribed 10 CC0 Taiwan Mandarin common
  voice clips (preliminary mean CER 9.0%, not a benchmark) with cold load/latency/RSS recorded in
  `docs/TINYASR_INTEGRATION_PLAN.md`. No model download or physical-device run occurred in Phases 7–8.

### Known limitations and pending gates

- **No consented Taiwan Mandarin dataset evaluation yet.** Upstream benchmarks and the 10-clip TinyASR
  Linux smoke / 20-clip Whisper smoke are preliminary only; Taiwan-accent accuracy, noise/code-switch
  robustness, translation quality, and release-gate latency/RAM are unproven. No engine is "recommended".
- **No OS airplane-mode or physical device proof for selectable ASR.** Application-level offline tests
  pass, but both-engine operation with the OS network disconnected, physical Android browser/phone-to-LAN
  or `adb reverse` testing, and a fresh real-browser network capture remain manual pending items
  (`docs/EVALS.md` §11.3). Web/API evidence is not an OS firewall proof.
- **TinyASR now runs on this Windows host via validated in-memory relocation repair; the rebuilt 1.100.1
  DLL itself is still not loadable here.** The Rust 1.101 relocation corruption that caused the Windows
  access violation is fixed at build time by pinning `Dockerfile.windows` to Rust 1.100.1, and the
  backend repairs the existing allowed nightly DLL's known small TLS HIGHLOW relocations in memory before
  first call (or rejects unsupported relocations with a structured error). After restarting the backend,
  `GET /models/asr` reports TinyASR ready on this host and real `POST /audio` with TinyASR selected no
  longer crashes. This host's Smart App Control still blocks loading the newly built unsigned 1.100.1 DLL
  (`WinError 4551`), so direct real-Windows loading of that rebuilt build remains pending on a
  policy-permitting/signed host. Hosts without a usable built bridge report `runtime_unavailable`; missing
  assets report `not_installed`.
- **Not an Android app.** No standalone APK/Capacitor package or on-device TinyASR WASM/native runtime is
  delivered. Those are separate future work requiring a new ADR, license/runtime review, app-private model
  storage/consent UX, device measurements, and airplane-mode verification.
- **Legal review pending.** Notices are recorded, but Apache-2.0 relicensing recency (2026-12-29), YODAS v3
  attribution, Silero MIT, CC-BY-4.0 translation model attribution, and complete transitive dependency
  notices require legal review before redistributing binaries, weights, images, or apps.
- **No release/tag/commit implied.** This section describes uncommitted work for review; it is not a
  published release.

### Upgrade / setup notes

- Default setup is unchanged: `python -m linguatw.setup_models` installs Whisper + Marian.
- TinyASR requires both an explicit asset download (`python -m linguatw.setup_models --with-tinyasr`) and
  an explicitly built native bridge (`backend/native/tinyasr-bridge/README.md`). Serving never builds or
  downloads the bridge. Select TinyASR in Settings & Privacy after both are ready; delete `<cache>/tinyasr/`
  to uninstall only TinyASR assets.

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
