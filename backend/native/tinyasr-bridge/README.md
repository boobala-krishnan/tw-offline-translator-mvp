# LinguaTW TinyASR native bridge

Thin C ABI `cdylib` around the pinned upstream TinyASR Rust core
(`dkaraush/tinyasr` commit `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`, Apache-2.0,
API version 10). Built **explicitly** from source; never built or downloaded by
the serving backend.

## Build (explicit, requires Rust with a C linker and network access for the pinned git dependency)

The pinned upstream uses unstable x86 target features (AVX-512/AVX-VNNI
intrinsics) on Linux, so the Linux build needs `nightly-2026-12-29`
(`Dockerfile`). **Windows builds must use Rust 1.100.1** (`Dockerfile.windows`),
not Rust 1.101+ / `nightly-2026-12-29`: Rust 1.101 enabled native TLS for
`*-windows-gnu`, and the resulting MinGW DLL contains `IMAGE_REL_BASED_HIGHLOW`
base relocations on thread-local displacements inside `.text`. Windows adds the
ASLR image-base delta to those displacements at load time, so the first
thread-local access crashes with an access violation (Rust 1.101 regression;
verified locally with 89 corrupted `.text` relocations versus zero in the
1.100.1 build). Use the Docker recipe below for a reproducible Windows DLL.

For a Linux host build with that nightly selected:

```bash
cd native/tinyasr-bridge
cargo build --release --locked
```

The library is written to `native/tinyasr-bridge/target/release/`:

- Windows: `tinyasr_bridge.dll`
- Linux: `libtinyasr_bridge.so`
- macOS: `libtinyasr_bridge.dylib`

The backend finds it there by default, or through `LINGUATW_TINYASR_LIBRARY`
(a file or directory). On Windows the backend inspects the PE relocation
table before calling any export. If an existing DLL has the known Rust 1.101
`windows-gnu` small-value TLS HIGHLOW relocations in `.text`, the loader
validates the PE image base/values and undoes Windows' erroneous ASLR delta in
memory (restoring page protection) before ABI checks; unsupported executable
relocations are rejected with a structured error instead of risking a native
crash. A DLL built with Rust 1.100.1 has zero such relocations and needs no
repair.

Docker (BuildKit) alternatives, writing the library into the same directory:

```bash
# Linux x86_64 (rust:1.101-bookworm + nightly-2026-12-29)
docker build --output type=local,dest=target/release .

# Windows x86_64 cross-compile (rust:1.100.1-bookworm + MinGW, static CRT) -> tinyasr_bridge.dll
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
