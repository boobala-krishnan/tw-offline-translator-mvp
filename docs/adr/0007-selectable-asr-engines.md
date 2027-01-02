# ADR 0007 — Selectable local ASR engines with optional TinyASR

- Status: Accepted and implemented through Phase 8 plus the Windows TinyASR relocation fix (Whisper default; optional TinyASR pinned native bridge smoke-verified in Linux/Wine and on this Windows host via validated in-memory TLS-relocation repair of the existing DLL; direct load of the rebuilt Windows DLL on this host and consented Taiwan Mandarin evaluation still pending; no engine marked "recommended")
- Date: 2026-12-30 (implementation and release-readiness evidence updated 2026-12-31)

## Context

LinguaTW currently has one speech-recognition path: the browser records 16 kHz mono 16-bit PCM WAV,
`POST /audio` validates it, `ModelManager` lazily loads `openai/whisper-small` @
`973afd24965f72e36ca33b3055d56a652f456b4d` (≈967 MB weights, Apache-2.0), the transcript is normalised
to Traditional Chinese (Taiwan) with local OpenCC `s2twp`, and Marian (`agentlans/zhtw-en`, CC-BY-4.0)
translates it to English. Serving is offline-locked (ADR 0002); no engine may download weights or fall
back to a cloud service during a request.

We want TinyASR (https://github.com/dkaraush/tinyasr, https://huggingface.co/TelegramMessenger/TinyASR)
as an **optional, user-selectable local ASR engine** alongside Whisper — not a replacement. Upstream
advertises compact INT4 Zipformer packs (~30–38 MiB compressed, ~120 MiB RAM) covering Chinese
Simplified and Traditional in one pack. Those are upstream claims; Taiwan-accented Mandarin accuracy,
Taiwan vocabulary, noisy-conversation robustness and behaviour on LinguaTW's microphone pipeline are
**not** established by upstream benchmarks. TinyASR also ships a browser WASM demo, which raises the
question of a future on-device path (ADR 0004 currently keeps Android to responsive web + PWA shell).

The feature requirements are: explicit selection per request; Whisper remains the default when no
engine is specified; unknown engine IDs are structured `422` errors; known-but-unready engines are
structured `503` errors; **never** a silent switch or automatic fallback; read-only discovery of engine
metadata and readiness; explicit opt-in setup; no implicit downloads; no audio/transcript persistence;
and honest readiness/error states in Settings & Privacy and in result cards.

### Upstream and licence audit (2026-12-30)

| Item | Verified fact |
|---|---|
| Engine source | `dkaraush/tinyasr`, branch `main` at commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84` (2026-12-29). No tags or GitHub releases. `Cargo.toml` version `0.1.0`, edition 2024, `license = "Apache-2.0"`. |
| Engine licence | Repository `LICENSE` is Apache-2.0 at the pinned commit. It was GPL-3.0-or-later until commit `ded454fb88` ("License update from GPL-v3 to Apache 2.0", 2026-12-29); an earlier `LICENSE-EXCEPTION.md` was removed the same day. The HF repo history shows `LICENSE` updated and `LICENSE-EXCEPTION.md` deleted on 2026-12-29. No `LICENSE-EXCEPTION.md` exists at the pinned commit. |
| Model repository | `TelegramMessenger/TinyASR` at HF commit `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239` (2026-12-29), model-card licence `apache-2.0`, `LICENSE` Apache-2.0, ungated. |
| Chinese pack | `models/zh.tzf.gz` — the only Chinese pack. **37,248,428 bytes** compressed (35.5 MiB), LFS SHA-256 `533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59`. One TZF6 Zipformer INT4 pack carries both `zh-Hans` and `zh-Hant` (`n_langs = 2`); Traditional is selected by passing `zh-Hant`. Upstream lists Simplified and Traditional as two benchmark rows under the same 35.5 MiB pack. |
| Required VAD | `models/silero_vad.onnx.gz` — **1,936,861 bytes** compressed (1.85 MiB), LFS SHA-256 `4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13`. Both `tinyasr_load` and `tinyasr_load_file` reject a missing VAD ("no VAD model"). Silero VAD is MIT; its notice must accompany redistribution. |
| Optional extras (not needed) | `tinylid.bin.gz` (spoken language ID; unnecessary because LinguaTW always uses `zh-Hant`), `tinypar.tpar.gz` (paragraphing), float32 checkpoints (fine-tuning only). |
| Runtime ABI | Rust library with C API (`include/tinyasr.h`, API version 10). `cargo build --release --features c-api` produces `target/release/libtinyasr.a` (`crate-type = ["rlib", "staticlib"]`; no `cdylib`, no prebuilt native binaries). Files are `.tzf` (int4, uncompressed) plus Silero `.onnx`; audio is mono float32 at 16 kHz in [-1, 1]; one language per recognition; file mode (`tinyasr_file_new/push/finish/next`) returns JSON pieces `{"text","start","end"}`; per-object API is not thread-safe, models are shareable. |
| Invalid/corrupt input | `tinyasr_load*` validates model files and returns NULL with a reason; it does not crash on corrupt files (per header). Still requires our own timeout/exception/empty-output handling. |
| Claimed footprint | Upstream README: ~30–38 MiB gzipped per model, ~120 MiB in RAM; HF card says ~100 MiB in RAM. Neither is locally measured. Peak RAM, cold-load time, latency and Taiwan Mandarin CER are **unverified**. |
| Training attribution | Upstream README: models trained primarily on YODAS v3 (ESPnet, CC BY 3.0); see the dataset card for per-source attribution. Attribution must be included in notices even though the model files are Apache-2.0. |
| Python package `tinyasr` 0.2.0 (PyPI) | **Independent** binding by `yshalsager/tinyasr-python`, not maintained by the upstream author. Metadata `License-Expression: GPL-3.0-or-later`; vendors upstream commit `b96f6cd1c8d98f86b74098f58cad70a89b64b7c6` (GPL-3.0-or-later era). Wheels only for CPython 3.12+ ABI3 on Linux x86-64 (glibc ≥ 2.28) and macOS arm64 (14+); no Windows wheel. Depends on `av>=19.0.2,<20` (PyAV/FFmpeg) and `platformdirs`. Whole-file transcription buffers the recording in memory. |
| Browser/WASM | Upstream web demo ships `web/tinyasr*.wasm` (~0.88–0.94 MB) and a demo page; no npm package, documented JS API or versioned web release. Running it would require browser-side asset management and a new evaluation; it does not make today's PWA standalone on a phone. |

## Decision

1. **Common ASR abstraction with two stable engine IDs.** Introduce an engine contract/registry in the
   backend (`whisper-small`, `tinyasr-zh-traditional`) and keep the existing OpenCC → Marian stages
   unchanged after either engine. The existing Whisper wrapper becomes an adapter with identical
   validation, language (`zh`), output normalisation, silence gate and error contract.
   **`whisper-small` remains the default** when no engine is supplied; the existing `asr_model` response
   value for Whisper (`openai/whisper-small`) is preserved for backward compatibility.
2. **Explicit request selection; no fallback.** `POST /audio` gains an optional multipart form field
   `asr_model`. Omitted or blank → default Whisper. Unknown ID → `422` structured error
   (`unknown_asr_model`, a validation error). Known ID that is not installed → `503 model_not_installed`;
   missing native runtime → `503 runtime_unavailable`; load failure → `503 model_load_failed`;
   inference failure → `500 inference_failed`. The backend never substitutes another engine, and the
   frontend never silently switches on failure — it offers an explicit "Use installed Whisper" action.
3. **Runtime path for TinyASR: native Rust engine via a thin, pinned C ABI bridge.** Build the upstream
   Rust core at commit `c2e03f26…` with a small local `cdylib` wrapper crate (pinned dependency plus
   committed `Cargo.lock`) and load that shared library from the Python backend via `ctypes`. Rationale:
   the pinned upstream code and weights are Apache-2.0; the C API is self-contained and offline; no
   Python/GPL/FFmpeg dependency is added to core requirements; the same binary can later be reused by
   other local hosts. The bridge is built from source by an explicit script / multi-stage Docker build
   target, not by `pip install` and not during serving. On a host without the built library the engine
   state is `runtime_unavailable` — never faked.
   - **Rejected:** the PyPI `tinyasr` 0.2.0 binding — GPL-3.0-or-later vs LinguaTW's MIT licence, pinned
     to an older GPL upstream snapshot, no Windows wheels, extra PyAV/FFmpeg dependency, and whole-file
     in-memory buffering. It must not be added to `requirements*.txt`.
   - **Deferred:** browser WASM / on-device Android — separate future path requiring its own ADR and
     measurements; this ADR does not change ADR 0004's "responsive web + PWA shell only" position.
4. **Discovery and readiness API.** Add `GET /models/asr` returning engine ID, display name, family,
   runtime, language/script, compressed download size (verified), estimated/observed RAM clearly
   labelled as an upstream estimate or local measurement, installed/loaded/ready state, offline
   capability, source pin, setup command and licence/attribution reference. `/models/asr` and `/health`
   only inspect cache/metadata; they never download weights or run inference. `/health` keeps its
   existing schema and semantics (`models.asr` remains the default Whisper readiness); per-engine state
   lives in `/models/asr`. `/translate` stays independent of ASR selection.
5. **One active ASR engine at a time.** Engines are loaded lazily behind a lock, reused while selected,
   and switched by unloading the previous ASR engine before loading the other (TinyASR holds ~120 MiB
   plus the ~967 MB Whisper model; do not keep both resident by default). The translator stays loaded
   independently. Discovery/health never force a load. Swift/atomic switching protects against
   double-load and concurrent-request corruption; inference failures leave a usable, retryable state.
6. **Explicit opt-in setup only.** `python -m linguatw.setup_models` keeps its current default scope
   (Whisper + Marian). TinyASR assets are fetched only with the explicit `--with-tinyasr` flag.
   That path downloads the two pinned HF files at commit `0b8ad96c…`, verifies exact byte sizes and
   SHA-256 (`533cd1cc…` for `zh.tzf.gz`, `4f4fd094…` for `silero_vad.onnx.gz`), decompresses to the
   `tinyasr` subdirectory of the configured cache using temporary files and atomic rename, reports
   source/size/checksum/destination/licence notice, and is repeatable. No weights are committed or
   bundled in the repository. Serving never downloads; a missing asset yields `503`/`not_installed`.
7. **Frontend selection in Settings & Privacy.** Settings gains a "Speech recognition model" control
   driven by `/models/asr` (name, language/script, size, state: `Ready`, `Not installed`, `Loading`,
   `Unavailable`, `Error`). Selection is explicit and session-only like the other preferences
   (no `localStorage`, preserving the existing "nothing saved on disk" privacy copy); the chosen ID is
   sent with every `/audio` call (single clip and live queue). If the selected engine is not ready,
   recording is blocked with an explanation and an explicit "Use installed Whisper" button; an old
   backend without `/models/asr` degrades to Whisper-only with an explanatory note. Result Details show
   the engine name. Demo stays canned and never claims a model produced it.
8. **Honest limitations and no unmeasured claims.** Do not describe TinyASR as "34 MB installed", do not
   claim Taiwan-accent accuracy, do not advertise streaming for the file-mode integration, and do not
   claim Android standalone/airplane-mode operation. Sizes are labelled compressed download sizes; RAM
   numbers are labelled upstream estimates until measured.

### Licence conclusions and caveats

- **Permitted path:** engine source and model weights at the pinned 2026-12-29 commits are Apache-2.0
  (plus MIT Silero VAD and CC BY 3.0 YODAS v3 attribution). LinguaTW does not redistribute weights; the
  user explicitly downloads them. A native bridge library built from the pinned source may be
  distributed with the backend image provided the Apache-2.0 licence/NOTICE, Silero MIT notice and
  upstream attribution are included; `THIRD_PARTY_NOTICES.md` records these obligations and the
  direct-dependency summary, and complete transitive notices must be generated before any image/release
  ships a compiled binary.
- **Do not use** the PyPI `tinyasr` 0.2.0 package or any pre-2026-12-29 upstream snapshot: those are
  GPL-3.0-or-later and incompatible with this decision.
- **Legal review flag:** the upstream relicense from GPL-3.0-or-later (with an app-store exception) to
  Apache-2.0 happened one day before this audit, with no tagged release; training data is attributed to
  YODAS v3 (CC BY 3.0). Treat Apache-2.0 as the stated upstream position at the pinned commit, obtain
  legal review before redistributing binaries/weights (Docker images, APKs, bundled WASM), and keep
  attribution notices with any redistribution.
- LinguaTW's own MIT licence is separate from TinyASR/model licences.

## Evidence and verification status

- Phase 0 baseline (2026-12-30): backend `101 passed` (pytest, `-o addopts=`), `ruff check` clean;
  frontend `tsc --noEmit`, ESLint clean, `127 passed` across 11 files, production build succeeds.
  Working tree clean at commit `e0ed976`.
- Upstream facts verified by direct API/raw reads of GitHub and Hugging Face on 2026-12-30 (pinned SHAs
  above) and by inspecting the PyPI 0.2.0 sdist metadata/notices.
- Phase 2 real smoke (2026-12-30, after explicit approval): the pinned bridge built with Docker
  (`nightly-2026-12-29`) as a Linux `.so` and cross-compiled Windows DLL; `setup_models --with-tinyasr`
  downloaded and checksum-verified the zh pack + VAD; the actual backend adapter in a Linux container
  transcribed 10 CC0 Taiwan Mandarin Common Voice clips with measured cold load, latency/RTF, and
  peak RSS (see `docs/TINYASR_INTEGRATION_PLAN.md`). The host's Application Control policy blocked
  loading the original Windows DLL (`WinError 4551`); later diagnosis found that the nightly build also
  carried 89 Rust 1.101 `windows-gnu` native-TLS HIGHLOW relocations in `.text` that caused a Windows
  access violation. `Dockerfile.windows` is now pinned to Rust 1.100.1 (0 such relocations), and the
  backend loader validates/repairs the known small-value TLS HIGHLOW entries of an existing DLL in
  memory before ABI checks (unsupported executable relocations are rejected with a structured error);
  real-Windows `GET /models/asr` ready and `POST /audio` with TinyASR selected pass on this host with
  the repaired DLL; the rebuilt 1.100.1 DLL passed Wine smoke. Direct load of the newly built unsigned
  DLL on this host remains blocked by Smart App Control (`WinError 4551`), so that specific load is
  still unverified (see `docs/EVALS.md` §12.5).
- Phases 3–5 (2026-12-30/31): explicit `/audio asr_model` selection + `/models/asr` discovery, setup
  lifecycle/checksum/uninstall hardening, and the Settings selector/status/metadata/no-fallback UI
  landed with backend/frontend tests.
- Phase 6 (2026-12-31): evaluation protocol `1.0` and stdlib-only offline runner with deterministic
  tests landed; no consented Taiwan Mandarin dataset has been run through it, and reports always carry
  `"recommendation": "none"`.
- Phase 7 (2026-12-31): privacy/offline/security audit hardened TinyASR URL/redirect policy, service
  worker API-path exclusion, and backend-host/phone wording; deterministic no-network/missing-engine/
  no-fallback/no-leak tests added. Automatic checks: backend `260 passed` at that phase (now 264) + Ruff clean; frontend `160
  passed` across 13 files + typecheck/lint/build clean. Physical airplane-mode/Android checks pending.
- Phase 8 (2026-12-31): documentation and release-readiness sweep updated README, DEEPWIKI,
  DEVELOPMENT_IMPLEMENTATION, EVALS, this ADR/index, integration plan, release notes, first-release
  checklist, `.env.example`, OpenAPI descriptions, and `THIRD_PARTY_NOTICES.md`; full checks rerun and
  recorded in `docs/EVALS.md` §12.
- Windows TinyASR fix (2027-01-01): pinned `Dockerfile.windows` to Rust 1.100.1 to eliminate the
  Rust 1.101 `windows-gnu` native-TLS type 3 HIGHLOW relocations in `.text` (89 in the nightly DLL, 0 in
  the rebuilt DLL), added a PE relocation planner/repair in `tinyasr_bridge.py` that validates small
  TLS-offset HIGHLOW values and undoes the loader's erroneous ASLR delta in memory before ABI checks
  (unsupported executable relocations return a structured error) (backend **264 passed** + Ruff clean),
  verified real-Windows TinyASR engine and HTTP `/models/asr` + `/audio` flow on this host with the
  repaired existing DLL and the rebuilt DLL under Wine; direct load of the rebuilt DLL on this host
  remains blocked by Smart App Control (`WinError 4551`). See `docs/EVALS.md` §12.5.
- **Still not verified:** broad Taiwan Mandarin accuracy across accents/noise/code-switching and
  microphone conditions (Phase 6 real-dataset run), loading the rebuilt Windows TinyASR DLL on a
  policy-permitting host, physical airplane-mode operation for both engines, physical Android/phone-browser networking, and legal review
  of third-party redistribution. While uninstalled or without a usable bridge, TinyASR must report
  `runtime_unavailable`/`not_installed`; the UI must not present it as ready or recommended before the
  evaluation gate.

## Consequences

- Whisper behaviour and the default API contract are unchanged; existing tests and clients remain valid.
- TinyASR is discoverable and selectable without silently downloading or loading anything; installing
  it requires an explicit setup command and a built native runtime.
- The backend gains a build-time native dependency for TinyASR only; it is optional at runtime. Windows
  development hosts without a Rust/MSVC toolchain can run Whisper and the full test suite; TinyASR
  reports unavailable there until built.
- Switching engines unloads the previous ASR model (slower first request after a switch, lower RAM).
- Evaluation of Taiwan Mandarin accuracy/performance remains a separate gate (see
  `docs/EVALUATION_PROTOCOL.md` and `docs/TINYASR_INTEGRATION_PLAN.md`); no "recommended" badge is shown
  before that gate passes.
- A future standalone Android/browser path via TinyASR WASM/native runtime or an APK requires a new ADR
  and does not follow automatically from this one; Phase 8 documentation does not deliver an APK.
- Third-party licence obligations are summarized in `THIRD_PARTY_NOTICES.md`; legal review before
  redistributing binaries/weights remains a release gate.
