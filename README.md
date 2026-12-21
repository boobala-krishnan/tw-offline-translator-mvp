# LinguaTW

<p align="center"><img src="assets/branding/linguatw-wordmark.svg" alt="LinguaTW" width="560"/></p>
<p align="center"><strong>Taiwan Mandarin (zh-TW) to English · Local, privacy-first speech translation MVP</strong></p>

**Status: MVP prototype / developer preview.** The responsive web UI and local FastAPI backend work on a
desktop host. **Android support is a mobile-first responsive web UI (with a PWA app shell) only — not a
standalone APK, and on-device/airplane-mode Android translation is not implemented or validated.**
**Live (beta)** utterance-level translation is implemented behind the build-time flag
`VITE_LINGUATW_LIVE_MODE` (off by default); the latency gate and real-microphone verification are still
pending, so Single clip remains the default. See [Verified vs. not verified](#verified-vs-not-verified)
before relying on anything here.

## Preview (concept art)

> These are polished **concept previews** of the intended product, not screenshots of the implemented
> app. The implemented MVP UI is a simpler, functional mobile-first interface.

| Conversation | Listening | Privacy principles |
|---|---|---|
| ![Conversation concept](assets/screenshots/conversation-preview.png) | ![Listening concept](assets/screenshots/listening-preview.png) | ![Privacy concept](assets/screenshots/privacy-preview.png) |

## What this MVP does

- **Local backend speech pipeline:** `POST /audio` accepts one 16 kHz/mono or stereo 16-bit PCM WAV clip
  (0.25–30 s, ≤ 10 MB), transcribes it with local `openai/whisper-small` (`language="zh"`),
  normalises output to Traditional Chinese with local OpenCC (`s2twp`), and translates to English with
  local `agentlans/zhtw-en`.
- **Text translation:** `POST /translate` translates Traditional Chinese text with the same local
  translation model (no ASR).
- **Explicit offline setup:** `python -m linguatw.setup_models` is the only command that downloads model
  weights (pinned revisions, ~1.2 GiB). Serving is offline-locked by default and never downloads weights
  during requests.
- **Mobile-first web UI:** `100dvh` app shell with compact `TopBar` (tappable backend status pill, Clear, Settings),
  conditional `StatusBanner` (Demo strip, background-stop, warmup, queue backlog, fatal error), sticky thumb-zone
  bottom dock (`Single clip` max 12 s / `Live (beta)`), compact bilingual `#N` cards with `ZH` / `EN` / pair copy,
  repetition-loop clamp (`detectRepetition()`), collapsible `Details` row, newest-at-bottom default with
  smart auto-scroll (`New translation` pill), and a `Settings & Privacy` bottom sheet (light/dark/system
  appearance, card order, inference timings, backend status). History stays in memory only.
- **Live (beta, opt-in via `VITE_LINGUATW_LIVE_MODE=true`):** browser-side 20 ms-frame VAD groups speech
  into utterances (400 ms minimum active speech, 300 ms pre-roll, 500 ms end silence trimmed to 200 ms,
  6 s soft cap, 8 s hard WAV cap with ~200 ms carryover) and uploads one 16 kHz WAV segment at a time to
  `/audio`. Limits: 10 minutes, 60 accepted cards, pending queue depth 4 (warning at 2); one retry for
  transient network/502/503/504, no timeout retry, `no_speech` skipped without gaps. Live cards are labelled
  `#N Live` (1-based accepted count, 0-based `seq` in collapsible `Details`). Stop releases the mic and
  flushes; Cancel aborts; tab hide stops with a persistent banner. It is **near-live utterance translation,
  not word-by-word streaming**.
- **Demo mode:** 8 hand-written canned phrases that work with the backend and network down, always
  labelled as not produced by a model.
- **Honest health/error states:** `/health` reports runtime/installed/loaded readiness per model; UI
  explains `Not ready`, `Unreachable`, microphone permission/secure-context errors and offers Demo mode.
- **Privacy posture:** no cloud inference/fallback, no telemetry/analytics, no remote fonts/assets, no
  logging of audio, transcripts or request bodies; CORS allowlist; interactive CDN-backed docs disabled.
- **PWA app shell:** production-only service worker caches same-origin static assets so the UI and Demo
  mode load offline after the first visit. It never caches or intercepts backend API requests.

**Not implemented:** word-by-word/WebSocket/SSE streaming, partial captions, text-to-speech playback,
persistent history, Android APK/Capacitor wrap, on-device inference, TLS termination, authentication,
fine-tuning, or a committed evaluation suite.

## Architecture

```mermaid
flowchart LR
  subgraph Browser["web/ (React + TypeScript + Vite)"]
    UI[UI + in-memory history] --> Rec[Web Audio recorder<br/>16 kHz mono 16-bit PCM WAV]
    UI --> Live[Live beta: AudioWorklet + VAD<br/>sequential 16 kHz WAV segments]
    UI --> Demo[Local canned phrasebook]
    Rec --> Client[Typed API client]
    Live --> Client
  end
  subgraph Backend["backend/ (FastAPI, local only)"]
    Client -->|GET /health| H[Readiness]
    Client -->|POST /audio multipart file (+ optional paired client_segment_id/sequence)| A[WAV validation + silence gate]
    A --> W[Whisper small · language=zh]
    W --> O[OpenCC s2twp → Traditional zh-TW]
    O --> T[Marian agentlans/zhtw-en]
  end
  Client -->|POST /translate| T
  Client -.->|not used by UI| D[POST /demo]
```

Single clip: one recording = one WAV upload = one response. Live (beta): each detected utterance = one WAV
upload, sequential, while the microphone stays open. Both are request/response **near-live translation —
not word-by-word streaming.**

## Quick start

Requirements: Python 3.12, Node.js (verified with Node 26 / npm 11), ~1.3 GiB free disk for model weights,
and CPU-only PyTorch works (GPU optional via `LINGUATW_DEVICE`). On Windows, invoke the project
interpreter directly if `python` on `PATH` is the Microsoft Store alias.

### 1. Backend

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

- `requirements.txt` (core API) is enough to run the server and unit tests, but without
  `requirements-models.txt` `/health` reports `runtime_unavailable` and inference endpoints return HTTP
  503 with a clear error instead of pretending to work.
- Default model cache is `~/.cache/linguatw/models` (override with `LINGUATW_MODEL_CACHE_DIR` or
  `--cache-dir` on setup). Pinned files: `openai/whisper-small@973afd24…` and
  `agentlans/zhtw-en@b7e27028…`.
- A `.env` file is **not** auto-loaded; export variables in your shell. See `backend/.env.example` and the
  configuration table in `docs/DEEPWIKI.md`.
- The first request after startup loads model weights and can take several seconds on CPU.

### 2. Frontend

```powershell
cd web
npm ci
npm run dev        # http://localhost:5173
# or production build + local preview:
npm run build
npm run preview    # http://localhost:4173
```

The API base URL defaults to `http://127.0.0.1:8000`. Override at build/dev time with
`VITE_LINGUATW_API_BASE_URL` (see `web/.env.example`). Default backend CORS allows
`localhost`/`127.0.0.1` on ports 4173 and 5173.

### Docker backend (optional, recommended on Windows with Smart App Control)

Docker Desktop with **Linux containers** avoids Windows Application Control blocking PyTorch's unsigned
native DLLs. The image installs the CPU-only PyTorch wheel. Weights are kept in a Docker named volume
(`linguatw-models`) on the VM's ext4 filesystem: mounting the Windows cache directly into the container
(9p bind mount) made CPU inference roughly 5x slower because `safetensors` memory-maps the weights.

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

Then open `http://127.0.0.1:8000/health` and check `models_ready: true` (models `state: "ready"`,
`download_allowed: false`). Run the web UI on the host as usual (`npm run dev` or `npm run preview`);
`localhost` is a secure context for microphone access, so no HTTPS setup is needed for local testing.

- The compose file mounts the `linguatw-models` volume read-only at `/models`
  (`LINGUATW_MODEL_CACHE_DIR=/models`) and sets `LINGUATW_HOST=0.0.0.0` inside the container; only
  `127.0.0.1:8000` is published to the host. Re-running the import command safely merges into the volume.
- If the host cache is empty or missing, download the pinned weights once straight into the volume (this
  is the only network step; the setup command ignores the serving offline lock):
  ```powershell
  docker volume create linguatw-models
  docker run --rm -it `
    -v linguatw-models:/models `
    -e LINGUATW_MODEL_CACHE_DIR=/models `
    linguatw-backend:local python -m linguatw.setup_models
  ```
  Then start compose normally; serving stays offline-locked.
- Measured on this dev machine (CPU-only container): warm `/audio` for a 5 s clip took ~2.8-3.5 s total
  (ASR ~2.0-2.3 s, translation ~0.3-0.5 s). The first one or two requests after a restart include model
  load/page-cache warm-up (6-12 s). This smoke clip was English SAPI speech, so Mandarin accuracy and
  the live-mode latency gate still need a real microphone run.
- Stop with `docker compose down` (the model volume persists); rebuild after backend changes with
  `docker compose build --no-cache`. Remove the weights with `docker volume rm linguatw-models`.
- The web frontend is not containerized in this cut; it is a static Vite app and runs on the host.

Live (beta) is **off by default** at build time. To try it in a beta build:

```powershell
$env:VITE_LINGUATW_LIVE_MODE = 'true'; npm run build    # PowerShell
# VITE_LINGUATW_LIVE_MODE=true npm run build            # bash/macOS/Linux
```

`VITE_LINGUATW_LIVE_MODE` accepts `true` or `1`; anything else (or unset) leaves only Single clip. Keep
the flag off in default builds until the Phase 0 latency gate and a real-microphone speech test pass (see
[`docs/adr/0006-live-translation-client-vad.md`](docs/adr/0006-live-translation-client-vad.md)).

### Try it

1. Open the web UI with the backend running; the connection panel should show **Models ready**.
2. In **Local backend** mode, press **Start recording**, allow microphone access, speak a short Taiwan
   Mandarin phrase, and press **Stop & translate** (auto-stops at 12 s).
3. Or (only when built with `VITE_LINGUATW_LIVE_MODE=true`) switch to **Live (beta)**, press **Start
   listening**, allow the microphone, and speak naturally with brief pauses. Finished utterances upload
   one at a time and appear as `Local model · live segment N`; **Stop listening** releases the mic and
   finishes queued work, and **Cancel** aborts it. Secure context (`https://`/`localhost`) is required
   for `AudioWorklet`. Changing tabs or hiding the page stops the session.
4. Or choose **Demo (offline)** and press **Add demo phrase** — works with the backend stopped and network
   offline; cards are labelled as canned phrases.

## Phone / LAN testing (Android browser)

The web UI is responsive and mobile-first, but a phone browser has two constraints:

1. **`127.0.0.1` is the phone itself**, not your computer. Point the app at an address that reaches the
   backend:
   - Easiest on a USB-connected Android device: `adb reverse tcp:8000 tcp:8000` (and reverse your web
     origin port if you serve the UI through the device), then use `http://localhost:<port>` on the phone
     so the configured API base `http://127.0.0.1:8000` works.
   - Or serve the UI from your PC and reach it via LAN. Set
     `VITE_LINGUATW_API_BASE_URL=http://<PC-LAN-IP>:8000` at build/dev time, start the backend with
     `LINGUATW_HOST=0.0.0.0`, add the phone-facing web origin to `LINGUATW_CORS_ORIGINS`, and allow the
     ports through the OS firewall. Expose only on a trusted network.
2. **Microphone capture requires a secure context**: HTTPS or `localhost`/`127.0.0.1`. Plain
   `http://<PC-LAN-IP>` triggers the UI's secure-context error in mobile browsers. Options are
   `adb reverse` with localhost, a local HTTPS proxy/certificate trusted by the device, or a
   development-only browser flag. No TLS proxy is bundled.

These phone/LAN flows are documented but **not tested on a physical Android device** in this pass.

## Verified vs. not verified

Full commands, outputs and failure examples are in [`docs/EVALS.md`](docs/EVALS.md).

| Checked on the build host (Windows, CPU) | Not verified / not included |
|---|---|
| `pytest`: **101 passed**; `ruff check .`: clean | Human zh-TW speech via a physical microphone or phone (Single clip or Live) |
| `npm run typecheck`, `npm run lint`: clean | Any physical Android device/browser; `adb reverse`/LAN/TLS setup |
| `npm test`: **127 passed** (11 files), including VAD, live capture, queue, repetition guard and mobile App flow tests with mocked audio/API | Live-mode Phase 0 latency gate freshly measured with real models; real-microphone live session; 10-minute real-time soak |
| `npm run build`: production bundle succeeds | Translation quality metrics (BLEU/COMET) or human adequacy ratings |
| Real pinned weights downloaded (2026-12-20); Linux CPU container (Docker) `/health` `models_ready: true`, real `/audio` HTTP 200 (English 5 s smoke clip, warm ~2.3–3.5 s); 101 tests + ruff pass in container | Mandarin speech via real microphone in a live session; fresh Phase 0 end-of-speech → card latency gate (native Windows `import torch` is blocked by Application Control) |
| Headless Chrome mobile smoke: record fake mic → `/audio` 200 → Local result card | Desktop clipboard copy success (headless showed "Copy failed"; unit test covers the mocked success path) |
| Demo mode made **0** network requests; PWA shell + Demo worked with network emulated offline | RAM/battery/GPU benchmarks, long-session/concurrency stability; Live audio tests use mocked Web Audio, not a real browser AudioWorklet |
| Network capture showed only local shell assets and `127.0.0.1:8000`; serving succeeded with outbound proxies pointed at a dead port | OS-level firewall/airplane-mode isolation proof |
| Derived Phase 0 estimate from the 2026-12-20 20-clip run: warm `timing_ms.total` p95 1,993 ms + 500 ms VAD wait ≈ 2.49 s, below the 4.0 s gate (not a fresh live measurement) | Full 3–6 s utterance live latency, encode/HTTP/render overhead, AGC false triggers, and `no_speech` skip rates in real room noise |

Known failure modes observed: Whisper hallucinates captions on non-speech/tone audio (digital silence is
gated before ASR, arbitrary noise is not); short-clip boundaries hurt recognition; the small translation
model produces literal or wrong English on some phrases (e.g. `基隆出發兩天一夜` → "Keelung set out for
two bottles of one page.").

## Models, datasets, and licenses

| Role | Artifact | Revision | License | Size |
|---|---|---|---|---|
| ASR | `openai/whisper-small` | `973afd24965f72e36ca33b3055d56a652f456b4d` | Apache-2.0 | ~967 MB (`model.safetensors`) |
| Translation | `agentlans/zhtw-en` (MarianMT fine-tune, requires attribution) | `b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a` | CC-BY-4.0 | ~310 MB (`model.safetensors`) |
| Smoke-eval data (not redistributed here) | `adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample` | `main` snapshot 2026-12-20 | CC0-1.0 | 20 clips from a 35.6 MB test tar |

Model weights are **not** bundled; they are downloaded only by the explicit setup command into a local
cache. `agentlans/zhtw-en`'s card states training data derives from Google-Translate-style parallel data
and reports only `eval_loss` 0.9878 — no published BLEU/CER. The original README's COCT and NTU ML2021
research leads were not verified or used. Check each artifact's license and attribution terms before
redistribution; the repository's MIT license covers only original code and documentation.

## API summary

Base URL default `http://127.0.0.1:8000`.

| Method & path | Purpose |
|---|---|
| `GET /health` | Service/model/runtime/device readiness (`ok` or `degraded`); never returns paths or secrets. |
| `POST /audio` | `multipart/form-data` field `file` = 16-bit PCM WAV (mono/stereo, 0.25–30 s, ≤ 10 MB), plus optional **paired** `client_segment_id` (`^[A-Za-z0-9_-]{1,64}$`) and `sequence` (0–100000). Returns transcript, translation, model IDs, durations/timings and nullable echoed live fields. One ASR call at a time (`503 backend_busy` on lock timeout; `499 client_disconnected` for cancelled callers; `422 no_speech` distinct from `422 invalid_request`). |
| `POST /translate` | JSON `{"text": "..."}` (1–500 chars, Traditional Chinese) → English using the local translation model. |
| `POST /demo` | Optional JSON `{"index": n}` → deterministic canned phrase response (`mode: "demo"`, not model output). |
| `GET /openapi.json` | OpenAPI schema. `/docs` and `/redoc` are intentionally disabled (they load CDN assets). |

Errors use `{"error": {"code", "message", "retryable"}}` (400/413/415/422/404/405/500/503 codes are listed
in [`docs/DEEPWIKI.md`](docs/DEEPWIKI.md#33-http-api)).

## Privacy and offline behavior

- Serving is offline-locked by default: `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`,
  `HF_DATASETS_OFFLINE=1`, `local_files_only=True`. Only `python -m linguatw.setup_models` (explicit,
  one-time, disclosed) downloads weights. `LINGUATW_ALLOW_MODEL_DOWNLOAD=true` exists as an explicit
  development opt-out and is off by default.
- No cloud inference or fallback, no telemetry/analytics/ads, no remote fonts or CDN scripts in the app.
  `/docs` is disabled for the same reason.
- Audio is captured into memory, sent only to the configured API base URL, processed in memory, and never
  written to disk or browser storage by this app. In Live (beta), each utterance segment is held in memory
  only until it is uploaded or discarded (Stop/Cancel/tab hide/mode switch/overflow), and only `/health`
  and `/audio` are contacted. Conversation cards exist only in the current tab's React state and disappear
  on reload or **Clear conversation**.
- Backend logs contain request method/path/status and exception types only; no audio, transcripts,
  translations, live segment IDs, request bodies or credentials.
- The PWA service worker caches only same-origin static shell assets and ignores cross-origin requests.
- Setup-time network use: installing Python/Node packages, and running `python -m linguatw.setup_models`
  which downloads ~1.2 GiB from huggingface.co.

## Documentation

- [DeepWiki: architecture, APIs, configuration, frontend, privacy](docs/DEEPWIKI.md)
- [Evaluation & verification report with exact results and limits](docs/EVALS.md)
- [Phase 0 audit: missing artifacts, model/license verification, risks](docs/AUDIT.md)
- [Development & implementation plan (clearly labelled reconstruction)](docs/DEVELOPMENT_IMPLEMENTATION.md)
- [Live translation design plan v2](docs/live-translation-plan-v2.md) and [ADR 0006: browser VAD + sequential `/audio`](docs/adr/0006-live-translation-client-vad.md)
- [Architecture Decision Records](docs/adr/README.md)
- [Release notes](RELEASE_NOTES.md) · [First release checklist](FIRST_RELEASE_CHECKLIST.md) (only verified items checked)
- [Branding assets](assets/branding/README.md)
- [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md)

## Project structure

```text
backend/    FastAPI app, model manager/engines, WAV decoder, setup command, 101 tests, Dockerfile
web/        React + TypeScript + Vite mobile UI, single-clip/live capture, VAD, queue, 127 tests (11 files), PWA shell
docs/       audit, DeepWiki, evals, live translation plan, reconstructed implementation plan, 6 ADRs
docker-compose.yml  optional Linux CPU backend using a Docker named model volume
assets/     branding (icon, wordmark) and concept screenshots
```

## License

[MIT](LICENSE) for original project source and documentation. Third-party models, datasets, libraries and
assets remain under their own licenses and conditions.
