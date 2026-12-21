# ADR 0001 — Browser-side WAV capture and one clip per request

- Status: Accepted
- Date: 2026-12-20

## Context

The original plan expected the React UI to send short audio segments to the local FastAPI backend for
Whisper speech recognition and local translation. `AGENTS.md` requires validating audio type and size,
converting formats through a documented path, cleaning up temporary resources, and not pretending the
MVP is a continuous streaming product. No scaffold code existed to define the audio contract.

Constraints:

- Mobile browsers must capture microphone audio without native binaries or ffmpeg.
- The backend should accept a deterministic format decodable with minimal dependencies.
- Whisper expects 16 kHz audio; the browser cannot assume a fixed hardware sample rate.
- A phone browser can only reach a backend that is explicitly configured and reachable.

## Decision

1. **Capture in the browser with the Web Audio API.** `web/src/audio/recorder.ts` requests mono audio
   with echo cancellation/noise suppression/auto-gain, collects PCM through an `AudioWorkletNode`
   (`audio-worklet.js`) with a `ScriptProcessorNode` fallback, resamples to 16 kHz (OfflineAudioContext
   where available, linear interpolation otherwise), and encodes 16-bit mono PCM WAV in memory
   (`wav.ts`). The microphone stream, nodes and `AudioContext` are released on stop, cancel, mode switch
   and component unmount.
2. **One clip per recording, max 12 s client-side.** Each recording is sent as one multipart request to
   `POST /audio` with field name `file` and filename `linguatw-recording.wav`. The UI explicitly says
   "Chunked, request/response translation — one WAV clip per recording, not live streaming." Auto-stop
   occurs at 12 s; the user can stop earlier.
3. **Backend accepts only uncompressed 16-bit PCM WAV.** `POST /audio` checks the declared media type
   against `audio/wav`, `audio/x-wav`, `audio/wave`, `audio/vnd.wave` (otherwise `415
   unsupported_media_type`), streams the upload with a 10 MB cap (`413 audio_too_large`), and decodes with
   the Python standard-library `wave` module (`linguatw/audio/wav.py`). It accepts mono or stereo, 8–96 kHz,
   16-bit PCM, 0.25–30 s (`invalid_audio`, `audio_too_short`, `audio_too_long` at 400), downmixes to mono
   and linearly resamples to 16 kHz. No temporary files are written and no ffmpeg/ffprobe dependency is
   needed.
4. **Silence gate before inference.** Clips whose peak absolute sample is below `1e-4` (~−80 dBFS) are
   rejected with `422 no_speech` because Whisper can emit hallucinated phrases from pure digital silence.
   This intentionally does not try to classify arbitrary non-speech noise.

## Consequences

- Deterministic validation and tests with generated WAV fixtures; no native audio tooling in the request
  path.
- Arbitrary compressed formats (MP3, M4A, WebM/Opus) uploaded by other clients are rejected by design;
  the built-in recorder always produces WAV.
- Long continuous speech must be captured in separate ≤12 s user-initiated clips. There is no streaming,
  partial-result or overlap/deduplication logic yet.
- Clip boundaries can reduce ASR accuracy; observed in headless-browser smoke tests where a fake capture
  fed with a real 3.36 s clip clipped the beginning and changed the transcript.
- A future compressed-upload path would need an explicit decoder decision and resource limits.
