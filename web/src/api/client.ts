import type {
  AsrModelsResponse,
  AudioResponse,
  DemoResponse,
  ErrorEnvelope,
  HealthResponse,
  TranslateResponse,
} from './types';

export const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000';

const HEALTH_TIMEOUT_MS = 20_000;
const TRANSLATE_TIMEOUT_MS = 60_000;
const AUDIO_TIMEOUT_MS = 180_000;

export class ApiError extends Error {
  readonly code: string;
  readonly retryable: boolean;
  readonly status: number;

  constructor(code: string, message: string, options: { status?: number; retryable?: boolean } = {}) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = options.status ?? 0;
    this.retryable = options.retryable ?? false;
  }
}

export interface RequestOptions {
  signal?: AbortSignal;
}

export interface AnalyzeAudioOptions extends RequestOptions {
  /** Override the default 180 s single-clip timeout. */
  timeoutMs?: number;
  /** Optional paired live fields echoed back by the backend. */
  clientSegmentId?: string;
  sequence?: number;
  /** Explicit local ASR engine ID; omitted means the backend default (Whisper). */
  asrModel?: string;
}

export interface LinguaTwApi {
  readonly baseUrl: string;
  getHealth(options?: RequestOptions): Promise<HealthResponse>;
  getAsrModels(options?: RequestOptions): Promise<AsrModelsResponse>;
  analyzeAudio(audio: Blob, filename?: string, options?: AnalyzeAudioOptions): Promise<AudioResponse>;
  translate(text: string, options?: RequestOptions): Promise<TranslateResponse>;
  demo(index: number, options?: RequestOptions): Promise<DemoResponse>;
}

export type FetchLike = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export function normalizeBaseUrl(value: string | undefined | null): string {
  const trimmed = (value ?? '').trim().replace(/\/+$/, '');
  return trimmed || DEFAULT_API_BASE_URL;
}

async function toApiError(response: Response): Promise<ApiError> {
  let code = 'http_error';
  let message = `The local backend returned HTTP ${response.status}.`;
  let retryable = response.status >= 500;

  try {
    const body = (await response.json()) as Partial<ErrorEnvelope>;
    const detail = body?.error;
    if (detail && typeof detail.code === 'string' && typeof detail.message === 'string') {
      code = detail.code;
      message = detail.message;
      retryable = Boolean(detail.retryable);
    }
  } catch {
    // Non-JSON error body: keep the generic message and never surface raw HTML.
  }

  if (response.status === 404) {
    code = 'not_found';
    message = 'The local backend does not expose this endpoint. Check the backend version.';
    retryable = false;
  }
  return new ApiError(code, message, { status: response.status, retryable });
}

async function request<T>(
  fetchImpl: FetchLike,
  url: string,
  init: RequestInit,
  timeoutMs: number,
  baseUrl: string,
  options?: RequestOptions,
): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const external = options?.signal;
  const onExternalAbort = () => controller.abort();
  if (external) {
    if (external.aborted) {
      controller.abort();
    } else {
      external.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  let response: Response;
  try {
    response = await fetchImpl(url, { ...init, signal: controller.signal });
  } catch (error) {
    if (timedOut) {
      throw new ApiError('timeout', `The local backend at ${baseUrl} did not respond in time.`, {
        retryable: true,
      });
    }
    if (external?.aborted) {
      throw error;
    }
    throw new ApiError('backend_unreachable', `Could not reach the local backend at ${baseUrl}.`, {
      retryable: true,
    });
  } finally {
    clearTimeout(timer);
    external?.removeEventListener('abort', onExternalAbort);
  }

  if (!response.ok) {
    throw await toApiError(response);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError('invalid_response', 'The local backend returned a response that could not be read.', {
      status: response.status,
      retryable: true,
    });
  }
}

export function createApiClient(
  baseUrlInput: string | undefined,
  fetchImpl: FetchLike = (input, init) => globalThis.fetch(input, init),
): LinguaTwApi {
  const baseUrl = normalizeBaseUrl(baseUrlInput);
  const jsonHeaders = { Accept: 'application/json', 'Content-Type': 'application/json' };

  return {
    baseUrl,
    getHealth(options) {
      return request<HealthResponse>(
        fetchImpl,
        `${baseUrl}/health`,
        { method: 'GET', headers: { Accept: 'application/json' } },
        HEALTH_TIMEOUT_MS,
        baseUrl,
        options,
      );
    },
    getAsrModels(options) {
      return request<AsrModelsResponse>(
        fetchImpl,
        `${baseUrl}/models/asr`,
        { method: 'GET', headers: { Accept: 'application/json' } },
        HEALTH_TIMEOUT_MS,
        baseUrl,
        options,
      );
    },
    analyzeAudio(audio, filename = 'linguatw-recording.wav', options) {
      const form = new FormData();
      form.append('file', audio, filename);
      if (options?.clientSegmentId !== undefined) {
        form.append('client_segment_id', options.clientSegmentId);
      }
      if (options?.sequence !== undefined) {
        form.append('sequence', String(options.sequence));
      }
      const asrModel = options?.asrModel?.trim();
      if (asrModel) {
        form.append('asr_model', asrModel);
      }
      return request<AudioResponse>(
        fetchImpl,
        `${baseUrl}/audio`,
        { method: 'POST', headers: { Accept: 'application/json' }, body: form },
        options?.timeoutMs ?? AUDIO_TIMEOUT_MS,
        baseUrl,
        options,
      );
    },
    translate(text, options) {
      return request<TranslateResponse>(
        fetchImpl,
        `${baseUrl}/translate`,
        { method: 'POST', headers: jsonHeaders, body: JSON.stringify({ text }) },
        TRANSLATE_TIMEOUT_MS,
        baseUrl,
        options,
      );
    },
    demo(index, options) {
      return request<DemoResponse>(
        fetchImpl,
        `${baseUrl}/demo`,
        { method: 'POST', headers: jsonHeaders, body: JSON.stringify({ index }) },
        HEALTH_TIMEOUT_MS,
        baseUrl,
        options,
      );
    },
  };
}
