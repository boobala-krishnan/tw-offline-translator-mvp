import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ApiError, type LinguaTwApi } from './api/client';
import type { AudioResponse, HealthResponse, ModelStatus } from './api/types';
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
  analyzeAudio?: (audio: Blob, filename?: string) => Promise<AudioResponse>;
}

function makeApi(overrides: FakeApiOverrides = {}) {
  const getHealth = vi.fn(overrides.getHealth ?? (async () => makeHealth()));
  const analyzeAudio = vi.fn(overrides.analyzeAudio ?? (async () => AUDIO_RESULT));
  const translate = vi.fn(async () => {
    throw new Error('not used in these tests');
  });
  const demo = vi.fn(async () => {
    throw new Error('not used in these tests');
  });
  const api: LinguaTwApi = { baseUrl: BASE_URL, getHealth, analyzeAudio, translate, demo };
  return { api, getHealth, analyzeAudio, translate, demo };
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
    expect(within(dialog).getByText(/adb reverse/)).toBeInTheDocument();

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
    const { api, analyzeAudio, getHealth } = makeApi({ getHealth: async () => health });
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
    const { api } = makeApi({
      getHealth: async () => {
        healthCalls += 1;
        return healthCalls === 1 ? makeHealth() : notInstalled;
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
