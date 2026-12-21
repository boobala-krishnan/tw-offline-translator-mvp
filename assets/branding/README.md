# LinguaTW Branding Assets

| File | Description | Origin |
|---|---|---|
| `linguatw-icon-1024.png` | Primary 1024 px app icon. | Original artifact supplied with the repository. |
| `linguatw-wordmark.svg` | Horizontal wordmark: speech-bubble/sound-wave mark plus "LinguaTW" text, 560×140 viewBox. Pure vector, system font stack, no external assets. | Created for this MVP. The README previously referenced this file but it was not present in the supplied package. |

## Application icons (generated)

The web app icons under `web/public/icons/` were generated from `linguatw-icon-1024.png` using Pillow
(dev-time only; not a runtime dependency):

| File | Size | Purpose |
|---|---|---|
| `web/public/icons/icon-192.png` | 192×192 | PWA manifest `any` icon, favicon. |
| `web/public/icons/icon-512.png` | 512×512 | PWA manifest `any` icon. |
| `web/public/icons/maskable-512.png` | 512×512 | PWA manifest `maskable` icon (safe-zone padded). |
| `web/public/icons/apple-touch-icon.png` | 180×180 | Apple touch icon, opaque background. |

The app header reuses `icon-192.png`; no remote images or fonts are loaded at runtime.

## Usage notes

- Rendered logo text uses a system font stack; if exact typography is required for print or store assets,
  convert the wordmark text to outlines in a design tool and re-export.
- Screenshots under `assets/screenshots/*-preview.png` are **concept previews** supplied with the original
  package, not captures of the implemented app. They are labelled as concepts in `README.md`.
- Branding asset licensing follows the repository's MIT license for original assets; confirm trademark
  and third-party icon provenance before public/commercial distribution.
