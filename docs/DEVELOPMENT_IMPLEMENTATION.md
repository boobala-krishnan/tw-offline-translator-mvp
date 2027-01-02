# LinguaTW Development & Implementation Plan (Reconstructed)

> **Provenance notice.** The original `docs/DEVELOPMENT_IMPLEMENTATION.md` referenced by `AGENTS.md` was
> **not present** in the supplied package (there was no `docs/` directory at all). This file was
> reconstructed **after** implementation from `AGENTS.md`, the supplied OpenCode master prompt, and the
> delivered code/docs, so that the repository has the source-of-truth plan its own instructions expect.
> It is a faithful statement of requirements and acceptance gates, not a recovered original document.
> Where an earlier unrecorded version may have differed, the implemented behaviour in code and
> `docs/DEEPWIKI.md` is authoritative and all such choices are recorded in `docs/adr/` and `docs/AUDIT.md`.

## 1. Mission and user flow

LinguaTW is an open-source, privacy-focused Taiwan Mandarin (`zh-TW`, Traditional Chinese) → English
speech translator MVP. Target flow:

1. User opens the app on an Android phone (or desktop browser).
2. User taps Start recording and grants microphone permission.
3. App captures a short audio clip in the browser.
4. A local ASR model transcribes Taiwan Mandarin into Traditional Chinese (Whisper Small by default;
   optional TinyASR only when explicitly selected and installed).
5. A local translation model translates the transcript into English; OpenCC `s2twp` normalises the
   transcript to Traditional Chinese (Taiwan) between ASR and translation.
6. App displays paired Chinese/English conversation cards; user can copy text or clear history.
7. Demo mode lets users explore the UI without microphone, backend, models or network, clearly labelled
   as canned output.

## 2. Non-negotiable requirements

### Offline and privacy
- Internet may be used only during development and explicit first-time model acquisition
  (`python -m linguatw.setup_models`), clearly disclosed and user-invoked.
- During translation there must be no cloud inference, hosted API, analytics, telemetry, remote font,
  silent online fallback, or CDN dependency.
- Serving defaults to offline-locked model loading; after setup, model loading and inference must require
  no outbound network.
- Do not persist raw audio or transcripts by default; conversation history stays local/in memory with a
  clear delete action. Never log audio, transcripts, credentials or other sensitive content.
- "Offline Ready" may be shown only when required models and runtime are installed and verified; health
  must tell the truth about installed / runtime / loaded states.

### Mobile-first frontend
- React + TypeScript (strict) + Vite, mobile-first layout usable on Android browser.
- Separate API client, audio capture/WAV encoding, UI components and state orchestration; typed API
  types matching backend schemas.
- Clear mode distinction (Local backend vs Demo offline); Demo output labelled "not produced by a model".
- Microphone permission grant/denial and other errors handled with actionable messages; release tracks on
  stop/cancel/mode switch/unmount; prevent duplicate sessions and stale async results; auto-stop at a
  documented maximum; never claim live streaming.
- PWA manifest and offline app-shell caching that does not intercept the API or cross-origin requests.
- Accessible touch targets, visible focus, live-region announcements.
- Configurable API base URL via `VITE_LINGUATW_API_BASE_URL`.

### Local backend
- FastAPI with Pydantic schemas; handlers separate from services; model manager loads each model at most
  once and reuses it; CPU fallback for device selection.
- Pinned model IDs/revisions and configuration via `LINGUATW_*` env variables, not hard-coded local paths.
- Validate audio media type, size, format and duration; decode through a documented path with no leftover
  temporary files; structured error envelope with stable codes.
- Endpoints: `GET /health`, `POST /demo`, `POST /translate`, `POST /audio` (multipart), `GET /openapi.json`.
  Disable CDN-backed docs pages.
- CORS allowlist (no wildcard); no wildcard credentials.
- Tests that do not require downloading weights for unit/integration coverage; optional manual/real-model
  verification must be documented with exact results.

### Models/datasets
- Verify model cards, revisions, licenses, formats and runtime requirements before adoption; record in
  audit. Do not invent model IDs, licenses, benchmarks or dataset fields.
- Dataset material is for evaluation/training, not a runtime engine; check licenses before downloading or
  redistributing. Do not commit weights, datasets, audio, credentials or build artifacts.

### Selectable ASR / optional TinyASR (ADR 0007)
- Whisper Small remains the default and unchanged when `asr_model` is omitted/blank. TinyASR is an
  **optional, explicitly user-selectable** local engine, never a replacement and never "recommended"
  before Taiwan Mandarin evaluation.
- `/audio` accepts an explicit validated `asr_model`: unknown ID -> structured `422 unknown_asr_model`;
  known but unready/unavailable -> structured `503`; no silent fallback to Whisper or a cloud service.
  `GET /models/asr` exposes engine metadata and cache/runtime readiness without downloading or loading
  anything. `/health` keeps reporting default Whisper readiness; `/translate` stays independent.
- Setup remains explicit: `python -m linguatw.setup_models` installs Whisper + Marian;
  `--with-tinyasr` additionally downloads the pinned TinyASR zh pack + Silero VAD after exact size and
  SHA-256 verification. Selecting an engine never installs or downloads anything. No weights or
  prebuilt native libraries are committed.
- At most one ASR engine is loaded at a time (switch unloads the previous engine); TinyASR inference
  runs only from local files through the pinned C ABI bridge. The PyPI `tinyasr` package
  (GPL-3.0-or-later) is not used.
- Settings & Privacy shows engine name, language/script, size, and honest state (`Ready`, `Not
  installed`, `Loading`, `Unavailable`, `Error`); recording is blocked when the selected engine is
  not ready, with an explicit "Use installed Whisper" action and no automatic fallback. Ready engines
  load lazily on the next translation: they keep a `Ready` badge plus a separate warm-up hint, while
  `Loading` is used only during catalog reads/selection validation. Engine metadata is shown in
  real-result Details; Demo remains canned and never claims TinyASR.
- Privacy/offline: no cloud inference/fallback, telemetry, implicit downloads, audio/transcript
  persistence, or content logging. The service worker excludes API paths. Selection is session-only
  (no `localStorage`).

### Android
- Do not add Capacitor/APK blindly. Choose packaging/on-device runtime only after measurements. Until then
  state clearly that Android support is a responsive web UI (PWA shell) requiring a reachable local backend
  and secure context for the microphone. The selectable-ASR feature does not deliver an APK: standalone
  APK/Capacitor packaging and on-device TinyASR WASM/native runtimes are separate future work requiring a
  new ADR, license/runtime review, app-private model storage/consent UX, measurements, and device tests.

## 3. Architecture (as implemented)

- **Browser:** `web/src/App.tsx` orchestrates mode, connection health, recording state machine, in-memory
  history and error UI. `api/client.ts` provides typed fetch wrappers with timeouts and error mapping.
  `audio/recorder.ts` + `audio-worklet.js` + `wav.ts` capture and encode 16 kHz mono 16-bit PCM WAV.
  `demo/phrasebook.ts` mirrors backend demo phrases. `public/sw.js` caches same-origin shell assets in
  production only.
- **Backend:** `linguatw/main.py` (`create_app`) wires CORS, errors and routes; `services/pipeline.py`
  orchestrates audio → decode → silence gate → selected ASR engine → OpenCC `s2twp` → Marian → response
  with engine metadata; `services/asr.py` defines the `AsrEngine` protocol, engine descriptors, and the
  stable-ID registry (`whisper-small` default, `tinyasr-zh-traditional` optional);
  `services/manager.py` checks cache, resolves engine IDs, lazily loads and keeps at most one ASR engine
  active with locking/switching; `services/engines.py` wraps Transformers Whisper/Marian with
  `local_files_only` and the `TinyAsrEngine` adapter; `services/tinyasr_bridge.py` is the ctypes wrapper
  around the explicitly built native C ABI bridge; `tinyasr_assets.py` pins/verifies/installs TinyASR
  assets; `services/runtime.py` probes imports/device; `audio/wav.py` validates/decodes WAV; `config.py`
  holds pinned settings (including TinyASR revision/assets/licence notice), offline locks, and validation
  caps; `setup_models.py` is the sole network command (`--with-tinyasr` opt-in).
- **Evaluation tooling:** `linguatw/evaluate.py` (stdlib-only offline runner),
  `evaluation_metrics.py` (CER/WER/chrF/statistics), and `evaluation_report.py` implement
  `docs/EVALUATION_PROTOCOL.md`; no engine is marked recommended until a consented Taiwan Mandarin
  dataset run passes the protocol gates.
- **Frontend:** `asr.ts` status helpers; `api/client.ts` sends `asr_model` and reads `/models/asr`;
  `SettingsSheet.tsx` provides the speech-recognition model selector/status; `EntryCard.tsx` shows engine
  metadata; Live/single flows propagate the selected engine; `public/sw.js` (`linguatw-shell-v4`)
  bypasses backend API paths. Service worker and UI text distinguish the backend host from a phone client.
- Contracts and ADRs: `docs/DEEPWIKI.md`, `docs/adr/0001`–`0007`, `THIRD_PARTY_NOTICES.md`.

## 4. Phase gates, acceptance criteria, and verified status

> The phases below are the original MVP delivery gates (2026-12-20/21). The later selectable-ASR/TinyASR
> feature has its own Phases 0–8 (2026-12-30/31) recorded in outline after §4 and in detail in
> [`docs/TINYASR_INTEGRATION_PLAN.md`](TINYASR_INTEGRATION_PLAN.md).

Status legend: **Done** (verified on build host, see `docs/EVALS.md`), **Not done** (clearly outstanding).

### Phase 0 — Audit and architecture
**Acceptance:** inventory existing artifacts, identify missing scaffold, verify model/dataset candidates
and licenses, record risks, write audit + ADRs + this plan before major work.
**Status: Done.** `docs/AUDIT.md`, `docs/adr/`, this reconstructed file. Audit confirmed the package had
docs/assets only and that README described non-existent code.

### Phase 1 — Frontend quality
**Acceptance:** reusable typed components; typed configurable API client; Demo mode labelled and working
without backend; recording lifecycle guards and error handling; local clearable history; PWA manifest and
app-shell caching; responsive mobile-first layout; automated tests + typecheck/lint/build pass.
**Status: Done (desktop/headless Chrome and unit tests).** 46 tests, typecheck/lint/build clean;
headless-Chrome mobile smoke exercised Local recording (fake mic), Demo mode with 0 requests, and offline
PWA shell reload. **Not verified:** physical Android browser, real desktop clipboard copy, real human mic.

### Phase 2 — Local inference API
**Acceptance:** stable schemas/errors; lazy load-once model manager; local Whisper + OpenCC + local Marian;
offline-locked serving after explicit pinned setup; CPU fallback; no content logging; tests cover states,
errors and validation; real-model smoke evidence.
**Status: Done on build host (CPU).** 90 tests + Ruff clean; both models downloaded via setup command and
ran real `/translate` and `/audio`; dead-proxy serving test and network capture; silence gate added after
observing digital-silence hallucination. **Not verified:** GPU, concurrency/load, memory, OS-level network
disconnection.

### Phase 3 — Dataset and baseline evaluation
**Acceptance (original gate):** inspect corpus fields/license/language/attribution; reproducible
preprocessing, dedup, split scripts; evaluate ASR and translation separately; record metrics and failure
examples; no fine-tuning before reproducibility.
**Status: Partial / smoke only.**
- Done: verified and used a CC0-1.0 Taiwan Mandarin sample dataset; ran a 20-clip ASR smoke check with
  reproducible metric definition and recorded exact results/failures (`docs/EVALS.md` §4); recorded
  translation output qualitatively.
- Not done: committed/reproducible preprocessing & evaluation harness, deduplication/splits, larger
  representative test set, reference translation metrics, human review, fine-tuning. COCT / NTU ML2021
  leads from the old README were not verified or used.

### Phase 4 — Android offline deployment
**Acceptance:** select Capacitor/native vs WASM based on measurements; implement Android mic capture and
on-device local inference; app-private model storage/setup/readiness/storage checks; remove dependency on
a development PC backend; verify full translation in airplane mode after setup.
**Status: Not done (explicitly deferred).** ADR 0004 records the decision not to wrap blindly. Delivered
only responsive web + PWA shell. No APK/AAB, no on-device runtime, no Android device test, no airplane-mode
proof.

### Phase 5 — Quality and performance
**Acceptance:** benchmark latency, RAM, CPU/GPU, battery, model size on target devices; test noisy/quiet
speech, chunk boundaries, overlap/dedup, long sessions; document measured results and limitations.
**Status: Partial (desktop CPU timings only).** Recorded warm ASR ~1.4–2.1 s per 2–4.6 s clip, translation
~0.2 s, first-request load overhead, ~1.2 GiB cache size on the build host; observed clip-boundary and
non-speech hallucination failure modes. **Not measured:** peak RAM, battery, GPU, Android devices, long
sessions, overlap/dedup (not implemented).

### Phase 6 — Release handoff
**Acceptance:** reproducible source/build instructions; model manifest/licenses/sizes/storage needs;
test report, device matrix and offline checklist; known limitations; honest release notes/checklist.
**Status: Done for prototype handoff (not for Android release).** README, RELEASE_NOTES,
FIRST_RELEASE_CHECKLIST (only verified items checked), LICENSE, `.gitignore`, branding README/wordmark,
docs suite. Android device matrix/APK items remain unchecked. At that original MVP handoff no git
repository existed on the build host, so nothing was committed or tagged then (the current repository is
under git with the feature work tracked in commits/status).

### Selectable ASR / TinyASR feature phases (2026-12-30 to 2026-12-31)

Detailed facts, measurements, and caveats live in `docs/TINYASR_INTEGRATION_PLAN.md` and
`docs/EVALS.md` §10–§12; the phase table there is authoritative.

- **Phase 0 — Audit/baseline/decision:** Done. ADR 0007 and integration plan record pinned upstream
  TinyASR commit/model revisions, sizes/hashes, licenses, runtime options, and rejection of the
  GPL-3.0-or-later PyPI binding.
- **Phase 1 — ASR abstraction/registry/Whisper adapter:** Done. Whisper default parity preserved.
- **Phase 2 — TinyASR bridge, explicit setup, real adapter:** Implemented and smoke-verified in Linux
  (pinned Rust core/C ABI; checksum-verified `--with-tinyasr` assets; 10-clip Linux smoke with measured
  CER/latency/RSS). The original Windows DLL had a Rust 1.101 `windows-gnu` TLS relocation fault; it is
  fixed at build time by pinning `Dockerfile.windows` to Rust 1.100.1, and the backend loader validates
  the PE table and repairs the known small TLS HIGHLOW entries of an existing DLL in memory before ABI
  checks (unsupported executable relocations are rejected with a structured error; see `docs/EVALS.md`
  §12.5). The existing allowed DLL now runs TinyASR on this Windows host; loading the newly built
  unsigned 1.100.1 DLL here remains blocked by Smart App Control (`WinError 4551`).
- **Phase 3 — `/audio asr_model` + `/models/asr`:** Done. Structured `422 unknown_asr_model`, structured
  `503` for unready/unavailable selected engines, no fallback, response engine metadata, `/health`
  compatibility, discovery never downloads/loads, OpenAPI documented.
- **Phase 4 — Setup lifecycle/checksums/uninstall docs:** Done. Explicit opt-in, exact compressed size
  and SHA-256 before decompression, 512 MiB decompressed cap, fixed filenames, atomic swap/rollback,
  repeatable verification, TinyASR-only uninstall, no weights committed.
- **Phase 5 — Frontend selector/status/metadata:** Done. Settings & Privacy selector/readiness states,
  record-blocking with setup guidance, explicit "Use installed Whisper" with no automatic fallback,
  session-only preference, result metadata, old-backend/malformed-catalog handling, Demo unchanged.
- **Phase 6 — Taiwan Mandarin evaluation protocol + offline runner:** Done as tooling/tests. Protocol
  `1.0` and stdlib-only runner with manifest/WAV validation, explicit selection/no auto-install,
  CER/WER/chrF, condition/latency/stability aggregation, aggregate-only report. **No consented dataset
  run yet; no engine is "recommended".**
- **Phase 7 — Privacy/offline/security/Android-readiness audit:** Done (automated). URL/redirect
  allowlist for TinyASR downloads, service-worker API-path exclusion, backend-host vs phone wording,
  and deterministic no-network/missing-TinyASR/no-fallback/no-leak tests. Physical airplane-mode and
  Android/phone-browser checks remain pending in `docs/EVALS.md` §11.3.
- **Phase 8 — Documentation and release readiness:** Done. README, DEEPWIKI, this file, EVALS, ADRs,
  integration plan, `RELEASE_NOTES.md`, `FIRST_RELEASE_CHECKLIST.md`, `.env.example` comments, OpenAPI
  metadata, and `THIRD_PARTY_NOTICES.md` updated honestly; final checks recorded in `docs/EVALS.md` §12.
  This is still a developer preview, not an Android/APK or production release.
- **Windows TinyASR fix (2027-01-01):** Done. Diagnosed the `/audio` native access violation as 89
  `IMAGE_REL_BASED_HIGHLOW` relocations on `.text` TLS displacements emitted by Rust 1.101-era
  `windows-gnu` native TLS. Pinned `Dockerfile.windows` to `rust:1.100.1-bookworm` (0 such relocations),
  added a PE relocation planner/repair in `tinyasr_bridge.py`: known small-value TLS HIGHLOW entries are
  validated (image base + values), the loader's erroneous ASLR delta is undone in memory with
  `VirtualProtect` protection restore before ABI checks, and unsupported executable relocations produce
  a structured unavailable error (no crash/fallback). Verified real-Windows `GET /models/asr` ready state
  and `POST /audio` with TinyASR selected (probe tone returns structured `422 no_speech`, engine loaded,
  no 500) on this host after restart, and ran the 1.100.1 DLL under Wine. Direct load of the newly built
  unsigned 1.100.1 DLL on this host remains blocked by Smart App Control (`WinError 4551`); backend
  **264 tests** + Ruff clean.

## 5. Definition-of-done checklist (`AGENTS.md` §9)

| Criterion | Status | Evidence |
|---|---|---|
| React app builds and is mobile usable | Verified (headless 390 px Chrome; physical device not tested) | `npm run build`, `docs/EVALS.md` §5 |
| Demo mode works with backend unavailable | Verified | Unit tests + offline-shell headless smoke with backend unreachable |
| Local ASR and translation models load and are used | Verified on build host CPU | `docs/EVALS.md` §3–4 |
| Android microphone input reaches local inference | **Not verified** | No Android device; desktop browser + fake mic only |
| App completes translation in airplane mode after setup | **Not verified on Android**; desktop-level offline evidence only | Dead-proxy backend + offline PWA shell + network capture |
| No external inference/network in translation path | Verified at application level | Network capture, no external code paths, offline env locks |
| History is local and clearable | Verified in unit tests/rendering; in-memory only | `App.test.tsx`, `docs/EVALS.md` |
| Test report and known limitations exist | Verified | `docs/EVALS.md`, README, RELEASE_NOTES |
| Selectable local ASR with Whisper default preserved | Verified by automated tests and mocked both-engine integration | `backend/tests/test_asr_api.py`, `test_tinyasr.py`, frontend selector/API tests, `docs/EVALS.md` §10–§12 |
| TinyASR optional, explicit setup, no implicit download/fallback | Verified at application/test level; real Linux/Wine smoke and real-Windows TinyASR engine/API inference on this host (existing DLL via validated in-memory TLS-relocation repair) recorded; direct load of rebuilt Windows DLL on this host and physical-device checks pending | `docs/TINYASR_INTEGRATION_PLAN.md`, `docs/EVALS.md` §10–§12.5 |
| Taiwan Mandarin evaluation protocol and runner | Tooling tested; consented dataset evaluation pending; no "recommended" engine | `docs/EVALUATION_PROTOCOL.md`, `docs/EVALS.md` §10.2 |
| Third-party attribution notices | Added for this preview; legal review and complete transitive notices pending before redistribution | `THIRD_PARTY_NOTICES.md`, `docs/adr/0007-selectable-asr-engines.md` |

## 6. Out of scope / next phases

- Text-to-speech playback of English (mentioned in long-term vision; not implemented).
- Persistent history across reloads or accounts.
- Word-by-word streaming/partial captions, overlap deduplication, background recording; Live (beta) is
  near-live utterance-level only and flag-gated.
- Real consented Taiwan Mandarin dataset evaluation, translation reference metrics/human review, and
  fine-tuning.
- Standalone Capacitor/APK packaging, on-device TinyASR WASM/native runtime, device matrix, and
  airplane-mode Android proof; these need a separate ADR and measurements (ADR 0004/0007 scope).
- TLS termination, authentication, multi-user hosting (API is a loopback/local service).
- Legal review of third-party weights/binaries and redistribution (notices are recorded, review pending).
