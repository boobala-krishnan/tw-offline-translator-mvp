# ADR 0005 — Honest demo mode, health states, and non-streaming UX

- Status: Accepted
- Date: 2026-12-20

## Context

Users need to explore the interface even when the backend or models are unavailable, and `AGENTS.md`
requires preserving Demo mode while making clear when output is not produced by a model. The project also
needs a truthful readiness signal: "Offline Ready" may only be shown when models and runtime dependencies
are installed and verified. Earlier README copy implied a working app that did not exist.

## Decision

1. **Two explicit UI modes.** "Local backend" performs real local capture and inference. "Demo (offline)"
   adds fixed example phrases from a phrasebook mirrored in backend `services/demo.py` and frontend
   `demo/phrasebook.ts` (8 phrases; a frontend test fails if they drift). Demo mode never opens the
   microphone or contacts the API; it works with the backend and network down.
2. **Labelling everywhere it matters.** Demo cards show "Demo · canned phrase", "Demo mode" pill and
   "Fixed demo phrase · not produced by a model". Local cards show "Local model", ASR/translation model
   timing, audio duration and whether OpenCC conversion occurred. The backend `/demo` response includes
   `mode: "demo"`, `demo: true` and a note; demo is not a translation endpoint.
3. **Truthful health contract.** `/health` returns `status: "ok" | "degraded"`, `models_ready`,
   `setup_required`, `download_allowed`, `setup_command`, per-model `{id, revision, installed,
   dependencies_available, loaded, ready, state}` and `device {requested, resolved}`. State precedence:
   `runtime_unavailable` (runtime imports fail) > `not_installed` (pinned cache files missing) > `ready`.
   The UI connection panel maps these to "Models ready", "Not ready" with concrete remediation steps, or
   "Unreachable", and offers "Try Demo mode".
4. **No fake streaming.** Recording is capped at 12 s with a live timer/progress bar and auto-stop, then
   one request/response cycle. Footer, recorder footnote and privacy card state that it is chunked, not
   live streaming. While processing, the UI says the first request can take a while on CPU.
5. **Local-only history and privacy copy.** Conversation entries live in React state only (newest first,
   never `localStorage`), with per-entry copy buttons and a Clear conversation action. Request bodies,
   audio, transcripts and generated text are never logged or persisted by the backend. Copy failures are
   shown as "Copy failed" with guidance instead of silently failing.
6. **Recorder lifecycle guards.** Capture generation and start-attempt counters invalidate stale captures
   and pending permission prompts across stop, mode switches and unmounts; streams are released on all
   exit paths.
7. **Error contract.** All errors use `{"error": {"code", "message", "retryable"}}`. The client maps
   network/timeout/HTTP failures to structured `ApiError` codes and UI hints; it never renders raw HTML
   error pages.

## Consequences

- Demo mode is durable, testable, and cannot be mistaken for model output.
- Health never claims readiness when runtime imports fail; a host missing PyTorch will show
  `runtime_unavailable` even if cache files exist.
- Conversation history is intentionally ephemeral (cleared on reload); persistence is future work and
  would require explicit user control.
- Initial load performs one `/health` request to the configured API base URL; in Demo mode switch no
  backend request is made.
