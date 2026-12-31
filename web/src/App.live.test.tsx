import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ApiError, type AnalyzeAudioOptions, type LinguaTwApi } from './api/client';
import type {
  AsrEngineInfo,
  AsrModelsResponse,
  AudioResponse,
  HealthResponse,
  ModelStatus,
} from './api/types';
import type {
  LiveCapture,
  LiveCaptureOptions,
  LiveSegment,
  StartLiveCapture,
} from './audio/live';
import { RecorderError } from './audio/recorder';
import { LIVE_SESSION_MAX_MS } from './live/types';

const BASE_URL = 'http://127.0.0.1:8000';

const READY_ASR: ModelStatus = {
  id: 'openai/whisper-small',
  revision: 'rev-asr',
  installed: true,
  dependencies_available: true,
  loaded: false,
  ready: true,
  state: 'ready',
};

const READY_TRANSLATION: ModelStatus = {
  id: 'agentlans/zhtw-en',
  revision: 'rev-mt',
  installed: true,
  dependencies_available: true,
  loaded: false,
  ready: true,
  state: 'ready',
};

function makeHealth(overrides: Partial<HealthResponse> = {}): HealthResponse {
  return {
    status: 'ok',
    service: 'linguatw-backend',
    version: '0.1.0',
    mode: 'local',
    models_ready: true,
    setup_required: false,
    download_allowed: false,
    setup_command: 'python -m linguatw.setup_models',
    models: { asr: READY_ASR, translation: READY_TRANSLATION },
    device: { requested: 'auto', resolved: 'cpu' },
    ...overrides,
  };
}

function liveResponse(
  options?: AnalyzeAudioOptions,
  overrides: Partial<AudioResponse> = {},
): AudioResponse {
  const sequence = options?.sequence ?? 0;
  return {
    mode: 'local',
    transcript_zh_tw: `第 ${sequence + 1} 句中文`,
    translation_en: `English sentence ${sequence + 1}`,
    asr_model: 'openai/whisper-small',
    translation_model: 'agentlans/zhtw-en',
    audio_duration_ms: 1300,
    traditional_conversion: 'opencc-s2twp',
    timing_ms: { decode: 2, asr: 110, translation: 43, total: 155 },
    client_segment_id: options?.clientSegmentId ?? null,
    sequence: options?.sequence ?? null,
    ...overrides,
  };
}

type AnalyzeImpl = (
  audio: Blob,
  filename?: string,
  options?: AnalyzeAudioOptions,
) => Promise<AudioResponse>;

function makeEngine(overrides: Partial<AsrEngineInfo> = {}): AsrEngineInfo {
  return {
    id: 'whisper-small',
    name: 'Whisper Small',
    family: 'Whisper',
    runtime: 'PyTorch + Transformers',
    language: 'zh (Mandarin), converted to zh-TW with OpenCC s2twp',
    script: 'Traditional Chinese (Taiwan) after normalization',
    offline: true,
    download_bytes: 966995080,
    download_label: '~967 MB model weights',
    ram_note: 'Not measured locally',
    source: 'openai/whisper-small@rev',
    license: 'Apache-2.0',
    attribution: 'OpenAI Whisper',
    installed: true,
    dependencies_available: true,
    loaded: false,
    ready: true,
    state: 'ready',
    setup: 'python -m linguatw.setup_models',
    ...overrides,
  };
}

const TINY_ENGINE: AsrEngineInfo = makeEngine({
  id: 'tinyasr-zh-traditional',
  name: 'TinyASR Chinese (Traditional)',
  family: 'TinyASR (Zipformer INT4)',
  runtime: 'TinyASR native library (pinned C API)',
  language: 'zh-Hant (Mandarin; Taiwan accents not yet evaluated)',
  script: 'Traditional Chinese',
  download_bytes: 39185289,
  download_label: '~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)',
  ram_note: '~120 MiB upstream estimate; not measured locally',
  source: 'TelegramMessenger/TinyASR@rev models/zh.tzf.gz + models/silero_vad.onnx.gz',
  license: 'Apache-2.0 (engine/model), MIT (Silero VAD); YODAS v3 CC BY 3.0 attribution',
  attribution: 'TinyASR (dkaraush/tinyasr), TelegramMessenger/TinyASR, Silero VAD, YODAS v3',
  setup: 'python -m linguatw.setup_models --with-tinyasr',
});

function makeAsrModels(): AsrModelsResponse {
  return { default: 'whisper-small', engines: [makeEngine(), TINY_ENGINE] };
}

function makeApi(
  overrides: {
    analyzeAudio?: AnalyzeImpl;
    getHealth?: () => Promise<HealthResponse>;
    getAsrModels?: () => Promise<AsrModelsResponse>;
  } = {},
) {
  const getHealth = vi.fn(overrides.getHealth ?? (async () => makeHealth()));
  const getAsrModels = vi.fn(overrides.getAsrModels ?? (async () => makeAsrModels()));
  const analyzeAudio = vi.fn(
    overrides.analyzeAudio ?? (async (_audio, _filename, options) => liveResponse(options)),
  );
  const translate = vi.fn(async () => {
    throw new Error('not used in live tests');
  });
  const demo = vi.fn(async () => {
    throw new Error('not used in live tests');
  });
  const api: LinguaTwApi = {
    baseUrl: BASE_URL,
    getHealth,
    getAsrModels,
    analyzeAudio,
    translate,
    demo,
  };
  return { api, getHealth, getAsrModels, analyzeAudio, translate, demo };
}

interface Gate<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function deferred<T>(): Gate<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function wavBlob(): Blob {
  return new Blob([new Uint8Array(44)], { type: 'audio/wav' });
}

function makeLiveHarness() {
  let options: LiveCaptureOptions | null = null;
  const stopHook: { current: null | (() => Promise<void> | void) } = { current: null };
  const stop = vi.fn(async () => {
    if (stopHook.current) {
      await stopHook.current();
    }
  });
  const cancel = vi.fn(async () => undefined);

  const startLiveCapture = vi.fn<StartLiveCapture>(async (opts) => {
    options = opts;
    const capture: LiveCapture = {
      sessionId: opts.sessionId,
      sampleRate: 16_000,
      stop,
      cancel,
    };
    return capture;
  });

  const emit = (sequence: number, overrides: Partial<LiveSegment> = {}): LiveSegment => {
    if (!options) {
      throw new Error('live capture has not been started');
    }
    const segment: LiveSegment = {
      clientSegmentId: `live-${options.sessionId}-${sequence}`,
      sequence,
      blob: wavBlob(),
      activeSpeechMs: 900,
      durationMs: 1300,
      sessionElapsedMs: 2100 + sequence * 1000,
      ...overrides,
    };
    options.onSegment(segment);
    return segment;
  };

  return {
    startLiveCapture,
    stop,
    cancel,
    stopHook,
    emit,
    get options() {
      return options;
    },
  };
}

function liveRegion(): HTMLElement {
  const node = document.querySelector('.sr-only[role="status"]');
  if (!node) {
    throw new Error('live region not found');
  }
  return node as HTMLElement;
}

function setVisibility(state: 'visible' | 'hidden'): () => void {
  const original = Object.getOwnPropertyDescriptor(document, 'visibilityState');
  Object.defineProperty(document, 'visibilityState', {
    value: state,
    configurable: true,
  });
  return () => {
    if (original) {
      Object.defineProperty(document, 'visibilityState', original);
    } else {
      Reflect.deleteProperty(document as unknown as Record<string, unknown>, 'visibilityState');
    }
  };
}

async function startLiveSession(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText('Local · Ready');
  await user.click(screen.getByRole('button', { name: /Live beta/ }));
  await user.click(screen.getByRole('button', { name: /Start listening/ }));
  await screen.findByRole('button', { name: /Stop listening/ });
}

let restoreVisibility: (() => void) | null = null;

afterEach(() => {
  restoreVisibility?.();
  restoreVisibility = null;
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('App — live feature flag and mobile dock toggle', () => {
  it('hides Live toggle behind the build flag and keeps Single clip as the default', async () => {
    const { api, analyzeAudio } = makeApi();
    const user = userEvent.setup();

    const first = render(<App api={api} apiBaseUrl={BASE_URL} liveModeEnabled={false} />);
    await screen.findByText('Local · Ready');
    expect(screen.queryByRole('button', { name: /Live beta/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeInTheDocument();
    first.unmount();

    const harness = makeLiveHarness();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await screen.findByText('Local · Ready');
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Live beta/ }));
    expect(screen.getByRole('button', { name: /Start listening/ })).toBeEnabled();

    await user.click(screen.getByRole('button', { name: 'Single clip' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeInTheDocument();

    expect(harness.startLiveCapture).not.toHaveBeenCalled();
    expect(analyzeAudio).not.toHaveBeenCalled();
  });
});

describe('App — live session flow (mobile UI)', () => {
  it('shows cold-start banner, backlog warning banner, ordered numbered cards, and stops cleanly', async () => {
    const gates: Gate<AudioResponse>[] = [];
    const { api, analyzeAudio } = makeApi({
      analyzeAudio: (_audio, _filename, options) => {
        const gate = deferred<AudioResponse>();
        gates.push(gate);
        void options;
        return gate.promise;
      },
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await startLiveSession(user);

    expect(screen.getByText('Listening…')).toBeInTheDocument();
    expect(screen.getByText('Local · Mic active')).toBeInTheDocument();
    expect(screen.getByRole('timer', { name: 'Live session time' })).toHaveTextContent('0:00 / 10:00 · 0/60');

    const emitted: LiveSegment[] = [];
    await act(async () => {
      emitted.push(harness.emit(0));
    });
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Warming up models')).toBeInTheDocument();

    await act(async () => {
      emitted.push(harness.emit(1));
      emitted.push(harness.emit(2));
    });
    expect(screen.getByText('2 queued — backend is busy')).toBeInTheDocument();
    expect(screen.getByText('2 / 4')).toBeInTheDocument();

    await act(async () => {
      gates[0]!.resolve(liveResponse(analyzeAudio.mock.calls[0]![2]));
    });
    const firstCard = (await screen.findByText('第 1 句中文')).closest('article')!;
    expect(firstCard).toHaveAttribute('data-sequence', '0');
    expect(within(firstCard).getByText('#1')).toBeInTheDocument();
    expect(within(firstCard).getByText('Live')).toBeInTheDocument();
    expect(within(firstCard).getByText('English sentence 1')).toBeInTheDocument();
    await user.click(within(firstCard).getByRole('button', { name: 'Details' }));
    expect(within(firstCard).getByText('seq 0')).toBeInTheDocument();
    expect(within(firstCard).getByText('1300 ms audio')).toBeInTheDocument();
    expect(within(firstCard).getByText('155 ms infer')).toBeInTheDocument();
    expect(within(firstCard).getByText('OpenCC s2twp')).toBeInTheDocument();
    expect(emitted[0]!.blob).toBeNull();
    await waitFor(() => expect(liveRegion()).toHaveTextContent('Live segment 1 translated.'));

    await act(async () => {
      gates[1]!.resolve(liveResponse(analyzeAudio.mock.calls[1]![2]));
    });
    await screen.findByText('第 2 句中文');

    await act(async () => {
      gates[2]!.resolve(liveResponse(analyzeAudio.mock.calls[2]![2]));
    });
    await screen.findByText('第 3 句中文');

    // Default mobile order is newest at bottom.
    const cards = screen.getAllByRole('article');
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveAttribute('data-sequence', '0');
    expect(cards[1]).toHaveAttribute('data-sequence', '1');
    expect(cards[2]).toHaveAttribute('data-sequence', '2');

    await user.click(screen.getByRole('button', { name: /Stop listening/ }));
    await waitFor(() => expect(harness.stop).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByText('Local · Ready')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /Start listening/ })).toBeEnabled();
  });

  it('skips no_speech segments without leaving card number gaps', async () => {
    const { api, analyzeAudio } = makeApi({
      analyzeAudio: async (_audio, _filename, options) => {
        if (options?.sequence === 0) {
          throw new ApiError('no_speech', 'No speech detected in the audio.', { status: 422 });
        }
        return liveResponse(options);
      },
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await startLiveSession(user);

    await act(async () => {
      harness.emit(0);
    });
    await waitFor(() => expect(screen.getByText('1 silent skipped')).toBeInTheDocument());
    expect(screen.queryByRole('article')).not.toBeInTheDocument();

    await act(async () => {
      harness.emit(1);
    });
    const card = (await screen.findByText('第 2 句中文')).closest('article')!;
    expect(card).toHaveAttribute('data-sequence', '1');
    expect(within(card).getByText('#1')).toBeInTheDocument();
    expect(analyzeAudio).toHaveBeenCalledTimes(2);
  });

  it('stops on visibilitychange, shows hidden_stopped banner with OK button, and aborts queued work', async () => {
    let aborted = false;
    const { api } = makeApi({
      analyzeAudio: (_audio, _filename, options) =>
        new Promise<AudioResponse>((_resolve, reject) => {
          options?.signal?.addEventListener('abort', () => {
            aborted = true;
            reject(new DOMException('Aborted', 'AbortError'));
          });
        }),
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await startLiveSession(user);
    const segment = harness.emit(0);

    restoreVisibility = setVisibility('hidden');
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    expect(harness.cancel).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(aborted).toBe(true));
    expect(segment.blob).toBeNull();
    expect(screen.getByText('Listening stopped')).toBeInTheDocument();
    expect(screen.getByText('Listening stopped because this tab was hidden.')).toBeInTheDocument();
    expect(screen.getByText('Mic released · tap Start to resume')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'OK' }));
    expect(screen.queryByText('Listening stopped')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Start listening/ })).toBeEnabled();
  });

  it('stops without retrying on timeout and lets Retry start a fresh session', async () => {
    let failFirst = true;
    const { api, analyzeAudio } = makeApi({
      analyzeAudio: async (_audio, _filename, options) => {
        if (failFirst) {
          failFirst = false;
          throw new ApiError('timeout', 'The local backend did not respond in time.', {
            retryable: true,
          });
        }
        return liveResponse(options);
      },
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await startLiveSession(user);

    await act(async () => {
      harness.emit(0);
    });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Live session stopped');
    expect(alert).toHaveTextContent('Backend timed out — try again shortly.');
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(harness.cancel).toHaveBeenCalledTimes(1);

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await screen.findByRole('button', { name: /Stop listening/ });
    expect(harness.startLiveCapture).toHaveBeenCalledTimes(2);
  });

  it('supports manual Stop draining and Cancel aborting the in-flight request', async () => {
    const gates: Array<Gate<AudioResponse> & { aborted: () => boolean }> = [];
    const { api } = makeApi({
      analyzeAudio: (_audio, _filename, options) => {
        const gate = deferred<AudioResponse>();
        let aborted = false;
        options?.signal?.addEventListener('abort', () => {
          aborted = true;
          gate.reject(new DOMException('Aborted', 'AbortError'));
        });
        gates.push({ ...gate, aborted: () => aborted });
        return gate.promise;
      },
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );
    await startLiveSession(user);

    const segment = harness.emit(0);
    await user.click(screen.getByRole('button', { name: /Stop listening/ }));
    expect(await screen.findByRole('button', { name: 'Finishing last clip…' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(gates[0]!.aborted()).toBe(true));
    expect(segment.blob).toBeNull();
    expect(screen.getByRole('button', { name: /Start listening/ })).toBeEnabled();
  });

  it('reports denied mic permission and handles 10-minute session auto-stop', async () => {
    const { api } = makeApi();
    const harness = makeLiveHarness();
    harness.startLiveCapture.mockRejectedValueOnce(new RecorderError('mic_denied', 'denied'));
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Live beta/ }));
    await user.click(screen.getByRole('button', { name: /Start listening/ }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Microphone permission was denied.');

    let now = 1000;
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    const ticker: { handler: (() => void) | null } = { handler: null };
    let intervalCalls = 0;
    vi.spyOn(window, 'setInterval').mockImplementation(((handler: TimerHandler, delay?: number) => {
      if (delay === 250) {
        ticker.handler = handler as () => void;
      }
      intervalCalls += 1;
      return intervalCalls as unknown as number;
    }) as typeof window.setInterval);
    vi.spyOn(window, 'clearInterval').mockImplementation(() => undefined);

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await screen.findByRole('button', { name: /Stop listening/ });

    now = 1000 + LIVE_SESSION_MAX_MS + 500;
    await act(async () => {
      ticker.handler?.();
    });
    await waitFor(() => expect(harness.stop).toHaveBeenCalledTimes(1));
  });

  it('uses the selected TinyASR engine for live segments and shows engine metadata on the card', async () => {
    const tinyResult = (options?: AnalyzeAudioOptions): AudioResponse =>
      liveResponse(options, {
        asr_model: 'tinyasr-zh-traditional',
        asr_engine: 'tinyasr-zh-traditional',
        asr_engine_name: 'TinyASR Chinese (Traditional)',
        asr_runtime: 'TinyASR native library (pinned C API)',
      });
    const { api, analyzeAudio, getAsrModels } = makeApi({
      getAsrModels: async () => makeAsrModels(),
      analyzeAudio: async (_audio, _filename, options) => tinyResult(options),
    });
    const harness = makeLiveHarness();
    const user = userEvent.setup();
    render(
      <App
        api={api}
        apiBaseUrl={BASE_URL}
        liveModeEnabled
        startLiveCapture={harness.startLiveCapture}
      />,
    );

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: 'Settings and privacy' }));
    const dialog = screen.getByRole('dialog', { name: 'Settings and privacy' });
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );
    expect(getAsrModels).toHaveBeenCalledTimes(2);
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));

    await user.click(screen.getByRole('button', { name: /Live beta/ }));
    await user.click(screen.getByRole('button', { name: /Start listening/ }));
    await screen.findByRole('button', { name: /Stop listening/ });

    await act(async () => {
      harness.emit(0);
    });
    const card = (await screen.findByText('第 1 句中文')).closest('article')!;
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(analyzeAudio.mock.calls[0]![2]).toMatchObject({
      asrModel: 'tinyasr-zh-traditional',
      sequence: 0,
      clientSegmentId: expect.stringMatching(/^live-/),
    });
    await user.click(within(card).getByRole('button', { name: 'Details' }));
    expect(within(card).getByText('ASR: TinyASR Chinese (Traditional)')).toBeInTheDocument();
    expect(within(card).getByText('TinyASR native library (pinned C API)')).toBeInTheDocument();
    expect(within(card).queryByText(/openai\/whisper-small/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Settings and privacy' }));
    const reopened = screen.getByRole('dialog', { name: 'Settings and privacy' });
    const option = within(reopened)
      .getByRole('radio', { name: 'TinyASR Chinese (Traditional)' })
      .closest('label')!;
    await waitFor(() => expect(within(option).getByText('Ready')).toBeInTheDocument());
    expect(within(option).queryByText('Loading')).not.toBeInTheDocument();
    await user.click(within(reopened).getByRole('button', { name: 'Close settings' }));

    await user.click(screen.getByRole('button', { name: /Stop listening/ }));
    await waitFor(() => expect(harness.stop).toHaveBeenCalledTimes(1));
  });
});
