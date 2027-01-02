# LinguaTW First Release Checklist

Check items only after verification. Do not mark roadmap goals complete based on the scaffold.
Verified items below were executed on 2026-12-20, with Live (beta) automated additions on 2026-12-21 and
selectable ASR/TinyASR additions on 2026-12-30/31; evidence is in `docs/EVALS.md` and
`docs/TINYASR_INTEGRATION_PLAN.md`. This release is a **developer preview / prototype** (see Release
decision). TinyASR remains optional and no engine is marked "recommended".

## Repository hygiene
- [ ] Confirm repo name, description, topics, and visibility. *(No git repository/remote exists on the build host.)*
- [x] Scan for secrets, tokens, personal data, recordings, and private transcripts. *(Secret-pattern scan over 95 source files: no matches; no audio/env/binary files in the source tree.)*
- [x] Confirm `.gitignore` excludes model weights, datasets, caches, audio, and env files. *(`.gitignore` added and reviewed; `.env.example` files explicitly re-included.)*
- [ ] Review MIT license scope and third-party notices/terms. *(`LICENSE` added; `THIRD_PARTY_NOTICES.md` records pinned models, runtime/dependency attribution, and caveats; complete transitive notices and legal review pending.)*
- [x] Confirm README claims match implementation. *(README rewritten with verified vs. unverified table and known limitations.)*
- [ ] Add maintainer contact/support route. *(Not added; use repository issues when published.)*

## Build and installation
- [x] Verify clean frontend install and build. *(`npm ci` exit 0, 0 vulnerabilities; typecheck/lint pass; **160 tests / 13 files** pass on 2026-12-31 incl. selectable ASR + Live beta; `npm run build` succeeds. Earlier: 147 on 2026-12-31 Phase 5, 128 on 2026-12-21, 46 on 2026-12-20.)*
- [x] Verify backend setup on Windows. *(CPython 3.12.16 venv; requirements installed; **264 tests** + ruff pass on 2027-01-01; Whisper/TinyASR API runs verified on the host; loading a newly built unsigned Windows TinyASR DLL is blocked by host Smart App Control, so the existing allowed DLL runs via validated in-memory relocation repair and direct load of the rebuilt 1.100.1 DLL remains pending on a policy-permitting host; Linux container smoke also ran.)*
- [x] Verify backend setup on Linux. *(Linux CPU container via Docker Desktop 4.103.0: image builds, `/health` `models_ready: true`, 101 tests + ruff pass in container, real `/audio` HTTP 200 for an English 5 s smoke clip at ~2.3–3.5 s warm. macOS and real Mandarin speech still unverified.)*
- [x] Test `/health`, `/demo`, `/translate`, and `/audio`. *(Live backend: /health 200, /demo 200, /translate 200, /audio 200 with real clip; error paths via HTTP + tests.)*
- [x] Document model download, cache, disk/RAM needs, and first-run steps. *(README + DEEPWIKI + `.env.example`: pinned revisions, ~1.2 GiB cache size, `python -m linguatw.setup_models`; RAM not measured and marked unverified.)*
- [x] Pin or document tested dependency/model versions. *(`requirements*.txt`, `package-lock.json`, pinned model revisions in config; versions listed in `docs/AUDIT.md`/`EVALS.md`.)*

## Functional QA
- [x] Microphone permission grant/denial states. *(Denial/insecure-context error handling covered by automated tests; granted fake-device capture exercised in headless Chrome. Physical device permission prompt not tested.)*
- [x] Recording start/stop and upload errors. *(Automated tests: start/stop, auto-stop at 12 s, unmount/mode-switch cancellation, upload failure hint; headless smoke recording uploaded successfully.)*
- [x] Empty, invalid, short, and unsupported audio handling. *(Automated tests for empty/malformed/non-PCM/bit-depth/channels/rate/too-short/too-long/too-large/wrong-MIME/digital-silence; live HTTP checks for 415, 422 no_speech and 422 invalid_request.)*
- [x] Traditional Chinese and English display correctness. *(Headless mobile screenshots reviewed; Traditional Chinese and English cards render with correct glyphs; separate translation-accuracy item remains unchecked.)*
- [ ] Responsive narrow-screen/Android browser layout. *(390 px mobile viewport verified in headless Chrome; physical Android browser not tested.)*
- [x] Backend unavailable state and recovery. *(Automated tests for unreachable offline state, Retry, health refresh, Open Demo mode; offline shell test showed "Unreachable" UI.)*
- [x] Demo clearly distinguished from real inference. *(Cards labelled "Demo · canned phrase" / "Fixed demo phrase · not produced by a model"; Local cards labelled "Local model"; unit tests assert labels.)*

## Offline and privacy
- [x] Capture network traffic and confirm no cloud inference calls. *(CDP capture listed only localhost:4173 assets and 127.0.0.1:8000 `/health` + `/audio`; Demo mode made 0 requests.)*
- [x] Verify no analytics/telemetry uploads audio or transcripts. *(Network capture + source review: no analytics/telemetry code; no external requests; backend logs contain no content.)*
- [x] Document audio, transcript, model cache, and log storage. *(DEEPWIKI §5 + README + privacy card: in-memory audio/transcripts, model cache at `~/.cache/linguatw/models`, content-free access logs.)*
- [x] Verify retention and deletion behavior. *(History is React state only, newest first, cleared by Clear conversation/reload; automated tests cover Clear; no localStorage/IndexedDB/cookies for user content; audio not written to disk.)*
- [ ] Test inference after setup with internet disconnected. *(Application-level offline simulation passed via dead outbound proxies + offline PWA shell; true OS-level internet disconnection not performed.)*
- [x] Disclose setup-time downloads/network requirements. *(README, privacy card, `/health` `setup_command`/`download_allowed`, `.env.example`, `setup_models.py` output.)*
- [ ] Test phone-to-backend networking; don't assume phone localhost reaches PC. *(README/UI document the limitation and `adb reverse`/LAN/HTTPS options, but no phone test was run.)*

## Quality and performance
- [ ] Build lawful representative Taiwan Mandarin test set. *(Only a 20-clip CC0 smoke sample was used; not representative and not committed.)*
- [ ] Measure ASR CER/WER and document method. *(Only a 20-clip smoke check: corpus CER 0.128, 9/20 exact; method documented in `docs/EVALS.md` §4 but not a full benchmark.)*
- [ ] Evaluate translation with metrics plus human review. *(Not done; only qualitative inspection showing literal/wrong outputs.)*
- [ ] Test accents, noise, code-switching, names, numbers, common phrases. *(Only 20 short read-speech clips; failures on names/numbers observed.)*
- [ ] Measure latency, throughput, memory, and model size. *(CPU latency and 1.2 GiB model cache recorded on one host; RAM/throughput/battery/GPU not measured.)*
- [ ] Publish device/model/config details and results. *(Basic host/device/model/revision noted; no formal benchmark report.)*
- [ ] Define release gates based on measured results. *(Recommended next steps listed in `docs/EVALS.md` §8; gates not yet calibrated on measurements.)*

## Selectable ASR / optional TinyASR — opt-in gate

Whisper Small remains the default; TinyASR is optional and explicitly selected only after the operator
builds the pinned bridge and runs the explicit asset setup. No engine is marked "recommended" until the
real Taiwan Mandarin evaluation passes. Do not claim Android/APK support from this feature.

- [x] Whisper default and regression parity; explicit `asr_model` selection; unknown ID → structured `422 unknown_asr_model`; known unready → structured `503` with no fallback; `/health` backwards compatible; `/translate` unchanged. *(264 backend tests + ruff, 2027-01-01.)*
- [x] Shared ASR registry/Whisper adapter/real TinyASR local adapter; one active ASR engine with safe switching; no path/content leakage; inference and readiness make no network calls. *(Backend tests incl. Phase 7 19-test privacy/offline suite.)*
- [x] `GET /models/asr` metadata/readiness (no downloads/loads/paths); OpenAPI documents selection/discovery and license/attribution metadata; result engine metadata shown in UI. *(Backend/frontend tests + real Linux smoke.)*
- [x] Explicit `--with-tinyasr` setup only; checksum/size verification before decompression; URL/redirect allowlist; atomic staging/rollback; repeatable verify; isolated uninstall; default setup never downloads TinyASR. *(Backend tests + Linux smoke; no weights/binaries committed.)*
- [x] Settings selector/readiness states, record-blocking for unready engine, explicit "Use installed Whisper" with no automatic fallback, session-only preference, old-backend/malformed-catalog handling, Demo never claims TinyASR. *(160 frontend tests / 13 files, typecheck/lint/build clean, 2026-12-31.)*
- [x] Privacy/offline automated checks: no cloud fallback/telemetry/persistence, content-free logs, service worker bypasses API paths, engine selection never installs, missing TinyASR returns 503 with no fetch/fallback. *(Phase 7 tests + docs/EVALS §11.)*
- [x] Taiwan Mandarin evaluation protocol + offline runner with deterministic tests; reports carry no recommendation. *(docs/EVALUATION_PROTOCOL.md; 84 evaluation tests.)*
- [x] Documentation, release notes, checklist, `.env.example`, OpenAPI, and `THIRD_PARTY_NOTICES.md` updated. *(Phase 8, 2026-12-31.)*
- [ ] Real consented Taiwan Mandarin dataset run under protocol `1.0` for both engines; no "recommended" label before it passes. *(Pending user-supplied/approved dataset; earlier 10/20-clip smokes are preliminary.)*
- [ ] Physical OS airplane-mode-after-setup run for both installed engines (application-level offline tests passed only).
- [ ] Physical Android browser/phone-to-LAN or `adb reverse` test for selectable ASR; backend host vs phone wording verified in UI/tests only.
- [x] Windows TinyASR inference root cause fixed and guarded: Rust 1.101+ `windows-gnu` native TLS emitted 89 HIGHLOW `.text` relocations that Windows corrupted under ASLR; `Dockerfile.windows` now pins Rust 1.100.1 (0 such relocations), and the backend validates the PE image base/relocations and repairs the existing DLL's known small TLS HIGHLOW entries in memory before ABI checks (unsupported executable relocations are rejected with a structured error). Real-Windows `/models/asr` ready state and `/audio` with TinyASR selected verified on this host after backend restart; 1.100.1 DLL also passed Wine smoke. *(264 backend tests + ruff.)*
- [ ] Load the rebuilt Rust 1.100.1 Windows TinyASR DLL directly on a policy-permitting/signed Windows host. *(This host's Smart App Control blocks newly built unsigned DLLs with `WinError 4551`; the existing allowed nightly DLL is the one running through validated in-memory repair.)*
- [ ] Legal review of TinyASR/model/relicensing, Silero MIT, CC-BY-4.0 attribution, YODAS v3, and complete transitive notices before redistributing binaries/images/weights.

## Live translation (beta) — opt-in gate

Live (beta) is compiled only with `VITE_LINGUATW_LIVE_MODE=true` (default `false`; Single clip remains
selected on load). Do not enable it by default or call it released until the manual items below pass.

- [x] Backend live contract: paired `client_segment_id`/`sequence`, validation 422s, nullable echo fields, `no_speech` vs validation codes, `503 backend_busy` ASR lock timeout, `499 client_disconnected`, no content/ID logging. *(101 backend tests + ruff clean, 2026-12-21.)*
- [x] Client VAD, live capture lifecycle, sequential queue, retry/no-timeout-retry rules, skip/overflow/60/10-minute limits, and UI numbering/accessibility. *(128 frontend tests with mocked Web Audio/API, 2026-12-21; typecheck/lint/build clean.)*
- [x] Privacy/offline source review for live mode. *(Only `/health` and `/audio`; no cloud fallback, telemetry, persistence, or logging of audio/transcripts/IDs; segment blobs released after upload/discard; Demo mode unchanged and zero-request.)*
- [ ] **Phase 0 latency gate freshly measured with real models**: warm 3–6 s utterances end-of-speech → card p95 ≤ 4.0 s (≤500 ms VAD + ≤3.5 s encode/backend/render). *Not run on 2026-12-21: `import torch` blocked by host policy; only a derived estimate from the 2026-12-20 20-clip run exists (see `docs/EVALS.md` §9).*
- [ ] Real desktop microphone session: permission, 3–6 s utterances, no clipped words, Stop flush, Cancel, immediate restart, no mic leak after hide/switch/unmount. *(Not run; automated tests use mocks.)*
- [ ] `getUserMedia` `autoGainControl: false` vs `true` check and room-noise false-trigger/`no_speech`/hallucination observation (fan/TV/typing). *(Not run.)*
- [ ] Real 10-minute memory/stability soak with repeated utterances. *(Automated accelerated limit test passes; no real-time soak.)*
- [ ] Physical Android browser live session over `adb reverse`/HTTPS (responsive web only; no background recording/APK). *(Not run.)*
- [ ] Fresh real-model live E2E network capture confirming only shell assets, `/health`, `/audio`. *(Covered by code/tests but not re-captured in a live real-model session on 2026-12-21.)*

## Android release (if claiming Android support)
Currently **not claimed**: responsive web UI + PWA shell only. Live (beta) and selectable ASR/TinyASR do
not change this: microphone capture is in a mobile browser only, requires a secure context, stops when the
tab is hidden, and there is no background/screen-lock recording, APK, or on-device WASM/native runtime.
Standalone APK/Capacitor packaging and an on-device TinyASR runtime are separate future work requiring a
new ADR, license/runtime review, app-private storage/consent UX, device measurements, and airplane-mode
verification.
- [ ] Package UI in native shell or native app.
- [ ] Select and validate on-device inference runtime.
- [ ] Test microphone lifecycle, permissions, interruptions, foreground/background.
- [ ] Verify model storage and first-run setup.
- [ ] End-to-end airplane mode/no-network test.
- [ ] Test multiple Android devices and OS versions.
- [ ] Produce signed APK/AAB and privacy/install documentation.

## GitHub release
- [x] Review README and screenshots; label concept vs real captures. *(Concept table explicitly labelled; no real captures are presented as product screenshots; smoke observations documented in `docs/EVALS.md`.)*
- [x] Update release date, changes, known issues, validation. *(`RELEASE_NOTES.md` updated for v0.1.0 developer preview with verification summary, limitations and next steps; public publication date to be set by maintainer.)*
- [ ] Create version tag (e.g. `v0.1.0`) and attach source archive. *(No git repository on build host.)*
- [ ] Verify issue/PR templates and Code of Conduct. *(Code of Conduct exists; issue/PR templates were absent and not added.)*
- [ ] Confirm CI passes if configured. *(No CI configuration exists.)*
- [ ] Add checksums for binaries if published. *(No binaries/weights are published in the repository.)*
- [x] State prototype status and invite focused feedback. *(README, RELEASE_NOTES and this checklist state prototype/developer-preview status and list next steps.)*

## Release decision
- [x] **Prototype release only:** limitations disclosed in README/release notes. *(Suitable as a source-only developer preview handoff; see `docs/EVALS.md` for unverified items.)*
- [ ] **Production offline Android:** applicable Android, privacy, model, and performance checks verified.
