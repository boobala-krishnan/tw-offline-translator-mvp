# ADR 0002 — Offline-only serving with explicit, pinned model setup

- Status: Accepted
- Date: 2026-12-20

## Context

Offline operation after setup is a hard product requirement. The runtime must not contact cloud
inference, hosted translation, analytics, remote fonts or silent download endpoints. Model weights are
large (about 1.2 GiB for both models) and cannot be committed to the repository. The Hugging Face
ecosystem downloads lazily on first use unless explicitly constrained.

## Decision

1. **Pinned models, revisions and files.** `backend/linguatw/config.py` pins:
   - `openai/whisper-small` @ `973afd24965f72e36ca33b3055d56a652f456b4d` (Apache-2.0)
   - `agentlans/zhtw-en` @ `b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a` (CC-BY-4.0)

   `CACHE_FILES` lists the required files and accepted weight filenames for each model.
2. **One explicit network command.** `python -m linguatw.setup_models` (run inside `backend/` with the
   project interpreter) prints what it will download, uses `huggingface_hub.snapshot_download` with
   `allow_patterns` and the pinned revision into `<cache>/hub`, then verifies installation using the same
   cache-only check the serving path uses. Cache location defaults to `~/.cache/linguatw/models` and is
   configurable via `LINGUATW_MODEL_CACHE_DIR` (or `--cache-dir`).
3. **Serving is offline by default and locked offline.** `create_app()` calls
   `Settings.apply_offline_environment()` before any HF/Transformers import: `HF_HOME` points at the cache
   and, unless `LINGUATW_ALLOW_MODEL_DOWNLOAD=true`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` and
   `HF_DATASETS_OFFLINE=1` are set. Engine loaders pass `local_files_only=True`. If the cache is missing
   files, requests fail with `503 model_not_installed` and health reports `not_installed`; the server never
   downloads during a request.
4. **Load once, lazily, behind locks.** `ModelManager` loads the ASR engine and translator on first use,
   with a lock and double-check per engine. `ModelManager.models_status()` reports `installed`,
   `dependencies_available`, `loaded`, `ready` and `state` (`ready`, `not_installed`,
   `runtime_unavailable`) without exposing filesystem paths. Runtime dependency checks really import
   `torch`, `transformers` and `sentencepiece` once per process.
5. **CPU fallback and configurable device.** `LINGUATW_DEVICE` accepts `auto` (CUDA when available, else
   CPU), `cpu`, or `cuda`. `resolve_device` never exposes system paths in responses.
6. **No CDN-backed API docs.** FastAPI's Swagger/ReDoc pages load remote assets, so `docs_url` and
   `redoc_url` are disabled; `/openapi.json` remains available. CORS is an explicit allowlist: default
   origins are the Vite dev server (`localhost`/`127.0.0.1:5173`) and preview server (`:4173`).
   `LINGUATW_CORS_ORIGINS` overrides the list; wildcards are not used.
7. **No telemetry, no content logging.** The app configures no analytics and adds no logging in request
   handlers. Uvicorn access logs contain only method, path, status. Error handlers log only exception
   types. Request validation errors do not echo submitted text.

## Consequences

- After setup, warm and cold requests and model loading work without network; validated by running the
  backend with outbound proxy variables pointing to a dead port (see `docs/EVALS.md`).
- `LINGUATW_ALLOW_MODEL_DOWNLOAD=true` remains an explicit opt-out for development: it disables the offline
  env flags and passes `local_files_only=False`, which could contact Hugging Face during loading. It is off
  by default, disclosed in `.env.example`, and health reports `download_allowed`.
- Users must have ~1.3 GiB free in the cache during setup; first request after startup is slower while
  weights load into RAM.
- Updating a model requires deliberately changing pinned revisions and re-running setup.
- This ADR does not claim OS-level network isolation; the evidence is application-level enforcement plus
  network capture and dead-proxy tests.
