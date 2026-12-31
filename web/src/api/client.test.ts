import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  createApiClient,
  normalizeBaseUrl,
  type FetchLike,
} from './client';
import type { AudioResponse, HealthResponse } from './types';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const healthBody: HealthResponse = {
  status: 'ok',
  service: 'linguatw-backend',
  version: '0.1.0',
  mode: 'local',
  models_ready: true,
  setup_required: false,
  download_allowed: false,
  setup_command: 'python -m linguatw.setup_models',
  models: {
    asr: {
      id: 'openai/whisper-small',
      revision: 'rev',
      installed: true,
      dependencies_available: true,
      loaded: false,
      ready: true,
      state: 'ready',
    },
    translation: {
      id: 'agentlans/zhtw-en',
      revision: 'rev',
      installed: true,
      dependencies_available: true,
      loaded: false,
      ready: true,
      state: 'ready',
    },
  },
  device: { requested: 'auto', resolved: 'cpu' },
};

const audioBody: AudioResponse = {
  mode: 'local',
  transcript_zh_tw: '請問，捷運站怎麼走？',
  translation_en: 'Excuse me, how do I get to the MRT station?',
  asr_model: 'openai/whisper-small',
  translation_model: 'agentlans/zhtw-en',
  audio_duration_ms: 1200,
  traditional_conversion: 'opencc-s2twp',
  timing_ms: { decode: 1, asr: 100, translation: 50, total: 155 },
};

describe('normalizeBaseUrl', () => {
  it('trims whitespace and trailing slashes', () => {
    expect(normalizeBaseUrl(' http://192.168.1.20:8000/// ')).toBe('http://192.168.1.20:8000');
  });

  it('falls back to the documented local default', () => {
    expect(normalizeBaseUrl('')).toBe('http://127.0.0.1:8000');
    expect(normalizeBaseUrl(undefined)).toBe('http://127.0.0.1:8000');
  });
});

describe('createApiClient', () => {
  it('calls /health with GET and parses the typed response', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => jsonResponse(healthBody));
    const api = createApiClient('http://127.0.0.1:8000/', fetchMock);
    const health = await api.getHealth();
    expect(health).toEqual(healthBody);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8000/health');
    expect(init?.method).toBe('GET');
    expect(api.baseUrl).toBe('http://127.0.0.1:8000');
  });

  it('calls GET /models/asr and returns the typed local engine catalog', async () => {
    const models = {
      default: 'whisper-small',
      engines: [
        {
          id: 'whisper-small',
          name: 'Whisper Small',
          family: 'Whisper',
          runtime: 'PyTorch + Transformers',
          language: 'zh (Mandarin)',
          script: 'Traditional Chinese',
          offline: true,
          download_bytes: 966995080,
          download_label: '~967 MB',
          ram_note: 'Not measured locally',
          source: 'openai/whisper-small@rev',
          license: 'Apache-2.0',
          attribution: 'OpenAI Whisper',
          installed: true,
          dependencies_available: true,
          loaded: false,
          ready: true,
          state: 'ready' as const,
          setup: 'python -m linguatw.setup_models',
        },
      ],
    };
    const fetchMock = vi.fn<FetchLike>(async () => jsonResponse(models));
    const api = createApiClient('http://127.0.0.1:8000/', fetchMock);

    expect(await api.getAsrModels()).toEqual(models);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8000/models/asr');
    expect(init?.method).toBe('GET');
    expect(new Headers(init?.headers).get('accept')).toBe('application/json');
  });

  it('appends a trimmed asr_model field only when explicitly selected', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => jsonResponse(audioBody));
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const blob = new Blob(['RIFF'], { type: 'audio/wav' });

    await api.analyzeAudio(blob, 'clip.wav', { asrModel: '  tinyasr-zh-traditional  ' });
    const explicitForm = fetchMock.mock.calls[0]![1]?.body as FormData;
    expect(explicitForm.get('asr_model')).toBe('tinyasr-zh-traditional');

    await api.analyzeAudio(blob, 'clip.wav', { asrModel: '   ' });
    const blankForm = fetchMock.mock.calls[1]![1]?.body as FormData;
    expect(blankForm.has('asr_model')).toBe(false);

    await api.analyzeAudio(blob, 'clip.wav');
    const omittedForm = fetchMock.mock.calls[2]![1]?.body as FormData;
    expect(omittedForm.has('asr_model')).toBe(false);
  });

  it('uploads audio as multipart field "file" with a WAV filename and no manual content type', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => jsonResponse(audioBody));
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const blob = new Blob(['RIFF'], { type: 'audio/wav' });
    const result = await api.analyzeAudio(blob, 'clip.wav');
    expect(result).toEqual(audioBody);

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8000/audio');
    expect(init?.method).toBe('POST');
    expect(init?.body).toBeInstanceOf(FormData);
    const headers = new Headers(init?.headers);
    expect(headers.has('content-type')).toBe(false);
    const file = (init?.body as FormData).get('file');
    expect(file).toBeInstanceOf(File);
    expect((file as File).name).toBe('clip.wav');
    expect((file as File).type).toBe('audio/wav');
    // Single clip requests omit the optional paired live fields.
    expect((init?.body as FormData).has('client_segment_id')).toBe(false);
    expect((init?.body as FormData).has('sequence')).toBe(false);
  });

  it('appends the paired client_segment_id and sequence live fields when supplied', async () => {
    const liveBody: AudioResponse = {
      ...audioBody,
      client_segment_id: 'live-session-7',
      sequence: 7,
    };
    const fetchMock = vi.fn<FetchLike>(async () => jsonResponse(liveBody));
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const blob = new Blob(['RIFF'], { type: 'audio/wav' });

    const result = await api.analyzeAudio(blob, 'linguatw-live-7.wav', {
      clientSegmentId: 'live-session-7',
      sequence: 7,
      timeoutMs: 30_000,
    });

    expect(result.client_segment_id).toBe('live-session-7');
    expect(result.sequence).toBe(7);
    const [, init] = fetchMock.mock.calls[0]!;
    const form = init?.body as FormData;
    expect(form.get('client_segment_id')).toBe('live-session-7');
    expect(form.get('sequence')).toBe('7');
    expect((form.get('file') as File).name).toBe('linguatw-live-7.wav');
  });

  it('honours a per-request timeout by aborting the underlying request', async () => {
    vi.useFakeTimers();
    let aborted = false;
    const fetchMock = vi.fn<FetchLike>((_input, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          aborted = true;
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const caught = api
      .analyzeAudio(new Blob(['RIFF'], { type: 'audio/wav' }), 'live.wav', { timeoutMs: 50 })
      .catch((error: unknown) => error);

    await vi.advanceTimersByTimeAsync(49);
    expect(aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    const error = await caught;

    expect(aborted).toBe(true);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: 'timeout', retryable: true });
  });

  it('aborts via an external signal without converting it into a reachability error', async () => {
    let aborted = false;
    const fetchMock = vi.fn<FetchLike>((_input, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          aborted = true;
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const controller = new AbortController();
    const caught = api
      .analyzeAudio(new Blob(['RIFF'], { type: 'audio/wav' }), 'live.wav', {
        signal: controller.signal,
      })
      .catch((error: unknown) => error);

    controller.abort();
    const error = await caught;

    expect(aborted).toBe(true);
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it('sends JSON for /translate and /demo', async () => {
    const fetchMock = vi
      .fn<FetchLike>()
      .mockResolvedValueOnce(
        jsonResponse({
          mode: 'local',
          input_text: '你好',
          translation_en: 'Hello',
          model: 'agentlans/zhtw-en',
          timing_ms: { total: 5 },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          mode: 'demo',
          demo: true,
          transcript_zh_tw: '這個多少錢？',
          translation_en: 'How much is this?',
          index: 2,
          total_phrases: 8,
          note: 'Demo phrasebook only.',
        }),
      );
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);

    const translated = await api.translate('你好');
    expect(translated.translation_en).toBe('Hello');
    const [translateUrl, translateInit] = fetchMock.mock.calls[0]!;
    expect(translateUrl).toBe('http://127.0.0.1:8000/translate');
    expect(translateInit?.method).toBe('POST');
    expect(JSON.parse(String(translateInit?.body))).toEqual({ text: '你好' });
    expect(new Headers(translateInit?.headers).get('content-type')).toBe('application/json');

    const demo = await api.demo(2);
    expect(demo.mode).toBe('demo');
    const [demoUrl, demoInit] = fetchMock.mock.calls[1]!;
    expect(demoUrl).toBe('http://127.0.0.1:8000/demo');
    expect(JSON.parse(String(demoInit?.body))).toEqual({ index: 2 });
  });

  it('maps structured backend errors to ApiError without losing code or retryability', async () => {
    const fetchMock = vi.fn<FetchLike>(async () =>
      jsonResponse(
        {
          error: {
            code: 'model_not_installed',
            message: 'The asr model is not installed.',
            retryable: false,
          },
        },
        503,
      ),
    );
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const error = await api.getHealth().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      code: 'model_not_installed',
      message: 'The asr model is not installed.',
      retryable: false,
      status: 503,
    });
  });

  it('falls back to a generic error for non-JSON error bodies', async () => {
    const fetchMock = vi.fn<FetchLike>(
      async () =>
        new Response('<html>Internal Server Error at C:\\secret\\path</html>', {
          status: 500,
          headers: { 'Content-Type': 'text/html' },
        }),
    );
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const error = (await api.getHealth().catch((caught: unknown) => caught)) as ApiError;
    expect(error.code).toBe('http_error');
    expect(error.status).toBe(500);
    expect(error.retryable).toBe(true);
    expect(error.message).not.toContain('secret');
  });

  it('maps 404 to not_found', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => new Response('missing', { status: 404 }));
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const error = (await api.getHealth().catch((caught: unknown) => caught)) as ApiError;
    expect(error.code).toBe('not_found');
    expect(error.retryable).toBe(false);
  });

  it('maps network failures to backend_unreachable with the configured URL', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => {
      throw new TypeError('Failed to fetch');
    });
    const api = createApiClient('http://192.168.1.20:8000', fetchMock);
    const error = (await api.getHealth().catch((caught: unknown) => caught)) as ApiError;
    expect(error.code).toBe('backend_unreachable');
    expect(error.retryable).toBe(true);
    expect(error.message).toContain('http://192.168.1.20:8000');
  });

  it('reports invalid JSON responses instead of throwing a raw SyntaxError', async () => {
    const fetchMock = vi.fn<FetchLike>(async () => new Response('not json', { status: 200 }));
    const api = createApiClient('http://127.0.0.1:8000', fetchMock);
    const error = (await api.getHealth().catch((caught: unknown) => caught)) as ApiError;
    expect(error.code).toBe('invalid_response');
    expect(error.retryable).toBe(true);
  });
});

afterEach(() => {
  vi.useRealTimers();
});
