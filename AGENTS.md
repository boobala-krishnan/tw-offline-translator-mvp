# AGENTS.md — OpenCode Project Instructions
## Taiwan Offline Live Translator (React PWA + Local Inference)

This file defines persistent instructions for OpenCode agents working in this repository. Follow it together with `docs/DEVELOPMENT_IMPLEMENTATION.md` (the product and implementation source of truth).

## 1. Product mission

Build a mobile-first offline translator for Taiwanese Mandarin speech (`zh-TW`, Traditional Chinese) to English.

Expected user flow:
1. User opens the app on Android.
2. User taps Start Listening and grants microphone permission.
3. App captures short audio segments.
4. A local speech recognition model transcribes Taiwanese Mandarin into Traditional Chinese.
5. A local translation model translates each finalized segment into English.
6. App displays paired Chinese/English transcript cards and optionally speaks the English translation.
7. User can pause/stop, review history and clear local records.

**Offline is a hard requirement.** Internet may be used during development and first-time model acquisition only. During translation, there must be no cloud inference, external API, analytics, remote font, or silent online fallback.

## 2. Instructions hierarchy

Use this order when requirements conflict:
1. User's latest explicit instruction
2. This `AGENTS.md` for agent behavior and repository workflow
3. `docs/DEVELOPMENT_IMPLEMENTATION.md` for product requirements, architecture, and acceptance criteria
4. Existing ADRs in `docs/adr/`
5. Existing code conventions, where they do not conflict with the above

If the implementation brief is absent, ask the user for it or create a short plan based on this file and clearly record assumptions.

## 3. Agent operating principles

- Work autonomously on well-defined tasks; ask questions only when a decision genuinely blocks progress.
- Inspect the repository before editing. Do not assume the existing scaffold is correct.
- Make incremental, testable changes; avoid broad rewrites without a written reason.
- Preserve working features, especially demo mode, while building the real offline pipeline.
- Do not claim something works unless you ran the relevant build, test, or device check.
- Report failures honestly and include exact commands and relevant error summaries.
- Do not invent model IDs, dataset contents, licenses, hardware benchmarks, or API behavior.
- Verify current model/dataset cards, licensing, supported languages, input/output formats, and runtime compatibility before selecting dependencies.
- If web access is unavailable, mark verification as pending rather than guessing.
- Keep model and runtime selection behind interfaces so candidates can be replaced.
- No cloud API keys should be needed for normal product operation.
- Avoid adding unrelated features, dependencies, or refactors.
- Never commit downloaded model weights, user recordings, credentials, or large datasets unless explicitly instructed and license-safe.

## 4. Required workflow for each task

Before implementation:
1. Read this file and `docs/DEVELOPMENT_IMPLEMENTATION.md`.
2. Inspect relevant code, configuration, tests, and current git status.
3. Restate the task in a short implementation plan.
4. Identify files expected to change and acceptance criteria.
5. Identify risk or unknowns, especially offline/runtime/model/licensing risks.

During implementation:
1. Implement the smallest coherent change.
2. Add or update tests.
3. Run relevant checks after each meaningful step.
4. Keep interfaces typed and error handling explicit.
5. Update docs/config/examples if behavior changes.
6. Avoid leaving broken placeholders or misleading “offline ready” status.

After implementation:
1. Run available tests, lint, type checks, and build.
2. Review the diff for unintended changes, secrets, remote dependencies, and unhandled errors.
3. Update `CHANGELOG.md` or the task log if present.
4. Report summary, files changed, commands run, results, limitations, and next recommended task.
5. Mark tasks complete only when their acceptance criteria have evidence.

## 5. Phase gates

Use `docs/DEVELOPMENT_IMPLEMENTATION.md` as the detailed phased plan. Do not skip gates silently.

### Phase 0 — Audit and architecture
- Audit current React/FastAPI scaffold.
- Check API field names, response schema, CORS, audio format, model loading, errors and cleanup.
- Verify ASR/translation candidates and dataset licenses.
- Create architecture overview, model/data evaluation notes, and ADRs.
- Do not begin a major rewrite before the audit report is complete.

### Phase 1 — Frontend quality
- Refactor into reusable components and services.
- Add typed API client and configurable endpoint.
- Preserve demo mode with visible demo labeling.
- Implement recording state/error handling and local history.
- Add PWA manifest and offline app-shell caching.
- Confirm demo UI works without backend or network.

### Phase 2 — Local inference API
- Implement stable request/response schemas and errors.
- Add separate ASR, translation, audio conversion, and model manager services.
- Load models once and reuse them.
- Add readiness checks and CPU fallback where supported.
- Add unit/integration tests with mocked and real local models.

### Phase 3 — Dataset and baseline evaluation
- Inspect corpus fields, license, language/dialect and attribution.
- Build reproducible preprocessing, deduplication and split scripts.
- Evaluate ASR and translation separately.
- Record metrics and failure examples.
- Do not fine-tune until the baseline is reproducible.

### Phase 4 — Android offline deployment
- Select Capacitor/native or browser WASM based on documented measurements.
- Implement Android microphone capture and local inference integration.
- Store model files in suitable app-private storage.
- Add model setup, readiness, storage checks and recoverable failures.
- Remove dependence on a separate development PC backend.
- Verify full translation in airplane mode after model setup.

### Phase 5 — Quality and performance
- Benchmark latency, RAM, CPU, battery and model size on target devices.
- Test noisy speech, quiet speech, chunk boundaries, overlap and duplicate suppression.
- Verify long-session stability.
- Document limitations and measured results.

### Phase 6 — Release handoff
- Provide reproducible source/build instructions and APK if supported.
- Include model manifest, licenses, checksums and storage requirements.
- Include test report, Android device matrix and offline test checklist.
- Document known limitations and future work.

## 6. Offline and privacy rules

- Do not use cloud speech recognition, cloud translation, LLM APIs, hosted inference or online fallback.
- Do not add telemetry, analytics or tracking by default.
- Do not persist raw audio unless explicitly requested by the user; default is ephemeral processing.
- Keep conversation history local and provide a clear delete action.
- Do not log raw audio, full transcripts or personally sensitive content by default.
- All remote URLs in the runtime app must be reviewed. The app shell and inference path must remain functional offline after setup.
- The app may use network access for first-run model downloads only if this is clearly labeled and user-controlled.
- “Offline Ready” may be displayed only when all required models and local runtime dependencies are installed and verified.

## 7. Code quality requirements

### TypeScript / React
- Use strict TypeScript; avoid `any` unless justified and isolated.
- Separate UI, state orchestration, audio capture, model/API services and persistence.
- Components should be focused and testable.
- Handle component unmount and stop recording tracks to prevent microphone leaks.
- Avoid duplicate sessions, unhandled promises and stale state.
- Keep audio chunks ordered; handle slow or failed requests without corrupting transcript sequence.
- Avoid auto-scrolling when the user is reading older conversation cards.
- Ensure mobile touch targets, legible text, responsive layout and accessible labels.

### Python / FastAPI
- Use typed Pydantic schemas.
- Separate API handlers from model service code.
- Load large models once; never reload per request.
- Validate audio type and size; convert formats through a documented path.
- Use temporary files safely and always clean them up.
- Provide consistent structured errors and accurate health/model status.
- Configure paths and model IDs through environment variables/config, not hard-coded local paths.
- Add tests that do not require downloading models, plus optional marked real-model tests.

### Dependencies
- Prefer maintained, actively supported libraries.
- Pin or lock dependencies for reproducible builds.
- Check licenses, Android compatibility and bundle size before adoption.
- Avoid unnecessary dependency duplication.
- Explain significant new dependencies in the PR/task report.

## 8. Model and dataset verification

Before using a model or dataset, record:
- Exact repository/model name and revision or version
- Source URL
- License and redistribution restrictions
- Language/dialect coverage
- Input/output format and tokenizer/runtime requirements
- Model size and expected memory/storage
- Hardware/runtime compatibility
- Evaluation method and measured result
- Whether the artifact is bundled, downloaded on first run, or supplied separately

Treat Kaggle/Hugging Face dataset pages as source leads, not automatic permission to redistribute. Check competition terms and dataset licenses. Dataset material is for training/evaluation and is not itself a runtime translation engine.

## 9. Tests and definition of done

A task is not done until:
- Relevant tests are added or updated.
- Type check/lint/build/test commands run where available.
- Error and loading states are covered.
- Offline constraints are reviewed.
- Documentation reflects actual behavior.
- No false claims about model readiness, accuracy or device performance remain.

For end-to-end MVP completion, evidence must show:
- React app builds and is mobile usable.
- Demo mode works with backend unavailable.
- Local ASR and translation models are loaded and used.
- Android microphone input reaches local inference.
- App completes translation in airplane mode after initial model setup.
- No external inference/network calls occur in the translation path.
- History is local and clearable.
- A test report and known-limitations section exist.

## 10. Git and delivery

- Check `git status` before changes.
- Do not overwrite user work or revert unrelated changes.
- Do not force-push, rewrite history, or delete branches unless explicitly requested.
- Use descriptive commits only if commit creation is requested or repository workflow expects it.
- Never commit `.env`, API secrets, private audio, dataset dumps, model weights or generated build artifacts without explicit approval.
- Keep `.env.example` safe and free of real secrets.
- At completion, provide:
  - What was implemented
  - Files changed
  - Commands/tests run and results
  - Remaining blockers/limitations
  - Whether offline operation was verified
  - Suggested next phase/task

## 11. OpenCode task prompt template

Use this prompt for each work session:

> Read `AGENTS.md` and `docs/DEVELOPMENT_IMPLEMENTATION.md` first. Inspect the repository and current git status. Work only on **[TASK / PHASE]**. Make a concise plan, implement the smallest complete change, add/update tests, and run relevant checks. Respect the hard offline requirement: no cloud inference or silent online fallback. Verify model/dataset claims and licenses rather than guessing. Do not mark acceptance criteria complete without test evidence. At the end, report files changed, commands and results, limitations, and next task. Ask only if a decision blocks progress.

## 12. First task recommendation

Start with **Phase 0 audit** of the existing MVP ZIP/repository. Check especially:
- The current FastAPI audio multipart field contract against the React client.
- Whether the selected translation model ID exists, supports Traditional Chinese → English, and has an acceptable license.
- Whisper's Taiwan Mandarin recognition quality and local device performance.
- Browser microphone chunk formats and Android compatibility.
- Why the development backend's `localhost` API cannot be assumed to work on a deployed phone.
- The practical route to package local models and inference inside a Capacitor Android app.

Produce the audit and ADRs first; then begin Phase 1.
