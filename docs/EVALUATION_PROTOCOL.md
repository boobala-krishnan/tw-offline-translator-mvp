# LinguaTW Taiwan Mandarin Evaluation Protocol

Protocol version: `1.0` (2026-12-31). This document defines how LinguaTW measures selectable local
ASR engines (default `whisper-small` and optional TinyASR) on Taiwan Mandarin, how the offline
runner [``backend/linguatw/evaluate.py``](../backend/linguatw/evaluate.py) produces its report, and
what must be true before any engine may be called "recommended". It is linked from
[`docs/EVALS.md`](EVALS.md); measured results belong there, not in this protocol.

**Status: protocol and runner implemented; a consented Taiwan Mandarin evaluation dataset has not yet
been run through the runner. No engine is marked "recommended" anywhere in the product or reports.**
Earlier smoke runs (20 Whisper clips, 10 TinyASR clips) are preliminary only and do not satisfy this
protocol.

## 1. Data governance and privacy

- Use only **consented local recordings** or **appropriately licensed public data**. Never collect
  user audio silently, never upload evaluation audio to a cloud service, and never add telemetry.
- Each manifest must set `"consent_confirmed": true` and a non-empty `"license"` string. For local
  recordings, obtain consent covering recording, local storage, evaluation, and aggregate reporting;
  keep the consent record separate from this repository. For public data, record the exact dataset
  name, version/revision, URL, and license in the dataset notes and in `docs/EVALS.md` before running.
- Audio and reference transcripts stay **local and outside the repository** unless their license
  explicitly permits redistribution and the user approves committing them. Never commit private
  recordings, speaker names, or identifying metadata. Use pseudonymous `speaker` IDs (for example
  `spk-07`) and avoid free-text identifying details in condition values.
- The default report is aggregate-only: it contains counts, rates, and condition buckets but **no
  transcripts, translations, audio paths, or raw error messages**. `--include-items` adds only item
  IDs and numeric scores (never text or paths). Do not add transcripts back into committed reports.
- Model weights and datasets are never downloaded by the runner. Model setup remains the explicit
  `python -m linguatw.setup_models [--with-tinyasr]` command; running an evaluation against a
  not-ready engine fails with its setup command instead of installing anything.

## 2. Dataset design

The goal is a repeatable Taiwan Mandarin (`zh-TW`, Traditional Chinese) evaluation that reflects
LinguaTW's actual single-clip product limits, not read-speech leaderboard conditions alone.

### 2.1 Speakers and references

- Native Taiwan Mandarin speakers with varied accents/backgrounds (for example different regions of
  Taiwan and self-described accent or family-language backgrounds). Record only broad, consented
  categories in `conditions.accent`; no more than 10% of speech clips should come from one speaker.
- References are written in **Traditional Chinese with Taiwan wording and terminology**, by fluent
  Taiwan Mandarin transcribers. References may be normalized by OpenCC `s2twp` conventions but should
  preserve what was actually spoken (do not rewrite away Taiwan terms or code-switched words).
- Keep reference transcripts verbatim in the manifest (punctuation is ignored by the metrics); note
  any deliberate corrections in the dataset notes.

### 2.2 Required coverage axes

Every manifest item has a non-empty `conditions` object mapping axis names to string values. Use
these canonical axes and values (extra axes are allowed and are reported too):

| Axis | Required values (at least these) | Purpose |
|---|---|---|
| `domain` | `conversation`, `directions`, `shopping`, `food`, `place-name` | Daily conversation, directions, shopping, food, local place names |
| `accent` | At least 3 distinct speaker accent/background values, e.g. `northern`, `central`, `southern`, `eastern`, `other` | Varied Taiwan Mandarin accents |
| `speed` | `slow`, `normal`, `fast` | Slow / normal / fast speech |
| `noise` | `quiet`, `street`, `restaurant` | Clean, street noise, restaurant noise |
| `distance` | `near-field`, `far-field` | Close microphone vs far-field capture |
| `content` | `speech`, `silence` | Speech vs silence / non-speech clips (empty reference) |
| `code_switch` | `none`, `yes` | Mandarin-English code-switching |
| `terms` | `general`, `taiwan-term`, `proper-noun` | Taiwan terms and proper nouns |
| `length` | `short`, `medium`, `long` | Short (~0.5-3 s), medium (~3-8 s), long (~8-30 s) clips within product limits |

- **Product limits:** clips must be uncompressed 16-bit PCM WAV, mono or stereo, 8-96 kHz sample
  rate, 0.25-30 s, and at most 10 MB, matching the backend `/audio` validation. The manifest loader
  rejects clips outside these limits.
- **Silence clips** have an empty (or punctuation/whitespace-only) `transcript_zh_tw`. They are used
  to measure empty-reference activation (a non-empty transcript on a silence clip), not CER/WER.

### 2.3 Sample size and coverage gates

- **Pilot (directional only, no release decision):** at least 60 speech clips + 10 silence clips from
  at least 8 speakers, with every canonical bucket represented.
- **Release-gate evaluation:** at least **300 speech clips + 20 silence clips**, from at least
  **20 speakers**; every canonical bucket in the table above has at least **10 clips** (silence
  buckets count toward the `content` axis); no speaker contributes more than 10% of speech clips.
  Record the exact manifest summary, license/consent basis, and both engines' reports in
  `docs/EVALS.md`.

## 3. Manifest format

JSON object with:

- `protocol_version` (optional, must be `"1.0"` when present)
- `name` (optional string), `license` (required non-empty string), `consent_confirmed` (must be `true`)
- `items` (required non-empty array), each item:
  - `id`: unique non-empty string
  - `audio`: path to a local WAV file, absolute or relative to the manifest directory
  - `transcript_zh_tw`: reference transcript string (may be empty for a silence clip)
  - `translation_en`: optional reference English translation for downstream chrF; omit if unavailable
  - `speaker`: required pseudonymous speaker/session ID
  - `conditions`: required non-empty object of axis -> string value

```json
{
  "protocol_version": "1.0",
  "name": "taiwan-mandarin-pilot",
  "license": "consented-local",
  "consent_confirmed": true,
  "items": [
    {
      "id": "clip-0001",
      "audio": "audio/clip-0001.wav",
      "transcript_zh_tw": "請問捷運站怎麼走？",
      "translation_en": "Excuse me, how do I get to the MRT station?",
      "speaker": "spk-01",
      "conditions": {
        "domain": "directions",
        "accent": "northern",
        "speed": "normal",
        "noise": "street",
        "distance": "far-field",
        "content": "speech",
        "code_switch": "none",
        "terms": "proper-noun",
        "length": "short"
      }
    }
  ]
}
```

## 4. Metrics and conventions

The deterministic implementation lives in
[``backend/linguatw/evaluation_metrics.py``](../backend/linguatw/evaluation_metrics.py); definitions
are frozen here for protocol version `1.0`. Rates are proportions (0-1) rounded to four decimals in
JSON; the Markdown summary displays percentages. `null` means undefined/no successful items.

### 4.1 CER and WER (Chinese tokenization conventions)

1. Normalize both reference and hypothesis with Unicode **NFKC** and **casefold**.
2. **CER tokens:** keep only Unicode letters (`L*`) and numbers (`N*`) - remove punctuation, symbols,
   whitespace, and control characters - and count every remaining character as one token. Chinese
   characters are therefore one token each; Latin letters are counted per character. This is the
   primary metric for Chinese/mixed-script clips and matches the convention used in `docs/EVALS.md`.
3. **WER tokens:** each Han ideograph (CJK Unified Ideographs and extensions) is one token; each
   contiguous run of other letters/digits (for example `iphone`, `101`) is one word token; all other
   characters separate tokens. This makes mixed Mandarin-English text measurable without a word
   segmenter: `我用 iPhone 16 拍照` -> `[我, 用, iphone, 16, 拍, 照]`.
4. Errors are the unit-cost Levenshtein edit distance (substitution/insertion/deletion).
   - `CER = errors / reference CER tokens`; `WER = errors / reference WER tokens`.
   - **Pooled** CER/WER sum errors and reference tokens across clips; **mean** CER/WER average the
     per-clip rates. Report both; do not compare pooled and mean rates interchangeably.
   - **Exact match** means the normalized CER token sequences are identical (punctuation and spacing
     do not matter). Report exact-match count/rate.
5. **Empty references (silence clips):** CER/WER are `null` and excluded from token totals. Report
   `empty_reference_items`, `empty_reference_nonempty_outputs`, and
   `empty_reference_activation_rate` (share of silence clips that produced a non-empty normalized
   transcript). An empty reference with an empty hypothesis counts as an exact match.

### 4.2 Downstream translation quality

- `/audio` already runs OpenCC `s2twp` and the local Marian translator on the engine's ASR output;
  the runner scores the returned `translation_en` against the manifest's optional `translation_en`
  reference. This measures translation quality **from actual ASR output**, not from gold transcripts.
- Metric: **chrF** (character n-gram F-score, `beta=2`, `n=1..6`, 0-100), implemented in the runner.
  Normalization: NFKC, casefold, punctuation/symbols/control characters replaced with spaces,
  whitespace collapsed. For each order with at least one n-gram in either text, multiset n-gram
  precision and recall are combined with `F_beta`; the score is `100 * mean(F_n)`. Identical
  normalized texts score 100; empty-vs-non-empty scores 0. Report mean chrF over items with a
  reference translation and the item count (`translation_chrf_items`).
- chrF is a deterministic, dependency-free proxy; it is **not** COMET, BLEU, or human
  adequacy/fluency review. Those remain separate future work.

### 4.3 Condition-wise error rates

For every condition axis and value, the report gives successful-item count, failure count, pooled
CER/WER, exact-match rate, mean chrF (when references exist), and empty-reference activation.
Failed requests never enter accuracy numerators/denominators; they are counted separately so a
condition cannot look better by dropping hard clips.

### 4.4 Latency, RTF, and cold load

- **Wall latency** is measured by the runner around the local HTTP `POST /audio` call (includes WAV
  upload, server decode, ASR, translation, and response). **Server timing** comes from `timing_ms`
  (`total`, `asr`, `translation`) when returned.
- **RTF** = latency seconds / audio duration seconds (from `audio_duration_ms`, falling back to the
  validated WAV duration). Report both `wall_rtf` and `server_rtf`; lower is faster. Summaries use
  count, mean, median, p95 (nearest-rank, matching `docs/EVALS.md`), min, and max.
- Per engine, report the **first request** separately from **subsequent** successful requests and
  **all** successful requests. When `GET /models/asr` reported `loaded: false` before the engine's
  first request, the first-request wall/server-ASR time is reported as the **cold first-request**
  measurement. This includes model loading **and** first-clip inference (the runner cannot separate
  pure weight-load time without instrumenting the server); it is not a cold-start-only number. When
  the engine was already loaded before the run, cold fields are `null`.
- The runner performs one attempt per clip (no automatic retries) so latency and stability are not
  hidden by retries.

### 4.5 Peak RAM and model storage

- `GET /models/asr` metadata is copied into the report: verified compressed `download_bytes` and
  `download_label`, `ram_note` (clearly labelled upstream estimate vs local measurement), source,
  license, attribution, runtime, installed/ready state, and setup command.
- **Compressed download size is not installed app size and not peak RAM.** Do not present it as
  either.
- Pass `--rss-pid <backend-pid>` to sample peak RSS of the backend process every 100 ms during the
  run (Linux `/proc/<pid>/status`, Windows process working-set counters; best effort). If closed or
  sampled as `null`, measure externally with the same host/process (for example `docker stats` or
  Task Manager), record the method and number in `docs/EVALS.md`, and include 30 s-clip peak memory.

### 4.6 Stability and crash rate

Per engine the report gives requests, successes, failures, `success_rate` / `failure_rate`, error
counts by code (structured backend error code, HTTP status, timeout, connection error, invalid
response, or `audio_read_error`), `connection_or_timeout_failures`, engine-echo mismatches (`asr_engine`
present but not the requested engine), missing engine echo (older backend), and `aborted_early`.
`--max-consecutive-failures` (default 3, `0` disables) stops an engine early when the backend appears
down; remaining clips are recorded as not attempted via `aborted_early`. The report also records
backend `/health` before and after the run; a failed post-run health check or non-zero connection
failures is a crash-like stability failure.

## 5. Running an evaluation

From `backend/` with the project virtualenv (the runner uses only the standard library):

```powershell
# 1. Validate manifest and local WAVs without contacting the backend
.\.venv\Scripts\python.exe -m linguatw.evaluate --manifest eval\manifest.json --validate-only

# 2. Run against a local backend (start it first with real models set up)
.\.venv\Scripts\python.exe -m linguatw.evaluate --manifest eval\manifest.json `
  --output eval\report.json --markdown eval\report.md `
  --engines whisper-small,tinyasr-zh --rss-pid <backend-pid>
```

Options:

| Option | Meaning |
|---|---|
| `--backend-url` | Local backend base URL (default `http://127.0.0.1:8000`). Proxies are disabled. |
| `--engines` | Comma-separated engine IDs to evaluate. Omit to evaluate **all ready** engines from `GET /models/asr`; unready engines are listed in `skipped_engines`. Explicit unready IDs fail with `engine_not_ready` and the setup command. |
| `--skip-unready` | With explicit `--engines`, skip unready IDs instead of failing (still never installs anything). |
| `--timeout` | Per-`/audio` request timeout in seconds (default 180; preflight calls use at most 20 s). |
| `--validate-only` | Validate the manifest/WAVs and print a summary; no backend calls, no report. |
| `--include-items` | Add per-item IDs and numeric scores to the JSON report (never transcripts or paths). |
| `--rss-pid` | Sample peak RSS of this backend PID during the run (best effort; see 4.5). |
| `--max-consecutive-failures` | Early-stop an engine after N consecutive failures; `0` disables (default 3). |

Preconditions enforced before any `/audio` call: `/health` is reachable and reports the translation
model ready (`models.translation.ready == true`; `/health` may be `degraded` if only the default
Whisper is missing while TinyASR is ready); `/models/asr` exists (older backends return
`models_asr_unavailable`); requested engines are present and ready. The runner only calls
`GET /health`, `GET /models/asr`, and `POST /audio` with an explicit `asr_model` field; it never
calls `/translate`, never downloads or installs anything, and never falls back to another engine.
The backend may lazily load the selected engine on the first request, which is measured as the cold
first request.

The JSON report contains `protocol_version`, `generated_at`, `runner`, `environment`, `manifest`,
`backend` (health before/after, sampled peak RSS), `catalog`, `evaluated_engines`, `skipped_engines`,
per-engine `metadata`/`accuracy`/`conditions`/`latency`/`stability`, optional `items`, the fixed
`"recommendation": "none"`, and notes. The Markdown option renders the same data for review.
Keep model/real-data runs separate from the deterministic unit test suite (`pytest` only runs
model-free tests with fake transports and temporary WAVs).

## 6. Release gates for a "recommended" label (provisional)

No engine may carry a "recommended" badge, default change, or release claim until **all** of these
gates pass on a release-gate dataset (section 2.3) and the results are written into `docs/EVALS.md`
with exact commands, manifest license/consent summary, host/environment, and both engines' reports.
The report itself always sets `"recommendation": "none"`; gate assessment is a manual review.

1. **Accuracy parity:** on the same dataset/host, TinyASR pooled CER is no worse than Whisper Small
   by more than **2.0 absolute percentage points**; every canonical condition bucket with at least
   10 clips is no worse than Whisper by more than **5.0 percentage points**; mean downstream chrF
   (clips with reference translation) is no lower than Whisper by more than **1.0 point**;
   empty-reference activation is no worse than Whisper by more than **5.0 percentage points** and at
   most **10%**.
2. **Stability:** at least **99%** successful requests per engine across the run; zero
   connection/timeout failures, zero engine-echo mismatches, no aborted-early run, and a reachable
   `/health` after the run. No unhandled backend process crash during the run.
3. **Latency:** on documented reference hardware (report CPU/RAM/OS/container and whether it is
   CPU-only), TinyASR median warm wall RTF <= **0.5**, p95 warm wall RTF <= **1.0**, and cold
   first-request wall time <= **30 s**; Whisper results on the same run are reported alongside.
4. **Memory/storage:** peak backend RSS is measured for both engines (via `--rss-pid` or documented
   external sampling) including a 30 s clip; no out-of-memory failure; compressed download sizes and
   any local measurements are reported with explicit labels (compressed size is neither installed app
   size nor peak RAM).
5. **Privacy/offline/legal:** only consented or appropriately licensed data; the default report has no
   transcripts or audio paths; no network traffic other than the configured local backend during the
   run; no silent audio collection or telemetry; model licenses/attribution reviewed and recorded.

Even if accuracy/latency gates pass, the UI must not auto-select TinyASR or auto-fallback between
engines: the user's explicit selection and explicit setup remain required.

## 7. Current status and limitations

- Deterministic tooling tests cover metrics, manifest/WAV validation, multipart transport/error
  mapping, engine selection/no-auto-install, accuracy/condition/latency/stability aggregation,
  failure/abort handling, RSS sampling, Markdown rendering, and CLI behavior. These tests use fake
  transports and synthetic WAVs only.
- A real release-gate Taiwan Mandarin dataset (consented or licensed, with the coverage above) has
  **not** been collected or run. The 20-clip Whisper smoke (`docs/EVALS.md` section 4) and the
  10-clip TinyASR Linux-container smoke (`docs/TINYASR_INTEGRATION_PLAN.md`) are small, preliminary
  smoke checks and do not establish Taiwan accent, noise, code-switching, or downstream translation
  quality.
- Host-native TinyASR inference on the Windows development host is blocked by local Application
  Control (`WinError 4551`); real TinyASR evaluation requires a Linux container or a
  policy-permitting host (see `docs/TINYASR_INTEGRATION_PLAN.md`). All real runs should document
  the host and container setup.
- chrF is a proxy, not human adequacy/fluency evaluation; peak RSS sampling is best effort and
  inclusive of the whole backend Python process; first-request cold timing includes inference;
  the runner is sequential (no concurrent-request stress).
