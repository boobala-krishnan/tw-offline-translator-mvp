# TinyASR Integration Plan — Selectable Local ASR Engines

Status: **Phases 0–2 implemented (real TinyASR build/download/smoke pending); Phases 3–8 pending.** Decision record:
[`docs/adr/0007-selectable-asr-engines.md`](adr/0007-selectable-asr-engines.md).

This document records the Phase 0 baseline, the verified TinyASR facts, the chosen architecture and
licence position, the planned API/UX contracts, and the validation plan. Measured results will be
appended as phases complete; unmeasured numbers are labelled as upstream claims or estimates.

---

## 1. Phase 0 baseline (recorded 2026-12-30)

Repository root: `LinguaTW-GitHub-Ready/taiwan-offline-translator-mvp` (branch `main`, commit `e0ed976`,
working tree clean before this phase's docs were added).

Host: Windows 11 x64 (`Windows-11-10.0.26300-SP0`), CPU-only. Python 3.12.16 in `backend/.venv`;
Node v26.13.0 / npm 11.20.0. No `rustc`/`cargo`, no MSVC `cl`, no `gcc`/`cmake`; Docker CLI present
but the Docker daemon was not running at audit time. No model weights were downloaded during Phase 0.

| Check | Command (cwd) | Result |
|---|---|---|
| Backend tests | `.\.venv\Scripts\python.exe -m pytest -o addopts=` (`backend/`) | **101 passed** in 3.28 s |
| Backend lint | `.\.venv\Scripts\ruff.exe check .` (`backend/`) | All checks passed |
| Frontend types | `npm run typecheck` (`web/`) | Passed (`tsc --noEmit`) |
| Frontend lint | `npm run lint` (`web/`) | Passed (`eslint .`) |
| Frontend tests | `npm test` (`web/`) | **11 files, 127 tests passed** (7.49 s) |
| Frontend build | `npm run build` (`web/`) | Passed; `index.html` 0.97 kB, CSS 19.97 kB (gzip 4.60 kB), JS 287.51 kB (gzip 88.38 kB), 232 ms |

Installed backend runtime versions: fastapi 0.168.3, uvicorn 0.58.0, pydantic 2.14.4,
python-multipart 0.0.37, torch 2.16.0, transformers 5.27.1, sentencepiece 0.2.3, opencc 1.4.2,
huggingface-hub 2.8.0, numpy 2.5.5, pytest 9.2.0, ruff 0.17.8. `tinyasr` is **not** installed.

No pre-existing failures were observed. Note: `docs/EVALS.md` still records the earlier 128-tests /
9-files frontend count; the current baseline measured here is 127 tests / 11 files.

### Current implementation map (traced)

| Area | Path | Current behaviour relevant to this feature |
|---|---|---|
| Config | `backend/linguatw/config.py` | Frozen `Settings` from `LINGUATW_*` env. Pins `openai/whisper-small` rev `973afd24…` and `agentlans/zhtw-en` rev `b7e27028…`; cache dir default `~/.cache/linguatw/models`; `allow_model_download=False`; `apply_offline_environment()` sets `HF_HOME` and `HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE`/`HF_DATASETS_OFFLINE`; `CACHE_FILES` describes HF hub files. |
| API app | `backend/linguatw/main.py` | `create_app(settings, manager, converter)`; routes `GET /health`, `POST /demo`, `POST /translate`, `POST /audio`; `/audio` multipart fields `file`, optional paired `client_segment_id` + `sequence`; validates type/size, checks disconnect, decodes WAV, calls `service.process_audio(decoded, decode_ms, client_segment_id=…, sequence=…)`. Docs UI disabled; `/openapi.json` served; structured error envelope; CORS allowlist. |
| Schemas | `backend/linguatw/schemas.py` | `ModelStatus` (`state: ready|not_installed|runtime_unavailable`), `ModelsStatus(asr, translation)`, `HealthResponse`, `TranslateRequest/Response`, `AudioResponse` (`asr_model`, `translation_model`, `timing_ms`, optional live echo fields), `ErrorDetail/ErrorResponse`. |
| Manager | `backend/linguatw/services/manager.py` | `is_model_installed` checks Hugging Face cache only; `ModelManager` holds single `_asr` + `_translator` with locks, lazy load, `_status(kind)`, `get_asr()`, `get_translator()`, readiness errors `runtime_unavailable`/`model_not_installed`/`model_load_failed` (503). No switching/unload. |
| Engines | `backend/linguatw/services/engines.py` | Protocols `AsrEngine.transcribe(samples, sample_rate) -> str`, `TranslatorEngine.translate`, `LoadableEngine.load`; `LocalWhisperAsr` (AutoProcessor + WhisperForConditionalGeneration, `language=asr_language`, `task=asr_task`, lock with `asr_lock_timeout_s` → `503 backend_busy`); `LocalMarianTranslator`. |
| Runtime | `backend/linguatw/services/runtime.py` | `check_runtime()` imports `torch`, `transformers`, `sentencepiece` once; `resolve_device(auto|cpu|cuda)`. |
| Pipeline | `backend/linguatw/services/pipeline.py` | `InferenceService.health()` (models_ready = asr.ready AND translation.ready; missing_files = not (both installed)), `translate()`, `process_audio()`: silence gate (peak < 1e-4 → `422 no_speech`) → `manager.get_asr()` → `transcribe()` → `.strip()` → OpenCC convert → `has_meaningful_text` check → `manager.get_translator()` → translate → `AudioResponse`. |
| Audio | `backend/linguatw/audio/wav.py` | Stdlib WAV decode; PCM 16-bit mono/stereo, 8–96 kHz, linear resample to 16 kHz, 0.25–30 s caps; returns float samples in [-1, 1] (list[float]) — matches TinyASR input format (mono float32 16 kHz). |
| Setup | `backend/linguatw/setup_models.py` | Sole network command; `snapshot_download` for Whisper + Marian into `<cache>/hub`; prints notes; verifies with `is_model_installed`; no flags beyond `--cache-dir`. |
| Backend tests | `backend/tests/` | 101 tests across `test_audio.py` (25), `test_demo.py` (6), `test_health.py` (19), `test_models.py` (14), `test_translate.py` (10), `test_wav.py` (16); fake manager/converter via `conftest.py`; no weights/torch imported. |
| Frontend state | `web/src/App.tsx` | Session-only state (theme, card order, showTimings, mode, submode) — no localStorage. `/health` on mount/recheck; single-clip and live flows call `api.analyzeAudio(...)`; entries carry `meta.asrModel`, `translationModel`, timings, conversion; errors mapped via `describeApiError`; live queue uses `api.analyzeAudio`. |
| Frontend API | `web/src/api/client.ts`, `types.ts` | `getHealth`, `analyzeAudio(audio, filename, options)` (appends `file`, optional live fields), `translate`, `demo`; `AudioResponse` includes `asr_model`; no `/models/asr`. |
| UI | `web/src/components/SettingsSheet.tsx`, `EntryCard.tsx`, `ConversationList.tsx`, `LivePanel.tsx`, `StatusBanner.tsx`, `TopBar.tsx` | Settings has privacy summary, mode picker, backend status with "Model details" (ASR/MT id + state), preferences. EntryCard details show seq, audio ms, infer ms, OpenCC/raw; no engine name. |
| Frontend tests | `web/src/**/*.test.ts(x)` | 11 files / 127 tests: `App.test.tsx`, `App.live.test.tsx`, `api/client.test.ts`, audio tests, `live/segment-queue.test.ts`, `errors.test.ts`, `conversation.test.ts`, `config.test.ts`, `demo/phrasebook.test.ts`. |
| Live queue | `web/src/live/segment-queue.ts` | Constructed with `{api, callbacks}`; retries 502/503/504 once; treats 422 `no_speech` as skip; treats contract errors as fatal. Needs engine ID passed through to each request. |
| Docs | `README.md`, `docs/DEEPWIKI.md`, `docs/DEVELOPMENT_IMPLEMENTATION.md`, `docs/EVALS.md`, `docs/AUDIT.md`, `docs/adr/0001…0006`, `docs/adr/README.md` | Sources of truth; to be updated at their phases (Phase 8 docs sweep). |

Contracts that must remain compatible: `/health` schema and semantics; `/audio` without `asr_model`
(Whisper default, same response fields and values); `/translate` and `/demo`; structured error envelope
`{"error":{"code","message","retryable"}}`; WAV caps and silence gate; OpenCC `s2twp` → Marian stage;
offline lock (`HF_*_OFFLINE`, `local_files_only`); no logging of audio/transcripts; no `localStorage`.

---

## 2. Verified TinyASR facts (2026-12-30)

| Item | Verified value |
|---|---|
| Engine repository | https://github.com/dkaraush/tinyasr — commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84` (2026-12-29), no tags/releases |
| Engine licence | Apache-2.0 (`LICENSE`); relicensed from GPL-3.0-or-later on 2026-12-29 (commit `ded454fb88`); `LICENSE-EXCEPTION.md` removed same day; none present at pin |
| Model repository | https://huggingface.co/TelegramMessenger/TinyASR — commit `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239` (2026-12-29), `license: apache-2.0`, ungated |
| Chinese recognizer | `models/zh.tzf.gz` — **37,248,428 bytes** (35.5 MiB), SHA-256 `533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59`; TZF6 Zipformer INT4; `n_langs=2` (`zh-Hans`, `zh-Hant`) in one pack |
| Required VAD | `models/silero_vad.onnx.gz` — **1,936,861 bytes** (1.85 MiB), SHA-256 `4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13`; Silero VAD v5/v6 ONNX (MIT) |
| Compressed download total | **39,185,289 bytes** (37.37 MiB) for the two files |
| Runtime files | Uncompressed `zh.tzf` + `silero_vad.onnx` (decompressed by setup; runtime reads the `.tzf` via `tinyasr_load_file`, streaming tensors) |
| Not required | `tinylid.bin.gz` (language ID), `tinypar.tpar.gz` (paragraphing; optional), float32 checkpoints |
| C API (version 10) | `tinyasr_version`; `tinyasr_load`/`tinyasr_load_file(asr, vad, err, err_len)`; `tinyasr_free`; `tinyasr_lang_count`/`tinyasr_lang`; `tinyasr_file_new(models, lang, beam, err, err_len)`; `tinyasr_file_push(pcm, n)`; `tinyasr_file_finish`; `tinyasr_file_next` → JSON array `[{"text","start","end"}]` or NULL; `tinyasr_file_free`; `tinyasr_set_threads`; `tinyasr_set_context` etc. |
| Audio contract | Mono `float32`, 16 kHz, samples in [-1, 1]; exactly one language per recognition (`zh-Hant`); file mode uses full-context beam pass, bounded ~2–3 MiB audio window upstream claim |
| Build | `cargo build --release --features c-api` → `target/release/libtinyasr.a`; crate-type `rlib` + `staticlib`, edition 2024, no dependencies, no prebuilt native release artifacts |
| Upstream footprint claims | ~30–38 MiB gzipped per pack; ~120 MiB RAM (repo README) / ~100 MiB RAM (HF card); ~155× realtime on Apple M5 Pro 4 threads, ~48× on Galaxy Z Fold7 (upstream claims, not locally measured) |
| Attribution | YODAS v3 (ESPnet, CC BY 3.0) primary training data; Silero VAD (MIT) |
| PyPI `tinyasr` 0.2.0 | Independent binding (`yshalsager/tinyasr-python`), **GPL-3.0-or-later**, vendors upstream `b96f6cd1c8d9…` (GPL era); wheels Linux x86-64 (glibc ≥ 2.28) + macOS arm64 (14+) only; requires Python ≥ 3.12, `av>=19.0.2,<20`, `platformdirs>=4,<5`; calls Hugging Face on demand unless `offline=True`/local files — **not chosen** |
| Browser WASM | Upstream `web/tinyasr*.wasm` (~0.88–0.94 MB) and demo page at `dkaraush.github.io/tinyasr/web/`; no npm package or documented JS API; deferred future work |

### Runtime options assessment

| Option | Licence | Platform / build | Offline behaviour | Verdict |
|---|---|---|---|---|
| Native Rust core + thin C ABI `cdylib` bridge loaded via `ctypes` | Apache-2.0 at pinned commit (models Apache-2.0 + Silero MIT + YODAS attribution) | Needs Rust toolchain (+ linker) at build time; build script / Docker multi-stage; no prebuilt binaries; not buildable on current host (no Rust/MSVC, Docker daemon stopped) | Local files only; no network code in engine; explicit library path and asset cache; fail clearly when absent | **Chosen** |
| PyPI `tinyasr` 0.2.0 | GPL-3.0-or-later (incompatible with MIT project), old GPL upstream snapshot | Windows unsupported; Linux x86-64/macOS arm64 only; pulls PyAV/FFmpeg | `offline=True` + local files possible, but package can download if not careful | **Rejected** |
| Browser WASM / future Android on-device | Upstream wasm demo assets Apache-2.0 (pin/verify separately) | Browser/PWA rewrite; no packaged API; not tested on phone | Would require browser-side model storage; PWA not standalone today | **Deferred** (future ADR; no Android claim) |

### Licence/distribution assessment

- Apache-2.0 for engine source and model files at the pinned 2026-12-29 commits; model card empty of
  extra restrictions. Do not use pre-relicense commits or the PyPI GPL binding.
- Weights are **not** bundled in the repository or image; the user downloads them via the explicit
  setup command. If the native bridge binary is shipped (e.g. Docker image), include Apache-2.0
  `LICENSE`/`NOTICE`, the Silero VAD MIT notice, and YODAS v3 (CC BY 3.0) attribution in a
  third-party notices file.
- Legal review flag: very recent relicense (one day before audit), no tagged release, app-store
  exception file removed, training-data attribution obligations. Record in notices and obtain review
  before any redistribution/APK/WASM packaging.

---

## 3. Planned design

### 3.1 Engine registry and lifecycle (Phases 1–2)

- `ASREngine` protocol in `backend/linguatw/services/asr/` (or extending `engines.py` if smaller):
  `id`, `info`, `load()`, `transcribe(samples, sample_rate) -> str`, `unload()`/state.
- `WhisperASREngine` (`whisper-small`): minimal refactor of `LocalWhisperAsr`; keeps `language=zh`,
  `task=transcribe`, `max_new_tokens`, lock timeout → `503 backend_busy`; model repo id
  `openai/whisper-small` revision `973afd24…`; Apache-2.0.
- `TinyASREngine` (`tinyasr-zh-traditional`): Apache-2.0 engine, `zh-Hant`, file-mode C API via the
  native bridge; loads uncompressed `<cache>/tinyasr/<revision>/zh.tzf` +
  `silero_vad.onnx`; joins piece texts in order; empty output → pipeline `no_speech` (422); corrupt
  model/load error → `503 model_load_failed`; native library missing/bad version → `503
  runtime_unavailable`; inference exception/invalid JSON → `500 inference_failed`; bounded lock →
  `503 backend_busy`; optional inference timeout; no timestamps exposed in API; no streaming claims.
- `ASREngineRegistry`/factory: maps stable IDs to descriptors and factories. Stable IDs:
  - `whisper-small` — "Whisper Small"
  - `tinyasr-zh-traditional` — "TinyASR Chinese (Traditional)"
- `ModelManager`: manages active ASR engine keyed by ID; lazy load; one active ASR engine at a time
  (unload previous before loading a different one); per-engine `loaded` state; translator remains
  independent; cache checks never touch network; thread-safe double-checked locking.
- Remove the direct `_asr_factory` assumption where needed while keeping test injection possible
  (fake manager duck-typing stays compatible via a default `get_asr(engine_id=None)` argument).
- Preprocessing: reuse `decode_wav` output (16 kHz mono float list); convert to `array('f')`/ctypes
  float32 once without extra copies where practical; keep 30 s / 10 MB caps and silence gate.

### 3.2 API contracts (Phase 3)

`POST /audio` (multipart form):
- `file` (existing, required), `client_segment_id` + `sequence` (existing, optional paired)
- `asr_model` (new, optional string): omitted/blank → default Whisper (`whisper-small`); must match a
  registry ID (trim; reject invalid characters/length/unknown with `422 unknown_asr_model` structured
  error; do not echo arbitrary submitted values beyond safe rule text).

Error mapping (unchanged envelope):

| Condition | HTTP | `code` |
|---|---|---|
| Unknown/blank-misuse `asr_model`, malformed field | 422 | `unknown_asr_model` / `invalid_request` |
| Known engine, model files missing | 503 | `model_not_installed` |
| Known engine, native runtime/library unavailable | 503 | `runtime_unavailable` |
| Load failure | 503 | `model_load_failed` |
| ASR busy (lock timeout) | 503 | `backend_busy` (retryable) |
| Inference exception / invalid output | 500 | `inference_failed` (retryable) |
| Empty transcript | 422 | `no_speech` |

`AudioResponse` additions (additive only):
- `asr_engine`: `"whisper-small" | "tinyasr-zh-traditional"`
- `asr_engine_name`: display name
- existing `asr_model` preserved (`openai/whisper-small` for Whisper default; engine asset/repo ID for
  TinyASR, e.g. `TelegramMessenger/TinyASR#models/zh.tzf.gz` or the registry's model id — finalise in
  Phase 3 without changing Whisper's value)
- optional `asr_runtime` / `asr_precision` info if useful; timings stay `decode`/`asr`/`translation`/`total`.

`GET /models/asr` (new, cache/metadata only; no downloads/loads):
```json
{
  "default": "whisper-small",
  "engines": [
    {
      "id": "whisper-small",
      "name": "Whisper Small",
      "family": "Whisper",
      "runtime": "PyTorch + Transformers",
      "language": "zh (Mandarin), converted to zh-TW with OpenCC s2twp",
      "script": "Traditional Chinese (Taiwan) after normalization",
      "offline": true,
      "download_bytes": 966995080,
      "download_label": "~967 MB model weights (plus tokenizer/config files)",
      "ram_note": "Not measured locally",
      "source": "openai/whisper-small@973afd24965f72e36ca33b3055d56a652f456b4d",
      "license": "Apache-2.0",
      "attribution": "OpenAI Whisper",
      "installed": true,
      "loaded": false,
      "ready": true,
      "state": "ready",
      "setup": "python -m linguatw.setup_models"
    },
    {
      "id": "tinyasr-zh-traditional",
      "name": "TinyASR Chinese (Traditional)",
      "family": "TinyASR (Zipformer INT4)",
      "runtime": "TinyASR native library (pinned C API)",
      "language": "zh-Hant (Mandarin; Taiwan accents not yet evaluated)",
      "script": "Traditional Chinese",
      "offline": true,
      "download_bytes": 39185289,
      "download_label": "~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)",
      "ram_note": "~120 MiB upstream estimate; not measured locally",
      "source": "TelegramMessenger/TinyASR@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239 models/zh.tzf.gz + models/silero_vad.onnx.gz",
      "license": "Apache-2.0 (engine/model), MIT (Silero VAD); YODAS v3 CC BY 3.0 attribution",
      "installed": false,
      "loaded": false,
      "ready": false,
      "state": "not_installed",
      "setup": "python -m linguatw.setup_models --with-tinyasr"
    }
  ]
}
```
`state` values: `ready`, `not_installed`, `runtime_unavailable` (plus `loading`/`error` UI mapping as
needed; backend can include `error`/`loaded` flags). No filesystem paths in `/models/asr` or `/health`.

`/health`: unchanged shape (`models.asr` remains default Whisper status + translation); existing tests
and clients unaffected. `/translate` and `/demo` unchanged.

### 3.3 Explicit setup and lifecycle (Phase 4)

- `python -m linguatw.setup_models` default: Whisper + Marian only (unchanged; no TinyASR download).
- New explicit flag: `--with-tinyasr` (also works with `--cache-dir`). Downloads only:
  - `https://huggingface.co/TelegramMessenger/TinyASR/resolve/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/models/zh.tzf.gz`
  - `https://huggingface.co/TelegramMessenger/TinyASR/resolve/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/models/silero_vad.onnx.gz`
- Verify size + SHA-256 before decompression; write to temp files, fsync/atomic rename; clean partial
  files on failure; never overwrite unrelated cache files; repeat runs verify existing files and skip
  re-download when valid.
- Destination: `<model_cache_dir>/tinyasr/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/` containing
  `zh.tzf`, `silero_vad.onnx`, and a `manifest.json` with source URLs, SHA-256, sizes, licence notice.
- Print source, compressed size, SHA-256, destination, licence/attribution notice, progress, errors.
- Uninstall: delete the `tinyasr/` directory under the configured cache (documented; does not touch
  `hub/` Whisper/Marian files).
- Serving: no TinyASR network code at all; offline env locks remain; empty cache → `not_installed`.

### 3.4 Frontend (Phase 5)

- `types.ts` / `client.ts`: add `AsrEngineInfo`, `AsrModelsResponse`, `getAsrModels(options?)`
  (GET `/models/asr`), optional `asrModel` in `AnalyzeAudioOptions` appended as form field
  `asr_model`; add `asr_engine`/`asr_engine_name` to `AudioResponse`; handle 404/old backend
  gracefully.
- `App.tsx`: fetch `/models/asr` on mount/backend recheck; hold `selectedAsrId` (default
  `whisper-small`) in session state; derive selected engine readiness; pass `asrModel` to
  single-clip and live `analyzeAudio` calls (SegmentQueue options); store engine metadata on entries;
  blocked reason / Start gating based on selected engine readiness; explicit "Use installed Whisper"
  action on selected-engine failure (no auto fallback); error mapping for `unknown_asr_model`,
  `model_not_installed`, `runtime_unavailable`, `model_load_failed`, `backend_busy`.
- `SettingsSheet.tsx`: "Speech recognition model" section with radio options (name, language/script,
  size, state badge: `Ready`, `Not installed`, `Loading`, `Unavailable`, `Error`), default/selected
  indicator, setup hint (explicit command), licence note, "not evaluated for Taiwan accents" note,
  accessible labels/fieldset, mobile layout/safe areas preserved.
- `EntryCard.tsx`: show engine name (`Whisper Small` / `TinyASR Chinese (Traditional)`) in Details;
  Demo stays clearly canned.
- CSS additions in `styles.css` using existing tokens; light/dark/system unchanged.

### 3.5 Evaluation (Phase 6)

Create repeatable protocol under `docs/` (linked from `docs/EVALS.md`), covering: Taiwan Mandarin
native speakers and accents; daily conversation, directions, shopping, food, local place names;
Taiwan terms/proper nouns; Mandarin–English code-switching; slow/normal/fast speech; street/restaurant
noise, far-field mic, silence; clip lengths within product limits; Traditional Chinese/Taiwan wording.
Metrics: CER/WER with stated Chinese tokenization conventions, latency/RTF, cold load, peak RAM, model
storage, condition-wise error rates, downstream translation quality from ASR output, stability.
Privacy-safe consented local data only; separate runner script using locally supplied audio and
references; deterministic unit tests stay model-free. No "recommended" badge until gates pass.

### 3.6 Privacy / offline / security checks (Phase 7)

Airplane-mode-after-setup manual checks for both engines; startup/inference with no network; missing
TinyASR returns not-ready and never fetches; no telemetry/external calls; service worker excludes
API/audio; selection never installs; local-backend-only phone connectivity caveat; native binary
dependency/licence audit; checksum verification and path safety (ZIP-slip not applicable; fixed
subdir + validated archive contents); logs contain no content; update README "Android remains
responsive web + PWA shell" (no APK). Future standalone/WASM work documented separately.

### 3.7 Documentation (Phase 8)

Update `README.md` (selection, setup flag, API field, sizes, limitations, licences), `docs/DEEPWIKI.md`
(architecture, request lifecycle, registry, status, config), `docs/DEVELOPMENT_IMPLEMENTATION.md`,
`docs/EVALS.md` (append measured results), `docs/adr/README.md` (0007 index), this plan (results),
`RELEASE_NOTES.md`, `FIRST_RELEASE_CHECKLIST.md`, `backend/.env.example`, OpenAPI descriptions, and a
third-party notices/attribution file. Add the ADR 0007 index entries (done in Phase 0).

### Phase 1 result (2026-12-30)

- Added `backend/linguatw/services/asr.py`: `AsrEngine` protocol, stable
  `DEFAULT_ASR_ENGINE_ID = "whisper-small"`, `AsrEngineDescriptor` (engine ID, model ID/revision,
  display name, factory, install/runtime checks) and ordered `AsrEngineRegistry` with one explicit
  default. Unknown IDs raise structured `422 unknown_asr_model` without echoing request input.
- Renamed the Whisper adapter to `WhisperAsrEngine`; kept `LocalWhisperAsr` as a compatibility alias.
  Language (`zh`), task, generation limits, lock timeout and output normalization are unchanged.
- `ModelManager` now resolves engines through the registry, exposes per-engine `asr_status(engine_id)`,
  accepts an optional `engine_id` on `get_asr()` (omitted/blank = Whisper), and keeps only one active
  ASR engine when switching. Existing `/health` still reports the default Whisper model.
- No API endpoint, request/response schema, frontend, setup, or TinyASR runtime changes in this phase.
- Verified: backend **109 passed** (101 prior + 8 new registry/manager tests), Ruff clean; frontend
  unchanged from Phase 0 baseline (typecheck/lint/127 tests/build previously recorded).

### Phase 2 result (2026-12-30)

- Added the pinned native bridge crate `backend/native/tinyasr-bridge/` (`Cargo.toml`,
  `Cargo.lock`, `src/lib.rs`, `README.md`, `Dockerfile`): a thin `cdylib` depending on
  `dkaraush/tinyasr` commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`, wrapping
  `Models::load_file` and file-mode `Transcription` with a versioned `ltw_tinyasr_*` C ABI.
  No prebuilt binary is committed; building is explicit (Cargo or Docker) and never happens during
  serving.
- Added `backend/linguatw/services/tinyasr_bridge.py` (ctypes loader, bridge ABI 1 and upstream
  API version 10 checks, local-file load, transcribe, free) and `TinyAsrEngine` in `engines.py`
  (lazy load from `<cache>/tinyasr/0b8ad96c…/`, `zh-Hant`, mono float32 16 kHz input, beam/thread
  config, upstream join-aware text assembly, lock timeout → `503 backend_busy`, native handle freed
  on garbage collection and explicit `unload`). Readiness errors map through the existing manager:
  missing assets → `503 model_not_installed` (setup hint includes `--with-tinyasr`), missing bridge
  → `503 runtime_unavailable`, load failure → `503 model_load_failed`, inference failure → pipeline
  `500 inference_failed`. Hard cancellation of a blocking native inference call is not supported;
  work is bounded by the existing 30 s clip cap and the lock timeout.
- Added `backend/linguatw/tinyasr_assets.py` and `--with-tinyasr` on
  `python -m linguatw.setup_models`: explicit opt-in only (default setup still fetches only
  Whisper + Marian). Downloads the two pinned HF files, verifies exact compressed byte size and
  SHA-256 before decompressing, enforces a 512 MiB decompressed safety cap, stages into a temp
  directory, writes `manifest.json` (source URLs, sizes, checksums, licence notice), atomically
  replaces `<cache>/tinyasr/<revision>/`, cleans partial files on error, deep-verifies and skips
  repeat runs. No assets were downloaded and no bridge was built during implementation.
- Registered TinyASR in the default ASR registry alongside Whisper; `whisper-small` remains the
  default and `/health` still reports only the default Whisper status. No API schema, `/audio`
  selection, `/models/asr`, frontend, or OpenAPI changes in this phase.
- Verified: backend **125 passed** (109 prior + 16 new TinyASR/registry tests), Ruff clean.
  On this host `tinyasr-zh-traditional` reports `runtime_unavailable` with an empty cache
  (`installed=false`), never `ready`; no weights or binaries were fetched.
- Still unverified: compiling/running the Rust bridge (no Rust/MSVC toolchain; Docker daemon not
  running), real asset download and TinyASR inference, cold load/latency/peak RAM, and Taiwan
  Mandarin accuracy. These require the user's explicit toolchain/build and download approval.

---

## 4. Phase plan and gates

| Phase | Scope | Exit criteria / gate |
|---|---|---|
| 0 | Audit, baseline, TinyASR/licence research, ADR 0007, this plan, ADR index | **Done**; stop for user review/commit |
| 1 | ASR abstraction (`AsrEngine`, registry, Whisper adapter) + tests; Whisper parity; default unchanged | **Done**; 109 backend tests passed, Ruff clean; stop for review/commit |
| 2 | TinyASR bridge crate + setup assets/`--with-tinyasr` + `TinyAsrEngine` (C ABI, local files, errors, lifecycle) + tests; real smoke only if toolchain + approved download available | **Implemented**; 125 backend tests passed, Ruff clean; real bridge build/download/smoke pending approval; stop for review/commit |
| 3 | API selection (`asr_model`), `/models/asr`, response metadata, `/health` compatibility, OpenAPI/tests | 422/503/500 mapping, default parity, no downloads, no path leakage; stop for review/commit |
| 4 | Setup flag + checksum/atomic install/repeatability + docs for uninstall + tests | Explicit opt-in, integrity, offline-lock; stop for review/commit |
| 5 | Frontend model list/selector/status/metadata/error handling + tests | Settings, cards, no fallback, old-backend handling, mobile/a11y; stop for review/commit |
| 6 | Taiwan Mandarin evaluation protocol + optional local runner | Protocol merged; no unmeasured accuracy claims; stop for review/commit |
| 7 | Privacy/offline/security audit + tests/manual checklist | Offline evidence documented; service worker excludes API; stop for review/commit |
| 8 | Docs, release notes, checklist, notices, final handoff report | Docs consistent with measured state; full checks recorded; stop for review/commit |

## 5. Risks and open items

1. **Native build availability (blocking real TinyASR verification).** No Rust/C toolchain or running
   Docker daemon on the build host at audit time. Need a build environment (install Rust + MSVC or
   start Docker Desktop / use a Linux Docker builder) to compile the pinned bridge. Without it the
   adapter is real but can only be tested with a fake native wrapper; real TinyASR smoke waits.
2. **Explicit approval to download model assets.** Phase 2 real verification needs the zh pack + VAD
   (~39.2 MB compressed) downloaded from Hugging Face. No weights were downloaded in Phase 0; do not
   download without user approval.
3. **Licence recency / legal review.** Apache-2.0 relicense is one day old at audit; no tagged release;
   PyPI binding remains GPL-3.0-or-later; YODAS v3 attribution. Obtain legal review before
   redistribution; include notices if shipping native binary.
4. **Taiwan Mandarin accuracy unknown.** Upstream Chinese benchmark does not establish Taiwan accents,
   vocabulary or noise performance; evaluation gate required before any "recommended" label.
5. **Memory/size claims unverified.** ~120 MiB RAM is upstream; compressed download ≠ installed
   footprint or peak RAM. Measure cold load, warm latency, peak RSS on this host before displaying
   measured values; until then label as estimate.
6. **One-active-engine switching.** Must avoid double-load races, handle concurrent requests, and
   ensure unload/reload semantics are testable with fakes; measure memory to confirm benefit.
7. **Native bridge maintenance.** Thin wrapper around pinned C ABI; upstream has no release tags and
   may change API (currently version 10). Pin commit + verify `tinyasr_version() == 10`; fail clearly
   on mismatch. `tinyasr_load_file` path strings must be UTF-8; Windows path handling needs care.
8. **Silero VAD licence notice (MIT)** must accompany any binary/model distribution; include it with
   the bridge build outputs.
9. **No Windows wheel / no Android path change.** The PyPI route is rejected; Windows dev hosts
   without Rust keep TinyASR unavailable. Browser WASM/Android remains future work requiring its own
   ADR and measurements; documentation must continue to say responsive web + PWA shell only.
10. **Output shape.** `tinyasr_file_next` returns piece objects with timestamps; join text safely,
    handle empty/NULL, punctuation/spacing conventions; OpenCC `s2twp` remains the only normalisation
    step; no duplicated translation logic.

## 6. Approval gates

- **Phase 0 gate:** submit baseline + ADR 0007 + this plan for manual review; user commits before
  Phase 1.
- **Before Phase 2 real verification (if pursuing):** user approves (a) building the Rust bridge
  (toolchain/Docker) and (b) downloading the pinned TinyASR zh pack + Silero VAD from Hugging Face for
  local smoke testing. Until then, TinyASR remains an implemented adapter that reports unavailable.
