# ADR 0004 — Android support is responsive web + PWA shell only

- Status: Accepted (native path deferred)
- Date: 2026-12-20

## Context

The product vision targets Android phones, and `AGENTS.md` Phase 4 describes selecting Capacitor/native or
browser WASM based on documented measurements and proving full translation in airplane mode on device.
No Android SDK, emulator, device, or measured on-device inference runtime was available, and the runtime
requirements of PyTorch/Transformers models on a phone have not been evaluated. Wrapping the existing web
UI in Capacitor without solving on-device inference would still depend on a separate development PC
backend and would make "offline Android app" claims misleading.

## Decision

1. Ship a **mobile-first responsive web UI** (390 px-targeted layout, ≥44 px controls, accessible labels)
   that runs in a current Android browser.
2. Add PWA basics that are honest without overclaiming: `manifest.webmanifest`, locally generated icons,
   and a production-only service worker (`web/public/sw.js`) caching same-origin GET app-shell assets
   (cache name `linguatw-shell-v2` at this decision; later hardened to `linguatw-shell-v4` with explicit
   same-origin backend API-path bypass in ADR 0007/Phase 7). Navigation is network-first with cached-shell
   fallback. The worker **never** intercepts cross-origin requests, including the backend API.
   Registration is skipped in dev.
3. Do **not** add Capacitor, a WebView shell, or an APK/AAB. Do not claim standalone Android or
   airplane-mode on-device translation.
4. Document the known networking facts in README/UI:
   - On a phone, `127.0.0.1` refers to the phone itself. Point the app at the PC's LAN address (with
     `LINGUATW_HOST=0.0.0.0`, CORS origins, and firewall allowance) or use `adb reverse tcp:8000 tcp:8000`
     (and for the web origin as needed) to test through localhost.
   - Mobile browsers require a secure context for microphone capture: `localhost`/`127.0.0.1` or HTTPS.
     Plain `http://<LAN-IP>` will show the `insecure_context` error. Android Chrome flags or a local HTTPS
     proxy can be used for development only.
   - No TLS termination is bundled.

## Consequences

- The MVP is usable on a desktop browser today and on a phone browser when the above network/secure-context
  requirements are met; this was **not** tested on a physical Android device.
- Offline PWA shell caching keeps the UI and Demo mode loadable without network, but Local backend mode
  still needs the configured backend and cached models on a reachable host.
- Android backlog before Phase 4 can be revisited: choose on-device inference runtime (e.g. native
  llama.cpp/ONNX/whisper.cpp-style bindings vs WASM) based on measurements; store models in app-private
  storage; implement model setup/readiness/storage checks in the app; validate microphone lifecycle and
  backgrounding; produce a signed APK/AAB; verify airplane-mode end-to-end on multiple devices.
