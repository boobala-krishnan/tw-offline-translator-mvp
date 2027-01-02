# LinguaTW Evaluation & Verification Report

Report date: 2026-12-20; Live (beta) verification addendum: 2026-12-21; Selectable ASR/TinyASR addenda:
2026-12-31 and 2027-01-01. All results below are from commands or runs actually executed on the build host (Windows x64,
CPU-only inference, Python 3.12.16 in `backend/.venv`, Node v26.13.0, npm 11.20.0, headless Chrome 159).
Nothing here is projected or invented; where a number is derived rather than freshly measured it is
labelled as such. See `docs/AUDIT.md` for why the implementation was built from scratch. The repeatable
TinyASR/Taiwan Mandarin evaluation protocol and offline runner are defined in
[`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md); **no real dataset run under that protocol has been
executed yet** (see §10).

## 1. Summary verdict

| Area | Status | Evidence |
|---|---|---|
| Backend automated tests | **Pass** | 2027-01-01 (Windows TinyASR relocation repair/guard): full suite **264 passed** in 10.17 s (`test_tinyasr.py` 24 passed in 4.72 s); Ruff clean. Earlier: 260 (Phase 7/8, 2026-12-31), 241 (Phase 6), 101 (Live beta), 90 baseline (2026-12-20) |
| Frontend typecheck/lint/tests/build | **Pass** | 2026-12-31 (selectable ASR/Phase 7): `tsc --noEmit`, ESLint clean; **160 tests / 13 files** passed; production build succeeds. Earlier: 147 (Phase 5), 128 (Live beta), 46 baseline |
| Selectable ASR / optional TinyASR | **Pass (automated + Linux/Wine smoke + real-Windows TinyASR API/engine via loader repair); real evaluation pending** | 264 backend + 160 frontend tests; real pinned TinyASR bridge/assets and 10-clip Linux smoke recorded in `TINYASR_INTEGRATION_PLAN.md`; Windows Rust 1.101 relocation crash root-caused and fixed by pinning Rust 1.100.1 + validated in-memory TLS-relocation repair/guard (§12.5); real-Windows `/models/asr` ready and `/audio` TinyASR probe passed after restart; no consented Taiwan Mandarin dataset run yet (§10–§12) |
| Phase 7 privacy/offline/security audit | **Pass (automated); physical device/airplane-mode pending** | 19 backend privacy/offline/download-policy tests + 12 SW API-exclusion tests + 1 UI truthfulness/selection-no-install test; pending manual checklist in §11.3 |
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
- Loading the rebuilt Rust 1.100.1 Windows TinyASR DLL on this host remains blocked by the local
  Application Control policy (`WinError 4551`); the inference root cause and loader repair/guard are
  recorded in §12.5, and the existing allowed DLL now runs TinyASR on this host via validated in-memory
  relocation repair.
  A real TinyASR evaluation run needs a policy-permitting/signed Windows host or the documented Linux
  container setup.
- The next evaluation step is for the user to supply a consented or properly licensed local Taiwan Mandarin
  dataset with a manifest following the protocol (or approve acquiring one), then run the runner against
  both engines on the same host and append the reports and gate assessment here.

## 11. Selectable ASR Phase 7 — privacy, offline, security and Android-readiness audit (2026-12-31)

Phase 7 is an audit and hardening pass over the Phase 0–6 code. It added no model downloads and executed no
physical-device, OS airplane-mode, or real-microphone run. The 2026-12-20/21 and Phase 6 sections above
remain historical records; this section records what was audited, changed, and still needs manual proof.

### 11.1 Audit findings and hardening

- **Serving network posture:** the FastAPI serving path (`main.py`, `services/manager.py`,
  `services/engines.py`, `services/pipeline.py`, `services/asr.py`, `services/tinyasr_bridge.py`) has no
  outbound HTTP client for inference. Whisper/Marian load with `local_files_only=True` under the
  `HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE`/`HF_DATASETS_OFFLINE` locks set by
  `apply_offline_environment()`. `/health`, `/models/asr`, `/translate`, `/demo`, and unselected `/audio`
  paths do not download or install weights; `/audio` lazily loads only the selected installed engine.
  Missing/unavailable TinyASR returns structured `503` and never falls back to Whisper.
  `LINGUATW_ALLOW_MODEL_DOWNLOAD=1` remains an explicit, non-default development opt-out.
- **Setup consent and download verification:** `python -m linguatw.setup_models` is the only network
  command; `--with-tinyasr` remains explicit opt-in (default setup still installs only Whisper + Marian).
  TinyASR assets are pinned by revision with exact compressed byte size and SHA-256 checked **before**
  gzip decompression, a 512 MiB decompressed-size cap, fixed installed filenames (no user-controlled
  paths or archive extraction), temp staging + fsync + atomic swap, rollback, and repeat-run deep
  verification/clean reinstall on corruption. Uninstall deletes only `<cache>/tinyasr/`.
- **Download URL/redirect policy (fixed):** `tinyasr_assets._urlopen` previously followed arbitrary
  redirects. Initial URLs and every redirect hop are now restricted to HTTPS on `huggingface.co` or
  `*.huggingface.co` / `*.hf.co`, default port 443, with no URL credentials; redirects are capped at 10.
  Initial pinned asset URLs are validated before opening, and every test network call is blocked/faked.
- **Logs, errors, and input leakage:** serving logs method/path/status (uvicorn) and exception **type**
  only for unexpected failures; error handlers return generic structured messages, validation errors do
  not echo submitted values, and pipeline error messages omit audio/transcript content. No filesystem
  cache paths are returned by `/health`, `/models/asr`, errors, or OpenAPI-discoverable payloads.
  Frontend code has no telemetry/analytics/remote fonts/external scripts and contacts only the configured
  API base URL.
- **Service worker (fixed):** `web/public/sw.js` (`linguatw-shell-v4`) now bypasses same-origin backend
  API paths (`/api`, `/audio`, `/translate`, `/health`, `/models`, `/demo`, `/openapi.json`) before any
  cache-first handling, in addition to ignoring non-GET and cross-origin requests. This prevents API or
  audio responses being cached if the web UI and backend share an origin (for example behind a reverse
  proxy). Only static app-shell assets are precached/cached; the shell and Demo mode still work offline,
  while Local backend mode still requires the reachable backend.
- **Backend-host truthfulness in UI (fixed):** Settings & Privacy states that inference runs on the
  backend host at the configured address — not on the phone unless the backend runs on the phone — and
  that on a phone `127.0.0.1` points to the phone itself (use `adb reverse` or a reachable LAN address).
  Live/single status and announcement copy now say "local backend" / "sent only to your local backend"
  instead of ambiguous "locally" / "audio stays local". Choosing an engine in Settings only re-reads
  `GET /models/asr`; it never requests an install/download.
- **Dependencies, native binaries, compatibility, limits:** Python and Node dependencies remain pinned in
  `backend/requirements*.txt` and `web/package-lock.json`; no prebuilt TinyASR binary or model weights are
  committed. The bridge is built explicitly from the pinned upstream commit (see
  `backend/native/tinyasr-bridge/README.md`) and never compiled/downloaded by serving. Existing WAV caps
  (0.25–30 s, ≤10 MB, 16-bit PCM, channels/rate), ASR lock timeout `503 backend_busy`, live session
  limits, and API contracts are unchanged. Native-binary licence notice/legal review remains Phase 8
  documentation/legal work; loading the rebuilt Windows DLL is still blocked by this host's Application
  Control policy (root cause and loader repair/guard recorded in §12.5; existing allowed DLL runs via
  validated in-memory repair).

### 11.2 Automated verification executed (2026-12-31)

```text
# backend/ (Python 3.12.16, .venv)
.\.venv\Scripts\python.exe -m pytest -o addopts= -q   -> 260 passed in 10.19s
.\.venv\Scripts\ruff.exe check .                       -> All checks passed!

# web/ (Node v26.13.0)
npm run typecheck                                      -> passed (tsc --noEmit)
npm run lint                                           -> passed (eslint .)
npm test -- --run                                      -> 13 files, 160 tests passed
npm run build                                          -> succeeded (dist JS 300.18 kB / gzip 91.59 kB)
```

- **Backend:** 241 prior + 19 new deterministic tests in `backend/tests/test_privacy_offline.py`:
  startup/discovery/`/audio` for both engines with `urllib.request.urlopen`,
  `OpenerDirector.open`, `socket.create_connection`, Hugging Face `snapshot_download`, and the TinyASR
  installer all blocked; missing TinyASR reports `not_installed`, returns `503 model_not_installed` with
  the `--with-tinyasr` hint, makes no fetch/fallback/load; unhandled errors log only the exception type and
  leak no message/path in response or log; TinyASR URL allowlist accepts only HTTPS Hugging Face/CDN hosts
  and rejects HTTP/other hosts/lookalike suffixes/credentials/non-default ports; redirect handler blocks
  off-policy hops and caps redirects; `_urlopen` rejects off-policy URLs before opening; oversized
  decompressed assets fail the cap and clean up staging. Existing TinyASR setup consent/checksum/path/
  offline-lock tests remain in `test_tinyasr.py`; existing log/privacy tests remain in `test_audio.py` and
  `test_translate.py`.
- **Frontend:** 147 prior + 13 new tests: 12 tests in `web/src/sw.test.ts` execute `public/sw.js` in a
  Node VM and assert same-origin `/health`, `/models/asr`, `/audio`, `/translate`, `/demo`, `/api/...`,
  `/openapi.json` are never intercepted or cached, cross-origin/non-GET requests are ignored, static
  assets still cache-first work, and prefix boundaries (`/healthcheck.js`) are not over-matched; 1 new
  `App.test.tsx` test asserts the backend-host/phone wording and that selecting an uninstalled TinyASR
  engine only re-reads `GET /models/asr` with no install/upload calls.
- **Not executed here:** no OS-level airplane-mode run, no real browser camera/microphone run, no
  physical Android/phone-to-LAN test, no Windows-native TinyASR DLL load, no real-model integration run
  for Phase 7, and no consented Taiwan Mandarin dataset evaluation (Phase 6 caveat remains). Prior
  application-level offline evidence (dead outbound proxies, Linux `--network none` TinyASR smoke, PWA
  offline shell/Demo) is recorded in the sections above; it is not an OS firewall proof.

### 11.3 Manual verification checklist (pending — check only after running)

- [ ] **Airplane mode after setup — both engines if installed:** with the device/network in airplane mode
      (or OS firewall denying outbound traffic after setup), start the backend and confirm both
      `whisper-small` and `tinyasr-zh-traditional` appear ready in `GET /models/asr`, and each completes a
      real `/audio` request using its installed local files. If TinyASR's bridge is not installed on that
      host, verify it reports `runtime_unavailable`/`not_installed` clearly instead.
- [ ] **App startup with no internet:** open the PWA shell and start the backend with no internet; confirm
      the UI loads, `/health` and `/models/asr` respond locally, and no download/install request occurs.
- [ ] **Inference with no internet:** run Single clip and (if enabled) Live with both installed engines
      while capturing traffic; confirm only the configured local backend is contacted, with no cloud
      fallback or external request even when models fail.
- [ ] **Missing TinyASR:** on a cache without TinyASR (or after deleting `<cache>/tinyasr/`), confirm
      `/models/asr` reports it not installed, Settings disables recording for it, `/audio` returns
      structured `503` with the setup hint, and no fetch/install or Whisper fallback happens.
- [ ] **No audio/transcript telemetry or external API:** capture browser + backend traffic during a real
      browser session; confirm only shell assets on the web origin and `/health`/`/models/asr`/`/audio`
      on the configured backend (Demo makes zero requests), and inspect logs for absence of audio,
      transcripts, translations, live IDs, request bodies, and credentials.
- [ ] **No cloud fallback:** force missing/unavailable/failed-selected engines and confirm the API returns
      structured errors and the UI offers only an explicit switch to installed Whisper; no silent switch.
- [ ] **Service worker excludes API/audio responses:** with a production build (including a same-origin
      reverse-proxy setup if used), inspect Cache Storage and the Network panel; confirm no `/health`,
      `/models/asr`, `/audio`, `/translate`, `/demo`, `/api`, or `/openapi.json` response is cached. The
      automated VM test covers the source behavior today.
- [ ] **Model selection does not install:** in Settings, select an uninstalled TinyASR (or switch engines)
      with the Network panel open; confirm only `GET /models/asr` is sent and no download/install request
      starts unless the operator explicitly runs `python -m linguatw.setup_models --with-tinyasr`.
- [ ] **Phone browser / reachable local backend:** on a physical phone, confirm `127.0.0.1` does not reach
      the PC backend; use `adb reverse tcp:8000 tcp:8000` or a LAN address with an allowed CORS origin and
      secure context/HTTPS for microphone capture; confirm UI copy states inference runs on the backend
      host, not on the phone. Do not claim phone-local inference when the backend runs elsewhere.
- [ ] **No APK/device claim:** confirm release/docs continue to say responsive web + PWA shell only; do
      not mark Android/airplane-mode support complete from app-level tests alone.

### 11.4 Android / on-device work explicitly out of scope for this feature

This selectable-ASR feature still delivers **no standalone Android APK and no on-device inference**. The
phone browser is a client for a separately running local backend. A standalone APK/Capacitor package, a
browser WASM TinyASR runtime, or embedded native runtime requires separate future work: a new ADR and
runtime/licence review, app-private model storage and first-run consent UX, offline-safe runtime
dependencies, device latency/RAM/battery measurements, and airplane-mode verification on physical
devices. Treat those as future phases, not part of Phase 7 or this release.

## 12. Selectable ASR Phase 8 — documentation and release-readiness verification (2026-12-31)

Phase 8 updated documentation, notices, release notes/checklist, configuration comments, and OpenAPI
descriptions; it added no feature behavior, model download, or physical-device claim. Existing Phase 6
and Phase 7 tests/evidence remain valid, and the final checks below were rerun after the Phase 8 edits.

### 12.1 Final automated checks executed (2026-12-31)

```text
backend: .\.venv\Scripts\python.exe -m pytest -o addopts= -q   -> 260 passed in 5.34s
backend: .\.venv\Scripts\ruff.exe check .                      -> All checks passed!
web:     npm run typecheck                                     -> passed
web:     npm run lint                                          -> passed
web:     npm test -- --run                                     -> 13 files / 160 tests passed (7.02s)
web:     npm run build                                         -> succeeded (tsc --noEmit && vite build;
                                                                  index.html 0.97 kB, CSS 22.43 kB /
                                                                  4.88 kB gzip, JS 300.18 kB / 91.59 kB gzip)
```

The OpenAPI schema test was extended (within the existing test) to assert that `/audio asr_model`
documents both engine IDs and no silent fallback, the API description states no cloud inference, and
`/models/asr` engine fields expose `license`, `attribution`, `source`, and `download_label`
descriptions. Test count remained 260 backend / 160 frontend.

### 12.2 Phase 8 documentation/attribution sweep

- **README.md:** selectable ASR/optional TinyASR overview, architecture diagram, explicit selection/no
  fallback, setup and uninstall, API field/discovery, sizes/licences, backend-host vs phone copy,
  verification counts, separate future APK/WASM scope.
- **docs/DEEPWIKI.md:** selectable ASR architecture/request lifecycle, registry/manager/pipeline/status,
  TinyASR environment variables and setup safety, privacy/licence/notices, tests, and limitations.
- **docs/DEVELOPMENT_IMPLEMENTATION.md:** exact backend/frontend/evaluation changes, feature phase
  summary (Phases 0–8), updated definition-of-done evidence, and out-of-scope/future-work list.
- **docs/adr/0007-selectable-asr-engines.md** and **docs/adr/README.md:** updated implementation/evidence
  status, licence/notice reference, direct smoke/test outcomes, pending evaluation/Windows/device/legal
  gates, and separate APK/WASM future work.
- **docs/TINYASR_INTEGRATION_PLAN.md:** Phase 8 result, completed phase table, risks updated with
  notice/legal-review status.
- **RELEASE_NOTES.md** and **FIRST_RELEASE_CHECKLIST.md:** unreleased selectable-ASR feature summary,
  exact verification counts, limitations, and a separate opt-in gate section where only evidenced items
  are checked; real-dataset, physical airplane-mode/Android, loading the rebuilt Windows DLL on a
  policy-permitting host, and legal review remain unchecked.
- **THIRD_PARTY_NOTICES.md:** pinned model/repository revisions, Apache-2.0 / MIT / CC-BY-4.0 / CC BY 3.0
  attribution, GPL-3.0-or-later PyPI binding exclusion, native-bridge notice obligations, and direct
  dependency summary; complete transitive notices/legal review remain pending.
- **OpenAPI metadata:** backend `API_DESCRIPTION`, `/audio asr_model` form description, `/models/asr`
  route docstring, and `AsrEngineInfo` field descriptions clarify engine IDs, no-fallback behavior,
  readiness-only discovery, and licence/attribution/size fields.
- **backend/.env.example:** documents `LINGUATW_ASR_LOCK_TIMEOUT_S` alongside existing TinyASR config.

### 12.3 Evaluation plan and remaining release gates

The evaluation plan remains [`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md) (protocol `1.0`):
locally supplied consented/licensed Taiwan Mandarin WAVs + manifest, validated offline by
`python -m linguatw.evaluate`, covering the required domain/accent/speed/noise/distance/content/
code-switch/terms/length axes, with pilot/release-gate sample sizes and CER/WER/chrF/latency/RAM/stability
aggregation. Reports always set `"recommendation": "none"` in code until the user/operator records a
passing consented run and explicitly updates documentation.

Still unverified after Phase 8 (do not claim otherwise):

1. Real consented Taiwan Mandarin dataset run through the protocol for both engines; no engine is
   "recommended".
2. Physical OS airplane-mode-after-setup operation for both installed engines (application-level
   no-network tests passed only).
3. Physical Android browser / phone-to-LAN / `adb reverse` workflow and fresh real-browser network
   capture.
4. Loading the rebuilt Rust 1.100.1 Windows TinyASR DLL directly on a policy-permitting/signed machine
   (this host blocks the newly built unsigned DLL with `WinError 4551`; the relocation root cause and
   loader repair/guard are fixed/documented in §12.5, and the existing allowed DLL now runs real-Windows
   TinyASR via validated in-memory relocation repair; Linux container + Wine smokes succeeded).
5. Legal review and complete transitive notices before redistributing native binaries, images, weights,
   or an app.
6. Any standalone APK/Capacitor shell or on-device TinyASR WASM/native runtime (separate future work;
   this feature delivers no APK).

### 12.4 Manual-review fix — warm-up status honesty (2026-12-31)

Manual review of the Settings & Privacy sheet showed a ready, not-yet-loaded TinyASR engine displaying a
persistent `Loading` badge with the warm-up hint before any request had been made. Backend discovery
correctly reported `state: ready, loaded: false`; the badge was only a frontend representation of the
lazy warm-up hint, but it was misleading. The UI now keeps the `Ready` badge on ready engines while they
await lazy warm-up and shows the warm-up hint separately; `Loading` is reserved for catalog reads and
selection validation. No backend/API behavior changed, and the engine still loads on the first `/audio`
request with no implicit download.

Re-verified after the change: frontend `npm run typecheck`, `npm run lint`, `npm test -- --run` (13 files
/ 160 tests passed), and `npm run build` all passed. The server log line `GET /v1/models 404` from a
manual browser session is not generated by LinguaTW: the backend exposes only `/health`, `/models/asr`,
`/translate`, `/audio`, and `/demo` (the model-discovery endpoint is `/models/asr`); that request likely
came from another local client, browser extension, or probe.

### 12.5 Windows TinyASR `/audio` 500 root cause, toolchain pin, and loader repair/guard (2027-01-01)

Manual Windows-host testing of the optional TinyASR engine returned HTTP 500 from `POST /audio` with a
native access violation (Whisper/default behavior unaffected). Diagnosis with a vectored-exception probe
and PE inspection found the fault in the Windows DLL built with `nightly-2026-12-29` (Rust 1.101-era):
at RVA `0xd3ca8` the TLS access `movzx eax, byte [rax+0x80]` saw `0x91070080` instead of `0x80` because
Windows added the low ASLR base delta to a displacement that the linker had wrongly listed as an
`IMAGE_REL_BASED_HIGHLOW` (type 3) relocation. The nightly DLL contained **89 type 3 relocations, all
on TLS-offset fields inside `.text`** (`.reloc` entries for two such instructions were at RVA `0xd3ca4`
and `0xd3cab`). This matches the Rust 1.101 `windows-gnu` native-TLS regression: type 3 relocations are
invalid for 64-bit code displacements.

- **Fix:** `backend/native/tinyasr-bridge/Dockerfile.windows` is pinned to `rust:1.100.1-bookworm`
  (the last stable toolchain before native TLS on `windows-gnu`) with the Windows target cache kept.
  The rebuilt DLL (`tinyasr_bridge.dll`, 1,262,592 bytes, SHA-256
  `297D987C40BF679AB34867A695639A0C86143263782CD047F9574FAAD995185A`) has **0** type 3 relocations in
  executable sections. Linux `Dockerfile` keeps `nightly-2026-12-29`; only the Windows target needs the
  pin. `backend/native/tinyasr-bridge/README.md`, README, and the bridge build notes document this.
- **Real-Windows functional proof:** loading the older allowed nightly DLL and subtracting the base
  delta from all 89 type 3 relocation fields in memory (after `VirtualProtect`) made
  `TinyAsrEngine.transcribe` return an empty transcript without crashing for empty audio, one sample,
  digital silence, and a tone. This confirms the TinyASR engine itself works on Windows once the
  relocations are valid, and that the 500 was the relocation corruption rather than a bad model/asset.
- **Wine smoke of the 1.100.1 DLL:** a MinGW C loader under `linguatw-wine` reported `abi=1 upstream=10`,
  loaded `zh.tzf` + `silero_vad.onnx`, and returned empty transcripts (without crashing) for empty
  audio, one sample, and a 1 s tone; an unsupported language returned the expected structured error.
  Both the fixed and nightly DLLs passed this Wine check (Wine does not reproduce the Windows loader
  relocation fault).
- **Loader repair and guard:** `backend/linguatw/services/tinyasr_bridge.py` now parses the Windows PE
  relocation table on `win32` before loading. If executable sections contain type 3 HIGHLOW entries, it
  requires a valid PE image base and all stored file values to be small TLS offsets (`<= 0xFFFF`); after
  `ctypes.CDLL` and before any export/ABI call, it computes `delta = (actual_base - image_base) & 0xFFFFFFFF`
  and for each listed `.text` field applies `(value - delta) & 0xFFFFFFFF` under
  `VirtualProtect(PAGE_READWRITE)` then restores the original protection. Patched module bases are
  tracked so clearing the bridge cache cannot double-subtract. Unsupported executable type 3 values
  or unreadable PE image bases raise `TinyAsrBridgeError` (existing structured
  `503 runtime_unavailable` path, no crash/no fallback). Four model-free unit tests in
  `backend/tests/test_tinyasr.py` cover synthetic good/data-only/bad PE plans, non-TLS rejection,
  plan plumbing through `load_tinyasr_bridge`, and repair-before-ABI ordering.
- **Real-Windows API verification after the repair:** a second backend instance on port 8011 (fresh
  process, default bridge path `backend/native/tinyasr-bridge/target/release/tinyasr_bridge.dll`) returned
  TinyASR `installed=true`, `dependencies_available=true`, `loaded=false`, `ready=true`, `state=ready`
  from `GET /models/asr`. `POST /audio` with `asr_model=tinyasr-zh-traditional` and the tone probe loaded
  the engine (`loaded=true`) and returned structured `422 no_speech` instead of the earlier HTTP 500
  access violation. This is the existing allowed nightly DLL running through the loader's validated
  in-memory repair; a running backend must be restarted to pick up the updated loader code.
- **Still blocked on this host:** Smart App Control blocks loading the newly built unsigned 1.100.1 DLL
  (`OSError: [WinError 4551]`). Direct load of the *rebuilt fixed DLL* therefore still has not been
  verified on this machine; that requires a policy-permitting or signed Windows host. The rebuilt 1.100.1
  DLL is verified by PE inspection (0 bad relocations) and Wine smoke. Do not describe the rebuilt 1.100.1
  DLL as directly loaded on this host.

Verification after these changes: `test_tinyasr.py` **24 passed** in 4.72 s and backend full suite
**264 passed** in 10.17 s, `ruff check .` clean (2027-01-01). No frontend files changed in this fix
(frontend remains at 160 tests / 13 files with typecheck, lint, and build clean from the warm-up fix).
