import { ApiError } from './api/client';
import { RecorderError, type RecorderErrorCode } from './audio/recorder';

export interface UiError {
  code: string;
  message: string;
  hint?: string;
}

const API_HINTS: Record<string, string> = {
  backend_unreachable:
    "Start it from backend/ with '.venv\\Scripts\\python.exe app.py' on Windows (or '.venv/bin/python app.py' on Linux/macOS) and retry. On a phone, localhost is the phone itself: point the app at your computer's LAN address (or use adb reverse) and see the README about HTTPS for microphone access.",
  backend_busy:
    'The local backend is busy with another request. Wait a moment, then retry.',
  client_disconnected:
    'The request was cancelled before local inference started. Retry when ready.',
  invalid_request:
    'The backend rejected the request fields. Retry, or switch to Single clip mode.',
  timeout:
    'The first request after startup can be slow while models load on CPU. Check the backend console and retry.',
  model_not_installed:
    "In backend/, run 'python -m linguatw.setup_models' once (or add '--with-tinyasr' for the optional TinyASR assets) on the backend host, then retry.",
  runtime_unavailable:
    'Install backend/requirements-models.txt for Whisper, or build the pinned TinyASR native bridge on the backend host, then restart the backend.',
  unknown_asr_model:
    'The selected speech recognition model is not recognized by this backend. Open Settings and choose an available speech model.',
  no_speech: 'Move closer to the microphone and speak a full phrase in Taiwan Mandarin.',
  audio_too_short: 'Tap start, wait a moment, then speak a full phrase before stopping.',
  audio_too_long: 'Record a shorter phrase (under 30 seconds).',
  audio_too_large: 'Record a shorter phrase.',
  unsupported_media_type: 'Use the built-in recorder, which sends 16 kHz mono PCM WAV audio.',
  invalid_audio: 'Try recording again with the built-in recorder.',
  inference_failed: 'Check the backend console for errors (no audio or text is logged) and retry.',
  internal_error: 'Check the backend console for errors and retry.',
  invalid_response: 'Check that the configured API URL points to the LinguaTW backend.',
  not_found:
    'Check that the configured API URL points to the LinguaTW backend and that it is up to date (older backends lack /models/asr).',
};

export function describeApiError(error: unknown, apiBaseUrl: string): UiError {
  if (error instanceof ApiError) {
    const message =
      error.code === 'backend_unreachable'
        ? `Could not reach the local backend at ${apiBaseUrl}.`
        : error.message;
    return { code: error.code, message, hint: API_HINTS[error.code] };
  }
  return {
    code: 'unexpected',
    message: 'Something went wrong while talking to the local backend.',
    hint: 'Retry, or switch to Demo mode to explore the interface.',
  };
}

const RECORDER_MESSAGES: Record<RecorderErrorCode, { message: string; hint: string }> = {
  mic_denied: {
    message: 'Microphone permission was denied.',
    hint: 'Allow microphone access for this site in your browser settings, then try again.',
  },
  mic_missing: {
    message: 'No microphone was found.',
    hint: 'Connect a microphone or check your device audio input settings, then try again.',
  },
  mic_busy: {
    message: 'The microphone is in use by another app or could not be opened.',
    hint: 'Close other apps that use the microphone and try again.',
  },
  mic_unavailable: {
    message: 'The microphone could not be opened.',
    hint: 'Check browser and system microphone permissions, then try again.',
  },
  insecure_context: {
    message: 'Microphone access requires HTTPS or localhost.',
    hint: 'Opening the app from a phone over plain http:// on a LAN address blocks microphone capture in mobile browsers. Use adb reverse with localhost or serve over HTTPS.',
  },
  unsupported_browser: {
    message: 'This browser does not support microphone recording.',
    hint: 'Use a current version of Chrome, Edge, or Firefox. Demo mode still works here.',
  },
  audio_worklet_unavailable: {
    message: 'Live mode needs AudioWorklet, which is not available in this browser context.',
    hint: 'Use a current Chrome, Edge, or Firefox over HTTPS, localhost, or 127.0.0.1. Single clip and Demo mode still work.',
  },
  recording_failed: {
    message: 'Recording failed unexpectedly.',
    hint: 'Check microphone permissions, reload the page, and try again.',
  },
  too_short: {
    message: 'That recording was too short.',
    hint: 'Tap start, speak a full phrase, then stop.',
  },
};

export function describeRecorderError(error: unknown): UiError {
  if (error instanceof RecorderError) {
    const description = RECORDER_MESSAGES[error.code];
    return { code: error.code, message: description.message, hint: description.hint };
  }
  return {
    code: 'recording_failed',
    message: 'Recording failed unexpectedly.',
    hint: 'Check microphone permissions, reload the page, and try again.',
  };
}
