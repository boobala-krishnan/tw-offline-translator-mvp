import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ApiError, type LinguaTwApi } from './api/client';
import type {
  AsrEngineInfo,
  AsrModelsResponse,
  AudioResponse,
  HealthResponse,
  ModelStatus,
} from './api/types';
import { RecorderError, type ActiveRecording, type StartRecording } from './audio/recorder';

const BASE_URL = 'http://127.0.0.1:8000';

const READY_ASR: ModelStatus = {
  id: 'openai/whisper-small',
  revision: '973afd24965f72e36ca33b3055d56a652f456b4d',
  installed: true,
  dependencies_available: true,
  loaded: false,
  ready: true,
  state: 'ready',
};

const READY_TRANSLATION: ModelStatus = {
  id: 'agentlans/zhtw-en',
  revision: 'b7e27028edf948c41bb9ddf7253c25b9fb8dbd9a',
  installed: true,
  dependencies_available: true,
  loaded: false,
  ready: true,
  state: 'ready',
};

function makeWhisperEngine(overrides: Partial<AsrEngineInfo> = {}): AsrEngineInfo {
  return {
    id: 'whisper-small',
    name: 'Whisper Small',
    family: 'Whisper',
    runtime: 'PyTorch + Transformers',
    language: 'zh (Mandarin), converted to zh-TW with OpenCC s2twp',
    script: 'Traditional Chinese (Taiwan) after normalization',
    offline: true,
    download_bytes: 966995080,
    download_label: '~967 MB model weights (plus tokenizer/config files)',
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

function makeTinyEngine(overrides: Partial<AsrEngineInfo> = {}): AsrEngineInfo {
  const installed = overrides.installed ?? false;
  const runtimeUnavailable = overrides.state === 'runtime_unavailable';
  const ready = installed && !runtimeUnavailable;
  return {
    id: 'tinyasr-zh-traditional',
    name: 'TinyASR Chinese (Traditional)',
    family: 'TinyASR (Zipformer INT4)',
    runtime: 'TinyASR native library (pinned C API)',
    language: 'zh-Hant (Mandarin; Taiwan accents not yet evaluated)',
    script: 'Traditional Chinese',
    offline: true,
    download_bytes: 39185289,
    download_label: '~37.4 MiB compressed (zh pack 35.5 MiB + Silero VAD 1.85 MiB)',
    ram_note: '~120 MiB upstream estimate; not measured locally',
    source: 'TelegramMessenger/TinyASR@rev models/zh.tzf.gz + models/silero_vad.onnx.gz',
    license: 'Apache-2.0 (engine/model), MIT (Silero VAD); YODAS v3 CC BY 3.0 attribution',
    attribution: 'TinyASR (dkaraush/tinyasr), TelegramMessenger/TinyASR, Silero VAD, YODAS v3',
    installed: ready,
    dependencies_available: !runtimeUnavailable,
    loaded: false,
    ready,
    state: runtimeUnavailable ? 'runtime_unavailable' : installed ? 'ready' : 'not_installed',
    setup: 'python -m linguatw.setup_models --with-tinyasr',
    ...overrides,
  };
}

function makeAsrModels(engines?: AsrEngineInfo[]): AsrModelsResponse {
  return {
    default: 'whisper-small',
    engines: engines ?? [makeWhisperEngine(), makeTinyEngine()],
  };
}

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

const AUDIO_RESULT: AudioResponse = {
  mode: 'local',
  transcript_zh_tw: '請問，捷運站怎麼走？',
  translation_en: 'Excuse me, how do I get to the MRT station?',
  asr_model: 'openai/whisper-small',
  translation_model: 'agentlans/zhtw-en',
  audio_duration_ms: 1200,
  traditional_conversion: 'opencc-s2twp',
  timing_ms: { decode: 2, asr: 110, translation: 43, total: 155 },
};

interface FakeApiOverrides {
  getHealth?: () => Promise<HealthResponse>;
  getAsrModels?: () => Promise<AsrModelsResponse>;
  analyzeAudio?: (audio: Blob, filename?: string) => Promise<AudioResponse>;
}

function makeApi(overrides: FakeApiOverrides = {}) {
  const getHealth = vi.fn(overrides.getHealth ?? (async () => makeHealth()));
  const getAsrModels = vi.fn(overrides.getAsrModels ?? (async () => makeAsrModels()));
  const analyzeAudio = vi.fn(overrides.analyzeAudio ?? (async () => AUDIO_RESULT));
  const translate = vi.fn(async () => {
    throw new Error('not used in these tests');
  });
  const demo = vi.fn(async () => {
    throw new Error('not used in these tests');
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

function makeWavBlob(): Blob {
  return new Blob([new Uint8Array(44)], { type: 'audio/wav' });
}

function makeRecorder() {
  const blob = makeWavBlob();
  const stop = vi.fn(async () => blob);
  const cancel = vi.fn(async () => undefined);
  const active: ActiveRecording = { stop, cancel };
  const startRecording = vi.fn<StartRecording>(async () => active);
  return { blob, stop, cancel, startRecording };
}

async function openSettings(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'Settings and privacy' }));
  return screen.getByRole('dialog', { name: 'Settings and privacy' });
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.documentElement.classList.remove('dark');
});

describe('App — mobile shell and local backend readiness', () => {
  it('checks /health on mount, updates the TopBar status pill, and exposes details in SettingsSheet', async () => {
    let resolveHealth!: (health: HealthResponse) => void;
    const pending = new Promise<HealthResponse>((resolve) => {
      resolveHealth = resolve;
    });
    const { api, getHealth } = makeApi({ getHealth: () => pending });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    expect(screen.getByText('Local · Checking…')).toBeInTheDocument();
    const recordBtn = screen.getByRole('button', { name: /Record single clip/ });
    expect(recordBtn).toBeDisabled();

    await act(async () => {
      resolveHealth(makeHealth());
    });

    expect(await screen.findByText('Local · Ready')).toBeInTheDocument();
    expect(getHealth).toHaveBeenCalledTimes(1);
    expect(recordBtn).toBeEnabled();

    const dialog = await openSettings(user);
    expect(within(dialog).getByText('Settings & Privacy')).toBeInTheDocument();
    expect(within(dialog).getByText('Models ready')).toBeInTheDocument();
    expect(within(dialog).getByText('No cloud inference or translation fallback')).toBeInTheDocument();
    expect(within(dialog).getByText('No telemetry, analytics, ads, or remote fonts')).toBeInTheDocument();
    expect(within(dialog).getAllByText(/adb reverse/).length).toBeGreaterThanOrEqual(1);

    const details = within(dialog).getByText('Model details').closest('details');
    expect(details).not.toHaveAttribute('open');
    expect(within(details as HTMLElement).getByText('openai/whisper-small')).toBeInTheDocument();
    expect(within(details as HTMLElement).getByText('agentlans/zhtw-en')).toBeInTheDocument();
  });

  it('disables recording when models are not ready and allows re-checking from Settings', async () => {
    const health = makeHealth({
      status: 'degraded',
      models_ready: false,
      setup_required: true,
      models: {
        asr: { ...READY_ASR, dependencies_available: false, ready: false, state: 'runtime_unavailable' },
        translation: {
          ...READY_TRANSLATION,
          installed: false,
          ready: false,
          state: 'not_installed',
        },
      },
    });
    const { api, analyzeAudio, getHealth } = makeApi({
      getHealth: async () => health,
      getAsrModels: async () =>
        makeAsrModels([
          makeWhisperEngine({
            installed: false,
            dependencies_available: false,
            ready: false,
            state: 'runtime_unavailable',
          }),
          makeTinyEngine(),
        ]),
    });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    expect(await screen.findByText('Local · Not ready')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeDisabled();
    expect(screen.getByText(/Backend models are not ready yet/)).toBeInTheDocument();

    const dialog = await openSettings(user);
    expect(within(dialog).getByText('Models not ready')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Re-check connection' }));
    await waitFor(() => expect(getHealth).toHaveBeenCalledTimes(2));
    expect(analyzeAudio).not.toHaveBeenCalled();
  });

  it('toggles Appearance dark mode, Card order, and Show inference timings from SettingsSheet', async () => {
    const { api } = makeApi();
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const card = await screen.findByRole('article');
    expect(within(card).queryByText('1200 ms audio')).not.toBeInTheDocument();

    const dialog = await openSettings(user);
    expect(document.documentElement.classList.contains('dark')).toBe(false);

    await user.click(within(dialog).getByRole('button', { name: 'light' }));
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(within(dialog).getByRole('button', { name: 'dark' })).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Newest at bottom' }));
    expect(within(dialog).getByRole('button', { name: 'Newest first' })).toBeInTheDocument();

    await user.click(within(dialog).getByLabelText('Show inference timings'));
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('1 phrase · newest first')).toBeInTheDocument();
    expect(within(card).getByText('1200 ms audio')).toBeInTheDocument();
    expect(within(card).getByText('155 ms infer')).toBeInTheDocument();
    expect(within(card).getByText('OpenCC s2twp')).toBeInTheDocument();
  });
});

describe('App — local single-clip recording flow', () => {
  it('records a clip, renders a compact bilingual card with collapsible Details, and updates counts', async () => {
    const { api, analyzeAudio, getHealth } = makeApi();
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));

    expect(await screen.findByText('Recording — speak naturally')).toBeInTheDocument();
    expect(screen.getByText('Local · Mic active')).toBeInTheDocument();
    expect(screen.getByRole('timer', { name: 'Recording time' })).toHaveTextContent('0.0s / 12s');

    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const card = await screen.findByRole('article');
    expect(within(card).getByText(AUDIO_RESULT.transcript_zh_tw)).toBeInTheDocument();
    expect(within(card).getByText(AUDIO_RESULT.translation_en)).toBeInTheDocument();
    expect(within(card).getByText('#1')).toBeInTheDocument();
    expect(within(card).getByText('Clip')).toBeInTheDocument();
    expect(within(card).queryByText('1200 ms audio')).not.toBeInTheDocument();

    await user.click(within(card).getByRole('button', { name: 'Details' }));
    expect(within(card).getByText('1200 ms audio')).toBeInTheDocument();
    expect(within(card).getByText('155 ms infer')).toBeInTheDocument();
    expect(within(card).getByText('OpenCC s2twp')).toBeInTheDocument();

    await user.click(within(card).getByRole('button', { name: 'Hide' }));
    expect(within(card).queryByText('1200 ms audio')).not.toBeInTheDocument();

    expect(recorder.stop).toHaveBeenCalledTimes(1);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(analyzeAudio).toHaveBeenCalledWith(recorder.blob, 'linguatw-recording.wav');
    expect(getHealth).toHaveBeenCalledTimes(1);
    expect(screen.getByText('1 phrase · newest at bottom')).toBeInTheDocument();
  });

  it('clamps repetition-loop output and toggles Show full / Collapse', async () => {
    const loopText = 'hi Hi Hi Hi Hi Hi Hi Hi Hi Hi';
    const { api } = makeApi({
      analyzeAudio: async () => ({
        ...AUDIO_RESULT,
        translation_en: loopText,
        traditional_conversion: 'none',
      }),
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const card = await screen.findByRole('article');
    const enPara = within(card).getByText(loopText);
    expect(enPara).toHaveClass('line-clamp-2');

    const toggle = within(card).getByRole('button', { name: /Possible repetition/ });
    expect(toggle).toHaveTextContent('Show full');
    await user.click(toggle);
    expect(enPara).not.toHaveClass('line-clamp-2');
    expect(toggle).toHaveTextContent('Collapse');

    await user.click(within(card).getByRole('button', { name: 'Details' }));
    expect(within(card).getByText('Raw output')).toBeInTheDocument();
  });

  it('shows a recoverable error banner when mic permission is denied and allows dismissing it', async () => {
    const { api, analyzeAudio } = makeApi();
    const startRecording = vi.fn<StartRecording>(async () => {
      throw new RecorderError('mic_denied', 'denied');
    });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Microphone permission was denied.');
    expect(alert).toHaveTextContent(/browser settings/);
    expect(analyzeAudio).not.toHaveBeenCalled();

    await user.click(within(alert).getByRole('button', { name: 'Dismiss error' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('maps an upload failure to StatusBanner, offers Open Demo, and refreshes readiness', async () => {
    const notInstalled = makeHealth({
      status: 'degraded',
      models_ready: false,
      setup_required: true,
      models: {
        asr: { ...READY_ASR, installed: false, ready: false, state: 'not_installed' },
        translation: READY_TRANSLATION,
      },
    });
    let healthCalls = 0;
    let catalogCalls = 0;
    const { api } = makeApi({
      getHealth: async () => {
        healthCalls += 1;
        return healthCalls === 1 ? makeHealth() : notInstalled;
      },
      getAsrModels: async () => {
        catalogCalls += 1;
        return makeAsrModels([
          catalogCalls === 1
            ? makeWhisperEngine()
            : makeWhisperEngine({ installed: false, ready: false, state: 'not_installed' }),
          makeTinyEngine(),
        ]);
      },
      analyzeAudio: async () => {
        throw new ApiError('model_not_installed', 'The asr model is not installed.', {
          status: 503,
          retryable: false,
        });
      },
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The asr model is not installed.');
    expect(await screen.findByText('Local · Not ready')).toBeInTheDocument();
    expect(healthCalls).toBe(2);

    await user.click(within(alert).getByRole('button', { name: 'Open Demo' }));
    expect(await screen.findByRole('button', { name: 'Add demo phrase' })).toBeInTheDocument();
    expect(screen.getByText('Demo · Offline')).toBeInTheDocument();
  });

  it('cancels the active microphone capture when unmounted', async () => {
    const { api } = makeApi();
    const recorder = makeRecorder();
    const user = userEvent.setup();
    const view = render(
      <App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />,
    );

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await screen.findByText('Recording — speak naturally');

    view.unmount();
    expect(recorder.cancel).toHaveBeenCalledTimes(1);
    expect(recorder.stop).not.toHaveBeenCalled();
  });
});

describe('App — demo mode, copying, and clearing', () => {
  it('supports Demo mode offline, clears history from TopBar, and copies pair/ZH/EN', async () => {
    const { api, analyzeAudio, getHealth } = makeApi({
      getHealth: async () => {
        throw new ApiError('backend_unreachable', 'Could not reach the local backend.');
      },
    });
    const user = userEvent.setup();
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    render(<App api={api} apiBaseUrl="http://192.168.1.20:8000/" />);

    expect(await screen.findByText('Local · Offline')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeDisabled();

    const dialog = await openSettings(user);
    await user.click(within(dialog).getByRole('button', { name: /Demo \(offline\)/ }));
    expect(screen.getByText('Offline demo · zero network requests')).toBeInTheDocument();

    const addBtn = screen.getByRole('button', { name: 'Add demo phrase' });
    await user.click(addBtn);
    await user.click(addBtn);

    const cards = screen.getAllByRole('article');
    expect(cards).toHaveLength(2);
    // Default order is newest at bottom.
    expect(within(cards[0]!).getByText('請問，捷運站怎麼走？')).toBeInTheDocument();
    expect(within(cards[1]!).getByText('我要一杯冰美式，謝謝。')).toBeInTheDocument();

    await user.click(within(cards[0]!).getByRole('button', { name: 'Copy Chinese and English' }));
    expect(writeText).toHaveBeenLastCalledWith(
      '請問，捷運站怎麼走？\nExcuse me, how do I get to the MRT station?',
    );
    await user.click(within(cards[0]!).getByRole('button', { name: 'Copy Chinese text' }));
    expect(writeText).toHaveBeenLastCalledWith('請問，捷運站怎麼走？');
    await user.click(within(cards[0]!).getByRole('button', { name: 'Copy English text' }));
    expect(writeText).toHaveBeenLastCalledWith('Excuse me, how do I get to the MRT station?');

    const clearBtn = screen.getByRole('button', { name: 'Clear conversation' });
    await user.click(clearBtn);
    expect(screen.queryAllByRole('article')).toHaveLength(0);
    expect(screen.getByText('No translations yet')).toBeInTheDocument();
    expect(clearBtn).toBeDisabled();

    expect(analyzeAudio).not.toHaveBeenCalled();
    expect(getHealth).toHaveBeenCalledTimes(1);
  });

  it('cancels an active recording when switching to Demo and re-checks health when returning', async () => {
    const { api, analyzeAudio, getHealth } = makeApi();
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await screen.findByText('Recording — speak naturally');

    const dialog = await openSettings(user);
    await user.click(within(dialog).getByRole('button', { name: /Demo \(offline\)/ }));
    expect(recorder.cancel).toHaveBeenCalledTimes(1);
    expect(recorder.stop).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Add demo phrase' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Switch to Local' }));
    await screen.findByText('Local · Ready');
    expect(getHealth).toHaveBeenCalledTimes(2);
    expect(analyzeAudio).not.toHaveBeenCalled();
  });
});

describe('App — speech recognition model selector and status', () => {
  it('loads the local ASR catalog and shows engine metadata, statuses, and session-only persistence', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const { api } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);

    expect(
      within(dialog).getByRole('heading', { name: 'Speech recognition model' }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Translation model selection stays separate/)).toBeInTheDocument();

    const radios = within(dialog).getAllByRole('radio');
    expect(radios).toHaveLength(2);

    const whisperRadio = within(dialog).getByRole('radio', { name: 'Whisper Small' });
    const tinyRadio = within(dialog).getByRole('radio', {
      name: 'TinyASR Chinese (Traditional)',
    });
    expect(whisperRadio).toBeChecked();
    expect(tinyRadio).not.toBeChecked();

    const whisperOption = whisperRadio.closest('label')!;
    expect(within(whisperOption).getByText('Ready')).toBeInTheDocument();
    expect(
      within(whisperOption).getByText(/zh \(Mandarin\), converted to zh-TW with OpenCC s2twp/),
    ).toBeInTheDocument();
    expect(
      within(whisperOption).getByText(/Traditional Chinese \(Taiwan\) after normalization/),
    ).toBeInTheDocument();

    const tinyOption = tinyRadio.closest('label')!;
    expect(within(tinyOption).getByText('Not installed')).toBeInTheDocument();
    expect(
      within(tinyOption).getByText(/zh-Hant \(Mandarin; Taiwan accents not yet evaluated\)/),
    ).toBeInTheDocument();
    expect(within(tinyOption).getByText(/~37\.4 MiB compressed/)).toBeInTheDocument();
    expect(within(tinyOption).getByText(/setup_models --with-tinyasr/)).toBeInTheDocument();

    // Translation model selection remains separate from the ASR list.
    const details = within(dialog).getByText('Model details').closest('details') as HTMLElement;
    expect(within(details).getByText('openai/whisper-small')).toBeInTheDocument();
    expect(within(details).getByText('agentlans/zhtw-en')).toBeInTheDocument();
    expect(within(dialog).getByText('Session only · nothing saved on disk')).toBeInTheDocument();
    expect(setItem).not.toHaveBeenCalled();
  });

  it('states inference runs on the backend host, not the phone, and selecting an uninstalled engine never installs or uploads', async () => {
    const { api, getHealth, getAsrModels, analyzeAudio, translate, demo } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl="http://192.168.1.20:8000/" />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    expect(within(dialog).getByText('http://192.168.1.20:8000')).toBeInTheDocument();
    expect(dialog).toHaveTextContent('Inference runs on the backend host at this address');
    expect(dialog).toHaveTextContent('not on the phone unless the backend itself runs on the phone');
    expect(dialog).toHaveTextContent('127.0.0.1 points to the phone itself');
    expect(dialog).toHaveTextContent('adb reverse or a reachable LAN address');

    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );

    expect(within(dialog).getByText('Selected model is not ready')).toBeInTheDocument();
    expect(
      within(dialog).getByText(/TinyASR Chinese \(Traditional\) is not installed on the backend host/),
    ).toBeInTheDocument();
    expect(
      within(within(dialog).getByRole('status')).getByText(/--with-tinyasr/),
    ).toBeInTheDocument();
    // Selection only re-reads GET /models/asr; there is no install/download request.
    expect(getHealth).toHaveBeenCalledTimes(1);
    expect(getAsrModels).toHaveBeenCalledTimes(2);
    expect(analyzeAudio).not.toHaveBeenCalled();
    expect(translate).not.toHaveBeenCalled();
    expect(demo).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeDisabled();
  });

  it('shows a loading state while the local speech catalog is being read', async () => {
    let resolveCatalog!: (value: AsrModelsResponse) => void;
    const pending = new Promise<AsrModelsResponse>((resolve) => {
      resolveCatalog = resolve;
    });
    const { api } = makeApi({ getAsrModels: () => pending });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    expect(within(dialog).getByText('Checking local speech models…')).toBeInTheDocument();
    expect(within(dialog).getByText('Loading')).toBeInTheDocument();
    expect(within(dialog).getByText(/No download is started/)).toBeInTheDocument();

    await act(async () => {
      resolveCatalog(makeAsrModels());
    });
    expect(
      await within(dialog).findByRole('radio', { name: 'Whisper Small' }),
    ).toBeChecked();
    expect(within(dialog).queryByText('Checking local speech models…')).not.toBeInTheDocument();
  });

  it('validates and switches to a ready TinyASR engine, shows warm-up, sends asr_model, and records engine metadata', async () => {
    const tinyResult: AudioResponse = {
      ...AUDIO_RESULT,
      asr_model: 'tinyasr-zh-traditional',
      asr_engine: 'tinyasr-zh-traditional',
      asr_engine_name: 'TinyASR Chinese (Traditional)',
      asr_runtime: 'TinyASR native library (pinned C API)',
    };
    const { api, getAsrModels, analyzeAudio } = makeApi({
      getAsrModels: async () =>
        makeAsrModels([makeWhisperEngine(), makeTinyEngine({ installed: true })]),
      analyzeAudio: async () => tinyResult,
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    let dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );
    expect(getAsrModels).toHaveBeenCalledTimes(2);

    const tinyOption = within(dialog)
      .getByRole('radio', { name: 'TinyASR Chinese (Traditional)' })
      .closest('label')!;
    expect(within(tinyOption).getByText('Ready')).toBeInTheDocument();
    expect(within(tinyOption).queryByText('Loading')).not.toBeInTheDocument();
    expect(within(tinyOption).getByText(/Warm-up: loads on the next translation/)).toBeInTheDocument();
    expect(within(dialog).queryByText('Selected model is not ready')).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    const recordBtn = screen.getByRole('button', { name: /Record single clip/ });
    expect(recordBtn).toBeEnabled();
    await user.click(recordBtn);
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const card = await screen.findByRole('article');
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(analyzeAudio).toHaveBeenCalledWith(recorder.blob, 'linguatw-recording.wav', {
      asrModel: 'tinyasr-zh-traditional',
    });
    await user.click(within(card).getByRole('button', { name: 'Details' }));
    const asrDetail = within(card).getByText('ASR: TinyASR Chinese (Traditional)');
    expect(asrDetail).toHaveAttribute('title', 'tinyasr-zh-traditional');
    expect(within(card).getByText('TinyASR native library (pinned C API)')).toBeInTheDocument();
    expect(within(card).queryByText(/openai\/whisper-small/)).not.toBeInTheDocument();

    dialog = await openSettings(user);
    const warmedOption = within(dialog)
      .getByRole('radio', { name: 'TinyASR Chinese (Traditional)' })
      .closest('label')!;
    expect(within(warmedOption).getByText('Ready')).toBeInTheDocument();
    expect(within(warmedOption).queryByText('Loading')).not.toBeInTheDocument();
    expect(within(warmedOption).queryByText(/Warm-up:/)).not.toBeInTheDocument();
  });

  it('keeps a not-ready selection disabled, shows setup, and switches only via explicit Use installed Whisper', async () => {
    const { api, analyzeAudio, getHealth, getAsrModels } = makeApi();
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    let dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );

    expect(within(dialog).getByText('Selected model is not ready')).toBeInTheDocument();
    expect(
      within(dialog).getByText(/TinyASR Chinese \(Traditional\) is not installed on the backend host/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/no automatic fallback to Whisper is used/)).toBeInTheDocument();
    expect(within(dialog).getAllByText('Not installed').length).toBeGreaterThanOrEqual(1);
    expect(within(dialog).getAllByText(/--with-tinyasr/).length).toBeGreaterThanOrEqual(1);
    expect(
      within(dialog).getByRole('button', { name: 'Use installed Whisper' }),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    const recordBtn = screen.getByRole('button', { name: /Record single clip/ });
    expect(recordBtn).toBeDisabled();
    expect(
      screen.getByText(
        /Speech recognition model TinyASR Chinese \(Traditional\) is not ready \(Not installed\)/,
      ),
    ).toBeInTheDocument();
    expect(analyzeAudio).not.toHaveBeenCalled();
    expect(getHealth).toHaveBeenCalledTimes(1);
    expect(getAsrModels).toHaveBeenCalledTimes(2);

    dialog = await openSettings(user);
    await user.click(within(dialog).getByRole('button', { name: 'Use installed Whisper' }));
    await waitFor(() =>
      expect(within(dialog).getByRole('radio', { name: 'Whisper Small' })).toBeChecked(),
    );
    expect(getAsrModels).toHaveBeenCalledTimes(3);
    expect(within(dialog).queryByText('Selected model is not ready')).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeEnabled();
    expect(screen.queryByText(/is not ready \(/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));
    await screen.findByRole('article');
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(analyzeAudio).toHaveBeenCalledWith(recorder.blob, 'linguatw-recording.wav');
  });

  it('labels an unavailable runtime and explains that no automatic fallback is used', async () => {
    const { api } = makeApi({
      getAsrModels: async () =>
        makeAsrModels([makeWhisperEngine(), makeTinyEngine({ state: 'runtime_unavailable' })]),
    });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );

    expect(within(dialog).getAllByText('Unavailable').length).toBeGreaterThanOrEqual(1);
    expect(
      within(dialog).getByText(
        /TinyASR Chinese \(Traditional\) cannot run because its local runtime is unavailable on the backend host/,
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: 'Use installed Whisper' }),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeDisabled();
    expect(
      screen.getByText(
        /Speech recognition model TinyASR Chinese \(Traditional\) is not ready \(Unavailable\)/,
      ),
    ).toBeInTheDocument();
  });

  it('keeps the previous selection when validation returns an unknown engine or fails', async () => {
    let catalogCalls = 0;
    const { api, analyzeAudio, getAsrModels } = makeApi({
      getAsrModels: async () => {
        catalogCalls += 1;
        if (catalogCalls === 1) {
          return makeAsrModels([makeWhisperEngine(), makeTinyEngine({ installed: true })]);
        }
        if (catalogCalls === 2) {
          return makeAsrModels([makeWhisperEngine()]);
        }
        throw new ApiError('backend_unreachable', 'Could not reach the local backend.');
      },
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    const tinyRadio = within(dialog).getByRole('radio', {
      name: 'TinyASR Chinese (Traditional)',
    });

    await user.click(tinyRadio);
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      /Invalid selection: this backend does not recognize the chosen speech recognition model/,
    );
    expect(within(dialog).getByRole('radio', { name: 'Whisper Small' })).toBeChecked();
    expect(tinyRadio).not.toBeChecked();

    await user.click(tinyRadio);
    await waitFor(() =>
      expect(within(dialog).getByRole('alert')).toHaveTextContent(
        /Could not validate the selected speech model: Could not reach the local backend at http:\/\/127\.0\.0\.1:8000/,
      ),
    );
    expect(within(dialog).getByRole('radio', { name: 'Whisper Small' })).toBeChecked();
    expect(tinyRadio).not.toBeChecked();
    expect(getAsrModels).toHaveBeenCalledTimes(3);

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));
    await screen.findByRole('article');
    expect(analyzeAudio).toHaveBeenCalledWith(recorder.blob, 'linguatw-recording.wav');
    expect(catalogCalls).toBe(3);
  });

  it('stays on default Whisper with an honest fallback row on an older backend without /models/asr', async () => {
    const { api, analyzeAudio } = makeApi({
      getAsrModels: async () => {
        throw new ApiError('not_found', 'Not Found', { status: 404 });
      },
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeEnabled();
    const dialog = await openSettings(user);
    expect(within(dialog).getByText('Model selection unavailable')).toBeInTheDocument();
    expect(within(dialog).getByText(/older backend/)).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    ).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/--with-tinyasr/)).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: 'Use installed Whisper' })).not.toBeInTheDocument();

    const radios = within(dialog).getAllByRole('radio');
    expect(radios).toHaveLength(1);
    expect(radios[0]).toBeDisabled();
    expect(radios[0]).toBeChecked();
    expect(within(dialog).getByText('Ready')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));
    const card = await screen.findByRole('article');
    expect(analyzeAudio).toHaveBeenCalledWith(recorder.blob, 'linguatw-recording.wav');
    await user.click(within(card).getByRole('button', { name: 'Details' }));
    expect(within(card).getByText('ASR: openai/whisper-small')).toBeInTheDocument();
    expect(within(card).queryByText(/TinyASR/)).not.toBeInTheDocument();
  });

  it('shows a catalog error with a retry action that reloads the speech model list', async () => {
    let catalogCalls = 0;
    const { api, getHealth } = makeApi({
      getAsrModels: async () => {
        catalogCalls += 1;
        if (catalogCalls === 1) {
          throw new ApiError('backend_unreachable', 'Could not reach the local backend.');
        }
        return makeAsrModels();
      },
    });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    expect(within(dialog).getByText('Speech model list unavailable')).toBeInTheDocument();
    expect(within(dialog).getByText(/Could not reach the local backend at http:\/\/127\.0\.0\.1:8000/)).toBeInTheDocument();
    expect(within(dialog).queryByRole('radio', { name: 'TinyASR Chinese (Traditional)' })).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Retry model list' }));
    expect(
      await within(dialog).findByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    ).toBeInTheDocument();
    expect(getHealth).toHaveBeenCalledTimes(2);
    expect(catalogCalls).toBe(2);
    expect(within(dialog).queryByText('Speech model list unavailable')).not.toBeInTheDocument();
  });

  it('shows a failed selected engine error with an explicit Use installed Whisper action and never retries silently', async () => {
    const { api, analyzeAudio, getHealth, getAsrModels } = makeApi({
      getAsrModels: async () =>
        makeAsrModels([makeWhisperEngine(), makeTinyEngine({ installed: true })]),
      analyzeAudio: async () => {
        throw new ApiError('model_not_installed', 'The tinyasr model is not installed.', {
          status: 503,
          retryable: false,
        });
      },
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    let dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));

    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The tinyasr model is not installed.');
    expect(alert).toHaveTextContent(/--with-tinyasr/);
    const useWhisper = within(alert).getByRole('button', { name: 'Use installed Whisper' });
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    await waitFor(() => expect(getHealth).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(getAsrModels).toHaveBeenCalledTimes(3));
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    await user.click(useWhisper);
    await waitFor(() => expect(getAsrModels).toHaveBeenCalledTimes(4));
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    dialog = await openSettings(user);
    expect(within(dialog).getByRole('radio', { name: 'Whisper Small' })).toBeChecked();
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));
    expect(screen.getByRole('button', { name: /Record single clip/ })).toBeEnabled();
  });

  it('surfaces unknown_asr_model as an actionable error and refreshes readiness', async () => {
    const { api, getHealth } = makeApi({
      getAsrModels: async () =>
        makeAsrModels([makeWhisperEngine(), makeTinyEngine({ installed: true })]),
      analyzeAudio: async () => {
        throw new ApiError('unknown_asr_model', 'Unknown speech recognition model.', {
          status: 422,
          retryable: false,
        });
      },
    });
    const recorder = makeRecorder();
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} startRecording={recorder.startRecording} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );
    await user.click(within(dialog).getByRole('button', { name: 'Close settings' }));

    await user.click(screen.getByRole('button', { name: /Record single clip/ }));
    await user.click(screen.getByRole('button', { name: /Stop & translate/ }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Unknown speech recognition model.');
    expect(alert).toHaveTextContent(/Open Settings and choose an available speech model/);
    await waitFor(() => expect(getHealth).toHaveBeenCalledTimes(2));
  });

  it('keeps Demo mode canned and never claims TinyASR generated demo entries', async () => {
    const { api, analyzeAudio } = makeApi({
      getAsrModels: async () =>
        makeAsrModels([makeWhisperEngine(), makeTinyEngine({ installed: true })]),
    });
    const user = userEvent.setup();
    render(<App api={api} apiBaseUrl={BASE_URL} />);

    await screen.findByText('Local · Ready');
    const dialog = await openSettings(user);
    await user.click(
      within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
    );
    await waitFor(() =>
      expect(
        within(dialog).getByRole('radio', { name: 'TinyASR Chinese (Traditional)' }),
      ).toBeChecked(),
    );
    await user.click(within(dialog).getByRole('button', { name: /Demo \(offline\)/ }));
    expect(screen.getByText('Offline demo · zero network requests')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add demo phrase' }));
    const card = await screen.findByRole('article');
    expect(within(card).getAllByText('Demo').length).toBeGreaterThan(0);
    expect(within(card).queryByText(/ASR:/i)).not.toBeInTheDocument();
    expect(within(card).queryByText(/TinyASR/i)).not.toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Details' })).not.toBeInTheDocument();
    expect(analyzeAudio).not.toHaveBeenCalled();
  });
});
