# LinguaTW — Architecture Decision Records

[![ADRs](https://img.shields.io/badge/ADRs-7_accepted-blue.svg)](#decision-index) [![License](https://img.shields.io/badge/license-MIT-green.svg)](../../LICENSE) [![Offline-first](https://img.shields.io/badge/offline--first-hard_requirement-critical.svg)](0002-offline-only-model-serving.md) [![Live (beta)](https://img.shields.io/badge/live_beta-flag_off_by_default-orange.svg)](0006-live-translation-client-vad.md)

> Decision log for LinguaTW, a local, privacy-first translator for Taiwan Mandarin (`zh-TW`) speech to English. Seven Architecture Decision Records (ADRs), each recording **Context → Decision → Consequences**, so the *why* behind the offline pipeline is not re-litigated from scratch on every change.

---

## Table of Contents

- [Overview](#overview)
- [Decision Principles](#decision-principles)
- [Decision Index](#decision-index)
- [Decisions at a Glance](#decisions-at-a-glance)
- [Project Structure](#project-structure)
- [Adding an ADR](#adding-an-adr)
- [Evidence and Verification Status](#evidence-and-verification-status)
- [Roadmap](#roadmap)

---

## Overview

These records describe the decisions made during the Phase 0 audit and implementation on **2026-12-20**, **2026-12-21**, and the selectable-ASR/TinyASR work on **2026-12-30/31**. They were written to answer one precise question:

> *How do we translate Taiwanese Mandarin to English locally, on a phone browser, without ever silently depending on the cloud?*

This is not a changelog and not marketing copy. It is an **experimentation and constraint log**: each variable — audio contract, model serving, script normalisation, platform target, demo/health honesty, and live mode — is isolated in its own record, with its trade-offs and its still-pending evidence stated plainly.

### Core capabilities

- **One record per decision** — numbered, dated, and statused; accepted ADRs are superseded, not silently rewritten
- **Offline as a hard requirement** — no cloud inference, hosted translation, analytics, remote fonts, or silent online fallback in the translation path ([0002](0002-offline-only-model-serving.md))
- **Honest states over fake readiness** — Demo output is labelled as canned, health reports `runtime_unavailable` / `not_installed` / `ready`, and "Offline Ready" is only claimed when models and runtime are verified ([0005](0005-honest-demo-and-health.md))
- **Reversible rollouts** — Live (beta) ships behind the build-time `VITE_LINGUATW_LIVE_MODE` flag (off by default) with Single clip and Demo as the unchanged defaults ([0006](0006-live-translation-client-vad.md))
- **No device claim without device evidence** — Android support is responsive web + PWA shell only; no APK, Capacitor wrap, or on-device translation is claimed ([0004](0004-android-responsive-web-only.md))
- **Explicit engine choice, no silent fallback** — Whisper remains the default; optional TinyASR is pinned, explicitly installed/selected, loaded only from local files, and never silently substituted ([0007](0007-selectable-asr-engines.md))

---

## Decision Principles

**Design principles that recur across the ADRs:**

1. **Offline first, explicit setup** — downloading pinned model weights is one deliberate, user-run command; serving is offline-locked and never downloads during a request ([0002](0002-offline-only-model-serving.md))
2. **One clip / one utterance per request** — deterministic WAV in, one request/response cycle out; no fake streaming, partial captions, or invented text between requests ([0001](0001-browser-wav-capture.md), [0005](0005-honest-demo-and-health.md), [0006](0006-live-translation-client-vad.md))
3. **Honesty in the UI and the API** — demo phrases are labelled canned, Traditional Chinese conversion is reported only when OpenCC actually ran, and errors use one structured contract ([0003](0003-zh-tw-normalization.md), [0005](0005-honest-demo-and-health.md))
4. **Bounded resources** — 12 s single-clip cap, 10 MB upload cap, live queue depth 4, 10-minute / 60-segment session limits; overload stops capture instead of accumulating work ([0001](0001-browser-wav-capture.md), [0006](0006-live-translation-client-vad.md))
5. **Mobile web today, native only when measured** — responsive web + PWA shell now; Capacitor/on-device inference waits for documented measurements on a real device ([0004](0004-android-responsive-web-only.md))

---

## Decision Index

Seven accepted records, in order:

| ADR | Title | Status | Date | The decision in one line |
|---|---|---|---|---|
| [0001](0001-browser-wav-capture.md) | Browser-side WAV capture and one clip per request | Accepted | 2026-12-20 | Browser records 16 kHz mono WAV; backend accepts only 16-bit PCM WAV, ≤ 10 MB, 0.25–30 s, with a silence gate |
| [0002](0002-offline-only-model-serving.md) | Offline-only serving with explicit, pinned model setup | Accepted | 2026-12-20 | Pinned model revisions, one explicit setup command, offline-locked serving (`local_files_only`), no telemetry or CDN docs |
| [0003](0003-zh-tw-normalization.md) | Explicit Traditional Chinese (Taiwan) normalisation after ASR | Accepted | 2026-12-20 | Whisper runs as `zh`; local OpenCC `s2twp` converts to Traditional (Taiwan) before translation, with honest fallback |
| [0004](0004-android-responsive-web-only.md) | Android support is responsive web + PWA shell only | Accepted (backlog for native) | 2026-12-20 | Mobile-first web UI + production-only PWA shell; no Capacitor/APK and no on-device translation claim |
| [0005](0005-honest-demo-and-health.md) | Honest demo mode, health states, and non-streaming UX | Accepted | 2026-12-20 | Demo is always labelled canned; `/health` reports truthful per-model readiness; history is in-memory only |
| [0006](0006-live-translation-client-vad.md) | Live translation with browser-side VAD and sequential `/audio` requests | Accepted (beta, flag off by default) | 2026-12-21 | Browser VAD segments utterances and uploads them sequentially to the existing `/audio`; near-live, not word-by-word streaming |
| [0007](0007-selectable-asr-engines.md) | Selectable local ASR engines with optional TinyASR | Accepted (TinyASR runtime/assets pending verification) | 2026-12-30 | Keep Whisper as the default behind a shared ASR contract; add optional, explicitly selected TinyASR via a pinned native C ABI, with no silent fallback or implicit downloads |

Each ADR follows the same structure — **Status / Date, Context, Decision, Consequences** — in the linked file.

---

## Decisions at a Glance

| Concern | Chosen approach | Why | ADR |
| --- | --- | --- | --- |
| **Audio contract** | Browser-side 16 kHz mono 16-bit PCM WAV, one clip per `POST /audio` | Deterministic validation with the stdlib `wave` module; no ffmpeg, no native binaries on mobile browsers | [0001](0001-browser-wav-capture.md) |
| **Model serving** | Pinned `openai/whisper-small` + `agentlans/zhtw-en` revisions; `python -m linguatw.setup_models` is the only download command | Serving never touches the network; a missing cache fails as `503 model_not_installed`, not a silent download | [0002](0002-offline-only-model-serving.md) |
| **Script normalisation** | Whisper `language="zh"` → OpenCC `s2twp` → translation | Whisper has no `zh-TW` token; conversion is orthographic/phrase-level and reported honestly (`none` if unavailable) | [0003](0003-zh-tw-normalization.md) |
| **Platform** | Responsive web (390 px target, ≥ 44 px controls) + PWA app shell; service worker never intercepts API calls | No measured on-device inference runtime exists yet; a Capacitor wrap would still need a PC backend | [0004](0004-android-responsive-web-only.md) |
| **Demo & health** | 8-phrase labelled Demo (zero network) + truthful `/health` precedence: `runtime_unavailable` > `not_installed` > `ready` | Users can explore with the backend down, and readiness is never faked | [0005](0005-honest-demo-and-health.md) |
| **Live mode (beta)** | Client-side `VadSegmenter` (20 ms frames) → bounded sequential queue → existing `/audio` with optional `client_segment_id` / `sequence` | Keeps the tested pipeline; streaming and WASM were evaluated and deferred in the v2 plan | [0006](0006-live-translation-client-vad.md) |
| **Selectable ASR (optional TinyASR)** | Shared ASR contract/registry; Whisper default; optional TinyASR via pinned native C ABI + explicit `--with-tinyasr` setup; `asr_model` + `/models/asr`; structured 422/503, no fallback | Keeps Whisper parity while allowing an opt-in compact engine; local-only serving and explicit selection preserve privacy/offline guarantees | [0007](0007-selectable-asr-engines.md) |

---

## Project Structure

```
docs/adr/
├── README.md                                ← this index
├── 0001-browser-wav-capture.md              # WAV capture, one clip per request
├── 0002-offline-only-model-serving.md       # pinned models, offline-locked serving
├── 0003-zh-tw-normalization.md              # OpenCC s2twp after ASR
├── 0004-android-responsive-web-only.md      # responsive web + PWA shell only
├── 0005-honest-demo-and-health.md           # labelled demo, truthful health
├── 0006-live-translation-client-vad.md      # Live (beta): browser VAD + sequential /audio
└── 0007-selectable-asr-engines.md           # selectable ASR engines, optional TinyASR
```

Related records live one level up: [`docs/DEVELOPMENT_IMPLEMENTATION.md`](../DEVELOPMENT_IMPLEMENTATION.md) (product/implementation source of truth), [`docs/live-translation-plan-v2.md`](../live-translation-plan-v2.md) (options behind ADR 0006), [`docs/TINYASR_INTEGRATION_PLAN.md`](../TINYASR_INTEGRATION_PLAN.md) (options and validation behind ADR 0007), and [`docs/EVALS.md`](../EVALS.md) (measurement evidence).

---

## Adding an ADR

### Workflow

1. **Check the index above first** — if the decision is already recorded, amend the code, not the history
2. **Create the next numbered file** — `NNNN-kebab-case-title.md` in this folder, with `Status`, `Date`, `Context`, `Decision`, and `Consequences` (plus an *Evidence and verification status* section if the decision is gated, as in [0006](0006-live-translation-client-vad.md))
3. **State what is *not* decided** — open questions, pending gates, and explicit non-goals belong in the record, not in chat threads
4. **Add one row to the [Decision Index](#decision-index)** — keep the original title verbatim and mark the status honestly (`Accepted`, `Accepted (beta, …)`, …)
5. **Supersede, don't rewrite** — to reverse an accepted decision, write a new ADR that links the old one and explains what changed

There is no ADR template file; the seven records above are the format to follow.

---

## Evidence and Verification Status

What each decision rests on — and what it explicitly does **not** yet claim:

| ADR | Evidence recorded | Still pending |
| --- | --- | --- |
| [0001](0001-browser-wav-capture.md) | Generated-WAV fixtures cover validation, size/duration limits, and the silence gate without native audio tooling | Clip-boundary ASR effects observed in smoke tests; compressed-upload support would need its own decoder decision |
| [0002](0002-offline-only-model-serving.md) | Warm/cold requests and model loading verified with outbound proxy pointed at a dead port (see [`docs/EVALS.md`](../EVALS.md)) | Application-level enforcement only — not an OS-level network-isolation claim |
| [0003](0003-zh-tw-normalization.md) | Tests cover conversion-enabled and fallback paths; real OpenCC conversion checked against the cached integration | Cannot fix mis-recognised homophones; this is normalisation, not Taiwan-specific vocabulary tuning |
| [0004](0004-android-responsive-web-only.md) | Secure-context and `127.0.0.1`-on-phone networking facts documented for browser testing | **Not tested on a physical Android device**; no airplane-mode on-device translation demonstrated |
| [0005](0005-honest-demo-and-health.md) | Demo phrasebook is mirrored frontend/backend with a drift-failing test; health precedence covered by tests | History persistence is future work and would require explicit user control |
| [0006](0006-live-translation-client-vad.md) | Automated checks recorded in the ADR (backend/frontend suites, mocked Web Audio and fake APIs) | **Phase 0 latency gate not freshly measured or signed off**; manual real-Mandarin microphone test, ambient-noise behaviour, a 10-minute soak, and a physical-Android pass are still pending |
| [0007](0007-selectable-asr-engines.md) | Pinned upstream source/model commits, sizes and SHA-256 recorded; shared registry/Whisper parity, optional native bridge + explicit `--with-tinyasr` install, `/models/asr` + `/audio asr_model`, Settings selector/no-fallback, evaluation protocol/runner, Phase 7 privacy/offline hardening, and `THIRD_PARTY_NOTICES.md`; bridge+Linux smoke and automated tests recorded in `docs/TINYASR_INTEGRATION_PLAN.md` and `docs/EVALS.md` §10–§12 | **No consented Taiwan Mandarin dataset run yet** (no "recommended" engine); real Windows-host TinyASR loading (`WinError 4551` on this host), physical airplane-mode/Android/phone-browser checks, and legal review of third-party redistribution remain pending |

**Key caveats:** ADR 0006 is *Accepted (beta)*, not *proven on device*. The flag stays off by default until the end-of-speech → card latency gate (p95 ≤ 4.0 s) is measured fresh with real speech and the manual microphone check passes. ADR 0007 is *Accepted* and implemented through Phase 8, but TinyASR is not *proven* for release: it must report `runtime_unavailable`/`not_installed` when unavailable, must not be presented as ready or recommended, and still needs a real consented Taiwan Mandarin dataset run, permissive Windows-host loading verification, physical airplane-mode/device checks, and third-party legal review.

---

## Roadmap

Decisions this log intentionally leaves open, in the order the ADRs queue them:

- **0007 follow-up (evaluation + manual gates)** — Phases 0–8 are implemented/documented; still pending are a consented Taiwan Mandarin dataset run under [`docs/EVALUATION_PROTOCOL.md`](../EVALUATION_PROTOCOL.md) before any TinyASR "recommended" label, physical airplane-mode/Android checks, Windows-host DLL loading, and legal review (see [`docs/TINYASR_INTEGRATION_PLAN.md`](../TINYASR_INTEGRATION_PLAN.md), [`docs/EVALS.md`](../EVALS.md) §11–§12)
- **0006 follow-up** — fresh end-of-speech → card latency measurement on real Mandarin speech, plus the manual microphone/noise/soak checks, before `VITE_LINGUATW_LIVE_MODE` defaults to on
- **0004 backlog / separate future work** — standalone Capacitor/APK packaging or an on-device TinyASR WASM/native runtime needs a new ADR, licence/runtime review, app-private model storage/consent UX, device measurements, then a signed APK/AAB verified in airplane mode; the selectable-ASR feature delivers no APK
- **0005 follow-up** — persistent history only with explicit user control; today it is tab-memory only
- **0001 / 0006 re-evaluation** — compressed uploads, streaming partials, overlap handling, or background recording require a *new* ADR; none are claimed by the current records

---

*Detailed context, decisions, and consequences are available in each linked ADR above. Product requirements live in [`docs/DEVELOPMENT_IMPLEMENTATION.md`](../DEVELOPMENT_IMPLEMENTATION.md); agent workflow rules live in [`AGENTS.md`](../../AGENTS.md).*
