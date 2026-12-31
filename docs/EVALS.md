# LinguaTW Evaluation & Verification Report

Report date: 2026-12-20; Live (beta) verification addendum: 2026-12-21; Selectable ASR/TinyASR addendum:
2026-12-31. All results below are from commands or runs actually executed on the build host (Windows x64,
CPU-only inference, Python 3.12.16 in `backend/.venv`, Node v26.13.0, npm 11.20.0, headless Chrome 159).
Nothing here is projected or invented; where a number is derived rather than freshly measured it is
labelled as such. See `docs/AUDIT.md` for why the implementation was built from scratch. The repeatable
TinyASR/Taiwan Mandarin evaluation protocol and offline runner are defined in
[`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md); **no real dataset run under that protocol has been
executed yet** (see §10).

## 1. Summary verdict

| Area | Status | Evidence |
|---|---|---|
| Backend automated tests | **Pass** | 2026-12-21 (Live Phase 1 added): 101 passed in 4.07 s; Ruff clean. Baseline 2026-12-20: 90 passed |
| Frontend typecheck/lint/tests/build | **Pass** | 2026-12-21 (Live beta added): `tsc --noEmit`, ESLint clean; 128 tests / 9 files passed; production build succeeds. Baseline 2026-12-20: 46 tests / 5 files |
| Pinned model download + cache verification | **Pass** | `python -m linguatw.setup_models` exit 0; both `[ok]`; ~1.2 GiB cached |
| Real local `/translate` and `/audio` on CPU | **Pass (2026-12-20)** | HTTP 200 with real weights; `opencc-s2twp` reported. 2026-12-21 re-run blocked by host policy (`import torch` blocked); see §9 |
| Live (beta) automated VAD/capture/queue/App tests | **Pass** | 128 frontend tests (9 files) with mocked Web Audio/API; 101 backend tests; see §9 |
| Live (beta) Phase 0 latency gate + real-mic live session | **Not signed off** | Only a derived estimate from the prior 20-clip run; no fresh real-model live measurement or human microphone test |
| 20-clip Taiwan Mandarin ASR smoke evaluation | **Pass (smoke only)** | corpus CER 0.128, exact 9/20; not a benchmark |
| Browser → local backend end-to-end | **Pass (fake microphone)** | Headless Chrome recorded WAV, uploaded to `/audio`, rendered Local card |
| Demo mode with backend unreachable | **Pass** | 0 requests in Demo mode; offline-shell test added a demo card while offline |
| Offline app-shell reload with network offline | **Pass** | Service worker cache served shell; Local mode showed "backend offline" |
| Serving without outbound network | **Pass (application-level simulation)** | Backend returned 200 for `/audio` with outbound proxies pointed at dead port |
| No external network requests from UI | **Pass** | CDP capture: only `localhost:4173` assets and `127.0.0.1:8000` API |
| Real human zh-TW microphone / phone / Android | **Not verified** | No physical Android device, no human speaker session, no HTTPS LAN setup |
| Translation adequacy (reference metrics/human) | **Not measured** | Only qualitative inspection of 20 outputs |
| Memory, GPU, battery, long-session stability | **Not measured** | Out of scope for this pass |

## 2. Automated checks

Run from `backend/` with `.venv` (2026-12-21, 101 tests):

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts="" -q   # 101 passed in 4.07s
.\.venv\Scripts\ruff.exe check .                        # All checks passed!
```

The 2026-12-20 baseline was 90 tests in 4.87 s; 11 tests were added for the Live beta backend contract
(paired-field validation/echo, nullable defaults, `no_speech` vs validation 422, ASR lock timeout
`503 backend_busy`, disconnect `499 client_disconnected`).

Breakdown: `tests/test_audio.py` 25, `test_demo.py` 6, `test_health.py` 19, `test_models.py` 14,
`test_translate.py` 10, `test_wav.py` 16. Tests never download weights or create a real engine; they
inject fake managers/converters. Two OpenCC tests use `pytest.importorskip("opencc")` (they ran here
because `requirements-models.txt` is installed; without OpenCC they are skipped).

Notable backend coverage: health OK/degraded/runtime precedence, real `ModelManager` cache check never
contacts network, offline env flags, CORS allowlist and preflight, OpenAPI served and docs absent, 404/405
envelopes, `/demo` wrapping and model independence, `/translate` validation without echoing input, `/audio`
MIME/size/bit-depth/duration/malformed-WAV/silence/empty-transcript/engine-failure/empty-translation
paths, load-once concurrency, retryable `model_load_failed`, log redaction on engine failure, stereo 44.1
kHz resampling, real OpenCC conversion (`请问，捷运站怎么走？` → `請問，捷運站怎麼走？`), and silence gate
ordering (digital silence rejected before ASR; quiet 0.001-amplitude signal still reaches ASR).

Run from `web/`:

| Command | Result |
|---|---|
| `npm ci` | Clean install from lockfile succeeded (exit 0, 0 vulnerabilities). |
| `npm run typecheck` | Passed with no output (strict TypeScript, `tsc --noEmit`). |
| `npm run lint` | Passed (`eslint .`, no findings). |
| `npm test` | **5 test files passed, 46 tests passed** (5.37 s before clean reinstall; 7.60 s after `npm ci`). |
| `npm run build` | Success after `npm ci`: 33 modules transformed in 412 ms. `dist/index.html` 0.97 kB (gzip 0.51 kB); `dist/assets/index-C4hU86Ij.css` 12.88 kB (gzip 3.55 kB); `dist/assets/index-NfiWBQxB.js` 254.32 kB (gzip 79.37 kB); manifest, service worker and icons copied to `dist/`. Same asset hashes as the build used for the browser smoke tests. After the smoke runs, the unreachable-backend hint copy was corrected to name the venv interpreter; a final rebuild produced `dist/assets/index-hqfhgI4h.js` 254.51 kB (gzip 79.45 kB) with identical CSS, and typecheck, lint and all 46 tests still pass. |

Frontend test distribution: `App.test.tsx` 15, `wav.test.ts` 10, `client.test.ts` 10, `errors.test.ts` 7,
`phrasebook.test.ts` 4. `App.test.tsx` covers health checking, runtime-unavailable and not-installed
states, local recording upload + card, conversion-unavailable wording, mic denial/retry, insecure-context
guidance, too-short clip, upload failure hint + "Open Demo mode" + health refresh, unmount capture cancel,
12 s auto-stop, Demo mode offline with zero uploads, mode-switch cancellation + health re-check,
newest-first history labelling + clear, and clipboard copy. `phrasebook.test.ts` reads
`backend/linguatw/services/demo.py` from disk and fails if phrases drift from the frontend.

## 3. Model setup and real local inference

### 3.1 Setup command

```powershell
.\.venv\Scripts\python.exe -m linguatw.setup_models   # exit=0
```

- Printed cache directory `C:\Users\Boobalakrishnan\.cache\linguatw\models` and downloaded allowed files for
  both pinned revisions from huggingface.co. Final verification printed `[ok]` for ASR and translation.
- Cache inspection: 23 files, 1,284,953,625 bytes (1.197 GiB). `openai/whisper-small` snapshot
  `973afd24…`: `model.safetensors` 966,995,080 bytes plus config/tokenizer/preprocessor/normalizer files.
  `agentlans/zhtw-en` snapshot `b7e27028…`: `model.safetensors` 309,965,092 bytes, `source.spm` 804,677,
  `target.spm` 806,530, `vocab.json` 1,747,906 and configs (no extra generation files).

### 3.2 Live backend (`python app.py`, port 8000)

- `GET /health` after setup: `status=ok`, `models_ready=true`, `setup_required=false`,
  `download_allowed=false`, both models `installed=true`, `dependencies_available=true`, `state=ready`,
  ASR `loaded=false` before first request, `device={requested:auto, resolved:cpu}`.
- `POST /translate` body `{"text":"請問，捷運站怎麼走？"}`:
  - First request after startup: 5,252 ms wall (`timing_ms.total` 5,187) including model load; output
    `"Question, how does the MRT station go?"` from `agentlans/zhtw-en`. (Awkward/literal English — a
    quality example, not a success claim for translation quality.)
  - Second request: 326 ms wall (`timing_ms.total` 274), same output.
  - After requests: both models `loaded=true`, health still `ok`.
- `POST /audio` with a real 3.36 s Taiwan Mandarin clip converted to 16 kHz mono 16-bit PCM WAV
  (`sample-1.wav` from the evaluation set below), after a backend restart:
  - `HTTP 200` in 5.919 s wall including first-request model loading.
  - `transcript_zh_tw`: `整理裡面的聲音與字幕`; `translation_en`: `Organize the sounds and subtitles inside`;
    `traditional_conversion`: `opencc-s2twp`; `timing_ms`: decode 3, asr 1628, translation 206, total 5886;
    `audio_duration_ms`: 3360; models reported as expected.

### 3.3 Digital silence gate

During smoke checks a 1.0 s digitally silent WAV was submitted and Whisper produced hallucinated text.
A peak-amplitude gate (`< 1e-4`, about −80 dBFS) was added before ASR; tests assert ASR is not called for
digital silence and that quiet audible signals still reach ASR. Re-submitting the same 1.0 s silent WAV
then returned `HTTP 422` with
`{"error":{"code":"no_speech","message":"No speech was detected in that recording. Try again and speak clearly into the microphone.","retryable":true}}`.
This gate 1) is not a speech detector and 2) does not stop hallucinations on tones or other non-speech
sound (observed with the fake microphone device; see §5).

### 3.4 HTTP error smoke

| Request | Observed |
|---|---|
| `POST /audio` with `type=text/plain` | `415 unsupported_media_type` JSON envelope |
| `POST /audio` with 1.0 s digital silence (`audio/wav`) | `422 no_speech` (after gate) |
| `POST /translate` body `{"text":"   "}` | `422 invalid_request`, message `"Invalid text: Value error, text must contain at least one non-whitespace character"` (submitted value not echoed) |
| `GET /docs` | `404 not_found` JSON envelope (interactive docs disabled) |
| `GET /health` | `200` with the documented schema |
| `POST /demo` (no body) and `POST /demo` `{"index":2}` | `200`, index 0 and index 2 phrase with `mode:"demo"`, `demo:true`, `total_phrases:8`, honest note (UTF-8 body; console display of CJK in PowerShell was mojibake only) |
| `GET /openapi.json` | `200`, title "LinguaTW Local API", version 0.1.0, paths `/health`, `/demo`, `/translate`, `/audio` |
| `OPTIONS /audio` with `Origin: http://localhost:4173` | `200`, `access-control-allow-origin: http://localhost:4173`, methods `GET, POST, OPTIONS`, headers include `Content-Type` |

## 4. ASR smoke evaluation (20 clips)

**Dataset and license.** `adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample` (Hugging Face dataset,
CC0-1.0), `test/test-000000.tar` (35,594,240 bytes, 3,801 entries). The dataset card says it is derived
from Mozilla Common Voice 22.0 `zh-TW`; treat the card as the source of that claim. The tar was downloaded
to a temporary workspace directory, not into the repository.

**Method.** A throwaway script outside the repository (`quick_asr_eval.py` in the temp workspace; not
committed) read the first 20 `test-XXXXXXXXX.mp3` + `.txt` pairs, decoded MP3 with `soundfile` (48 kHz),
downmixed/averaged to mono, linearly resampled to 16 kHz, encoded 16-bit PCM WAV, and POSTed each clip
sequentially to the running local backend `/audio`. Normalisation before scoring removed whitespace and
punctuation (`，。、？！：；「」『』（）…—·,.!?;:'"-`); CER = Levenshtein edit distance on characters ÷
reference character count; "exact" means normalised strings are identical. Per-clip `asr`/`translation`/
`total` timings come from the backend response (CPU, warm models, no HTTP overhead).

**Result:**

```json
{"clips":20,"exact_matches":9,"exact_rate":0.45,"mean_cer":0.131,"corpus_cer":0.128,
 "total_reference_chars":148,"mean_asr_ms":1588,"mean_total_ms":1797}
```

Mean translation time was 209 ms; clip durations ranged 1.82–4.61 s. Warm ASR ranged 1,447–2,139 ms.

| Sample | Reference | Hypothesis | CER | Model English |
|---|---|---|---|---|
| 000000000 | 遲遲未定的原因 | 持持未定的原因 | 0.286 | The reasons for holding open |
| 000000001 | 整理裡面的聲音與字幕 | 整理裡面的聲音與字幕 | 0.0 | Organize the sounds and subtitles inside |
| 000000002 | 納入經常性的辦理事項 | 那入進長新的辦理事項 | 0.4 | The new director of the board of directors will be promoted. |
| 000000003 | 蠻值得觀摩看看 | 蠻值得觀摩看看 | 0.0 | It is quite worth observing. |
| 000000004 | 青年職涯發展中心 | 青年直衍發展中心 | 0.25 | Youth Dynasty Development Center |
| 000000005 | 爭取必要的資源 | 爭取必要的資源 | 0.0 | Fight for the necessary resources |
| 000000006 | 贊成代表比例的產生 | 贊成代表比例的產生 | 0.0 | The generation of pro-success proportions |
| 000000007 | 把生態圈的精神 | 把生態圈的精神 | 0.0 | The spirit of the ecosystem |
| 000000008 | 廣十地下停車場 | 廣石地下停車場 | 0.143 | Guangshi Underground Parking Lot |
| 000000009 | 讓事情能溝通到圓滿 | 讓事情能溝通到人們 | 0.222 | Allow things to be communicated to people. |
| 000000010 | 極度瞧不起他 | 極度瞧不起哈 | 0.167 | He looked down on him very much. |
| 000000011 | 店員在櫃台滑半天 | 店員在櫃臺滑半天 | 0.125 | The clerk slid on the counter for half a day. |
| 000000012 | 基隆出發兩天一夜 | 基隆出發兩瓶一頁 | 0.25 | Keelung set out for two bottles of one page. |
| 000000013 | 她會告訴你 | 他會告訴你 | 0.2 | He will tell you. |
| 000000015 | 加強都市更新 | 加強都市更新 | 0.0 | Strengthening urban renewal |
| 000000016 | 完備相關程序 | 完美相關程式 | 0.333 | Perfect related programs |
| 000000017 | 可以找爸爸商量 | 可以找爸爸商量 | 0.0 | You can discuss it with your father. |
| 000000018 | 並授權給搜尋引擎使用 | 並授權給搜尋引擎使用 | 0.0 | And authorized for use by search engines |
| 000000019 | 沒有表演的尾牙 | 沒有表演的尾牙 | 0.0 | A year-end party without performances |
| 000000020 | 有朝一日 | 有招一日 | 0.25 | There is a trick for one day. |

(Clip 000000014 was not among the tar's first 20 `.mp3`/`.txt` pairs selected by sorted base name; the
evaluation ran on the 20 pairs that were present, listed above.)

**Interpretation and limits.**

- This is a **convenience smoke check**, not a representative benchmark: 20 short read-speech clips from
  one public sample, single run, greedy defaults, no confidence intervals, punctuation stripped, and no
  human verification of references beyond the dataset labels.
- ASR errors cluster around homophones and names/numbers (`遲遲`→`持持`, `廣十`→`廣石`, `兩天一夜`→`兩瓶一頁`,
  `她`→`他`, `完備`→`完美`), which then derails translation. OpenCC correctly produced Traditional forms
  (e.g. `櫃臺`).
- Translation errors also occur independently of ASR (`把生態圈的精神` → "The spirit of the ecosystem" is
  acceptable, but `基隆出發兩天一夜` → "…two bottles of one page." and `有朝一日` → "There is a trick for one
  day." are wrong). The model is a small MarianMT fine-tune with no published quality metrics in its card
  beyond `eval_loss` 0.9878, which is not a translation-quality metric. No BLEU/chrF/COMET/human scores are
  claimed.
- Two unit-level translation checks also showed literal output (`請問，捷運站怎麼走？` → "Question, how does
  the MRT station go?"), while `/demo` contains hand-written example translations and is unrelated.

## 5. Browser smoke tests (headless Chrome 159, raw CDP)

Production build served by `vite preview --host 127.0.0.1 --port 4173`; backend at
`http://127.0.0.1:8000`. Chrome launched with
`--headless=new --remote-debugging-port=9333 --use-fake-ui-for-media-stream --use-fake-device-for-media-stream`
and a mobile viewport (390×844, DPR 2, touch emulation). Screenshots were captured and visually reviewed at
mobile width: layout single-column, no horizontal overflow, Chinese glyphs render, controls are 44 px
high, "Local backend"/"Demo (offline)" modes and privacy card are visible.

**Network capture (default fake microphone device):**

```text
GET http://localhost:4173/
GET http://localhost:4173/assets/index-NfiWBQxB.js
GET http://localhost:4173/assets/index-C4hU86Ij.css
GET http://localhost:4173/manifest.webmanifest
GET http://localhost:4173/icons/icon-192.png
GET http://127.0.0.1:8000/health
POST http://127.0.0.1:8000/audio
```

No other hosts; no console errors or exceptions. Switching to Demo (offline) and adding two phrases
produced **0** additional requests. Demo cards showed `Demo · canned phrase` and
`Fixed demo phrase · not produced by a model`; the newest-first order was visible (demo cards above the
earlier local card).

**Local recording flow.** `Start recording` enabled when health reported ready; timer showed
`1.5s / 12s`; stop uploaded the WAV and the UI rendered a `Local model` card with Chinese transcript,
English translation, duration and inference ms, and the OpenCC note. Verified across four runs:

| Fake microphone source | Captured clip | Result shown in UI | Observation |
|---|---|---|---|
| Default Chrome fake device (tone) | 941 ms / 1,171 ms | `字幕by索蘭婭` → "Subtitles by Solana"; another run `字幕製作人Zither Harp` → "Subtitle producer Zither Harp" | Whisper hallucinates on non-speech tone; UI renders it as a Local model result because the backend cannot distinguish non-speech from speech here. |
| `--use-file-for-fake-audio-capture=sample-1.wav` (real 3.36 s clip), ~3.5 s recording | 2,960 ms | `音音的聲音與字幕` → "Sound and subtitles of the sound" | Capture window cut the clip start/loop; showed mechanical E2E works with real speech audio but clip timing matters. |
| Same file, ~4.3 s recording | 4,101 ms | `掌聲` → "applause" | Loop/boundary produced a hallucination. |

All four runs produced `POST /audio` HTTP 200 with `mode:"local"`, real model IDs, and real status.
**Copy button:** clicking "Copy Chinese" in headless Chrome showed `Copy failed` and the card label
updated accordingly; the clipboard write was rejected/unavailable in the headless context. The success
path is covered by a unit test with a mocked clipboard, but copying in a real focused desktop browser was
not verified.

**Offline app shell and Demo mode.** Fresh profile, online load to register the worker, then CDP
`Network.emulateNetworkConditions {offline:true}` and navigation to `http://localhost:4173/`:

- Service worker active and controlling; cache `linguatw-shell-v2` contained `/`, `/index.html`,
  `/manifest.webmanifest`, five icons, and both hashed CSS/JS assets.
- Offline reload rendered the full app shell; status pill `Local · backend offline`; connection panel
  "Unreachable — Could not reach the local backend at http://127.0.0.1:8000"; `Start recording`
  disabled.
- Switching to "Demo (offline)" and clicking "Add demo phrase" rendered a `Demo · canned phrase` card
  while still offline; status pill `Demo mode`. Exactly one request failed while offline
  (`net::ERR_INTERNET_DISCONNECTED`, the expected `/health` call to the backend); shell assets came from
  cache.

## 6. Offline and privacy evidence

1. **Offline serving locks (automated + live).** `Settings.apply_offline_environment()` sets `HF_HOME`,
   `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`; unit tests assert the flags and
   their opt-in exception; live `/health` reported `download_allowed: false`.
2. **Dead-proxy serving simulation.** A second backend was launched on port 8001 with
   `HTTP_PROXY=HTTPS_PROXY=ALL_PROXY=http://127.0.0.1:9` and `NO_PROXY=127.0.0.1,localhost`, using the same
   offline cache. Results: `/health` `ok` / `models_ready=true` / `download_allowed=false`; `POST /audio`
   with the real 3.36 s clip returned **HTTP 200 in 7.85 s** (cold model load), translation
   "Organize the sounds and subtitles inside", `total_ms=7790`, `traditional_conversion=opencc-s2twp`;
   health afterward showed both engines `loaded=true`. The test server was stopped. This shows inference
   and model loading needed no outbound HTTP; it is not an OS-level firewall test.
3. **No external requests from the UI.** CDP capture above lists only local shell assets and the configured
   loopback API. No analytics, fonts, icons or telemetry hosts. Demo mode adds zero requests.
4. **No content logging.** Inspected backend stdout/stderr after translate/audio requests: only uvicorn
   access lines (method, path, status), Hugging Face load-progress bars, and Transformers warnings. No
   audio bytes, transcripts, translations or request bodies appear. Automated tests also assert failure
   logs do not contain the transcript and validation errors do not echo input.
5. **Data retention.** Audio lives only in memory in browser/server; conversation history is React state
   only (newest first, cleared on Clear/reload). No `localStorage`/cookies/indexedDB persistence exists in
   the app (the service worker cache stores only static shell assets).
6. **Source review.** No `fetch`/XHR target other than the configured API client; service worker ignores
   cross-origin requests; FastAPI docs pages disabled to avoid CDN assets; no third-party scripts in
   `index.html`; `package.json` runtime dependencies are only `react` and `react-dom`.

## 7. What was NOT verified

- Human Taiwan Mandarin speech through a physical microphone on desktop or Android, including accent,
  noise, fast speech, code-switching, names and numbers.
- Any physical Android device/browser: microphone permission UX, `adb reverse`/LAN/TLS setup, responsive
  layout on real screens, PWA install/standalone mode, offline shell on mobile, performance/battery.
- Android standalone packaging (none exists), on-device inference, airplane-mode operation on a phone.
- Network-level denial test (firewall/airplane mode on the OS) for the backend; only application offline
  locks, CDP capture and dead-proxy simulation.
- Memory/RAM usage, GPU/CUDA execution, concurrency/load behavior, long-session stability, thermal/battery
  behavior.
- Translation quality metrics and human adequacy ratings; large-scale ASR CER/WER.
- Clipboard copy success in a real desktop browser; only the headless failure path and unit-tested success
  path were observed.
- Legal review of model licenses/data provenance. Licenses recorded: Whisper Apache-2.0, `agentlans/zhtw-en`
  CC-BY-4.0 (attribution required), eval dataset CC0-1.0; MIT covers only original project code/docs.

## 8. Release gates and next evaluation steps

**Current decision: developer preview / MVP prototype only.** Automated checks, local inference and
desktop browser smoke evidence pass, but the project does not meet production Android/offline-device
gates. Recommended order of next work:

1. **Build a committed, reproducible evaluation harness** with a lawful, representative Taiwan Mandarin
   set (speaker/accent/noise diversity), reporting ASR CER/WER by category and translation metrics
   (e.g. chrF/COMET) plus human adequacy/fluency review; document dataset fields/licenses before use.
   *Update 2026-12-31: the protocol and offline runner are implemented (§10,
   [`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md)); a consented/representative dataset run is still
   pending.*
2. **Human end-to-end acceptance run** on desktop browsers with real zh-TW speech, quiet/noisy rooms, and
   focused clipboard copy; keep non-speech hallucination risks visible in UI copy.
3. **Phone browser smoke via `adb reverse` or local HTTPS** on one Android device per target browser,
   verifying mic permission states, CORS, errors and layout; then decide Capacitor vs WASM/on-device
   runtime using measurements.
4. **Measure and reduce latency/RAM** (peak RSS, cold/warm timings, optional GPU, thread settings), and
   evaluate VAD/anti-hallucination post-processing.
5. Only after 1–4: expand the first-release checklist, finalize release notes and tag.

## 9. Live (beta) verification addendum — 2026-12-21

Live translation is implemented behind the build-time flag `VITE_LINGUATW_LIVE_MODE` (default off).
Decision record and exact VAD/queue/backend rules: [`adr/0006-live-translation-client-vad.md`](adr/0006-live-translation-client-vad.md).
No claim below treats mocked Web Audio or derived latency as a real-microphone session.

### 9.1 Automated checks executed

From `backend/` with `.venv` (unchanged by frontend work):

```text
.\.venv\Scripts\python.exe -m pytest -o addopts="" -q   -> 101 passed in 4.07s
.\.venv\Scripts\ruff.exe check .                        -> All checks passed!
```

From `web/`:

| Command | Result |
|---|---|
| `npm run typecheck` | Clean (`tsc --noEmit`). |
| `npm run lint` | Clean (`eslint .`). |
| `npm test` | **9 files / 128 tests passed** (16.44 s on the final run after copy updates). |
| `npm run build` | Production build succeeded (default flag off): 39 modules, `dist/assets/index-DL1odeqU.js` 292.70 kB (gzip 88.96 kB), `dist/assets/index-CNcgq_tJ.css` 15.49 kB (gzip 3.99 kB), built in 283 ms. |

Frontend test distribution (128 total): `App.live.test.tsx` 20, `App.test.tsx` 15 (baseline),
`live.test.ts` 18 (mocked AudioContext/AudioWorkletNode/`getUserMedia`), `vad.test.ts` 20,
`segment-queue.test.ts` 19, `client.test.ts` 13, `errors.test.ts` 9, `wav.test.ts` 10,
`phrasebook.test.ts` 4.

Coverage added for Live (beta):
- **Backend contract:** paired `client_segment_id`/`sequence` accepted and echoed, omitted fields remain
  `null`, partial pair / bad charset / out-of-range sequence → `422 invalid_request`, `no_speech` remains
  distinct from validation `422`, ASR lock timeout → `503 backend_busy`, pre-inference disconnect →
  `499 client_disconnected`, no ID/content logging.
- **VAD/capture:** synthetic silence/speech/silence, pre-roll, minimum 400 ms active speech rejecting
  short blips, trailing silence trimmed to 200 ms, soft cap at 6 s with 250 ms pause, 8 s hard cut with
  carryover, asymmetric noise floor and immediate-speech protection, Stop flush vs. discard, synchronous
  mic/node release, cancel/ended/unmount safety, 48 kHz → 16 kHz WAV encoding, mocked error mapping.
- **Queue:** sequential order, depth 4 overflow and depth 2 warning, one retry on network/502/503/504
  incl. `backend_busy`, no timeout retry, `no_speech` skipped without consuming the 60 cap, other 422
  fatal, client dedupe/echo mismatch handling, cancel/drain/limit behavior.
- **App/UI:** flag off by default + Single clip default, start → ordered numbered cards, numbering across
  skipped `no_speech`, cold-start notice, Stop flush/drain, Cancel abort, queue overflow, backend loss,
  validation 422 fatal, visibility-hidden banner, mic end, mode/sub-mode switch, unmount, 60-segment and
  10-minute limits, Demo mode zero `/audio` requests, `aria-live` announcements.

### 9.2 Phase 0 latency gate — status and derived analysis

**Not freshly measured, not signed off.** On 2026-12-21 the local model runtime could not be re-executed in
this host session: `import torch` failed with
`ImportError: DLL load failed while importing _C: An Application Control policy has blocked this file.`
and `/health` reported `runtime_unavailable` (inference endpoints would return 503). Therefore no new
real-model live session, VAD/encode timing, cold-start timing, AGC comparison, or room-noise false-trigger
run was performed.

**Derived analysis (clearly labelled as derived, not a fresh measurement).** From the prior real-model
20-clip run stored in `eval-20.json` (2026-12-20, same host, CPU):

| Metric | min | median (nearest-rank) | p95 (nearest-rank) | max | mean |
|---|---|---|---|---|---|
| Clip duration (s) | 1.82 | 3.10 | 4.37 | 4.61 | 3.00 |
| `timing_ms.total` (warm backend) | 1591 | 1731 | 1993 | 2336 | 1797 |
| `timing_ms.asr` | 1447 | 1561 | 1701 | 2139 | 1588 |
| `timing_ms.translation` | 129 | 197 | 287 | 362 | 209 |

All 20 clips are under 4.61 s, so the normal 500 ms end-silence wait applies (the 6 s soft-cap 250 ms
window is not reached). Adding that wait to warm `timing_ms.total` yields derived end-of-speech→backend
values of p95 ≈ 2.49 s and max ≈ 2.84 s. That would leave ~1.5 s at p95 under the 4.0 s gate for capture,
resampling/WAV encode, HTTP transfer and rendering — but it is an **estimate** from short read-speech
clips and does not include measured VAD/encode/render time or real 3–6 s conversational utterances. It
supports proceeding with the beta code but does **not** satisfy the gate by itself.

### 9.3 Docker Linux-container real-model smoke (2026-12-21)

The Windows `import torch` block is bypassed by running the pinned CPU runtime in a Linux container
(Docker Desktop 4.103.0, Engine 29.10.2, `linux/amd64`; image built from `python:3.12-slim` with
`torch==2.16.0+cpu`, `transformers==5.27.1`, `sentencepiece==0.2.3`, `opencc==1.4.2`). The host Hugging
Face cache was imported once into the Docker named volume `linguatw-models`; compose mounts it read-only
at `/models` and publishes `127.0.0.1:8000`.

- **Readiness:** `/health` returned `models_ready: true`; both models reported `installed: true`,
  `dependencies_available: true`, `state: "ready"`, `download_allowed: false`.
- **Real `/audio` call:** HTTP 200 for an English SAPI TTS smoke clip (16 kHz mono WAV, 5,045 ms). No
  Mandarin TTS voice is installed on the host, so this smoke clip is **English**, not zh-TW. Transcript
  `Hello, this is a smoke test of the local translation back-end.`; translation
  `Hello, this is a smoke test of the local transfer back-end.` (literal; a model error on "back-end").
- **Warm CPU timings (named volume):** 6 consecutive calls after warm-up took ~2.3–3.5 s HTTP total;
  response `timing_ms` ASR ~2.0–2.3 s, translation ~0.3–0.5 s, decode ~3–4 ms. The first 1–2 calls after
  container start took 5.9–12.1 s (model load and page-cache warm-up).
- **Storage location matters:** bind-mounting the Windows model cache directly into the container (9p
  filesystem) gave warm totals of ~13–14 s (ASR ~9.8 s, translation ~4.5 s) for the same clip, because
  `safetensors` memory-maps weights over 9p. CPU throughput itself matched the host (~190 vs ~174 GFLOPS
  in a 2048×2048 matmul). Using the named volume gave a ~5x speedup, so compose uses a volume.
- **Tests in the container:** `pytest` 101 passed and `ruff check .` clean inside the image.

This confirms the real pinned ASR and translation models load and serve locally on CPU without network
access. It does **not** replace the Phase 0 gate: Mandarin speech through a real microphone, browser
`AudioWorklet`/VAD/encode timings, AGC/room-noise checks, the 10-minute soak, and physical Android
testing remain pending.

### 9.4 Pending manual gate and remaining live checks

- Real desktop microphone session (secure context, permission, 3–6 s Mandarin utterances): confirm
  end-of-speech → card p95 ≤ 4.0 s, no clipped starts/ends, no microphone leak after Stop/Cancel/tab
  hide/mode switch.
- Compare `autoGainControl: false` vs. `true` and observe VAD false triggers and `no_speech` skip rate in
  fan/TV/typing room noise; watch for Whisper hallucinations on near-silence/short clips.
- Real 10-minute memory/stability soak with repeated utterances; accelerated limit tests already pass.
- Physical Android browser via `adb reverse`/HTTPS (responsive web only, no background recording, no APK).
- Keep `VITE_LINGUATW_LIVE_MODE` off in default builds until the gate and manual speech test pass.

## 10. Selectable ASR / TinyASR addendum — 2026-12-31

Phases 0–6 of the selectable-ASR work are implemented (see
[`docs/TINYASR_INTEGRATION_PLAN.md`](TINYASR_INTEGRATION_PLAN.md) and
[`docs/adr/0007-selectable-asr-engines.md`](adr/0007-selectable-asr-engines.md)). This addendum records the
Phase 6 tooling result and its limits; the 2026-12-20 and 2026-12-21 sections above are unchanged history.

### 10.1 Phase 6 evaluation protocol and runner (2026-12-31)

- **Protocol:** [`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md) (protocol version `1.0`) defines the
  consent/privacy rules, manifest format, required Taiwan Mandarin coverage axes (domain, accent, speed,
  noise, distance, speech/silence, code-switching, terms, length), CER/WER tokenisation conventions, chrF
  for downstream translation from actual ASR output, latency/RTF and cold-first-request definitions, peak
  RSS sampling, storage-size honesty, stability/crash metrics, and provisional release gates. No engine gets
  a "recommended" badge until those gates pass on a release-gate dataset.
- **Runner:** `backend/linguatw/evaluate.py` (`python -m linguatw.evaluate`) uses only the Python standard
  library and locally supplied clips. It validates the manifest and WAVs (including the product's
  0.25–30 s / 10 MB / 16-bit PCM / mono-or-stereo / 8–96 kHz limits) before any backend call; requires
  `/health` translation readiness and `GET /models/asr`; evaluates all ready engines by default (explicit
  unready engines fail with the setup command unless `--skip-unready`); sends explicit `asr_model` on every
  `POST /audio`; never downloads, installs, loads models through discovery, switches engines, calls
  `/translate`, or retains audio. Reports are aggregate by default (no transcripts, translations, audio
  paths, or raw error text); `--include-items` adds only item IDs and numeric scores. The report always
  sets `"recommendation": "none"`. Metrics live in `backend/linguatw/evaluation_metrics.py`, Markdown
  rendering in `backend/linguatw/evaluation_report.py`.
- **Automated checks executed (2026-12-31, from `backend/`):**

```text
.\.venv\Scripts\python.exe -m pytest -o addopts= -q   -> 241 passed in 13.66s
.\.venv\Scripts\ruff.exe check .                       -> All checks passed!
```

  The 84 new deterministic, model-free tests cover metrics/tokenisation/chrF/percentiles, manifest and WAV
  validation, multipart encoding, transport/error mapping, engine selection/no-auto-install, accuracy and
  condition aggregation including silence clips, latency/cold/subsequent summaries, failure/timeout/abort
  handling, engine-echo mismatch, progress-RSS sampling, Markdown rendering and CLI exit codes. Frontend
  tests (147 passed / 12 files) and frontend build were not changed in Phase 6.

### 10.2 What is NOT measured yet

- **No consented Taiwan Mandarin dataset has been run through the Phase 6 protocol.** The earlier 20-clip
  Whisper smoke (§4) and the 10-clip TinyASR Linux-container smoke (TinyASR plan) are preliminary smoke
  checks from small public samples; they do **not** measure native-speaker accent variety, directions/
  shopping/food/local-place-name coverage, street/restaurant/far-field noise, code-switching, long clips
  within product limits, peak memory, cold load, or downstream translation quality under this protocol and
  are **not** Phase 6 results.
- No engine is "recommended"; TinyASR remains optional and user-selected, Whisper remains the default.
- Host-native Windows TinyASR loading remains blocked by the local Application Control policy
  (`WinError 4551`); a real TinyASR evaluation run needs that policy-permitting host or the documented Linux
  container setup.
- The next evaluation step is for the user to supply a consented or properly licensed local Taiwan Mandarin
  dataset with a manifest following the protocol (or approve acquiring one), then run the runner against
  both engines on the same host and append the reports and gate assessment here.
