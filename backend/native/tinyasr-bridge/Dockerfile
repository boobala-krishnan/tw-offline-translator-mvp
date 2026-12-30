FROM rust:1.101-bookworm AS build
ENV RUSTUP_TOOLCHAIN=nightly-2026-12-29
RUN rustup toolchain install nightly-2026-12-29 --profile minimal
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN --mount=type=cache,target=/usr/local/cargo/git,id=linguatw-tinyasr-cargo-git \
    --mount=type=cache,target=/usr/local/cargo/registry,id=linguatw-tinyasr-cargo-registry \
    cargo build --release --locked

FROM scratch AS export
COPY --from=build /src/target/release/libtinyasr_bridge.so /
