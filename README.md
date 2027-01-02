# LinguaTW

<p align="center"><img src="assets/branding/linguatw-wordmark.svg" alt="LinguaTW" width="560"/></p>
<p align="center"><strong>Taiwan Mandarin (zh-TW) to English · Local, privacy-first speech translation MVP</strong></p>

[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/) [![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE) [![Offline-first](https://img.shields.io/badge/offline--first-hard_requirement-critical.svg)](#privacy-and-offline-behavior) [![Live (beta)](https://img.shields.io/badge/live_beta-flag_off_by_default-orange.svg)](#modes)

> Mobile-first, offline translator for Taiwanese Mandarin speech (`zh-TW`, Traditional Chinese) to English — browser capture in, local Whisper (or optionally TinyASR) + OpenCC + Marian translation out, paired transcript cards on screen. No cloud inference, no analytics, no silent online fallback.

**Status: MVP prototype / developer preview.** The responsive web UI and local FastAPI backend work on a desktop host. **Android support is a mobile-first responsive web UI (with a PWA app shell) only — not a standalone APK, and on-device/airplane-mode Android translation is not implemented or validated.** **Whisper Small remains the default ASR engine**; optional **TinyASR** is explicitly selectable in Settings & Privacy when its native bridge and assets are installed, with no automatic fallback or implicit download. **Live (beta)** utterance-level translation is implemented behind the build-time flag `VITE_LINGUATW_LIVE_MODE` (off by default); the latency gate and real-microphone verification are still pending, so Single clip remains the default. See [Verified vs. not verified](#verified-vs-not-verified) before relying on anything here.

---

## Table of Contents

- [Overview](#overview)
- [Screenshots](#screenshots)
- [Preview (concept art)](#preview-concept-art)
- [Architecture](#architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Quick Start](#quick-start)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Configuration](#configuration)
  - [Full Pipeline](#full-pipeline)
- [Modes](#modes)
- [API Summary](#api-summary)
- [Models, Datasets, and Licenses](#models-datasets-and-licenses)
- [Verified vs. Not Verified](#verified-vs-not-verified)
- [Privacy and Offline Behavior](#privacy-and-offline-behavior)
- [Phone and LAN Testing (Android Browser)](#phone-and-lan-testing-android-browser)
- [Tests](#tests)
- [Roadmap](#roadmap)
- [Documentation](#documentation)
- [License](#license)

---

## Overview

**LinguaTW** was built to answer one precise question:

> *Can a phone browser capture Taiwanese Mandarin, translate it to English entirely on local machines, and show paired Traditional Chinese / English cards — with the network unplugged after setup?*

This project is not a cloud translation app with an offline label. It is a **local pipeline**: the browser records audio, a local FastAPI backend transcribes with Whisper, normalises to Traditional Chinese with OpenCC, translates with a local Marian model, and every state — demo, not-ready, unreachable, backgrounded — is reported honestly instead of faked.

### Core capabilities

- **Local backend speech pipeline** — `POST /audio` accepts one 16 kHz mono/stereo 16-bit PCM WAV clip (0.25–30 s, ≤ 10 MB), transcribes it with local `openai/whisper-small` (`language="zh"`) or an explicitly selected `tinyasr-zh-traditional` (when installed), normalises output to Traditional Chinese with local OpenCC (`s2twp`), and translates to English with local `agentlans/zhtw-en`. Omitted/blank `asr_model` means Whisper; unknown IDs return `422 unknown_asr_model`; known-but-unready engines return structured `503`; the backend never silently switches engines
- **Text translation** — `POST /translate` translates Traditional Chinese text with the same local translation model (no ASR)
- **Explicit offline setup** — `python -m linguatw.setup_models` is the only command that downloads model weights (pinned revisions, ~1.2 GiB); serving is offline-locked by default and never downloads weights during requests. TinyASR assets (~37.4 MiB compressed) are opt-in via `--with-tinyasr` only, and engine selection never downloads or installs anything
- **Mobile-first web UI** — `100dvh` app shell with compact `TopBar` (tappable backend status pill, Clear, Settings), conditional `StatusBanner` (Demo strip, background-stop, warmup, queue backlog, fatal error), sticky thumb-zone bottom dock (`Single clip` max 12 s / `Live (beta)`), compact bilingual `#N` cards with `ZH` / `EN` / pair copy, repetition-loop clamp (`detectRepetition()`), collapsible `Details` row (including ASR engine metadata), newest-at-bottom default with smart auto-scroll (`New translation` pill), and a `Settings & Privacy` bottom sheet (speech recognition model selector with local engine metadata/status and explicit installed-Whisper action, light/dark/system appearance, card order, inference timings, backend status). History and model preference stay in memory only
- **Live (beta, opt-in)** — browser-side 20 ms-frame VAD groups speech into utterances and uploads one 16 kHz WAV segment at a time to `/audio` (details in [Modes](#modes)); near-live utterance translation, **not word-by-word streaming**
- **Demo mode** — 8 hand-written canned phrases that work with the backend and network down, always labelled as not produced by a model
- **Honest health/error states** — `/health` reports runtime/installed/loaded readiness per model; the UI explains `Not ready`, `Unreachable`, and microphone permission/secure-context errors, and offers Demo mode
- **PWA app shell** — a production-only service worker caches same-origin static assets so the UI and Demo mode load offline after the first visit; it never caches or intercepts backend API requests

**Not implemented:** word-by-word/WebSocket/SSE streaming, partial captions, text-to-speech playback, persistent history, Android APK/Capacitor wrap, on-device inference, TLS termination, authentication, fine-tuning, or a published benchmark dataset/results. The repeatable evaluation protocol and offline local runner for selectable ASR engines are implemented ([`docs/EVALUATION_PROTOCOL.md`](docs/EVALUATION_PROTOCOL.md)); no consented Taiwan Mandarin dataset has been run through them yet and no engine is marked "recommended".

---

## Screenshots

Captures of the implemented app at 412 px-wide phone viewports (DPR 2), taken from a running local build (Vite dev server with `VITE_LINGUATW_LIVE_MODE=true` + local backend reporting **Models ready**). The first three use 412×915 CSS px; the TinyASR model-selection capture below uses a taller 412×1365 viewport so the full Settings sheet fits in one image. These are headless-browser captures, not photos from a physical Android device.

| Live (beta) ready | Conversation (Demo offline) | Settings & Privacy |
|---|---|---|
| <a href="assets/screenshots/app-live-ready.png"><img src="assets/screenshots/app-live-ready.png" alt="LinguaTW Live beta ready screen with Local Ready status and Start listening button" width="250"/></a> | <a href="assets/screenshots/app-conversation.png"><img src="assets/screenshots/app-conversation.png" alt="Demo mode conversation with three labelled canned Chinese to English phrase cards" width="250"/></a> | <a href="assets/screenshots/app-settings.png"><img src="assets/screenshots/app-settings.png" alt="Settings and Privacy sheet showing Models ready, inference mode, appearance, card order and timings" width="250"/></a> |
| TopBar `Local · Ready`, Live/Single clip dock, empty session | Three phrases labelled `Demo`, dock `Add demo phrase` (canned, not model output) | `Models ready` at `127.0.0.1:8000`, mode switch, Appearance / Card order / Show timings |

### TinyASR model selection

<a href="assets/screenshots/app-settings-tinyasr.png"><img src="assets/screenshots/app-settings-tinyasr.png" alt="Settings and Privacy sheet with the Speech recognition model selector: Whisper Small Ready and TinyASR Chinese (Traditional) Ready, with TinyASR selected" width="300"/></a>

TinyASR is included as an optional, local-only speech recognition engine alongside the default Whisper Small. This capture shows both engines reported as **Ready** on the backend host, **TinyASR Chinese (Traditional)** selected, and its warm-up hint (the engine loads on the next translation). No engine is marked "recommended," and TinyASR requires explicit asset installation (`python -m linguatw.setup_models --with-tinyasr`).

---

## Preview (concept art)

> These are polished **concept previews** of the intended product, not screenshots of the implemented app. The implemented MVP UI is a simpler, functional mobile-first interface.

| Conversation | Listening | Privacy principles |
|---|---|---|
| ![Conversation concept](assets/screenshots/conversation-preview.png) | ![Listening concept](assets/screenshots/listening-preview.png) | ![Privacy concept](assets/screenshots/privacy-preview.png) |

---

## Architecture

```mermaid
flowchart LR
  subgraph Browser["web/ (React + TypeScript + Vite)"]
    UI[UI + in-memory history] --> Rec["Single-clip recorder: AudioWorklet<br/>16 kHz mono 16-bit PCM WAV"]
    UI --> Live["Live beta: AudioWorklet + VAD<br/>bounded sequential segment queue"]
    UI --> Demo[Local canned phrasebook]
    Rec --> Client[Typed API client]
    Live --> Client
  end
  subgraph Backend["backend/ (FastAPI, local only)"]
    Client -->|"GET /health"| H[Readiness]
    Client -->|"GET /models/asr"| M["ASR registry metadata + readiness<br/>cache/runtime probe only"]
    Client -->|"POST /audio multipart WAV<br/>optional asr_model + paired live fields"| A["WAV validation + decode<br/>silence gate"]
    A --> R{"ASR registry<br/>explicit engine ID"}
    R -->|default / whisper-small| W[Whisper small, language zh]
    R -->|tinyasr-zh-traditional| X["TinyASR local native bridge<br/>local .tzf + Silero VAD"]
    W --> O["OpenCC s2twp to Traditional zh-TW<br/>identity fallback if unavailable"]
    X --> O
    O --> T[Marian agentlans/zhtw-en]
  end
  Client -.->|"POST /translate, typed client only"| T
  Client -.->|"POST /demo, not used by UI"| D[POST /demo]
```

Single clip: one recording = one WAV upload = one response. Live (beta): each detected utterance = one WAV upload, sequential, while the microphone stays open. Both are request/response **near-live translation — not word-by-word streaming.**

**Architectural principles:**

1. **Offline-locked by default** — serving sets `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1` and `local_files_only=True` before any model import; the one explicit setup command is the only network step ([ADR 0002](docs/adr/0002-offline-only-model-serving.md))
2. **One clip / one utterance per request** — deterministic WAV validation, a silence gate before ASR, and no fake streaming or invented partial text ([ADR 0001](docs/adr/0001-browser-wav-capture.md), [ADR 0005](docs/adr/0005-honest-demo-and-health.md))
3. **Honesty in UI and API** — demo output is labelled canned, Traditional conversion is reported only when OpenCC actually ran, and errors use one structured contract ([ADR 0003](docs/adr/0003-zh-tw-normalization.md), [ADR 0005](docs/adr/0005-honest-demo-and-health.md))
4. **Bounded resources** — 12 s single-clip cap, 10 MB upload cap, live queue depth 4, 10-minute / 60-segment session limits; overload stops capture instead of accumulating work ([ADR 0006](docs/adr/0006-live-translation-client-vad.md))
5. **Mobile web today, native only when measured** — responsive web + PWA shell now; no APK or on-device claim without device evidence ([ADR 0004](docs/adr/0004-android-responsive-web-only.md))
6. **Explicit ASR selection, never silent fallback** — Whisper remains the default behind a shared engine contract; TinyASR is optional, pinned, and user-selected, with local-only loading and structured `422`/`503` errors ([ADR 0007](docs/adr/0007-selectable-asr-engines.md))

---

## Technology Stack

| Layer | Technology | Why |
| --- | --- | --- |
| **Backend API** | FastAPI 0.168.3 + Uvicorn 0.58.0, Pydantic 2.14.4 (`backend/requirements.txt`) | Typed schemas, structured errors, explicit CORS allowlist |
| **Frontend** | React 19.3.1 + TypeScript 5.9.3 + Vite 8.4.4 (`web/package.json`) | Mobile-first PWA shell; typed API client; strict typechecking |
| **Audio capture** | Web Audio API + `AudioWorkletNode` (with `ScriptProcessorNode` fallback), 16 kHz mono 16-bit PCM WAV | No native binaries or ffmpeg on mobile browsers; deterministic backend decoding |
| **ASR** | Default `openai/whisper-small` @ `973afd24…` (Apache-2.0), `language="zh"`; optional `TelegramMessenger/TinyASR` @ `0b8ad96c…` (Apache-2.0 + MIT Silero VAD) via pinned native bridge | Local Mandarin-capable transcription; Whisper has no `zh-TW` token (see ADR 0003); TinyASR is opt-in, user-selected, and never auto-downloaded ([ADR 0007](docs/adr/0007-selectable-asr-engines.md)) |
| **Normalisation** | OpenCC 1.4.2, `s2twp` (Simplified → Traditional with Taiwan usage) | Deterministic, fully offline script normalisation after ASR |
| **Translation** | `agentlans/zhtw-en` @ `b7e27028…` (CC-BY-4.0, MarianMT fine-tune) | Local Traditional Chinese → English; serves both `/audio` and `/translate` |
| **Model runtime** | PyTorch 2.16.0, Transformers 5.27.1, SentencePiece 0.2.3 (`backend/requirements-models.txt`) | CPU works; GPU optional via `LINGUATW_DEVICE` |
| **Deployment (optional)** | Docker Linux containers + named volume `linguatw-models` | Bypasses Windows Smart App Control blocking PyTorch DLLs; weights stay off the slow 9p bind mount |
| **Tests** | `pytest` (264, including model-free evaluation runner/metrics, Phase 7 privacy/offline tests, and Windows bridge-relocation repair/guard tests) + `ruff`; Vitest (160 in 13 files) + ESLint + `tsc --noEmit` (recorded - see [Verified](#verified-vs-not-verified)) | Mocked/no-network suites plus documented real-model smoke runs; Phase 6 evaluation runner uses locally supplied data only |

---

## Project Structure

```text
taiwan-offline-translator-mvp/
├── backend/                 ← FastAPI app, ASR registry/model manager/engines, WAV decoder,
│   │                           setup command, TinyASR asset installer, evaluation runner,
│   │                           264 tests, Dockerfile
│   └── native/tinyasr-bridge/  # explicit-only pinned Rust/C ABI bridge (no prebuilt binary)
├── web/                     ← React + TypeScript + Vite mobile UI: single-clip/live
│   │                           capture, VAD, queue, ASR selector, 160 tests (13 files), PWA shell
│   └── src/
│       ├── components/      # TopBar, StatusBanner, EntryCard, LivePanel, SettingsSheet, …
│       ├── audio/           # recorder, WAV encode, VAD segmenter
│       └── live/            # segment queue and live session logic
├── docs/
│   ├── adr/                 # 7 Architecture Decision Records (+ index)
│   ├── AUDIT.md             # Phase 0 audit
│   ├── DEVELOPMENT_IMPLEMENTATION.md   # product/implementation source of truth
│   ├── DEEPWIKI.md          # architecture, APIs, configuration
│   ├── EVALUATION_PROTOCOL.md  # Taiwan Mandarin ASR evaluation protocol (Phase 6)
│   ├── EVALS.md             # evaluation & verification report
│   ├── TINYASR_INTEGRATION_PLAN.md     # selectable-ASR phases/results
│   └── live-translation-plan-v2.md     # options behind ADR 0006
├── assets/                  ← branding (icon, wordmark), final app screenshots, concept art
├── docker-compose.yml       ← optional Linux CPU backend on a Docker named model volume
├── RELEASE_NOTES.md, FIRST_RELEASE_CHECKLIST.md
├── THIRD_PARTY_NOTICES.md   ← model/runtime attribution and license caveats
├── AGENTS.md                ← agent workflow instructions
└── README.md                ← this file
```

---

## Quick Start

### Prerequisites

- **Python 3.12** and **Node.js** (verified with Node 26 / npm 11)
- **~1.3 GiB free disk** for model weights; CPU-only PyTorch works (GPU optional via `LINGUATW_DEVICE`)
- On Windows, invoke the project interpreter directly if `python` on `PATH` is the Microsoft Store alias
- Microphone capture requires a **secure context**: `http://localhost` / `http://127.0.0.1` or HTTPS

### Installation

#### 1. Backend

Install into `backend/.venv` (shown for Windows PowerShell; on Linux/macOS use `.venv/bin/...`):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt      # core API + tests/lint (no PyTorch)
.\.venv\Scripts\python.exe -m pip install -r requirements-models.txt   # + torch 2.16.0, transformers 5.27.1, sentencepiece, opencc

# One-time explicit download of pinned weights (~1.2 GiB, the ONLY command that contacts the network):
.\.venv\Scripts\python.exe -m linguatw.setup_models

# Start the local API on http://127.0.0.1:8000 (offline serving):
.\.venv\Scripts\python.exe app.py
```

- `requirements.txt` (core API) is enough to run the server and unit tests, but without `requirements-models.txt` `/health` reports `runtime_unavailable` and inference endpoints return HTTP 503 with a clear error instead of pretending to work.
- Default model cache is `~/.cache/linguatw/models` (override with `LINGUATW_MODEL_CACHE_DIR` or `--cache-dir` on setup). Pinned files: `openai/whisper-small@973afd24…` and `agentlans/zhtw-en@b7e27028…`.
- A `.env` file is **not** auto-loaded; export variables in your shell. See `backend/.env.example` and the configuration table in [`docs/DEEPWIKI.md`](docs/DEEPWIKI.md).
- The first request after startup loads model weights and can take several seconds on CPU.

**Optional TinyASR engine (not downloaded by default).** The default setup above installs only Whisper + Marian. To opt in explicitly (requires the pinned native bridge build described in `backend/native/tinyasr-bridge/README.md` and [`docs/TINYASR_INTEGRATION_PLAN.md`](docs/TINYASR_INTEGRATION_PLAN.md)):

```powershell
.\.venv\Scripts\python.exe -m linguatw.setup_models --with-tinyasr
# or with a custom cache directory:
.\.venv\Scripts\python.exe -m linguatw.setup_models --cache-dir PATH --with-tinyasr
```

This downloads only the two pinned TinyASR files (~37.4 MiB compressed) from Hugging Face, verifies their exact size and SHA-256 before decompression, and installs `zh.tzf`, `silero_vad.onnx`, and `manifest.json` under `<cache>/tinyasr/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/`. It prints the source URLs, sizes, checksums, destination, progress, and the licence/attribution notice. Re-running verifies the installed files and skips without downloading; a failed run removes staging files and leaves unrelated cache content untouched. Serving remains offline-locked.

On Windows, build the native bridge with `backend/native/tinyasr-bridge/Dockerfile.windows` (Rust 1.100.1 + MinGW, static CRT). Do not use Rust 1.101+ / `nightly-2026-12-29` for the Windows target: its `windows-gnu` native-TLS output contains HIGHLOW code relocations that Windows corrupts under ASLR, causing an access violation on inference. The backend inspects the PE relocation table before calling any export: for an existing DLL with the known small TLS-offset HIGHLOW entries it validates the image base/values and undoes the loader's erroneous ASLR delta in memory before ABI checks; unsupported executable relocations are rejected with a structured unavailable reason instead of crashing. A bridge built with Rust 1.100.1 has no such relocations and needs no repair.

To uninstall TinyASR, remove only its cache subdirectory (Whisper/Marian `hub/` files and the separately built native bridge are untouched):

```powershell
Remove-Item -Recurse -Force "$env:USERPROFILE\.cache\linguatw\models\tinyasr"
# Custom cache: Remove-Item -Recurse -Force "<cache-dir>\tinyasr"
```

```bash
rm -rf "${LINGUATW_MODEL_CACHE_DIR:-$HOME/.cache/linguatw/models}/tinyasr"
```

After removal, `/models/asr` no longer reports TinyASR as installed and selecting it on `/audio` returns structured `503` rather than falling back to Whisper.

#### 2. Frontend

```powershell
cd web
npm ci
npm run dev        # http://localhost:5173
# or production build + local preview:
npm run build
npm run preview    # http://localhost:4173
```

The API base URL defaults to `http://127.0.0.1:8000`. Override at build/dev time with `VITE_LINGUATW_API_BASE_URL` (see `web/.env.example`). Default backend CORS allows `localhost`/`127.0.0.1` on ports 4173 and 5173.

#### Docker backend (optional, recommended on Windows with Smart App Control)

Docker Desktop with **Linux containers** avoids Windows Application Control blocking PyTorch's unsigned native DLLs. The image installs the CPU-only PyTorch wheel. Weights are kept in a Docker named volume (`linguatw-models`) on the VM's ext4 filesystem: mounting the Windows cache directly into the container (9p bind mount) made CPU inference roughly 5x slower because `safetensors` memory-maps the weights.

```powershell
docker compose build
docker volume create linguatw-models

# One-time import of the cache created by `python -m linguatw.setup_models` on the host.
docker run --rm `
  -v linguatw-models:/to `
  -v "$env:USERPROFILE\.cache\linguatw\models:/from:ro" `
  linguatw-backend:local `
  python -c "import shutil; shutil.copytree('/from', '/to', dirs_exist_ok=True)"

docker compose up -d
```

Then open `http://127.0.0.1:8000/health` and check `models_ready: true` (models `state: "ready"`, `download_allowed: false`). Run the web UI on the host as usual (`npm run dev` or `npm run preview`); `localhost` is a secure context for microphone access, so no HTTPS setup is needed for local testing.

- The compose file mounts the `linguatw-models` volume read-only at `/models` (`LINGUATW_MODEL_CACHE_DIR=/models`) and sets `LINGUATW_HOST=0.0.0.0` inside the container; only `127.0.0.1:8000` is published to the host. Re-running the import command safely merges into the volume.
- If the host cache is empty or missing, download the pinned weights once straight into the volume (this is the only network step; the setup command ignores the serving offline lock):

  ```powershell
  docker volume create linguatw-models
  docker run --rm -it `
    -v linguatw-models:/models `
    -e LINGUATW_MODEL_CACHE_DIR=/models `
    linguatw-backend:local python -m linguatw.setup_models
  ```

  Then start compose normally; serving stays offline-locked.
- Measured on this dev machine (CPU-only container): warm `/audio` for a 5 s clip took ~2.8–3.5 s total (ASR ~2.0–2.3 s, translation ~0.3–0.5 s). The first one or two requests after a restart include model load/page-cache warm-up (6–12 s). This smoke clip was English SAPI speech, so Mandarin accuracy and the live-mode latency gate still need a real microphone run.
- Stop with `docker compose down` (the model volume persists); rebuild after backend changes with `docker compose build --no-cache`. Remove the weights with `docker volume rm linguatw-models`.
- The web frontend is not containerized in this cut; it is a static Vite app and runs on the host.

### Configuration

Export variables in your shell (no auto-loaded `.env`); full table in [`docs/DEEPWIKI.md`](docs/DEEPWIKI.md).

| Variable | Default | Purpose |
| --- | --- | --- |
| `LINGUATW_MODEL_CACHE_DIR` | `~/.cache/linguatw/models` | Pinned weights cache (setup command also accepts `--cache-dir`) |
| `LINGUATW_DEVICE` | `auto` | `auto` (CUDA if available, else CPU), `cpu`, or `cuda` |
| `LINGUATW_ALLOW_MODEL_DOWNLOAD` | `false` | Explicit dev opt-out only: disables the offline lock, may contact Hugging Face during loading |
| `LINGUATW_CORS_ORIGINS` | Vite dev/preview on `localhost`/`127.0.0.1` (5173, 4173) | Comma-separated allowlist; no wildcards |
| `LINGUATW_HOST` | `127.0.0.1` | Bind address (set `0.0.0.0` for trusted LAN testing) |
| `VITE_LINGUATW_API_BASE_URL` | `http://127.0.0.1:8000` | Backend base URL baked into the web build/dev server |
| `VITE_LINGUATW_LIVE_MODE` | `false` | Build-time Live (beta) flag; `true` or `1` enables the Live sub-mode (Single clip still loads by default) |

**Live (beta) is off by default** at build time. To try it in a beta build:

```powershell
$env:VITE_LINGUATW_LIVE_MODE = 'true'; npm run build    # PowerShell
# VITE_LINGUATW_LIVE_MODE=true npm run build            # bash/macOS/Linux
```

`VITE_LINGUATW_LIVE_MODE` accepts `true` or `1`; anything else (or unset) leaves only Single clip. Keep the flag off in default builds until the Phase 0 latency gate and a real-microphone speech test pass (see [`docs/adr/0006-live-translation-client-vad.md`](docs/adr/0006-live-translation-client-vad.md)).

### Full Pipeline

```powershell
# 1. Download pinned weights once (the only network step)
cd backend; .\.venv\Scripts\python.exe -m linguatw.setup_models

# 2. Start the offline backend
.\.venv\Scripts\python.exe app.py          # http://127.0.0.1:8000/health → models_ready: true

# 3. Start the web UI (second terminal)
cd web; npm ci; npm run dev                # http://localhost:5173
```

**Try it:**

1. Open the web UI with the backend running; the connection panel should show **Models ready**.
2. In **Local backend** mode, press **Start recording**, allow microphone access, speak a short Taiwan Mandarin phrase, and press **Stop & translate** (auto-stops at 12 s).
3. Or (only when built with `VITE_LINGUATW_LIVE_MODE=true`) switch to **Live (beta)**, press **Start listening**, allow the microphone, and speak naturally with brief pauses. Finished utterances upload one at a time and appear as `Local model · live segment N`; **Stop listening** releases the mic and finishes queued work, and **Cancel** aborts it. Secure context (`https://`/`localhost`) is required for `AudioWorklet`. Changing tabs or hiding the page stops the session.
4. Or choose **Demo (offline)** and press **Add demo phrase** — works with the backend stopped and network offline; cards are labelled as canned phrases.

---

## Modes

Three explicit UI modes — the variable this project isolates, mirroring an experiment table:

| Mode | Enabled by default | Input | Network in the translation path | Labelling |
| --- | --- | --- | --- | --- |
| **Single clip** (Local backend) | ✅ Default on load | One ≤ 12 s recording = one WAV upload | Only configured local backend (`/health`, `/audio`) | `Local model`, timings, OpenCC conversion shown |
| **Live (beta)** | ❌ Build flag `VITE_LINGUATW_LIVE_MODE=true` only | Continuous VAD utterances, sequential uploads; 10 min / 60 accepted-segment cap, queue depth 4 (warning at 2) | Only configured local backend; one retry for transient network/502/503/504, **no** timeout retry; `no_speech` skipped without gaps | `Local model · live segment N` (`#N Live`; 0-based `seq` in `Details`) |
| **Demo (offline)** | ✅ Always available | Fixed phrasebook, no microphone | **Zero requests** — works with backend and network down | `Demo · canned phrase`, “not produced by a model” |

Live VAD defaults: 400 ms minimum active speech, 300 ms pre-roll, 500 ms end silence trimmed to a 200 ms tail, 6 s soft cap, 8 s hard WAV cap with ~200 ms carryover. The mic is released on Stop/Cancel/tab-hide/mode switch; an unexpected `ended` event stops capture with a banner. Full contract: [ADR 0006](docs/adr/0006-live-translation-client-vad.md).

---

## API Summary

Base URL default `http://127.0.0.1:8000`.

| Method & path | Purpose |
|---|---|
| `GET /health` | Service/model/runtime/device readiness (`ok` or `degraded`); `models.asr` reports the default Whisper engine; never returns paths or secrets. |
| `GET /models/asr` | Selectable local ASR engines with metadata (name, family, runtime, language/script, verified compressed download bytes, labelled RAM note, source pin, license/attribution, setup command) and per-engine cache/runtime/loaded/ready state. Cache/metadata only: no downloads, no engine loads, no filesystem paths. |
| `POST /audio` | `multipart/form-data` field `file` = 16-bit PCM WAV (mono/stereo, 0.25–30 s, ≤ 10 MB), optional `asr_model` (`whisper-small` default when omitted/blank, or `tinyasr-zh-traditional`), plus optional **paired** `client_segment_id` (`^[A-Za-z0-9_-]{1,64}$`) and `sequence` (0–100000). Returns transcript, translation, selected engine metadata (`asr_model`, `asr_engine`, `asr_engine_name`, `asr_runtime`), durations/timings and nullable echoed live fields. Unknown `asr_model` → `422 unknown_asr_model`; known but unready selected engine → `503` with no silent fallback. One ASR call at a time (`503 backend_busy` on lock timeout; `499 client_disconnected` for cancelled callers; `422 no_speech` distinct from `422 invalid_request`). |
| `POST /translate` | JSON `{"text": "..."}` (1–500 chars, Traditional Chinese) → English using the local translation model. |
| `POST /demo` | Optional JSON `{"index": n}` → deterministic canned phrase response (`mode: "demo"`, not model output). |
| `GET /openapi.json` | OpenAPI schema. `/docs` and `/redoc` are intentionally disabled (they load CDN assets). |

Errors use `{"error": {"code", "message", "retryable"}}` (400/413/415/422/404/405/500/503 codes are listed in [`docs/DEEPWIKI.md`](docs/DEEPWIKI.md#33-http-api)).

---

## Models, Datasets, and Licenses

| Role | Artifact | Revision | License | Size |
|---|---|---|---|---|
| ASR (default) | `openai/whisper-small` | `973afd24965f72e36ca33b3055d56a652f456b4d` | Apache-2.0 | ~967 MB (`model.safetensors`) |
| ASR (optional TinyASR) | `TelegramMessenger/TinyASR` `models/zh.tzf.gz` + `models/silero_vad.onnx.gz` | `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239` | Apache-2.0 (engine/model), MIT (Silero VAD); YODAS v3 CC BY 3.0 attribution | ~37.4 MiB compressed (~49.6 MiB installed); explicit `setup_models --with-tinyasr` only |
| Translation | `agentlans/zhtw-en` (MarianMT fine-tune, requires attribution) | `b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a` | CC-BY-4.0 | ~310 MB (`model.safetensors`) |
| Smoke-eval data (not redistributed here) | `adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample` | `main` snapshot 2026-12-20 | CC0-1.0 | 20 clips from a 35.6 MB test tar |

Model weights are **not** bundled; they are downloaded only by the explicit setup command into a local cache. `agentlans/zhtw-en`'s card states training data derives from Google-Translate-style parallel data and reports only `eval_loss` 0.9878 - no published BLEU/CER. The original README's COCT and NTU ML2021 research leads were not verified or used. Check each artifact's license and attribution terms before redistribution; the repository's MIT license covers only original code and documentation. Attribution, pinned revisions, native-bridge notes, and legal-review caveats are collected in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Verified vs. Not Verified

Full commands, outputs and failure examples are in [`docs/EVALS.md`](docs/EVALS.md). Counts below are as recorded on the build host during MVP validation:

| Checked on the build host (Windows, CPU) | Not verified / not included |
|---|---|
| `pytest`: **264 passed** (157 prior + 84 model-free Phase 6 evaluation tests + 19 Phase 7 privacy/offline tests + 4 Windows bridge-relocation repair/guard tests); `ruff check .`: clean | Human zh-TW speech via a physical microphone or phone (Single clip or Live) |
| Selectable ASR: shared registry with Whisper default parity, optional TinyASR local adapter, explicit `asr_model`/`/models/asr`, structured 422/503 with no fallback, opt-in `--with-tinyasr` checksum setup, Settings selector; real TinyASR bridge/assets and 10-clip Linux-container smoke (preliminary, not a benchmark); Windows TinyASR inference root cause fixed by pinning Rust 1.100.1 and validated in-memory TLS-relocation repair for existing HIGHLOW DLLs; real-Windows TinyASR engine/API verification on this host with the repaired DLL | Real consented Taiwan Mandarin dataset evaluation for both engines; loading the rebuilt 1.100.1 Windows DLL on this specific host (`WinError 4551` from Smart App Control on newly built unsigned binaries; the existing allowed nightly DLL works via the loader's validated in-memory repair); physical airplane-mode/Android checks; no engine is "recommended" |
| Phase 6 evaluation protocol + offline runner: manifest/WAV validation, explicit engine selection/no auto-install, CER/WER/chrF, condition/latency/stability aggregation, CLI/report tests with fake transport and synthetic WAVs | Real consented Taiwan Mandarin dataset run through the protocol; no release-gate accuracy, latency, RAM, or translation-quality results exist yet (earlier 10/20-clip smokes are preliminary only) |
| Phase 7 privacy/offline/security audit: TinyASR download URLs/redirects restricted to HTTPS Hugging Face/CDN hosts, service worker explicitly bypasses same-origin backend API paths, UI states inference runs on the backend host (not the phone), no-network startup/both-engine serving/missing-TinyASR-503/no-log-leak/selection-no-install tests; Phase 8 docs/notices updated (`THIRD_PARTY_NOTICES.md`), deferred APK/WASM scope documented | OS-level airplane-mode run for both engines, physical Android/phone-to-LAN or `adb reverse` test, fresh network capture in a real browser session, legal review of third-party notices, loading the rebuilt Windows TinyASR DLL on a policy-permitting host |
| `npm run typecheck`, `npm run lint`: clean | Any physical Android device/browser; `adb reverse`/LAN/TLS setup |
| `npm test`: **160 passed** (13 files), including VAD, live capture, queue, ASR model selector/status, service-worker API-exclusion VM tests, repetition guard and mobile App flow tests with mocked audio/API | Live-mode Phase 0 latency gate freshly measured with real models; real-microphone live session; 10-minute real-time soak |
| `npm run build`: production bundle succeeds | Translation quality metrics (BLEU/COMET) or human adequacy ratings |
| Real pinned weights downloaded (2026-12-20); Linux CPU container (Docker) `/health` `models_ready: true`, real `/audio` HTTP 200 (English 5 s smoke clip, warm ~2.3–3.5 s); 101 tests + ruff pass in container | Mandarin speech via real microphone in a live session; fresh Phase 0 end-of-speech → card latency gate (native Windows `import torch` is blocked by Application Control) |
| Headless Chrome mobile smoke: record fake mic → `/audio` 200 → Local result card | Desktop clipboard copy success (headless showed "Copy failed"; unit test covers the mocked success path) |
| Demo mode made **0** network requests; PWA shell + Demo worked with network emulated offline | RAM/battery/GPU benchmarks, long-session/concurrency stability; Live audio tests use mocked Web Audio, not a real browser AudioWorklet |
| Network capture showed only local shell assets and `127.0.0.1:8000`; serving succeeded with outbound proxies pointed at a dead port | OS-level firewall/airplane-mode isolation proof |
| Derived Phase 0 estimate from the 2026-12-20 20-clip run: warm `timing_ms.total` p95 1,993 ms + 500 ms VAD wait ≈ 2.49 s, below the 4.0 s gate (not a fresh live measurement) | Full 3–6 s utterance live latency, encode/HTTP/render overhead, AGC false triggers, and `no_speech` skip rates in real room noise |

**Key findings:**

- **Offline serving works with a dead proxy** — model loading and inference made no outbound calls after setup (application-level evidence, not an OS firewall proof)
- **Demo cannot be mistaken for model output** — labelled everywhere, with a mirrored phrasebook guarded by a drift test
- **Derived latency has headroom, fresh measurement does not exist yet** — the ~2.49 s p95 estimate is derived from short read-speech clips, not a VAD/encode/card run; the 4.0 s gate remains unsigned
- **Known failure modes** — Whisper hallucinates captions on non-speech/tone audio (digital silence is gated before ASR, arbitrary noise is not); short-clip boundaries hurt recognition; the small translation model produces literal or wrong English on some phrases (e.g. `基隆出發兩天一夜` → "Keelung set out for two bottles of one page.")

---

## Privacy and Offline Behavior

- Serving is offline-locked by default: `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`, `local_files_only=True`. Only `python -m linguatw.setup_models` (explicit, one-time, disclosed) downloads weights. `LINGUATW_ALLOW_MODEL_DOWNLOAD=true` exists as an explicit development opt-out and is off by default.
- No cloud inference or fallback, no telemetry/analytics/ads, no remote fonts or CDN scripts in the app. `/docs` is disabled for the same reason.
- Audio is captured into memory, sent only to the configured API base URL, processed in memory, and never written to disk or browser storage by this app. In Live (beta), each utterance segment is held in memory only until it is uploaded or discarded (Stop/Cancel/tab hide/mode switch/overflow), and only `/health` and `/audio` are contacted. Conversation cards exist only in the current tab's React state and disappear on reload or **Clear conversation**.
- Backend logs contain request method/path/status and exception types only; no audio, transcripts, translations, live segment IDs, request bodies or credentials.
- The PWA service worker (`linguatw-shell-v4`) caches only same-origin static shell assets; it ignores non-GET and cross-origin requests and explicitly bypasses same-origin backend API paths (`/api`, `/audio`, `/translate`, `/health`, `/models`, `/demo`, `/openapi.json`), so API/audio responses are never cached even behind a same-origin reverse proxy.
- Speech recognition and translation run on the **backend host** at the configured API URL. A phone browser is only a client: unless the backend itself runs on the phone, inference is not phone-local, and on a phone `127.0.0.1` points to the phone itself.
- Setup-time network use: installing Python/Node packages, and running `python -m linguatw.setup_models` which downloads ~1.2 GiB from huggingface.co. `--with-tinyasr` is an explicit opt-in that additionally downloads ~37.4 MiB of pinned TinyASR assets from huggingface.co; TinyASR download URLs and redirects are restricted to HTTPS `huggingface.co` or its CDN (`*.huggingface.co`, `*.hf.co`) before size/SHA-256 verification. The default setup never downloads TinyASR, and engine selection never installs anything.

---

## Phone and LAN Testing (Android Browser)

The web UI is responsive and mobile-first. A phone browser is a **client** for a backend host — speech recognition and translation run on the machine at the configured API URL, not on the phone unless the backend itself runs on the phone. The UI states this; do not claim phone-local inference when the backend is on another machine. The phone browser also has two constraints:

1. **`127.0.0.1` is the phone itself**, not your computer. Point the app at an address that reaches the backend:
   - Easiest on a USB-connected Android device: `adb reverse tcp:8000 tcp:8000` (and reverse your web origin port if you serve the UI through the device), then use `http://localhost:<port>` on the phone so the configured API base `http://127.0.0.1:8000` works.
   - Or serve the UI from your PC and reach it via LAN. Set `VITE_LINGUATW_API_BASE_URL=http://<PC-LAN-IP>:8000` at build/dev time, start the backend with `LINGUATW_HOST=0.0.0.0`, add the phone-facing web origin to `LINGUATW_CORS_ORIGINS`, and allow the ports through the OS firewall. Expose only on a trusted network.
2. **Microphone capture requires a secure context**: HTTPS or `localhost`/`127.0.0.1`. Plain `http://<PC-LAN-IP>` triggers the UI's secure-context error in mobile browsers. Options are `adb reverse` with localhost, a local HTTPS proxy/certificate trusted by the device, or a development-only browser flag. No TLS proxy is bundled.

These phone/LAN flows are documented but **not tested on a physical Android device** in this pass.

---

## Tests

```powershell
# Backend — offline unit tests (no model download), lint
cd backend; .\.venv\Scripts\python.exe -m pytest; .\.venv\Scripts\ruff.exe check .

# Frontend — typecheck, lint, tests (mocked Web Audio/API), production build
cd web; npm run typecheck; npm run lint; npm test; npm run build
```

**Recorded on the build host during MVP validation** (see [Verified vs. not verified](#verified-vs-not-verified) and [`docs/EVALS.md`](docs/EVALS.md)):

- Backend: **264 passed**, `ruff check .` clean (157 before Phase 6; +84 deterministic evaluation protocol/runner tests; +19 Phase 7 privacy/offline/download-policy tests; +4 Windows bridge-relocation repair/guard tests)
- Frontend: **160 passed** across 13 files (147 before Phase 7; +12 service-worker API-exclusion tests and +1 backend-host/selection-no-install test; includes VAD, live capture, queue, speech recognition model selector/status, repetition guard, and mobile App flow tests), `typecheck`/`lint`/`build` clean

Re-run the commands above on your machine before citing counts for your environment; live-mode and device behaviours still rely on mocked audio until the pending real-microphone/Android checks are done.

---

## Roadmap

- **ADR 0006 follow-up** — fresh end-of-speech → card latency measurement (p95 ≤ 4.0 s gate) on real Mandarin speech, plus manual microphone/noise/10-minute-soak checks, before `VITE_LINGUATW_LIVE_MODE` defaults on
- **ADR 0004 backlog / separate future work** - selectable ASR and Phase 7–8 hardening do not deliver an APK. A standalone Android APK/Capacitor package or on-device TinyASR runtime (WASM or embedded native) requires a new ADR, licence/runtime review, app-private model storage and consent UX, device measurements, and airplane-mode verification on physical devices
- **Quality evaluation** — collect or approve a consented/licensed Taiwan Mandarin dataset and run the Phase 6 protocol/runner (`docs/EVALUATION_PROTOCOL.md`); COMET/BLEU or human adequacy ratings and release-gate assessment are still pending, and none are claimed today (see [`docs/EVALS.md`](docs/EVALS.md))
- **Persistent history** — only with explicit user control; today history is tab-memory only ([ADR 0005](docs/adr/0005-honest-demo-and-health.md))
- **Compressed uploads / streaming** — any WebSocket/SSE partials, overlap handling, or background recording require a new ADR; none are claimed by the current records

---

## Documentation

- [Architecture Decision Records](docs/adr/README.md) - the seven decisions behind this design, indexed with evidence status
- [DeepWiki: architecture, APIs, configuration, frontend, privacy](docs/DEEPWIKI.md)
- [Evaluation & verification report with exact results and limits](docs/EVALS.md)
- [Taiwan Mandarin evaluation protocol and offline runner usage (Phase 6)](docs/EVALUATION_PROTOCOL.md)
- [TinyASR selectable-ASR integration plan and phase results](docs/TINYASR_INTEGRATION_PLAN.md)
- [Phase 0 audit: missing artifacts, model/license verification, risks](docs/AUDIT.md)
- [Development & implementation plan (clearly labelled reconstruction)](docs/DEVELOPMENT_IMPLEMENTATION.md)
- [Live translation design plan v2](docs/live-translation-plan-v2.md) and [ADR 0006: browser VAD + sequential `/audio`](docs/adr/0006-live-translation-client-vad.md)
- [Release notes](RELEASE_NOTES.md) · [First release checklist](FIRST_RELEASE_CHECKLIST.md) (only verified items checked)
- [Branding assets](assets/branding/README.md)
- [Third-party notices, attribution, and license caveats](THIRD_PARTY_NOTICES.md)
- [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md)

---

## License

[MIT](LICENSE) for original project source and documentation. Third-party models, datasets, libraries and assets remain under their own licenses and conditions; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Legal review of third-party terms and redistribution is still pending.
