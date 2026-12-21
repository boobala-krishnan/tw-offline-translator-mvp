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
4. A local ASR model transcribes Taiwan Mandarin into Traditional Chinese.
5. A local translation model translates the transcript into English.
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

### Android
- Do not add Capacitor/APK blindly. Choose packaging/on-device runtime only after measurements. Until then
  state clearly that Android support is a responsive web UI (PWA shell) requiring a reachable local backend
  and secure context for the microphone.

## 3. Architecture (as implemented)

- **Browser:** `web/src/App.tsx` orchestrates mode, connection health, recording state machine, in-memory
  history and error UI. `api/client.ts` provides typed fetch wrappers with timeouts and error mapping.
  `audio/recorder.ts` + `audio-worklet.js` + `wav.ts` capture and encode 16 kHz mono 16-bit PCM WAV.
  `demo/phrasebook.ts` mirrors backend demo phrases. `public/sw.js` caches same-origin shell assets in
  production only.
- **Backend:** `linguatw/main.py` (`create_app`) wires CORS, errors and routes; `services/pipeline.py`
  orchestrates audio → decode → silence gate → Whisper (`language="zh"`) → OpenCC `s2twp` → Marian →
  response; `services/manager.py` checks cache and lazy-loads once; `services/engines.py` wraps
  Transformers with `local_files_only`; `services/runtime.py` probes imports/device; `audio/wav.py`
  validates/decodes WAV; `config.py` holds pinned settings and offline locks; `setup_models.py` is the sole
  network command.
- Contracts and ADRs: `docs/DEEPWIKI.md`, `docs/adr/0001`–`0005`.

## 4. Phase gates, acceptance criteria, and verified status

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
docs suite. Android device matrix/APK items remain unchecked. No git repository exists on the build host;
nothing was committed or tagged.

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

## 6. Out of scope / next phases

- Text-to-speech playback of English (mentioned in long-term vision; not implemented).
- Persistent history across reloads or accounts.
- Streaming/continuous capture, VAD, overlap dedup.
- Full benchmark harness and fine-tuning.
- Capacitor/APK packaging, on-device runtime, device matrix and airplane-mode Android proof.
- TLS termination, authentication, multi-user hosting (API is a loopback/local service).
