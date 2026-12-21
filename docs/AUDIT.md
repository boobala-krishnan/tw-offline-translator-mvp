# Phase 0 Audit — LinguaTW MVP

Audit date: 2026-12-20
Working repository root: `taiwan-offline-translator-mvp/`
Sources of truth: `AGENTS.md`, the supplied OpenCode master prompt, and the original artifacts listed below.

## 1. What was in the package before implementation

The package contained only documentation, messaging assets and images:

| Present | Notes |
|---|---|
| `AGENTS.md` | Operating rules, privacy constraints, phase gates, definition of done. |
| `README.md` | Product intent plus a quick start that referenced files that did not exist. |
| `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` | Community documents. |
| `RELEASE_NOTES.md`, `FIRST_RELEASE_CHECKLIST.md` | Release intent and verification checklist. |
| `assets/branding/linguatw-icon-1024.png` | Only original branding asset. |
| `assets/screenshots/{conversation,listening,privacy}-preview.png` | Concept art only. The existing README labels these as concepts, not captures of a working app. |

### Files referenced or implied by the original README but missing

`web/` (entire frontend), `backend/` (entire backend), `docs/DEEPWIKI.md`, `docs/EVALS.md`,
`docs/DEVELOPMENT_IMPLEMENTATION.md`, `LICENSE`, `assets/branding/README.md`,
`assets/branding/linguatw-wordmark.svg`, `.gitignore`, and GitHub issue/PR templates.
No `docs/adr/` existed. There was no git repository (`git` is not installed on the build host).

A duplicate folder, `LinguaTW-GitHub-Launch-Pack/`, held an identical subset of the documents and assets.
It was not modified. All implementation work is in `taiwan-offline-translator-mvp/`.

### Consequences for the audit

- There was no React/FastAPI scaffold to audit for field names, CORS, audio formats, or cleanup. Those
  contracts were designed from scratch against `AGENTS.md` and the master prompt and are documented in
  `docs/adr/`.
- `docs/DEVELOPMENT_IMPLEMENTATION.md` had to be reconstructed after implementation. It is clearly
  labelled as a reconstruction rather than an original artifact.

## 2. Model and dataset verification

Verification was performed against the Hugging Face API and model cards on 2026-12-20, and the files
below were then downloaded into the local cache and checksummed by size. Pinned revisions are recorded in
`backend/linguatw/config.py` and downloaded only by the explicit setup command.

| Role | Repository | Pinned revision | License | Local artifact size (measured) | Task / constraints |
|---|---|---|---|---|---|
| ASR | [`openai/whisper-small`](https://huggingface.co/openai/whisper-small/tree/973afd24965f72e36ca33b3055d56a652f456b4d) | `973afd24965f72e36ca33b3055d56a652f456b4d` | Apache-2.0 | `model.safetensors` 966,995,080 bytes (~967 MB) | Multilingual Whisper. Has a `zh` language token but **no `zh-TW` token**, so serving uses `language="zh"`, `task="transcribe"` and normalises output to Traditional Chinese (OpenCC `s2twp`). |
| Translation | [`agentlans/zhtw-en`](https://huggingface.co/agentlans/zhtw-en/tree/b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a) | `b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a` | CC-BY-4.0 (attribution required) | `model.safetensors` 309,965,092 bytes (~310 MB) | MarianMT seq2seq fine-tune for Traditional Chinese → English. Requires `source.spm`, `target.spm`, `vocab.json`, `config.json`, tokenizer files. Model card reports `eval_loss` 0.9878 on its own validation data and no BLEU/COMET/human-evaluation figures; none are invented here. Card states training data derives from Google-Translate-style parallel data. |
| ASR smoke-evaluation source | [`adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample`](https://huggingface.co/datasets/adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample) | `main` snapshot fetched 2026-12-20 (`test/test-000000.tar`, 35,594,240 bytes) | CC0-1.0 | Not stored in the repository | Sample derived from Mozilla Common Voice 22.0 `zh-TW`; WebDataset tar of MP3 + text. Used for a 20-clip smoke evaluation only (see `docs/EVALS.md`). |

Total local cache on the build host after setup: 1,284,953,625 bytes (1.197 GiB) across both models,
including tokenizer files and Hugging Face metadata.

### Not verified / not used

- The original README mentioned the **COCT Taiwan parallel text corpus** and the **NTU ML2021 ASR-ST
  dataset** as research directions. Their fields, licenses and contents were not verified in this pass and
  neither is used by the MVP runtime or evaluation. Treat them as leads only.
- No fine-tuning was performed.
- Translation quality was not measured with a reference metric or human rating. Only qualitative
  observation of 20 example outputs is reported.

## 3. Runtime and toolchain on the build host

| Component | Verified version / path | Notes |
|---|---|---|
| OS | Windows (x64) | SmartScreen/App Control policies apply; use the project venv. |
| Python (backend) | CPython 3.12.16 managed by `uv` in `backend/.venv` | The `python` alias on `PATH` is a Windows Store stub on this host. Invoke `.venv\\Scripts\\python.exe` or `uv run --python .venv\\Scripts\\python.exe`. |
| Backend packages | fastapi 0.168.3, uvicorn 0.58.0, pydantic 2.14.4, python-multipart 0.0.37, starlette 1.11.2, torch 2.16.0+cpu, transformers 5.27.1, tokenizers 0.23.3, sentencepiece 0.2.3, opencc 1.4.2, numpy 2.5.5, huggingface-hub 2.8.0, pytest 9.2.0, httpx 0.29.0, ruff 0.17.8 | Pinned in `backend/requirements*.txt`. Torch imports and runs CPU inference. |
| Node | v26.13.0, npm 11.20.0 | Web dependencies pinned in `web/package.json` with `package-lock.json`. |
| Web stack | React 19.3.1, Vite 8.4.4, TypeScript 5.9.3 (strict), Vitest 5.1.2 + jsdom 31.3.0, Testing Library, ESLint 10.17.0 + typescript-eslint 8.76.0 | TypeScript 7 was rejected by the installed typescript-eslint; 5.9.3 is pinned. |
| Browser used for smoke tests | Headless Chrome 159 via raw Chrome DevTools Protocol | Fake media-device flags used; see `docs/EVALS.md`. |

## 4. Architecture decisions made during the audit

1. **Browser WAV capture, one clip per request.** The web app captures 16 kHz mono 16-bit PCM WAV in the
   browser (AudioWorklet with ScriptProcessor fallback), capped at 12 seconds, and `POST`s multipart field
   `file` to `/audio`. The backend accepts only PCM WAV (0.25–30 s, ≤ 10 MB, mono/stereo 8–96 kHz, stdlib
   `wave` decoder) to avoid ffmpeg and make validation deterministic. Not live streaming; labelled as such
   in the UI. → `docs/adr/0001-browser-wav-capture.md`
2. **Offline-only serving by default.** Pinned model revisions are fetched only by
   `python -m linguatw.setup_models` (the sole command that contacts the network). `python app.py` sets
   `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`, uses `local_files_only=True` and
   refuses to download missing weights. → `docs/adr/0002-offline-only-model-serving.md`
3. **Explicit zh-TW normalisation.** Whisper runs with `language=zh`; OpenCC `s2twp` converts to
   Traditional Chinese with Taiwan usage before translation. If OpenCC is unavailable the raw text is
   returned and the response says `traditional_conversion: "none"`. → `docs/adr/0003-zh-tw-normalization.md`
4. **Android = responsive web UI only.** No Capacitor wrapping or APK was added because on-device/Gradle
   runtime feasibility and performance have not been measured. PWA manifest and same-origin app-shell
   caching are included; microphone capture still requires a secure context and network reachability to
   the configured backend. → `docs/adr/0004-android-responsive-web-only.md`
5. **Honest demo mode and health reporting.** Demo phrases are hand-written/canned, labelled in UI cards
   as "not produced by a model", work with the backend and network down. Health exposes installed /
   runtime / loaded states rather than a binary "offline ready". → `docs/adr/0005-honest-demo-and-health.md`
6. **Local-only API surface.** Endpoints: `GET /health`, `POST /demo`, `POST /translate`, `POST /audio`,
   `GET /openapi.json`. FastAPI's interactive `/docs` and `/redoc` are disabled because they load CDN
   assets. CORS allows only configured localhost origins by default. No telemetry, analytics, remote fonts
   or cloud fallback exist in the code. Request bodies, audio, transcripts and generated text are never
   logged; access logs contain only method/path/status.

## 5. Risks and known gaps found

| Risk | Evidence / mitigation |
|---|---|
| Translation quality | The 20-clip smoke run showed literal or wrong translations on ambiguous short phrases (e.g. `基隆出發兩天一夜` → "Keelung set out for two bottles of one page."). No reference benchmark exists yet. |
| ASR homophone/name/number errors | Mean corpus CER was 0.128 on 20 short clips (9/20 exact); errors included `遲遲`→`持持`, `廣十`→`廣石`, `兩天一夜`→`兩瓶一頁`. |
| Whisper hallucination on non-speech audio | Headless-Chrome fake microphone tones (not human speech) produced invented subtitles such as `字幕製作人Zither Harp` / "Subtitle producer Zither Harp" and `掌聲` / "applause". A digital-silence gate rejects clips with peak amplitude below 1e-4 (~−80 dBFS) before ASR, but arbitrary non-speech sound is **not** reliably rejected. |
| Latency / memory | On the build host CPU: first request after startup took ~5–8 s including model load; warm ASR averaged ~1.6 s per 2–4.6 s clip and translation ~0.2 s. Peak RAM was not measured. No GPU tests. |
| Phone networking | A phone's `127.0.0.1` is the phone. Reaching a PC backend needs LAN/`adb reverse`, CORS configuration and HTTPS/localhost for microphone access. No TLS termination is bundled. |
| No Android packaging or on-device runtime | Backgrounded; see ADR 0004 and `docs/DEVELOPMENT_IMPLEMENTATION.md` Phases 4–5. |
| Dataset licensing | Model weights carry Apache-2.0 (Whisper) and CC-BY-4.0 (translation model, attribution required). Evaluation data is CC0-1.0 but is not redistributed in this repository. The MIT `LICENSE` covers original project code/docs only. |
| Old placeholder state | The original README/release notes described a scaffold that did not exist; both were rewritten to match verified behaviour. |

## 6. Prioritised execution plan (and outcome)

| Priority | Task | Phase | Outcome |
|---|---|---|---|
| P0 | Write audit, ADRs, and reconstructed implementation doc | 0 | Done (this file, `docs/adr/`, `docs/DEVELOPMENT_IMPLEMENTATION.md`). |
| P0 | Build typed FastAPI backend: config, schemas, errors, WAV decoding, model manager, local engines, setup command | 2 | Done; 90 backend tests. |
| P0 | Build strict TypeScript React UI with demo mode, recorder lifecycle, error states, privacy copy, PWA manifest/service worker | 1 | Done; 46 frontend tests. |
| P0 | Verify real local inference (Whisper + OpenCC + Marian) and HTTP/browser smoke tests | 2/3 | Done on build host; see `docs/EVALS.md`. |
| P1 | Run 20-clip ASR smoke evaluation on licensed zh-TW sample and document method/limits | 3 | Done as smoke only; no reproducible full benchmark yet. |
| P1 | Offline/network evidence: offline-serving env locks, CORS allowlist, offline-shell reload, network capture | 1/2 | Done; see `docs/EVALS.md`. |
| P2 | Full reproducible evaluation harness, translation metrics + human review, accents/noise sets | 3/5 | Not done. |
| P2 | Android packaging, on-device runtime selection, device benchmarking, airplane-mode proof | 4/5 | Not done — documented as backlog. |
| P0 | Release documentation: README, release notes, checklist, LICENSE, `.gitignore`, branding assets | 6 | Done; checklist marks only verified items. |

## 7. Verified vs unverified summary

**Verified on this host:** source builds and type-checks; 90 backend + 46 frontend automated tests pass;
`ruff` and ESLint pass; both models download via the explicit setup command with pinned revisions; warm
and cold local `/translate` and `/audio` work on CPU via real model weights; `/health` reports
`models_ready=true` when installed and `runtime_unavailable` when imports are mocked to fail; invalid
inputs map to structured errors; OpenCC conversion is exercised; the production build boots in headless
Chrome, records through a fake microphone, uploads WAV to `/audio`, and renders the result; Demo mode
makes zero network requests; the service worker serves the app shell and Demo mode with the network
offline; network capture shows no external hosts; serving succeeds with outbound proxies pointed at a dead
port.

**Not verified:** real Taiwan Mandarin speakers or acoustic environments; any Android device/browser
microphone flow; LAN/phone networking; TLS deployment; memory/battery/GPU benchmarks; translation
adequacy with human raters; full-dataset CER/WER; behaviour under concurrent requests; redistribution
compliance of third-party weights (licenses recorded, not legally reviewed). See `docs/EVALS.md` for the
full ledger.
