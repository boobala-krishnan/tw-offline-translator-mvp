# LinguaTW Third-Party Notices

LinguaTW's original source code and documentation are licensed under the MIT License (`LICENSE`).
Third-party models, datasets, libraries, runtime tools, and assets remain under their own licenses.
This file records the third-party components that matter for LinguaTW's selectable-ASR feature and
provides attribution pointers. It is a practical summary, **not a complete legal review or a substitute
for the full upstream license texts**.

No model weights, evaluation audio/transcripts, or prebuilt TinyASR native libraries are committed to
this repository. Model weights and TinyASR assets are downloaded only by the explicit setup command
(`python -m linguatw.setup_models [--with-tinyasr]`). Legal review of third-party terms and any
redistribution (Docker images, bundled native libraries, or future APKs) is still pending.

## Models and evaluation assets

| Component | Pinned source | License / attribution | Distribution notes |
|---|---|---|---|
| OpenAI Whisper Small (default ASR) | `openai/whisper-small` at Hugging Face revision `973afd24965f72e36ca33b3055d56a652f456b4d` | Apache-2.0; attribution: OpenAI Whisper | Not bundled. Downloaded by explicit `setup_models` only; full license and model card are at the upstream repository. |
| MarianMT zh-TW -> en translation model | `agentlans/zhtw-en` at Hugging Face revision `b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a` | CC-BY-4.0; attribution: `agentlans/zhtw-en` (Hugging Face repository) | Not bundled. CC-BY-4.0 requires attribution and a link to the license when redistributed; model card reports only `eval_loss` 0.9878, with no BLEU/COMET/human-evaluation figure. |
| TinyASR engine and Chinese pack | `dkaraush/tinyasr` at GitHub commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`; `TelegramMessenger/TinyASR` at Hugging Face revision `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239` (`models/zh.tzf.gz`) | Apache-2.0 at the pinned upstream commit/revision; attribution: TinyASR (`dkaraush/tinyasr`, `TelegramMessenger/TinyASR`) | Not bundled. Upstream changed from GPL-3.0-or-later to Apache-2.0 on 2026-12-29 and has no tagged release; treat this as the stated upstream position at the pinned commit and obtain legal review before redistributing binaries or weights. The independent PyPI `tinyasr` 0.2.0 package is GPL-3.0-or-later and is not used. |
| Silero VAD (required by TinyASR) | `TelegramMessenger/TinyASR` revision `0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239` (`models/silero_vad.onnx.gz`) | MIT; attribution: Silero VAD | Not bundled. The MIT notice must accompany any redistribution of the VAD asset or a binary/library that depends on it. |
| TinyASR training data attribution | YODAS v3 (upstream model card) | CC BY 3.0; attribution: YODAS v3 / its dataset card and per-source attributions | Not distributed by LinguaTW. Preserve the YODAS v3 attribution with TinyASR notices; see the upstream dataset card for per-source attribution. |
| 20-clip ASR smoke-evaluation sample | `adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample` (snapshot fetched 2026-12-20) | CC0-1.0 | Not stored in this repository. Used only for a preliminary smoke check, not a representative benchmark. |

The TinyASR download metadata in `backend/linguatw/tinyasr_assets.py` and `/models/asr` expose the
same source, license, attribution, size, and checksum information available to operators at install
time.

## Native TinyASR bridge

`backend/native/tinyasr-bridge` is a small first-party Apache-2.0 `cdylib` wrapper around the pinned
upstream TinyASR Rust core (`c2e03f26442ab2e4b9e14c3919a85eede2f86d84`, C API version 10). It is built
only by an explicit command or Docker build, never during serving, and no compiled artifact is committed.

- Include the upstream TinyASR Apache-2.0 license/NOTICE, the Silero VAD MIT notice, and the YODAS v3
  CC BY 3.0 attribution with any redistributed bridge binary.
- Transitive Rust crates are pinned in `backend/native/tinyasr-bridge/Cargo.lock`; generate and review
  their notices before distributing a compiled library or image.
- The bridge's `licence notes` are also documented in `backend/native/tinyasr-bridge/README.md`.

## Direct runtime and development dependencies

Exact versions are pinned in `backend/requirements*.txt`, `web/package.json`, and
`web/package-lock.json`; each package's own license governs its use. Principal direct components:

- **Backend runtime:** FastAPI (MIT), Uvicorn (BSD-3-Clause), Pydantic (MIT), python-multipart
  (Apache-2.0), Starlette (BSD-3-Clause), PyTorch (BSD-3-Clause plus bundled third-party terms; see
  package metadata), Transformers (Apache-2.0), Tokenizers (Apache-2.0), SentencePiece (Apache-2.0),
  OpenCC (Apache-2.0), NumPy (BSD-3-Clause plus bundled terms), and Hugging Face Hub (Apache-2.0).
- **Backend development/test:** pytest (MIT), HTTPX (BSD-3-Clause), Ruff (MIT).
- **Frontend runtime:** React and React DOM (MIT).
- **Frontend build/test tooling:** Vite (MIT), TypeScript (Apache-2.0), Vitest (MIT), jsdom (MIT),
  Testing Library packages (MIT), ESLint (MIT), typescript-eslint (MIT), and their transitive
  dependencies as recorded in `web/package-lock.json`.

Before publishing an image, binary, or packaged app, generate complete third-party notices from the
Python environment, `web/package-lock.json`, and `Cargo.lock`, and have counsel review the result.

## Branding and visual assets

- `assets/branding/linguatw-icon-1024.png` was supplied with the original project package;
  `assets/branding/linguatw-wordmark.svg` and the generated PWA icons under `web/public/icons/` are
  original project assets. Their use follows LinguaTW's MIT license, subject to trademark and
  provenance review noted in `assets/branding/README.md`.
- No remote fonts, CDN scripts, analytics, or externally hosted visual assets are loaded at runtime.
