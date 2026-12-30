# LinguaTW TinyASR native bridge

Thin C ABI `cdylib` around the pinned upstream TinyASR Rust core
(`dkaraush/tinyasr` commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`, Apache-2.0,
API version 10). Built **explicitly** from source; never built or downloaded by
the serving backend.

## Build (explicit, requires nightly Rust with a C linker and network access for the pinned git dependency)

The pinned upstream uses unstable x86 target features (AVX-512/AVX-VNNI
intrinsics), so stable Rust does not compile it. The Dockerfile pins
`nightly-2026-12-29`. From `backend/` with that nightly toolchain selected:

```bash
cd native/tinyasr-bridge
cargo build --release --locked
```

The library is written to `native/tinyasr-bridge/target/release/`:

- Windows: `tinyasr_bridge.dll`
- Linux: `libtinyasr_bridge.so`
- macOS: `libtinyasr_bridge.dylib`

The backend finds it there by default, or through `LINGUATW_TINYASR_LIBRARY`
(a file or directory).

Docker (BuildKit) alternatives, writing the library into the same directory:

```bash
# Linux x86_64 (rust:1.101-bookworm + nightly-2026-12-29)
docker build --output type=local,dest=target/release .

# Windows x86_64 cross-compile (MinGW, static CRT) -> tinyasr_bridge.dll
docker build -f Dockerfile.windows --output type=local,dest=target/release .
```

Build outputs are ignored by git (`target/`). The serving backend never builds
or downloads the bridge.

## Runtime assets

The bridge does not download models. Install the pinned recognizer and Silero
VAD once with an explicit setup command from `backend/`:

```bash
python -m linguatw.setup_models --with-tinyasr
```

That command verifies compressed sizes and SHA-256 checksums, decompresses to
`<cache>/tinyasr/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/`, and writes
`manifest.json`. Serving only reads those local files.

## Licence notes

The compiled library embeds upstream TinyASR (Apache-2.0) and expects Silero
VAD (MIT) plus models trained primarily on YODAS v3 (CC BY 3.0). Include the
upstream Apache-2.0 `LICENSE`, the Silero notice, and YODAS attribution with any
redistribution. Obtain legal review before shipping binaries or weights.
