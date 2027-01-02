# TinyASR Integration Plan — Selectable Local ASR Engines

Status: **Phases 0-8 implemented and documented; real TinyASR build, asset install, and Linux smoke verified (2026-12-30); Phase 6 protocol/runner verified with deterministic tests and a consented Taiwan Mandarin dataset run still pending (2026-12-31); Phase 7 privacy/offline/security audit hardened and verified with deterministic tests (2026-12-31), physical airplane-mode/Android manual checks pending; Phase 8 documentation/release-readiness sweep completed (2026-12-31); Windows TinyASR access-violation root cause fixed by pinning Rust 1.100.1 with validated in-memory TLS-relocation repair/guard in the loader (2027-01-01), TinyASR runs on this host with the existing allowed DLL while direct loading of the newly built DLL remains blocked by Smart App Control; no APK delivered and no engine "recommended".** Decision record:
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
| Docs | README.md, docs/DEEPWIKI.md, docs/DEVELOPMENT_IMPLEMENTATION.md, docs/EVALS.md, docs/AUDIT.md, docs/adr/0001–0006, docs/adr/README.md, THIRD_PARTY_NOTICES.md | Sources of truth; updated through Phase 8 (2026-12-31; see Phase 8 result). |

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
  repeat runs.
- Registered TinyASR in the default ASR registry alongside Whisper; `whisper-small` remains the
  default and `/health` still reports only the default Whisper status. No API schema, `/audio`
  selection, `/models/asr`, frontend, or OpenAPI changes in this phase.
- Verified: backend **125 passed** (109 prior + 16 new TinyASR/registry tests), Ruff clean.
  With an empty cache `tinyasr-zh-traditional` reports `runtime_unavailable` (`installed=false`),
  never `ready`; unit tests use fake bridges/assets only.

### Phase 3 result (2026-12-30)

- `POST /audio` now accepts optional multipart `asr_model`: omitted/blank/whitespace = default
  `whisper-small`; registered IDs are trimmed and validated against `^[a-z0-9][a-z0-9-]{0,63}$`
  before MIME/audio processing. Unknown or malformed IDs return structured `422 unknown_asr_model`
  without echoing input; known engines that are not installed/runtime-unavailable/load-failing return
  `503 model_not_installed` / `runtime_unavailable` / `model_load_failed` and never fall back to Whisper.
  Selected-engine inference failures remain `500 inference_failed` (retryable); empty transcripts remain
  `422 no_speech`. Uploads are closed on validation errors.
- `AudioResponse` adds `asr_engine`, `asr_engine_name`, and `asr_runtime` while preserving existing
  fields: default `asr_model` is still `openai/whisper-small`; TinyASR returns its registry model ID
  `TelegramMessenger/TinyASR`. `/translate` and `/demo` are unchanged and translation stays independent
  of ASR selection.
- Added `GET /models/asr` (`AsrModelsResponse`) backed by `ModelManager.list_asr_models()`:
  cache/runtime/loaded/ready/state per registered engine plus name, family, runtime, language/script,
  verified compressed `download_bytes` (Whisper 966,995,080; TinyASR 39,185,289), labelled `ram_note`
  (Whisper unmeasured locally; TinyASR cites the preliminary 129.1 MB peak process RSS smoke and the
  ~120 MiB upstream estimate), offline flag, source pin, license/attribution, and explicit setup command.
  Discovery constructs/loads no engines and performs no downloads; no filesystem paths are exposed.
- `/health` keeps its existing schema and semantics (`models.asr` remains the default Whisper status);
  no `engines` field was added there. OpenAPI description/tags and error responses now document
  selection and discovery; `docs/DEEPWIKI.md` and README API summary updated.
- Tests added in `backend/tests/test_asr_api.py` (registry metadata, no-load/no-network/no-path
  discovery, runtime/install states, default parity for omitted/blank/default, explicit TinyASR path,
  malformed/unknown ID rejection without echo, validation-before-audio order, 503 not-installed/runtime/
  load-failure without fallback, 500 inference failure without fallback, empty transcript → `422
  no_speech`, loaded-state reporting without extra loads, `/translate` independence, OpenAPI contract).
  Verified: backend **152 passed** (125 prior + 27 new Phase 3 tests), Ruff clean.

#### Real smoke verification (2026-12-30, user-approved)

After explicit user approval for the toolchain build and pinned asset download:

- **Toolchain finding.** The pinned upstream uses unstable x86 target features (AVX-512/AVX-VNNI),
  so stable Rust 1.85 fails with 178 errors. The original `Dockerfile` and `Dockerfile.windows` used
  `rust:1.101-bookworm` plus pinned `nightly-2026-12-29`; both built cleanly with no warnings after
  switching the C ABI handle to `*mut c_void`. Docker outputs are ignored build artifacts:
  `libtinyasr_bridge.so` (1,285,624 bytes, Linux x86_64) and cross-compiled `tinyasr_bridge.dll`
  (1,248,256 bytes, Windows x86_64, MinGW static CRT). That Windows build was later found to contain
  the Rust 1.101 `windows-gnu` native-TLS relocation bug (see the 2027-01-01 Windows fix below);
  `Dockerfile.windows` is now pinned to Rust 1.100.1 while the Linux `Dockerfile` keeps the nightly.
- **Host policy limitation.** On this Windows host, `ctypes.CDLL` rejects the locally built DLL
  with `OSError: [WinError 4551] An Application Control policy has blocked this file` (including
  when copied to a temp directory). The real smoke therefore ran through the actual backend
  `Settings.from_env()` / `ModelManager` / `TinyAsrEngine` code in a Linux container with the
  Docker-built `.so`, the host model cache mounted read-only, and `HF_HUB_OFFLINE=1`,
  `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`. This remains true for the rebuilt 1.100.1 DLL.
- **Asset installation verified.** `python -m linguatw.setup_models --with-tinyasr` downloaded and
  verified both pinned files (compressed sizes and SHA-256 matched the manifest constants):
  - `zh.tzf.gz` 37,248,428 bytes → `zh.tzf` 49,852,403 bytes, SHA-256
    `77e634e6b16298862169df056b9f279dc9d4fd13f982eccc4f690c86a35e1bdd`.
  - `silero_vad.onnx.gz` 1,936,861 bytes → `silero_vad.onnx` 2,204,103 bytes, SHA-256
    `f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31`.
  - Installed assets total 52,056,506 bytes (~49.6 MiB) plus `manifest.json` (1,453 bytes).
    A repeat install deep-verified both files, skipped with `[skip]`, and left no staging directories.
- **Real inference measurements.** Runtime: Docker Desktop WSL2 Linux (glibc 2.41), Python 3.12.16,
  Intel Core Ultra 5 226V, 8 logical CPUs; TinyASR `threads=1`, `beam=4`, language `zh-Hant`,
  bridge ABI 1 / upstream API 10. Audio: 10 CC0 clips (`OpenFormosa/common_voice_25_zh-TW`,
  `test` split) converted from MP3 to 16 kHz mono 16-bit PCM WAV, 46.428 s total (2.99–7.74 s each).
  - Cold load **0.589 s**; reload via a fresh manager **0.518 s** and reproduced the first transcript.
  - First-pass mean latency **0.257 s** (0.176–0.367 s), mean RTF **0.0566** (0.0474–0.0681),
    about 17.7× real time on one thread.
  - 3 warm repeats of clip 0: 0.25 s each, identical transcript; 1 s silence returned `""` in 0.001 s.
  - Process RSS: baseline 35.6 MB → after load 102.2 MB → before unload 121.7 MB; peak RSS
    **129.1 MB** (whole Python process including backend/pydantic).
  - Preliminary accuracy: mean per-clip CER **9.0%** (pooled 6 edits / 83 reference characters =
    7.2%), 5/10 exact after stripping whitespace/punctuation. This small 10-clip smoke is **not**
    the Phase 6 Taiwan Mandarin evaluation and does not establish accent/noise/code-switch accuracy.
  - Offline verification: after rebuilding both libraries from the final warning-free source, a
    repeat 10-clip smoke with Docker `--network none` reproduced the exact same 10 transcripts and
    mean CER 9.0% (`--with-tinyasr` was not run). TinyASR inference made no network calls; all model
    files came from the mounted read-only local cache. Reported timings and RSS above are from the
    first uncontended run; load/latency vary with host load.

### Phase 4 result (2026-12-30)

- Audit of the Phase 2 installer confirmed the Phase 4 contract was largely present: explicit
  `--with-tinyasr` opt-in (default setup downloads only Whisper + Marian), pinned source URLs,
  compressed byte-size + SHA-256 verification before gzip decompression, streaming temp staging,
  fsync, manifest with source/sizes/checksums/licence notice, repeat-run deep verification that skips
  downloads, and failure cleanup with no network code in serving.
- Hardened lifecycle code: setup clears all three Hugging Face offline locks
  (`HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_DATASETS_OFFLINE`) for its one-time run; replacing an
  existing (stale/corrupt) TinyASR revision now moves the old directory to a hidden backup, swaps the
  verified staging directory into place, restores the previous directory if the swap fails, and removes
  the backup after success. Failure cleanup also removes an empty `tinyasr/` parent while preserving
  unrelated cache/sibling files.
- Added Phase 4 tests: setup env/hub-cache handling, offline lock assertions including
  `HF_DATASETS_OFFLINE`, stale-directory replacement preserving `hub/` and sibling revisions, rollback
  on simulated swap failure with no staging/backup leftovers, cache-path error reporting (unwritable
  staging), and uninstall-by-removing-`tinyasr/` isolation. Verified: backend **157 passed**
  (152 prior + 5 new tests), Ruff clean.
- Documented explicit TinyASR installation and uninstall (delete only `<cache>/tinyasr/`; `hub/`
  Whisper/Marian files and the native bridge stay untouched) in `README.md`, `docs/DEEPWIKI.md`, and
  `backend/.env.example`. No model weights were downloaded in this phase; serving remains
  offline-locked and empty-cache behavior remains not installed/503.

### Phase 5 result (2026-12-31)

- Added `GET /models/asr` to the typed frontend client (`getAsrModels`) and optional
  `asr_model` multipart field on `POST /audio` (omitted/blank keeps the default Whisper request
  unchanged). Added `AsrEngineInfo`/`AsrModelsResponse` types plus optional `asr_engine`,
  `asr_engine_name`, and `asr_runtime` response fields for older-backend compatibility.
- Settings & Privacy now has a **Speech recognition model** section listing local engines as radios with
  display name, language, script, download size label, status (`Ready`, `Not installed`, `Loading`,
  `Unavailable`, `Error`), setup command when not ready, and a warm-up hint after switching.
  Selection is validated with a fresh `GET /models/asr` before updating the session-only preference;
  invalid or failed validation leaves the previous selection unchanged. No `localStorage` is used,
  transcription/audio remain in-memory only, and translation model selection stays separate.
- A selected engine that is not ready keeps the preference but disables recording, shows the setup
  guidance, and offers an explicit **Use installed Whisper** action (`StatusBanner` also offers it on a
  failed request). There is no automatic fallback. Older backends without `/models/asr` (404) show an
  honest disabled default-Whisper row and keep working on default Whisper; catalog/validation failures
  show actionable errors and retry.
- `EntryCard` Details show the ASR engine name and runtime when returned by the backend; legacy
  responses still show `asr_model`. Demo mode stays canned and never shows ASR engine metadata or claims
  TinyASR. New `web/src/asr.ts` holds status helpers. Live mode passes the selected engine through
  `SegmentQueue` to every segment request.
- Post-review correction: a ready selected engine waiting for lazy warm-up now remains `Ready` with the
  warm-up hint instead of showing a misleading persistent `Loading` badge; `Loading` is reserved for
  catalog reads/selection validation. The engine still loads on the first translation (corrected during
  Phase 8 manual review).
- Frontend verification: `npm test -- --run` **147 passed across 12 files** (127 prior + 20 new tests:
  `asr.test.ts`, client catalog/`asr_model`, error hints, segment queue pass-through, and App
  selector/status/validation/no-fallback/old-backend/live/demo flows), `npm run typecheck` clean,
  `npm run lint` clean, `npm run build` succeeded. Backend untouched (157 tests previously verified).

### Phase 6 result (2026-12-31)

- Added [`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md) (protocol version `1.0`) as a repeatable
  Taiwan Mandarin evaluation protocol linked from `docs/EVALS.md`: consent/license/privacy rules, manifest
  schema, required coverage axes (native/varied accents; conversation, directions, shopping, food, local
  place names; Taiwan terms/proper nouns; Mandarin–English code-switching; slow/normal/fast speech; street/
  restaurant noise, far-field mic, silence; short/medium/long clips within product limits; Traditional
  Chinese/Taiwan wording), metric definitions, runner usage, privacy behavior, and provisional release
  gates. No engine is marked "recommended".
- Added a standard-library-only offline runner in `backend/linguatw/`: `evaluate.py` (CLI
  `python -m linguatw.evaluate`), `evaluation_metrics.py` (CER/WER tokenisation, Levenshtein, chrF,
  nearest-rank percentiles), and `evaluation_report.py` (Markdown summary). The runner validates a
  consent-gated manifest and local WAV files before any backend call, preflights local `/health` and
  `GET /models/asr`, evaluates ready engines (default all ready; explicit unready requires
  `--skip-unready`; never installs/downloads/falls back), sends explicit `asr_model` per `/audio` request,
  and reports accuracy, condition-wise error rates, downstream translation chrF from actual ASR output,
  first/cold/subsequent/all latency+RTF, best-effort peak RSS (`--rss-pid`), compressed storage metadata,
  and stability/error/echo/abort counts. Reports are aggregate-only by default (no transcripts or audio
  paths); `--include-items` adds only item IDs and numeric scores. `"recommendation"` is always `"none"`.
- Added 84 model-free deterministic tests (`backend/tests/test_evaluation_metrics.py`,
  `test_evaluate.py`, `test_evaluate_runner.py`) with fake transports and synthetic WAVs. Verification from
  `backend/`: `pytest -o addopts= -q` **241 passed in 13.66 s** (157 prior + 84 new), `ruff check .` clean.
- **No real consented Taiwan Mandarin dataset run has been executed yet.** The earlier 10-clip TinyASR
  Linux-container smoke (above) and 20-clip Whisper smoke (`docs/EVALS.md` §4) are preliminary only and
  are not Phase 6 evaluation results. A release-gate dataset (protocol §2.3: ≥300 speech + ≥20 silence
  clips, ≥20 speakers, bucket coverage) and its consent/license record must be supplied locally by the
  user before running the runner against both engines and recording results in `docs/EVALS.md`. The
  TinyASR accuracy claims therefore remain unmeasured, and loading the rebuilt Windows TinyASR DLL still
  requires a policy-permitting/signed host (or use of the Linux container).

### Phase 7 result (2026-12-31)

- **Audit completed** across backend serving/config/setup/asset installer, frontend API/UI/service worker,
  dependencies/native-binary build path, and docs. Serving remains offline-locked with no inference
  network code; `setup_models` remains the only network command and `--with-tinyasr` stays explicit
  opt-in. No prebuilt native bridge binary or model weights are committed; no APK/on-device runtime is
  delivered. Findings and the pending manual checklist are recorded in `docs/EVALS.md` §11.
- **Hardened TinyASR download safety:** `backend/linguatw/tinyasr_assets.py` now validates initial URLs
  and every redirect hop as HTTPS on `huggingface.co` or `*.huggingface.co`/`*.hf.co`, default port 443,
  no URL credentials, and caps redirects at 10. Checksum-before-decompress, 512 MiB decompressed cap,
  fixed installed filenames, staging/fsync/atomic swap/rollback/cleanup and uninstall isolation remain.
- **Hardened service worker:** `web/public/sw.js` (`linguatw-shell-v4`) now explicitly bypasses
  same-origin backend API paths (`/api`, `/audio`, `/translate`, `/health`, `/models`, `/demo`,
  `/openapi.json`) before cache-first handling, in addition to non-GET/cross-origin requests, so API or
  audio responses cannot be cached even behind a same-origin reverse proxy.
- **Clarified backend-host truthfulness:** Settings & Privacy and Live/single status copy now say
  inference runs on the backend host at the configured address, not on the phone unless the backend runs
  on the phone; phone `127.0.0.1` is documented as the phone itself (`adb reverse`/LAN required). Engine
  selection only re-reads `GET /models/asr` and never installs.
- **Tests added:** 19 backend deterministic tests in `backend/tests/test_privacy_offline.py` (no-network
  startup/discovery/both-engines serving, missing TinyASR `503` with no fetch/fallback, log/error leak
  checks, URL/redirect policy, pre-open rejection, decompressed cap cleanup) and 13 frontend tests (12
  service-worker VM exclusion tests + 1 backend-host/selection-no-install App test).
- **Verified:** backend **260 passed** (241 prior + 19), Ruff clean; frontend **160 passed / 13 files**
  (147 prior + 13), `typecheck`/`lint`/`build` clean (2026-12-31). Existing Phase 6 real-dataset caveat,
  host Windows TinyASR DLL Application Control block, and physical airplane-mode/Android/phone-browser
  checks remain pending; no model download or physical-device run was performed in Phase 7.
- **Separate future work:** standalone Android APK/Capacitor packaging and on-device WASM/native TinyASR
  runtime are explicitly out of scope for this feature and need their own ADR, licence/runtime review,
  storage/consent UX, device measurements, and airplane-mode device verification.

### Phase 8 result (2026-12-31)

- **Documentation and release-readiness sweep completed** across existing docs: `README.md` (selection,
  setup, API field, sizes, limitations, licenses), `docs/DEEPWIKI.md` (architecture/request lifecycle,
  registry, status, config), `docs/DEVELOPMENT_IMPLEMENTATION.md` (exact changes and feature phases),
  `docs/EVALS.md` §12 (final checks and evaluation plan reference), ADR 0007 and its index, this plan,
  `RELEASE_NOTES.md`, `FIRST_RELEASE_CHECKLIST.md`, `backend/.env.example`, and OpenAPI metadata.
- **Attribution notices added:** `THIRD_PARTY_NOTICES.md` records pinned model/repository revisions,
  Apache-2.0 / MIT / CC-BY-4.0 / CC BY 3.0 attribution, the GPL-3.0-or-later PyPI binding exclusion,
  native-bridge notice obligations, and the direct dependency summary. Complete transitive notices and
  legal review remain pending before any redistribution.
- **Honest release status:** this remains a developer-preview/source handoff, not a production or Android
  release. No APK/Capacitor package or on-device WASM/native runtime is delivered. No engine is marked
  "recommended"; the consented Taiwan Mandarin dataset run, physical airplane-mode/Android checks,
  loading the rebuilt Windows TinyASR DLL on a policy-permitting host, and third-party legal review
  remain pending.
- **Final verification:** recorded in `docs/EVALS.md` §12 after the Phase 8 edits (backend and frontend
  tests, Ruff/typecheck/lint/build/git diff check).

### Windows TinyASR access-violation fix (2027-01-01)

Manual Windows-host testing of `POST /audio` with TinyASR selected returned HTTP 500 from a native access
violation. A vectored-exception probe and PE relocation analysis found the faulting instruction at RVA
`0xd3ca8` (`movzx eax, byte [rax+0x80]`, a TLS access) reading `0x91070080` because Windows had added
the ASLR base delta to a displacement. The nightly DLL had **89 `IMAGE_REL_BASED_HIGHLOW` (type 3)
relocations, all on TLS-offset fields in `.text`** — the Rust 1.101 `windows-gnu` native-TLS regression,
not a model/asset/bridge-API problem.

- `Dockerfile.windows` is pinned to `rust:1.100.1-bookworm`; the rebuilt DLL has 1,262,592 bytes,
  SHA-256 `297D987C40BF679AB34867A695639A0C86143263782CD047F9574FAAD995185A`, and **0** type 3
  relocations in `.text`, versus 89 in the nightly DLL.
- `backend/linguatw/services/tinyasr_bridge.py` computes a Windows PE relocation plan before loading:
  for the known bug it requires all executable type 3 fields to be small TLS offsets (`<= 0xFFFF`) and a
  valid PE image base, then after `ctypes.CDLL` and before any export/ABI call undoes the loader's
  erroneous ASLR delta in memory (`VirtualProtect` → patch → restore page protection, idempotent per
  module base). Unsupported executable type 3 relocations raise a structured error through the existing
  `503 runtime_unavailable` path. Four model-free tests cover the parser/plan, rejection, cache/loader
  plumbing, and repair-before-ABI ordering (`backend` total **264 passed**, Ruff clean).
- Real-Windows proof on this host: with the existing allowed nightly DLL (89 type 3 fields) repaired in
  memory by the backend loader, `GET /models/asr` reports TinyASR `installed=true`,
  `dependencies_available=true`, `ready=true`, `state=ready`; `POST /audio` with
  `asr_model=tinyasr-zh-traditional` loaded the engine (`loaded=true`) and returned a structured
  `422 no_speech` for the tone probe instead of the earlier HTTP 500/access violation. The rebuilt 1.100.1
  DLL also passed a Wine loader smoke (`abi=1`, `upstream=10`, local models loaded, empty/one-sample/tone
  returned empty transcripts, bad language returned the expected error).
- **Still pending:** this host's Smart App Control blocks loading the newly built unsigned 1.100.1 DLL
  (`WinError 4551`), so direct real-Windows loading of the rebuilt DLL remains unverified here and needs
  a policy-permitting or signed host; the existing allowed nightly DLL is the one running through
  validated in-memory repair. A backend restart is required after updating the loader. Details are in
  `docs/EVALS.md` §12.5.

---

## 4. Phase plan and gates

| Phase | Scope | Exit criteria / gate |
|---|---|---|
| 0 | Audit, baseline, TinyASR/licence research, ADR 0007, this plan, ADR index | **Done**; stop for user review/commit |
| 1 | ASR abstraction (`AsrEngine`, registry, Whisper adapter) + tests; Whisper parity; default unchanged | **Done**; 109 backend tests passed, Ruff clean; stop for review/commit |
| 2 | TinyASR bridge crate + setup assets/`--with-tinyasr` + `TinyAsrEngine` (C ABI, local files, errors, lifecycle) + tests; real smoke only if toolchain + approved download available | **Implemented and smoke-verified on Linux**; 125 backend tests passed, Ruff clean; real Linux `.so` build, verified asset install, 10-clip smoke with measured CER/latency/RSS recorded above; Windows DLL built (Rust 1.101 relocation bug later fixed by pinning 1.100.1; host policy blocks loading newly built DLLs, but the existing allowed DLL runs via validated in-memory repair); stop for review/commit |
| 3 | API selection (`asr_model`), `/models/asr`, response metadata, `/health` compatibility, OpenAPI/tests | **Implemented**; 422/503/500 mapping, default parity, no downloads/loads in discovery, no path leakage; stop for review/commit |
| 4 | Setup flag + checksum/atomic install/repeatability + docs for uninstall + tests | **Implemented**; 157 backend tests passed, Ruff clean; explicit opt-in, integrity/rollback/repeatability, offline-lock, uninstall docs; stop for review/commit |
| 5 | Frontend model list/selector/status/metadata/error handling + tests | **Done**; 147 frontend tests passed (12 files), typecheck/lint/build clean; Settings selector, card engine metadata, explicit Whisper action with no auto fallback, old-backend/demo handling; stop for review/commit |
| 6 | Taiwan Mandarin evaluation protocol + optional local runner | **Done (tooling)**; 241 backend tests passed (157 prior + 84 new), Ruff clean; protocol + offline stdlib runner + deterministic tests; no consented Taiwan Mandarin dataset run yet; no "recommended" badge; stop for review/commit |
| 7 | Privacy/offline/security audit + tests/manual checklist | **Done (automated)**; 260 backend tests passed (241 prior + 19 new), Ruff clean; 160 frontend tests passed (13 files; 147 prior + 13 new), typecheck/lint/build clean; URL/redirect and service-worker API-exclusion hardening, backend-host/phone wording, no-network/missing-engine/no-leak tests, docs updated with pending physical airplane-mode/Android manual checklist; stop for review/commit |
| 8 | Docs, release notes, checklist, notices, final handoff report | **Done**; README/DEEPWIKI/DEVELOPMENT_IMPLEMENTATION/EVALS/ADR/plan/release notes/checklist/.env.example/OpenAPI updated; `THIRD_PARTY_NOTICES.md` added; full checks recorded; stop for review/commit. No APK and no "recommended" engine; real-dataset/manual/legal gates remain pending |

## 5. Risks and open items

1. **Native build availability (Linux verified; Windows root cause fixed, direct load blocked here).**
   The pinned upstream requires nightly Rust on Linux (stable 1.85 fails on unstable AVX-512/AVX-VNNI
   target features), so `Dockerfile` keeps `nightly-2026-12-29`. Windows builds must use
   `Dockerfile.windows` (Rust 1.100.1): the original nightly `windows-gnu` build contained 89 type 3
   HIGHLOW TLS relocations in `.text`, causing the Windows access violation; the backend now validates
   the PE image base/values and repairs those known small TLS offsets in memory before ABI calls, and
   rejects unsupported executable relocations with a structured error. This host's Smart App Control
   policy blocks loading the newly built unsigned 1.100.1 DLL (`WinError 4551`), so direct load of the
   fixed build still needs a policy-permitting/signed Windows host; the existing allowed nightly DLL now
   runs on this host via the in-memory repair. Serving hosts without a usable bridge continue to report
   `runtime_unavailable`.
2. **Explicit approval to download model assets (granted and exercised 2026-12-30).** The zh pack +
   VAD were downloaded and checksum-verified through the explicit `--with-tinyasr` path only; serving
   remains network-free and offline-locked.
3. **Licence recency / legal review.** Apache-2.0 relicense is one day old at audit; no tagged release;
   PyPI binding remains GPL-3.0-or-later; YODAS v3 attribution. `THIRD_PARTY_NOTICES.md` now records
   obligations and a direct-dependency summary, but complete transitive notices and legal review remain
   pending before redistributing a native binary, image, or app.
4. **Taiwan Mandarin accuracy unknown.** Upstream Chinese benchmark does not establish Taiwan accents,
   vocabulary or noise performance; evaluation gate required before any "recommended" label. The
   10-clip Common Voice smoke (mean CER 9.0%) is preliminary only.
5. **Memory/size claims (preliminary local measurement).** Compressed download is 39,185,289 bytes
   (~37.4 MiB), installed assets are 52,056,506 bytes (~49.6 MiB), and measured process peak RSS was
   129.1 MB on one host/clip set (steady ~121.7 MB before unload). Keep upstream estimates labelled
   and treat these as preliminary until Phase 6 measures more broadly.
6. **One-active-engine switching.** Must avoid double-load races, handle concurrent requests, and
   ensure unload/reload semantics are testable with fakes; measure memory to confirm benefit.
7. **Native bridge maintenance.** Thin wrapper around pinned C ABI; upstream has no release tags and
   may change API (currently version 10). Pin commit + verify `tinyasr_version() == 10`; fail clearly
   on mismatch. `tinyasr_load_file` path strings must be UTF-8; Windows path handling needs care.
8. **Silero VAD licence notice (MIT)** must accompany any binary/model distribution; it is recorded in
   `THIRD_PARTY_NOTICES.md` and `backend/native/tinyasr-bridge/README.md`, and must also be included
   with any redistributed bridge build output.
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
  local smoke testing. **Approved and exercised 2026-12-30** (results above). Any future redistributable
  binary or bundled asset still requires legal/licence review; no weights or binaries are committed.
