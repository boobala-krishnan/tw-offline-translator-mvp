# LinguaTW DeepWiki

Technical guide to the LinguaTW MVP: architecture, APIs, data flow, configuration, privacy guarantees,
testing, and limitations. For what was actually executed and measured, see [`EVALS.md`](EVALS.md); for
audit findings and decisions, see [`AUDIT.md`](AUDIT.md) and [`adr/`](adr/).

## 1. System overview

LinguaTW is a local-only Taiwan Mandarin (`zh-TW`) → English speech translator MVP. It has two parts:

- `web/` — mobile-first React 19 + TypeScript (strict) + Vite 8 single-page app with a browser recorder,
  Demo mode, privacy copy, connection diagnostics, and a production-only service worker.
- `backend/` — Python 3.12 FastAPI service that validates PCM WAV uploads, routes through a selectable
  local ASR engine registry (`whisper-small` default; optional `tinyasr-zh-traditional` via an explicitly
  built C ABI bridge), normalises output to Traditional Chinese with OpenCC (`s2twp`), and translates with
  local MarianMT (`agentlans/zhtw-en`).

```mermaid
flowchart LR
  subgraph Browser["Browser (web/)"]
    UI[React UI] --> Rec[Web Audio recorder]
    UI --> Demo[Canned phrasebook]
    Rec -->|16 kHz mono PCM WAV blob| Client[Typed API client]
  end
  subgraph Backend["Local FastAPI backend (backend/)"]
    Client -->|"GET /health"| Health[Health / readiness]
    Client -->|"GET /models/asr"| Catalog[ASR registry metadata + cache/runtime probe]
    Client -->|"POST /audio multipart file + optional asr_model"| API[audio handler]
    API --> WAV[stdlib WAV decode + validation]
    WAV --> Gate[digital-silence gate]
    Gate --> Registry{ASR engine registry: explicit ID}
    Registry -->|default whisper-small| ASR[Whisper small, language=zh]
    Registry -->|tinyasr-zh-traditional| Tiny[TinyASR native bridge + local .tzf/Silero VAD]
    ASR --> OpenCC[OpenCC s2twp]
    Tiny --> OpenCC
    OpenCC --> MT[Marian zhtw-en]
    MT --> Resp[transcript + translation + engine metadata JSON]
  end
  Client -->|"POST /translate"| TL[Local translator]
  Client -->|"POST /demo (not used by UI)"| DemoEP[Demo phrasebook]
```

Key properties:

- **No cloud inference or fallback.** The only code path that contacts the network is the explicit setup
  command `python -m linguatw.setup_models` (with `--with-tinyasr` as an explicit opt-in). `POST /audio`
  never downloads engines and never silently switches to another ASR engine; missing/unready selection
  returns structured `503`, and unknown IDs return `422 unknown_asr_model`.
- **No telemetry/analytics/remote fonts.** All UI assets are local. FastAPI's Swagger/ReDoc pages are
  disabled; `/openapi.json` is served.
- **No persistence of user content.** Audio is processed in memory; conversation cards live only in React
  state; request bodies, transcripts and translations are not logged.
- **Single clip by default; Live (beta) behind a build-time flag.** One Single clip recording (≤12 s in
  the UI) equals one WAV upload and one JSON response. When built with `VITE_LINGUATW_LIVE_MODE=true`,
  a `Live (beta)` sub-mode keeps the microphone open, cuts speech with an on-device VAD, and uploads one
  utterance WAV at a time. Neither mode streams partial text; the UI says "near-live, not word-by-word
  streaming."

## 2. Repository map

```text
taiwan-offline-translator-mvp/
├── AGENTS.md, README.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, LICENSE, .gitignore
├── RELEASE_NOTES.md, FIRST_RELEASE_CHECKLIST.md, THIRD_PARTY_NOTICES.md
├── assets/
│   ├── branding/ (icon-1024, wordmark.svg, README.md)
│   └── screenshots/ (concept art only — labelled in README)
├── backend/
│   ├── app.py                         # launcher: python app.py
│   ├── requirements.txt               # core API (no PyTorch)
│   ├── requirements-models.txt        # + torch, transformers, sentencepiece, opencc
│   ├── requirements-dev.txt           # + pytest, httpx, ruff
│   ├── pyproject.toml                 # pytest + ruff config
│   ├── .env.example                   # documented backend settings
│   ├── native/tinyasr-bridge/         # explicit-only pinned Rust C ABI bridge (no committed binary)
│   ├── linguatw/
│   │   ├── config.py                  # Settings, pinned models, CACHE_FILES, offline env
│   │   ├── main.py                    # create_app: routes, CORS, error handlers
│   │   ├── schemas.py                 # Pydantic request/response models
│   │   ├── errors.py                  # AppError + error envelope
│   │   ├── setup_models.py            # explicit download + verification command
│   │   ├── tinyasr_assets.py          # pinned TinyASR asset manifest/verify/install
│   │   ├── evaluate.py                # Phase 6 offline evaluation runner + CLI
│   │   ├── evaluation_metrics.py      # CER/WER tokenisation, chrF, statistics
│   │   ├── evaluation_report.py       # Markdown report renderer
│   │   ├── audio/wav.py               # WAV validation/decoding/resampling
│   │   └── services/
│   │       ├── asr.py                 # AsrEngine protocol, registry, descriptors
│   │       ├── demo.py                # 8 canned phrases
│   │       ├── engines.py             # WhisperAsrEngine, LocalMarianTranslator
│   │       ├── tinyasr_bridge.py      # ctypes native bridge wrapper (TinyASR)
│   │       ├── manager.py             # cache check, lazy load-once ModelManager
│   │       ├── runtime.py             # import probe + device resolution
│   │       ├── text.py                # OpenCC s2twp converter + fallback
│   │       └── pipeline.py            # health, translate, process_audio
│   └── tests/                         # 264 tests, no weights/PyTorch needed
└── web/
    ├── package.json, package-lock.json, tsconfig.json, vite.config.ts, eslint.config.js
    ├── index.html, .env.example
    ├── public/ (manifest.webmanifest, sw.js, icons/*.png generated from branding icon)
    └── src/
        ├── main.tsx, App.tsx, asr.ts, config.ts, connection.ts, conversation.ts, errors.ts, mode.ts, styles.css
        ├── api/ (types.ts, client.ts + tests)
        ├── audio/ (wav.ts, recorder.ts, audio-worklet.js, vad.ts, live.ts + tests)
        ├── live/ (types.ts, segment-queue.ts + tests)
        ├── demo/ (phrasebook.ts + sync test)
        ├── components/ (ConnectionPanel, RecorderPanel, LivePanel, LocalSubmodeSwitch, DemoPanel,
        │                ConversationList, EntryCard, CopyButton, ModeSwitch, PrivacyNotice, StatusPill, icons)
        └── test/setup.ts
```

Documentation: [`AUDIT.md`](AUDIT.md), [`DEEPWIKI.md`](DEEPWIKI.md), [`EVALS.md`](EVALS.md),
[`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md), [`TINYASR_INTEGRATION_PLAN.md`](TINYASR_INTEGRATION_PLAN.md),
[`DEVELOPMENT_IMPLEMENTATION.md`](DEVELOPMENT_IMPLEMENTATION.md), [`adr/`](adr/).

## 3. Backend

### 3.1 Settings and environment

`Settings` (`linguatw/config.py`) is an immutable dataclass built from environment variables. Every
setting is optional; defaults are local-safe. `Settings.apply_offline_environment()` sets `HF_HOME` to the
model cache directory and, when `allow_model_download` is false (default), sets `HF_HUB_OFFLINE=1`,
`TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`. It runs at app creation before model libraries load.

| Variable | Default | Purpose |
|---|---|---|
| `LINGUATW_HOST` | `127.0.0.1` | Bind address for `python app.py`. Use `0.0.0.0` only for LAN access. |
| `LINGUATW_PORT` | `8000` | Bind port. |
| `LINGUATW_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173` | Comma-separated exact origins; no wildcard. |
| `LINGUATW_MODEL_CACHE_DIR` | `%HF_HOME%` if set, else `~/.cache/linguatw/models` | Model cache root; Hugging Face files live under `hub/`. |
| `LINGUATW_ASR_MODEL_ID` / `LINGUATW_ASR_REVISION` | `openai/whisper-small` / `973afd24…` | Pinned ASR model. |
| `LINGUATW_TRANSLATION_MODEL_ID` / `LINGUATW_TRANSLATION_REVISION` | `agentlans/zhtw-en` / `b7e27028…` | Pinned translation model. |
| `LINGUATW_DEVICE` | `auto` | `auto` (CUDA if available else CPU), `cpu`, `cuda`. |
| `LINGUATW_ALLOW_MODEL_DOWNLOAD` | `false` | If true, disables offline locks and allows HF downloads during loading. Not recommended. |
| `LINGUATW_ASR_LANGUAGE` / `LINGUATW_ASR_TASK` | `zh` / `transcribe` | Whisper generation options. |
| `LINGUATW_ASR_MAX_NEW_TOKENS` / `LINGUATW_TRANSLATION_MAX_NEW_TOKENS` | `224` / `256` | Decoding caps. |
| `LINGUATW_TRADITIONAL_CONVERSION` | `true` | Enables OpenCC `s2twp` conversion; falls back honestly if unavailable. |
| `LINGUATW_MAX_AUDIO_BYTES` | `10485760` (10 MB) | Upload size cap. |
| `LINGUATW_MIN_AUDIO_DURATION_S` / `LINGUATW_MAX_AUDIO_DURATION_S` | `0.25` / `30` | WAV duration bounds. |
| `LINGUATW_ASR_LOCK_TIMEOUT_S` | `5.0` | Max seconds an `/audio` call waits for the single ASR lock before `503 backend_busy`. |
| `LINGUATW_TINYASR_LIBRARY` | unset (auto-discover `backend/native/tinyasr-bridge/target/release/`) | Explicit path (file or directory) to a separately built TinyASR bridge library. Missing/unusable library reports `runtime_unavailable`; never built or downloaded while serving. |
| `LINGUATW_TINYASR_THREADS` / `LINGUATW_TINYASR_BEAM` | `1` / `4` | TinyASR native inference threads and beam width. |
| `LINGUATW_TARGET_SAMPLE_RATE` | `16000` | Resampled audio rate fed to the selected ASR engine. |

Startup: `backend/app.py` configures logging, builds `create_app(Settings.from_env())`, and runs uvicorn.
`.env` files are not auto-loaded by the backend; export variables in your shell or use the process
environment. Tests inject `Settings` objects, fake managers and fake converters directly.

### 3.2 Health and readiness

`GET /health` → `HealthResponse`:

```json
{
  "status": "ok",
  "service": "linguatw-backend",
  "version": "0.1.0",
  "mode": "local",
  "models_ready": true,
  "setup_required": false,
  "download_allowed": false,
  "setup_command": "python -m linguatw.setup_models",
  "models": {
    "asr": {"id": "openai/whisper-small", "revision": "973afd24…", "installed": true,
            "dependencies_available": true, "loaded": false, "ready": true, "state": "ready"},
    "translation": {"id": "agentlans/zhtw-en", "revision": "b7e27028…", "installed": true,
            "dependencies_available": true, "loaded": false, "ready": true, "state": "ready"}
  },
  "device": {"requested": "auto", "resolved": "cpu"}
}
```

- `installed` comes from `huggingface_hub.try_to_load_from_cache` against the pinned revision and
  `CACHE_FILES` (required files plus at least one weights file). It never hits the network.
  Successful checks are cached per process in `ModelManager._installed_cache`.
- `dependencies_available` comes from `runtime.check_runtime()`: it actually imports `torch`,
  `transformers` and `sentencepiece` once per process (cached). Failure reasons are reduced to
  `module:ExceptionType` and never returned by the API.
- State precedence per model: `runtime_unavailable` > `not_installed` > `ready`. `ready` means cached and
  runtime importable; `loaded` reports whether the engine is currently in memory.
- `models_ready` is true only when both models are `ready`. `status` is `ok` iff `models_ready`, else
  `degraded`. `setup_required` is true when either model's files are missing.
- `device.requested` echoes the setting; `device.resolved` tries CUDA via PyTorch when requested and falls
  back to `cpu`.
- Health responses contain no filesystem paths, environment values or credentials.
- `/health` keeps reporting the default Whisper model in `models.asr`; optional TinyASR readiness is
  exposed by `GET /models/asr` (below).

`GET /models/asr` → `AsrModelsResponse` (metadata and readiness only):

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
      "ram_note": "Not measured locally; RAM depends on runtime and device.",
      "source": "openai/whisper-small@973afd24965f72e36ca33b3055d56a652f456b4d",
      "license": "Apache-2.0",
      "attribution": "OpenAI Whisper",
      "installed": true,
      "dependencies_available": true,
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
      "language": "zh-Hant (Mandarin; preliminary Taiwan Mandarin smoke only)",
      "script": "Traditional Chinese",
      "offline": true,
      "download_bytes": 39185289,
      "download_label": "~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)",
      "ram_note": "Observed ~129 MB peak process RSS in a 10-clip Linux container smoke (includes Python backend); upstream estimate ~120 MiB.",
      "source": "TelegramMessenger/TinyASR@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239 models/zh.tzf.gz + models/silero_vad.onnx.gz",
      "license": "TinyASR engine and models: Apache-2.0; Silero VAD: MIT; trained primarily on YODAS v3 (CC BY 3.0; see the dataset card for per-source attribution).",
      "attribution": "TinyASR (dkaraush/tinyasr), TelegramMessenger/TinyASR, Silero VAD, YODAS v3",
      "installed": false,
      "dependencies_available": true,
      "loaded": false,
      "ready": false,
      "state": "not_installed",
      "setup": "python -m linguatw.setup_models --with-tinyasr"
    }
  ]
}
```

- Discovery never constructs or loads model engines and never downloads weights: it checks the local
  cache (`installed`), probes the runtime (PyTorch imports or the built TinyASR bridge), and reports
  whether that engine is the currently `loaded` one.
- `state` uses the same `runtime_unavailable` > `not_installed` > `ready` precedence as `/health`.
  `download_bytes` is the verified compressed asset size; `ram_note` labels local measurements versus
  upstream estimates; responses contain no filesystem paths.

### 3.3 HTTP API

CORS is enabled for configured origins with methods `GET, POST, OPTIONS`, headers `Content-Type`,
credentials disabled. Interactive `/docs` and `/redoc` return the JSON 404 error; `/openapi.json` returns
the schema.

#### `POST /demo`

Optional JSON body `{"index": 0}` (`0 ≤ index ≤ 1,000,000`; default 0 when body omitted). Returns a
deterministic phrase from the 8-phrase phrasebook, wrapping the index:

```json
{"mode":"demo","demo":true,"transcript_zh_tw":"請問，捷運站怎麼走？",
 "translation_en":"Excuse me, how do I get to the MRT station?",
 "index":0,"total_phrases":8,
 "note":"Demo phrasebook only. No microphone audio was captured and no model was used."}
```

No model, audio decoder or microphone is involved. The web UI mirrors the phrasebook locally and does
not call this endpoint.

#### `POST /translate`

JSON body `{"text": "請問，捷運站怎麼走？"}`. `text` is trimmed; must be 1–500 characters and contain at
least one non-whitespace character. Requires the translation model only (ASR is not loaded). Response:

```json
{"mode":"local","input_text":"請問，捷運站怎麼走？",
 "translation_en":"Excuse me, how do I get to the MRT station?",
 "model":"agentlans/zhtw-en","timing_ms":{"total":274}}
```

Input is expected to be Traditional Chinese; no script conversion is applied on this endpoint. Validation
errors return `422 invalid_request` without echoing the submitted text. Missing/unavailable models map to
503 errors described below.

#### `POST /audio`

Multipart form upload with a required file field named `file`, two optional live fields, and an optional
ASR engine selector:

- `client_segment_id` (`^[A-Za-z0-9_-]{1,64}$`) and `sequence` (integer `0–100000`) must be supplied
  together or both omitted; partial pairs, invalid IDs, and out-of-range sequences return
  `422 invalid_request` before reading the audio. Single-clip callers omit both. The built-in recorders
  send `linguatw-recording.wav` (Single clip) or `linguatw-live-<sequence>.wav` (Live) with type
  `audio/wav`.
- `asr_model` selects a registered local engine (`whisper-small`, `tinyasr-zh-traditional`). Omitted,
  blank, or whitespace-only values use the default `whisper-small`. Values are trimmed and must match
  `^[a-z0-9][a-z0-9-]{0,63}$` and a registered ID; unknown or malformed values return
  `422 unknown_asr_model` before audio validation, without echoing the submitted value. The backend
  never silently falls back to another engine: unavailable selections return `503` (`model_not_installed`,
  `runtime_unavailable`, or `model_load_failed`) with setup hints; only one ASR engine stays loaded.

Processing order in `main.py` / `services/pipeline.py`:

1. Validate the paired live fields, then resolve/validate `asr_model`, closing the upload on errors.
2. Declared MIME type must be one of `audio/wav`, `audio/x-wav`, `audio/wave`, `audio/vnd.wave`
   (case-insensitive, parameters stripped), else `415 unsupported_media_type` (file closed).
3. Body is read in 1 MiB chunks up to `max_audio_bytes`; exceeding it aborts with `413 audio_too_large`.
   If `request.is_disconnected()` is true after reading, return `499 client_disconnected` before decoding.
4. `decode_wav` validates RIFF/WAVE header, uncompressed PCM, 1–2 channels, 16-bit samples, sample rate
   8–96 kHz, non-zero frames, duration within `[min_audio_duration_s, max_audio_duration_s]`, then
   downmixes and linearly resamples to `target_sample_rate` (16 kHz). Failures are `400 invalid_audio`,
   `400 audio_too_short`, `400 audio_too_long`. A second disconnect check runs before inference starts.
5. If peak absolute amplitude < `1e-4`, return `422 no_speech` before touching any model.
6. Lazy-load the selected ASR engine (`ModelManager.get_asr(engine_id)`; Whisper defaults to
   `language="zh"`, `task="transcribe"`, TinyASR to `zh-Hant` local files), acquire the single ASR
   engine lock within `asr_lock_timeout_s` (or fail with `503 backend_busy`), and transcribe. A load
   failure returns `503 model_load_failed`; an inference exception or invalid output returns
   `500 inference_failed` (retryable).
7. Convert transcript with OpenCC `s2twp` when available. If the result has no Unicode letter/digit,
   return `422 no_speech`.
8. Lazy-load the translator (independent of ASR selection), translate, reject empty output with
   `500 inference_failed`.
9. Return `AudioResponse`, echoing `client_segment_id` and `sequence` (both `null` when omitted):

```json
{"mode":"local","transcript_zh_tw":"整理裡面的聲音與字幕",
 "translation_en":"Organize the sounds and subtitles inside",
 "asr_model":"openai/whisper-small","asr_engine":"whisper-small",
 "asr_engine_name":"Whisper Small","asr_runtime":"PyTorch + Transformers",
 "translation_model":"agentlans/zhtw-en",
 "audio_duration_ms":3360,"traditional_conversion":"opencc-s2twp",
 "timing_ms":{"decode":3,"asr":1628,"translation":206,"total":5886},
 "client_segment_id":null,"sequence":null}
```

Echo fields are for client ordering/sanity checks only: the server keeps no session state and does not
deduplicate retries. `asr_model` echoes the selected engine's underlying model/asset ID
(`openai/whisper-small` for Whisper default, `TelegramMessenger/TinyASR` for TinyASR);
`asr_engine` is the stable registry ID and `asr_engine_name`/`asr_runtime` are its display metadata.
`traditional_conversion` is `"opencc-s2twp"` or `"none"`. `audio_duration_ms` is the decoded source
duration. `timing_ms.total` includes model loading on the first request after startup.

#### Error envelope

All application and framework errors use:

```json
{"error": {"code": "model_not_installed", "message": "…", "retryable": false}}
```

| HTTP | `code` | When | Retryable |
|---|---|---|---|
| 400 | `invalid_audio` | Not RIFF/WAVE, non-PCM, unsupported channels/bit depth/sample rate, empty samples | false |
| 400 | `audio_too_short` | Duration < 0.25 s (default) | true |
| 400 | `audio_too_long` | Duration > 30 s (default) | true |
| 413 | `audio_too_large` | Upload > 10 MB (default) | false |
| 415 | `unsupported_media_type` | Declared MIME type not WAV | false |
| 422 | `invalid_request` | Pydantic/body validation (missing field, blank text, too long, bad index, live fields unpaired/bad ID/out-of-range sequence, malformed form field) | false |
| 422 | `unknown_asr_model` | `asr_model` is not a registered engine ID (message never echoes the input) | false |
| 422 | `no_speech` | Digital silence, empty ASR transcript, or transcript without letters/digits | true |
| 499 | `client_disconnected` | Caller disconnected before decoding/inference started | true |
| 500 | `inference_failed` | Model call raised or returned empty output | true |
| 500 | `internal_error` | Unexpected exception (only its type is logged) | true |
| 404 | `not_found` | Unknown route, including `/docs` and `/redoc` | false |
| 405 | `method_not_allowed` | Wrong HTTP method on an existing route | false |
| 503 | `backend_busy` | Another ASR call held the engine lock for `asr_lock_timeout_s` | true |
| 503 | `model_not_installed` | Required cache files for the selected engine are missing for the pinned revision/assets | false |
| 503 | `runtime_unavailable` | Runtime import probe failed (PyTorch stack or TinyASR native bridge) | false |
| 503 | `model_load_failed` | Selected engine `load()` raised (corrupt cache, OOM, device issue) | false |
| other | `http_error` | Other Starlette HTTP errors | false |

The frontend validates/parses this shape (`web/src/api/client.ts`), maps network failures to
`backend_unreachable`, timeouts to `timeout`, non-JSON success bodies to `invalid_response`, and any 404
to `not_found`.

### 3.4 Model management and setup

- `is_model_installed(kind, cache_dir, model_id, revision)` checks the local Hugging Face hub cache
  layout (`<cache>/hub`) via `try_to_load_from_cache`; no network.
- `AsrEngineRegistry` maps stable IDs to descriptors (`whisper-small` default, optional
  `tinyasr-zh-traditional`) carrying metadata, factories, and install/runtime hooks. Unknown IDs raise
  `422 unknown_asr_model` from `resolve()`; `get()` enforces the ID pattern and treats blank as default.
- `ModelManager` keeps at most one active ASR engine with a lock and double-checked state; switching
  drops the previous engine before loading the selected one, and a failed load leaves no active ASR
  (`model_load_failed`, retryable by a later request). Readiness is re-checked before loading. Engines are
  `WhisperAsrEngine` (`AutoProcessor` + `WhisperForConditionalGeneration`, alias `LocalWhisperAsr`),
  `TinyAsrEngine` (local `.tzf` + Silero VAD via the pinned native bridge), and `LocalMarianTranslator`
  (`AutoTokenizer` + `AutoModelForSeq2SeqLM`); heavy libraries are imported lazily inside `load()`, moved
  to the resolved device, set to eval mode, and run under `torch.inference_mode()`. Marian uses
  `num_beams` from the model's generation config (fallback 4). ASR adapters serialise inference with a
  `threading.Lock` acquired with `asr_lock_timeout_s` (default 5 s) and raise `503 backend_busy` on
  timeout; `LocalMarianTranslator.translate()` holds its own lock. The core API and 264 unit tests run
  without PyTorch or model weights. On Windows, `tinyasr_bridge.py` parses the DLL's PE relocation table
  before calling exports. For the known Rust 1.101 `windows-gnu` native-TLS regression (small TLS-offset
  type 3 HIGHLOW entries in `.text`), it validates the image base and stored values and undoes Windows'
  erroneous ASLR delta in memory before ABI checks, restoring page protection; unsupported executable
  type 3 relocations return a structured unavailable error instead of crashing. A Rust 1.100.1 build
  (`Dockerfile.windows`) has zero such relocations and needs no repair.
- `ModelManager.list_asr_models()` (used by `GET /models/asr`) combines registry metadata with
  `_asr_status()` per engine (`installed` cache check, runtime probe, active `loaded` flag, state
  precedence) without constructing engines or touching the network.
- `python -m linguatw.setup_models [--cache-dir PATH]` is the only network command. It clears
  `HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE`/`HF_DATASETS_OFFLINE`, sets `HF_HOME`, downloads the allow-listed
  files for each pinned revision with `snapshot_download`, and prints `[ok]`/`[missing]` per model.
  `--with-tinyasr` explicitly installs the pinned TinyASR zh pack + Silero VAD into
  `<cache>/tinyasr/<revision>/` alongside a `manifest.json` (source URLs, compressed/installed sizes,
  SHA-256 digests, license notice); the default setup never downloads TinyASR. Exit code 1 if anything
  fails or required files are missing.
- TinyASR install lifecycle: downloads stream to a hidden `.staging-*` directory under `<cache>/tinyasr/`,
  enforce exact compressed size + SHA-256 before gzip decompression, hash/size-check decompressed files,
  fsync files, then swap the staged revision directory into place (an existing directory is moved to a
  hidden backup and restored if the swap fails; backup removal is best-effort). Download URLs and every
  redirect hop are restricted to HTTPS on `huggingface.co` / `*.huggingface.co` / `*.hf.co` (default
  port 443, no credentials, max 10 redirects), and off-policy URLs are rejected before opening.
  Failures remove staging,
  remove the `tinyasr/` parent only when it is empty, and never touch `hub/` or other cache entries.
  Repeated runs verify existing decompressed files with SHA-256 (`deep=True`) and skip downloads when
  valid; corrupt files trigger a clean reinstall. Output includes source URL, compressed size, SHA-256,
  destination, progress markers, and the TinyASR/Silero/YODAS license notice.
- Uninstall: delete only `<cache>/tinyasr/` (or the configured `--cache-dir` equivalent). Whisper/Marian
  files under `<cache>/hub/` and the native bridge build are untouched; subsequent `/models/asr` reports
  TinyASR not installed (or runtime-unavailable if the bridge is also missing).
- First request after startup loads the required model(s); the UI warns this can take several seconds on
  CPU. Models remain loaded for the process lifetime (TinyASR unloads the previous ASR when selected).

### 3.5 Evaluation runner and protocol (Phase 6)

- **Protocol:** [`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md) (version `1.0`) defines consent/license
  rules, the manifest schema, required Taiwan Mandarin coverage axes, metrics, runner usage, and
  provisional release gates. No "recommended" badge is granted by code or reports (`report["recommendation"]`
  is always `"none"`).
- **`linguatw/evaluate.py`** (standard library only, `python -m linguatw.evaluate`): validates the JSON
  manifest (`consent_confirmed: true`, non-empty `license`, non-empty `items` with unique `id`, `audio`,
  `transcript_zh_tw` that may be empty for silence, optional `translation_en`, `speaker`, and non-empty
  string `conditions`) and checks each local WAV against the product limits (0.25–30 s, ≤10 MB, 16-bit PCM
  mono/stereo, 8–96 kHz) **before any backend call**. `--validate-only` exits without touching the backend.
- **Backend transport:** injectable `UrlLibTransport` with proxies disabled calls only local
  `GET /health`, `GET /models/asr`, and `POST /audio` (multipart always with explicit `asr_model` and WAV
  file). Preflight requires translation ready (health may be `degraded` while Whisper is missing if TinyASR
  is ready) and `/models/asr` present (404 → `models_asr_unavailable`). Default evaluates all ready
  catalog engines and lists unready ones in `skipped_engines`; explicit unknown IDs fail
  `unknown_asr_engine`; explicit unready IDs fail `engine_not_ready` with the setup command unless
  `--skip-unready`; no ready engine → `no_ready_engines`. The runner never installs, downloads, falls back,
  calls `/translate`, or retries requests.
- **Metrics (`linguatw/evaluation_metrics.py`):** NFKC + casefold normalization; CER tokens are each
  letter/number character (punctuation/whitespace removed); WER tokens are one token per Han character plus
  contiguous non-Han letter/digit runs; unit-cost Levenshtein; pooled and mean CER/WER; normalized exact
  match; empty-reference silence clips yield `null` CER/WER and feed `empty_reference_activation_rate`;
  chrF (beta=2, n=1..6, 0–100) on `translation_en` vs optional reference (computed from actual ASR
  output); nearest-rank percentiles. For each engine the report aggregates accuracy, condition-wise
  breakdowns, first/cold/subsequent/all latency and RTF (wall and server), compressed download metadata,
  and stability (success/failure rates, error codes, connection/timeout failures, engine echo
  mismatches/missing, `aborted_early`). `--rss-pid` samples peak backend RSS via a daemon thread
  (Linux `/proc/<pid>/status` or Windows `K32GetProcessMemoryInfo` working set). `--max-consecutive-failures`
  (default 3, `0` off) stops an engine early on consecutive request failures.
- **Report privacy:** aggregate-only by default; never includes transcripts, translations, audio paths,
  raw error messages, or absolute paths. `--include-items` adds only item IDs and numeric scores/error
  code. `linguatw/evaluation_report.py` renders the same report to Markdown with an explicit
  no-recommendation note. The runner uses locally supplied data only and does not retain audio.
- **Status:** deterministic tests (fake transport, synthetic WAVs) pass; **no real consented Taiwan Mandarin
  dataset has been run through the runner yet**, so no release-gate accuracy/latency/RAM results exist.
  Real-model evaluation runs are manual and separate from `pytest`.

## 4. Frontend

### 4.1 Stack and scripts

React 19.3.1, TypeScript 5.9.3 strict (`noUncheckedIndexedAccess`, `noUnusedLocals/Parameters`,
`verbatimModuleSyntax`), Vite 8.4.4, Vitest 5.1.2 + jsdom, Testing Library, ESLint 10 flat config with
`typescript-eslint` and `react-hooks` (including React 19 hook rules). No `any` in source; no runtime
dependencies beyond React. Scripts: `dev`, `build` (`tsc --noEmit && vite build`), `preview`, `typecheck`,
`lint`, `test`, `test:watch`.

Configuration: `VITE_LINGUATW_API_BASE_URL` (default `http://127.0.0.1:8000`), normalized by stripping
trailing slashes, and `VITE_LINGUATW_LIVE_MODE` (build-time beta flag; `true`/`1` case-insensitive enables
the `Live (beta)` local sub-mode, default `false`). Vite embeds both at build/dev time
(`web/.env.example`). Vite dev port 5173, preview port 4173, both `strictPort`.

### 4.2 Application state and flows (`App.tsx`)

- **Modes:** `local` (default) and `demo`. Switching modes invalidates the current capture generation and
  pending start attempt, cancels any active recording (releasing the mic), resets error/timer, returns to
  `idle`, and announces the change via a screen-reader live region. Switching to `local` triggers a health
  refresh.
- **Health check:** on mount and on demand (`refreshHealth`), calls `GET /health` with a 20 s timeout and
  ignores stale responses via a request id. Connection state: `checking`, `online` (with `HealthResponse`)
  or `offline` (message). Header status pill reflects mode/connection: `Demo mode`, `Local · checking`,
  `Local · backend offline`, `Local models`, or `Local · not ready`.
- **Speech recognition model catalog and selection:** on mount and alongside every health refresh, the
  app calls `GET /models/asr` (metadata/cache/runtime only; no downloads or loads) and keeps the result
  in session state (`loading` / `ready` / `unsupported` / `error`). The selected engine defaults to
  `whisper-small` and is never persisted. Local recording/live readiness requires the backend connection,
  the translation model ready, and the selected ASR engine ready (from the catalog, or the default
  Whisper health fallback before the catalog loads and on older backends). Switching engines validates
  against a fresh `GET /models/asr` first: an unknown engine or failed validation leaves the previous
  selection unchanged and shows an error; a known ready engine becomes selected and shows a `Ready`
  badge with a lazy warm-up hint (the model loads on the next `/audio` request) until a response reports
  that engine; a known not-ready engine can be selected but keeps recording disabled. `Loading` is shown
  only while the catalog is being read or a selection is being validated, not while a ready lazy-loaded
  engine waits for its first request. Recording sends `asr_model` only when a non-default engine is
  selected. Failed `/audio` requests with `unknown_asr_model` also refresh readiness. Not-ready
  engines show setup guidance and an explicit `Use installed Whisper` action; there is no automatic
  fallback. A 404 from `/models/asr` marks the backend as older and shows a disabled default-Whisper row
  while default Whisper keeps working. Errors for unavailable models, unavailable runtimes, old
  backends, and invalid selections are surfaced in the sheet/banner (`src/asr.ts` holds status helpers
  and labels: `Ready`, `Not installed`, `Loading`, `Unavailable`, `Error`).
- **Recording state machine:** `idle → requesting → recording → processing → idle`. `handleStart` only
  runs in Local mode when the connection is online, translation is ready, and the selected ASR engine is
  ready; missing mic/secure-context errors are mapped to specific `RecorderError` codes and shown with
  hints. Start-attempt and capture-generation counters ensure stale permission results or in-flight
  requests after stop/mode change/unmount are discarded and their recordings cancelled. Unmount cleanup
  cancels an active capture.
- **Timing/auto-stop:** while `recording`, a 100 ms interval updates elapsed time; reaching 12 s triggers a
  single auto-stop via a guard ref. The recorder panel shows a `role="timer"` readout and progress bar.
- **Stop/upload:** `stopRecording` sets `processing`, stops the recorder to obtain the WAV `Blob`, uploads
  via `analyzeAudio` (multipart field `file`, optional `asr_model` when a non-default engine is selected;
  180 s timeout), and on success appends a Local `EntryCard` (newest first) with transcript,
  translation, model names, optional engine name/runtime, audio duration, total inference ms, and
  OpenCC conversion state. `EntryCard` Details shows `ASR: <engine name or asr_model>` plus the runtime
  when returned. API errors map to `UiError` with hints; readiness/connectivity errors
  (`backend_unreachable`, `model_not_installed`, `runtime_unavailable`, `unknown_asr_model`, `not_found`)
  also trigger a health/catalog refresh. `processing`/`requesting` cannot be started again.
- **Errors:** shown in `RecorderPanel` with an alert role; for `backend_unreachable`, `model_not_installed`,
  `runtime_unavailable`, and `timeout` an "Open Demo mode" shortcut is offered.
- **Conversation:** in-memory `ConversationEntry[]` only; never persisted. `ConversationList` shows empty
  state or cards with source badge (`Local model` or `Demo · canned phrase`), timestamp, Chinese and
  English text, and a 44 px Copy button per text. `CopyButton` uses `navigator.clipboard.writeText`,
  resets feedback after 1.8 s, and reports "Copy failed" with guidance if the API is unavailable or
  rejected. `Clear conversation` empties the list.
- **Demo mode:** local phrasebook (8 phrases, same content as backend `services/demo.py`). `Add demo
  phrase` cycles through phrases and appends cards labelled "not produced by a model". It makes zero
  network requests, does not open the microphone, and works with the backend down and network offline.
  Demo cards never show Details/ASR engine metadata or claim TinyASR produced them, even if TinyASR is
  selected for Local mode.
- **Accessibility/layout:** mobile-first single-column CSS that widens on desktop, ≥44 px touch targets,
  semantic headings/sections, `role="status"`/`aria-live` announcements, `role="alert"` errors, visible
  focus styles, `lang="zh-Hant-TW"` on Chinese text blocks, no remote fonts or assets.
- **Live (beta) orchestration (`App.tsx`, `src/live/`):** shown only when the build flag is enabled;
  Single clip stays selected on load. Local mode carries a `Single clip` / `Live (beta)` sub-mode switch.
  - `startLiveCapture` creates a session ID, runs browser VAD, and hands `LiveSegment`s to `SegmentQueue`
    with sequential `POST /audio` (`client_segment_id`, `sequence`, optional `asrModel` for a non-default
    selected engine, 30 s timeout for sequence 0, 12 s afterwards). Cards are added on `200`, deduped by
    `client_segment_id`; the label is
    `Local model · live segment N` with `N` the 1-based accepted count (skipped `no_speech` leaves no
    gap; internal `sequence` remains 0-based). Entries live in the same in-memory conversation list.
  - Queue policy: pending depth 4, warning badge at ≥2; on overflow the new/queued blobs are released,
    capture is stopped, and the in-flight item may finish. One retry for transient network/502/503/504
    (including `backend_busy`); timeouts never retry; `422 no_speech` increments the skipped count and
    does not consume the 60-accepted-segment cap; other 422s/contract mismatches stop the session. The
    10-minute timer and 60-card cap stop capture cleanly and drain.
  - Stop releases the microphone immediately, flushes the current utterance when active speech ≥400 ms,
    and drains sequentially; Cancel aborts in-flight and queued work and releases blobs. Mode switch,
    sub-mode switch, unmount, and `visibilitychange` (hidden) abort; hiding leaves a persistent banner
    until dismissed. Unexpected microphone end stops capture with a banner. The live panel shows
    requesting/listening/draining/ended/error states, elapsed timer, counts, cold-start hint, Retry and
    Open Demo shortcuts; a sticky bar keeps the active microphone visible while scrolling. New cards
    auto-follow only when near the bottom, otherwise a "New translation" button/count appears.
  - Details and the rollout gate are in [`adr/0006-live-translation-client-vad.md`](adr/0006-live-translation-client-vad.md).

### 4.3 Audio capture (`src/audio/`)

- `recorder.ts`: checks `window.isSecureContext` and `navigator.mediaDevices.getUserMedia`; requests mono
  audio with echoCancellation/noiseSuppression/autoGainControl; creates `AudioContext` (resuming if
  suspended), source node, zero-gain sink, and either an `AudioWorkletNode` (`audio-worklet.js` posts
  copies of input Float32Arrays) or a `ScriptProcessorNode` fallback. `onended` tracks mark capture
  stopped. Stop releases all nodes/tracks, closes the context, concatenates chunks, rejects too-short
  captures (`too_short`), resamples to 16 kHz (OfflineAudioContext, else linear interpolation), and encodes
  WAV. `cancel()` releases resources and drops chunks without output. `getUserMedia` errors map to
  `mic_denied`, `mic_missing`, `mic_busy`, or `mic_unavailable`; missing APIs → `unsupported_browser`;
  non-secure context → `insecure_context`.
- `wav.ts`: constants (`TARGET_SAMPLE_RATE = 16000`), chunk concatenation, linear resampler, 44-byte
  RIFF/WAVE header with 16-bit PCM encoding, `isTooShort` (< 0.25 s), `MAX_RECORDING_SECONDS = 12`.
- `live.ts` + `vad.ts`: separate Live (beta) path used only when the flag is on. `startLiveCapture`
  resumes/creates `AudioContext` synchronously in the Start click, requests mono audio with
  `echoCancellation: true`, `noiseSuppression: true`, `autoGainControl: false`, and loads the
  `linguatw-live-frames` `AudioWorklet` (`audio-worklet.js`), which posts exact 20 ms frames at the actual
  context rate. `VadSegmenter` is pure/deterministic: asymmetric noise floor updated only while idle,
  3-frame onset, 300 ms pre-roll, 400 ms minimum active speech, 500 ms end silence trimmed to a 200 ms
  tail, 6 s soft cap with a 250 ms pause window, 8 s hard WAV cap with ~200 ms carryover. Emitted
  samples are resampled to 16 kHz (OfflineAudioContext, else linear interpolation), encoded as WAV, and
  tagged with `live-<sessionId>-<sequence>`. `stop()` synchronously releases track/nodes/context, flushes
  if active speech ≥400 ms, and resolves after the flush; `cancel()` releases and discards; unexpected
  track `ended` fires `onEnded`. Microphone/worklet failures map to existing `RecorderError` codes plus
  `audio_worklet_unavailable`.
- `client.ts` timeouts: health 20 s, translate 60 s, audio 180 s by default; live requests override this
  with 30 s (sequence 0) / 12 s (warm) and pass `clientSegmentId`/`sequence` as paired multipart fields
  when present. `analyzeAudio` also accepts an abort `signal` and an optional trimmed `asrModel` (sent as
  the `asr_model` multipart field only when non-blank). `getAsrModels()` calls `GET /models/asr` and
  returns the typed `AsrModelsResponse` engine catalog.

### 4.4 PWA and offline shell

- `public/manifest.webmanifest`: name/short name, standalone display, portrait, start URL `/`, theme
  colors, icons 192/512 (any) and 512 maskable; `index.html` also references apple-touch-icon.
- Icons in `web/public/icons/` were generated from `assets/branding/linguatw-icon-1024.png` (Pillow):
  `icon-192.png`, `icon-512.png`, `maskable-512.png` (maskable safe area), `apple-touch-icon.png` (180 px,
  opaque).
- `public/sw.js` (cache `linguatw-shell-v4`): on install precaches manifest/icons, fetches `/index.html`
  and the hashed JS/CSS assets it references, stores `/` and `/index.html`; on activate deletes older
  caches and claims clients. Fetch handler: ignores non-GET, any request whose origin differs from the
  worker origin, and same-origin backend API paths (`/api`, `/audio`, `/translate`, `/health`, `/models`,
  `/demo`, `/openapi.json`) before any cache lookup — so API/audio responses are never intercepted or
  cached, even behind a same-origin reverse proxy; navigations are network-first with cached
  `/index.html`/`/` fallback; other same-origin GETs are cache-first then network with caching of
  successful basic responses.
- `main.tsx` registers `/sw.js` only in production (`import.meta.env.PROD`) on `load`; dev server stays
  uncached. The shell and Demo mode work offline; Local backend mode still needs the reachable backend.

## 5. Privacy, security, and offline posture

- **Network egress at runtime:** none from the app itself. The service worker handles only static
  same-origin requests and explicitly bypasses same-origin backend API paths; the only API host contacted
  is the configured `VITE_LINGUATW_API_BASE_URL` (default loopback). Model weights are never downloaded
  during serving unless the operator explicitly sets `LINGUATW_ALLOW_MODEL_DOWNLOAD=true`. Whisper/Marian
  load with `local_files_only=True` under the `HF_*_OFFLINE` locks; TinyASR loads only local cache files
  through the pinned native bridge, and missing/unavailable TinyASR returns structured 503 (never
  Whisper fallback).
- **Backend host vs phone:** inference runs on the machine at the configured API base URL, not on the
  phone unless the backend runs on the phone. Settings & Privacy and Live/single status copy state this;
  on a phone `127.0.0.1` is the phone itself (`adb reverse` or a reachable LAN/HTTPS address is needed).
- **Setup download safety:** TinyASR asset URLs and redirect hops are restricted to HTTPS
  `huggingface.co` / `*.huggingface.co` / `*.hf.co` (default port, no credentials, max 10 redirects);
  exact compressed size + SHA-256 are verified before decompression, with a 512 MiB decompressed cap,
  fixed installed filenames and atomic staging/rollback. No user-controlled archive extraction/paths.
- **Logging:** backend logs method/path/status via uvicorn and exception types for unexpected failures;
  no audio, transcripts, translations, request bodies, headers or live segment IDs are logged. Frontend has
  no logging or telemetry calls. Error responses avoid echoing user input.
- **Storage/retention:** audio exists in the browser as an in-memory `Blob` (Single clip) or as per-utterance
  segment `Blob`s held only while queued/in flight (Live beta), and server-side as an in-memory byte
  buffer/list; nothing is written to disk or browser storage. Segment blobs are released after upload or
  discard. Conversation cards are React state only and vanish on reload or Clear. The backend does not
  persist transcripts or live IDs.
- **CORS:** explicit allowlist, no credentials, limited methods/headers. LAN/phone origins must be added
  deliberately by the operator.
- **Setup disclosure:** README, privacy card, health `setup_command`/`download_allowed` flag and
  connection panel disclose that setup downloads ~1.2 GiB of weights from Hugging Face; `--with-tinyasr`
  is explicit opt-in (~37.4 MiB compressed) and the default setup/engine selection never downloads TinyASR.
- **Notices and licenses:** `THIRD_PARTY_NOTICES.md` records the pinned model/repository revisions,
  Apache-2.0 / MIT / CC-BY-4.0 / CC BY 3.0 attribution, the GPL-3.0-or-later PyPI `tinyasr` package
  exclusion, native-bridge notice obligations, and direct runtime dependency licenses. No weights,
  prebuilt bridge libraries, or APKs are committed or bundled. Full transitive notices and legal review
  are still pending before any redistribution.
- **Not covered:** legal review of third-party licenses, multi-user/hostile-network hardening, TLS
  termination, authentication (the API is a loopback/local-network service), rate limiting, or protection
  against a compromised local machine.

## 6. Testing strategy

- **Backend (`backend/tests/`, 264 tests):** runs without weights or PyTorch. `FakeManager`/fake engines
  verify `/health` state precedence, lazy load-once behavior, model cache checks with monkeypatched cache
  helpers, offline environment flags (including `HF_DATASETS_OFFLINE`), explicit TinyASR setup opt-in,
  cache-path error reporting, checksum/atomic-swap/rollback/cleanup/repeatability/uninstall-isolation
  tests with in-memory gzip payloads, error mappings, ASR registry/discovery metadata (no model loads,
  downloads or path leakage), explicit `asr_model` selection/default parity/no silent fallback, WAV
  decoding/resampling edge cases, upload size/MIME/duration limits, silence gate ordering (`no_speech`
  before ASR for digital silence; quiet audible signal still reaches ASR), `/translate` validation and
  ASR independence, `/demo` wrapping and honesty, CORS defaults, docs disabled, OpenAPI fields, structured
  404/405 errors, live paired-field validation/echo and nullable defaults, distinct `no_speech` vs
  validation `422` codes, ASR lock timeout → `503 backend_busy`, disconnect → `499 client_disconnected`,
  and that logs/responses do not leak content. Phase 6 adds 84 deterministic tests for evaluation metrics
  (CER/WER tokenisation, empty-reference silence conventions, chrF, nearest-rank stats, accuracy summaries),
  manifest/WAV validation, multipart `asr_model` encoding, HTTP/transport error mapping, engine
  selection/skip/no-auto-install rules, condition/latency/stability aggregation, failure/abort/timeout and
  echo-mismatch handling, RSS parsing/sampling, Markdown rendering, report privacy (no transcripts/paths),
  and CLI exit codes/output using fake transports and synthetic WAVs. Phase 7 adds 19 deterministic
  privacy/offline tests (`test_privacy_offline.py`) for blocked-network startup/discovery/both-engine
  serving, missing TinyASR no-fetch/no-fallback 503, log/response leak checks, TinyASR URL/redirect policy,
  pre-open rejection and decompressed-size-cap cleanup. See `docs/EVALS.md`.
- **Frontend (`web/src/**/*.test.*`, 13 files / 160 tests):** Vitest + jsdom + Testing Library covering WAV
  encode/resample and recorder guards; VAD boundaries, pre-roll, soft/hard caps and stop flush/discard;
  live capture startup ordering, worklet frames, 48 kHz→16 kHz resampling, mic end, cancel and cleanup
  with mocked Web Audio; segment queue ordering, retry rules, skips, overflow, limits, abort, drain and
  `asrModel` pass-through; API client error/timeout/abort/live-field handling, `/models/asr` catalog and
  `asr_model` multipart handling; ASR status helpers (`asr.test.ts`); error descriptors including
  `unknown_asr_model`; phrasebook sync with `backend/linguatw/services/demo.py` (reads the Python file
  through `process.cwd()`); `App` Single clip/Demo flows (recording, auto-stop, error banner/Open Demo,
  copy, clear, mode switch, unmount, offline Demo, health refresh), speech model selector flows (catalog
  loading/error/retry, engine metadata and statuses, validated switching and warm-up, `asr_model`
  single-clip/live requests, EntryCard engine metadata, not-ready/Unavailable/runtime errors, explicit
  `Use installed Whisper` with no auto fallback, invalid/failed validation preserving selection, old
  backend without `/models/asr`, unknown ASR error refresh, canned Demo never claiming TinyASR),
  Phase 7 backend-host/phone wording and selection-no-install behavior, and Live
  flows (flag off by default, ordered numbering across skips, cold-start notice, Stop/Cancel, overflow,
  backend loss, 60/10-minute limits, visibility banner, mic end, mode/sub-mode switch, unmount, retries,
  validation errors, selected TinyASR engine propagation). `sw.test.ts` executes `public/sw.js` in a
  Node VM to assert same-origin API/audio paths are not intercepted or cached while static assets remain
  cache-first.
- **Real-model smoke (manual/scripted, outside automated tests):** see `docs/EVALS.md` for the executed
  commands, 20-clip CER smoke run, dead-proxy offline serving test, HTTP curl checks, headless-Chrome
  browser/Demo/offline-shell tests and network capture. These require the downloaded weights and are not
  part of `npm test`/`pytest`.
- **Phase 6 real evaluation (manual, outside automated tests):** `python -m linguatw.evaluate` requires a
  locally supplied, consented/licensed manifest and WAVs plus a running local backend with models set up;
  see [`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md). No such dataset run has been executed yet; the
  earlier 10-clip TinyASR and 20-clip Whisper smokes are preliminary and not protocol results.

## 7. Setup and operation

```powershell
# 1. Backend runtime (inside backend/)
uv venv .venv --python 3.12        # or python -m venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
uv pip install --python .venv\Scripts\python.exe -r requirements-models.txt
# 2. One-time weight download + verification (only network step; ~1.2 GiB)
.\.venv\Scripts\python.exe -m linguatw.setup_models
# Optional explicit TinyASR assets (~37.4 MiB compressed; not included by default).
# TinyASR also needs the separately built native bridge from backend/native/tinyasr-bridge/README.md;
# serving never builds or downloads that library:
# .\.venv\Scripts\python.exe -m linguatw.setup_models --with-tinyasr
# Uninstall TinyASR only (leaves hub/ Whisper/Marian files and native bridge untouched):
# Remove-Item -Recurse -Force "$env:USERPROFILE\.cache\linguatw\models\tinyasr"
# 3. Run the local backend (offline serving)
.\.venv\Scripts\python.exe app.py
```

```powershell
# 4. Web UI (inside web/)
npm ci
npm run dev        # http://localhost:5173
# or production build + preview:
npm run build
npm run preview    # http://localhost:4173
```

Minimum core install without model inference: `requirements.txt` (+ `requirements-dev.txt` for tests);
`/health` reports `runtime_unavailable` / `not_installed` and `/audio` and `/translate` return 503
instead of pretending to work. GPU is optional (`LINGUATW_DEVICE=auto|cuda|cpu`).

Docker alternative (Linux container, CPU-only PyTorch): from the repository root, run
`docker compose build`, `docker volume create linguatw-models`, import the host cache once with
`docker run --rm -v linguatw-models:/to -v "$env:USERPROFILE\.cache\linguatw\models:/from:ro" linguatw-backend:local python -c "import shutil; shutil.copytree('/from', '/to', dirs_exist_ok=True)"`,
then `docker compose up -d`. The compose file mounts the named volume read-only at `/models` and
publishes `127.0.0.1:8000`; the web UI still runs on the host. This avoids Windows Application Control
blocking PyTorch DLLs. Do not bind-mount the Windows cache directly: 9p `mmap` made CPU inference ~5x
slower (14 s vs 2.8 s warm for a 5 s clip). See README for the volume-populated setup command when the
cache is empty and for measured timings.

Phone/LAN testing: see ADR 0004 and README. The phone browser is a client only — inference runs on the
backend host at the configured API URL, not on the phone unless the backend runs on the phone. A phone
cannot use the PC's `127.0.0.1`; microphone capture needs HTTPS or localhost (e.g. `adb reverse`); CORS
origins must include the web origin the phone uses; backend must bind an address the phone can reach
(`LINGUATW_HOST=0.0.0.0` on trusted LAN only). Physical-phone/airplane-mode verification is still pending
(see `docs/EVALS.md` §11.3).

## 8. Known limitations and roadmap

- **Not an Android app.** No Capacitor shell, APK/AAB, on-device inference runtime, airplane-mode
  translation, or device benchmarks. Responsive web UI + PWA shell only. Selectable ASR and Phase 7–8
  hardening do not change this: a standalone APK or on-device WASM/native runtime is separate future work
  needing its own ADR, licence/runtime review, app-private model storage, measurements and device
  verification.
- **Quality unproven.** The 20-clip Whisper and 10-clip TinyASR smokes are not representative benchmarks;
  the Phase 6 protocol and offline runner are implemented and tested, but no consented Taiwan Mandarin
  dataset has been run through them yet, so selectable-ASR accuracy, latency, RAM, and downstream
  translation quality remain unmeasured and no engine is "recommended". Translation still lacks
  reference metrics and human review in the product; failures occur on homophones, names/numbers, and
  ambiguous short phrases.
- **Non-speech hallucinations.** Digital silence is gated; tones/noise can still trigger Whisper
  hallucinations (observed in headless fake-audio tests).
- **Single clip is the default; Live (beta) is flag-gated.** Single clip keeps the 12 s cap and one clip
  per request. Live (beta) does utterance-level near-live translation with sequential uploads when
  `VITE_LINGUATW_LIVE_MODE=true`; it is not word-by-word streaming. The flag stays off by default until the
  Phase 0 latency gate and a real-microphone speech test pass; a real-microphone live session, real-room-
  noise false-trigger check, and 10-minute real-time soak are still pending. The real pinned models do
  load and serve inside the Linux CPU Docker container (`/health` `models_ready: true`; real `/audio`
  smoke HTTP 200, ~2.3–3.5 s warm for a 5 s clip), which bypasses the host's Application Control block
  on native `import torch`; see `docs/EVALS.md` §9.3 for timings and caveats.
- **Live audio/Web Audio evidence is automated-mock only so far.** Browser live capture uses
  `AudioWorklet` and requires a secure context; there is no background/screen-lock recording and no APK.
- **Latency/memory.** CPU ASR ~1.4–2.1 s per 2–4.6 s clip on the build host; model load first request
  adds seconds; RAM/GPU/battery not measured.
- **Phone networking/TLS** is operator-managed; no bundled HTTPS.
- **History ephemeral**; no export, persistence across reloads, or text-to-speech playback (not
  implemented despite long-term product vision).
- **Evaluation tooling** is committed as the Phase 6 protocol + offline runner (`evaluate.py`,
  `evaluation_metrics.py`, `evaluation_report.py`); a lawful, consented expanded Taiwan Mandarin dataset
  run and release-gate assessment are still next steps. Earlier one-off smoke scripts remain history only.
