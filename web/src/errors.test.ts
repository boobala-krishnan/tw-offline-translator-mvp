import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './api/client';
import { RecorderError } from './audio/recorder';
import { describeApiError, describeRecorderError } from './errors';

describe('describeApiError', () => {
  it('replaces backend_unreachable text with the configured URL and adds a hint', () => {
    const result = describeApiError(
      new ApiError('backend_unreachable', 'Could not reach the local backend at http://x.'),
      'http://192.168.1.20:8000',
    );
    expect(result.message).toBe('Could not reach the local backend at http://192.168.1.20:8000.');
    expect(result.hint).toMatch(/python app\.py/);
    expect(result.hint).toMatch(/localhost is the phone itself/i);
  });

  it('preserves safe backend messages and adds code-specific hints', () => {
    const result = describeApiError(
      new ApiError('model_not_installed', 'The translation model is not installed.', {
        status: 503,
      }),
      'http://127.0.0.1:8000',
    );
    expect(result.message).toBe('The translation model is not installed.');
    expect(result.hint).toMatch(/setup_models/);
    expect(result.hint).toMatch(/--with-tinyasr/);
  });

  it('maps ASR model selection and runtime errors to actionable hints', () => {
    const unknown = describeApiError(
      new ApiError('unknown_asr_model', 'Unknown speech recognition model.', { status: 422 }),
      'http://127.0.0.1:8000',
    );
    expect(unknown.message).toBe('Unknown speech recognition model.');
    expect(unknown.hint).toMatch(/Settings/);

    const runtime = describeApiError(
      new ApiError('runtime_unavailable', 'Whisper dependencies are missing.', { status: 503 }),
      'http://127.0.0.1:8000',
    );
    expect(runtime.hint).toMatch(/TinyASR native bridge/);

    const notFound = describeApiError(
      new ApiError('not_found', 'Not Found', { status: 404 }),
      'http://127.0.0.1:8000',
    );
    expect(notFound.hint).toMatch(/\/models\/asr/);
  });

  it('maps live-specific backend errors to actionable hints', () => {
    const busy = describeApiError(
      new ApiError('backend_busy', 'The local backend is busy.', { status: 503, retryable: true }),
      'http://127.0.0.1:8000',
    );
    expect(busy.message).toBe('The local backend is busy.');
    expect(busy.hint).toMatch(/busy/i);
    expect(busy.hint).toMatch(/retry/i);

    const disconnected = describeApiError(
      new ApiError('client_disconnected', 'The client disconnected.', { status: 499 }),
      'http://127.0.0.1:8000',
    );
    expect(disconnected.hint).toMatch(/cancelled/i);

    const invalid = describeApiError(
      new ApiError('invalid_request', 'Invalid client_segment_id.', { status: 422 }),
      'http://127.0.0.1:8000',
    );
    expect(invalid.hint).toMatch(/Single clip/);
  });

  it('handles unknown errors generically without leaking details', () => {
    const result = describeApiError(new Error('secret raw stack'), 'http://127.0.0.1:8000');
    expect(result.code).toBe('unexpected');
    expect(result.message).not.toContain('secret');
  });
});

describe('describeRecorderError', () => {
  it('maps microphone permission denial to a helpful message', () => {
    const result = describeRecorderError(new RecorderError('mic_denied', 'raw'));
    expect(result.code).toBe('mic_denied');
    expect(result.message).toBe('Microphone permission was denied.');
    expect(result.hint).toMatch(/browser settings/i);
  });

  it('explains the insecure-context microphone restriction for phone testing', () => {
    const result = describeRecorderError(new RecorderError('insecure_context', 'raw'));
    expect(result.message).toMatch(/HTTPS or localhost/);
    expect(result.hint).toMatch(/phone/i);
  });

  it('maps the AudioWorklet-unavailable live error to secure-context guidance', () => {
    const result = describeRecorderError(new RecorderError('audio_worklet_unavailable', 'raw'));
    expect(result.code).toBe('audio_worklet_unavailable');
    expect(result.message).toMatch(/AudioWorklet/);
    expect(result.hint).toMatch(/Single clip/);
  });

  it('falls back to recording_failed for unknown errors', () => {
    const result = describeRecorderError(new Error('boom'));
    expect(result.code).toBe('recording_failed');
  });

  it('does not call any network API', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    describeRecorderError(new RecorderError('mic_missing', 'raw'));
    expect(fetchSpy).not.toHaveBeenCalled();
    fetchSpy.mockRestore();
  });
});
