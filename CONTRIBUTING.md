# Contributing to LinguaTW

Thanks for helping make Taiwan-focused speech translation more useful, private, and accessible.

## Before you contribute
- Read `README.md`, `docs/DEEPWIKI.md`, `docs/EVALS.md`, and `AGENTS.md`.
- Keep local-first inference and privacy-by-design as core requirements.
- Never add cloud fallback, telemetry, audio uploads, or transcript sharing without explicit user consent and a documented opt-in.
- Do not commit model weights, large datasets, audio recordings, credentials, or personal transcripts.
- Verify the licenses and usage terms of all models, datasets, and third-party assets.

## Workflow
1. Open an issue describing the problem or proposal.
2. Create a focused branch and make a small, reviewable change.
3. Add or update tests and evaluation cases where behavior changes.
4. Run the frontend build and backend tests that apply to your change.
5. Submit a pull request with motivation, implementation notes, validation, and privacy impact.

## Pull request quality bar
- Clear scope and rationale
- No secrets or private user data
- Tests/evals updated as needed
- Offline/privacy implications stated
- Documentation updated for user-visible changes

## Current project status
LinguaTW is an MVP scaffold. The browser UI + local FastAPI backend is not yet a standalone, fully offline Android app. Contributions should avoid presenting that future capability as already delivered.
