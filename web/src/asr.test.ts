import { describe, expect, it } from 'vitest';
import {
  DEFAULT_ASR_ENGINE_ID,
  engineStateLabel,
  engineStatusLabel,
  engineStatusTone,
  fallbackWhisperInfo,
  findAsrEngine,
  isEngineReady,
} from './asr';
import type { AsrEngineInfo, AsrModelsResponse } from './api/types';

function makeEngine(overrides: Partial<AsrEngineInfo> = {}): AsrEngineInfo {
  return {
    id: 'tinyasr-zh-traditional',
    name: 'TinyASR Chinese (Traditional)',
    family: 'TinyASR (Zipformer INT4)',
    runtime: 'TinyASR native library (pinned C API)',
    language: 'zh-Hant (Mandarin)',
    script: 'Traditional Chinese',
    offline: true,
    download_bytes: 39185289,
    download_label: '~37.4 MiB compressed',
    ram_note: '~120 MiB upstream estimate',
    source: 'TelegramMessenger/TinyASR@rev',
    license: 'Apache-2.0',
    attribution: 'TinyASR',
    installed: true,
    dependencies_available: true,
    loaded: false,
    ready: true,
    state: 'ready',
    setup: 'python -m linguatw.setup_models --with-tinyasr',
    ...overrides,
  };
}

describe('ASR status helpers', () => {
  it('maps model states to the documented status labels and tones', () => {
    expect(engineStateLabel('ready')).toBe('Ready');
    expect(engineStateLabel('not_installed')).toBe('Not installed');
    expect(engineStateLabel('runtime_unavailable')).toBe('Unavailable');

    expect(engineStatusLabel(makeEngine())).toBe('Ready');
    expect(engineStatusLabel(makeEngine({ state: 'not_installed', ready: false }))).toBe(
      'Not installed',
    );
    expect(
      engineStatusLabel(makeEngine({ state: 'runtime_unavailable', ready: false })),
    ).toBe('Unavailable');
    expect(
      engineStatusLabel(makeEngine({ loaded: false }), { validating: false }),
    ).toBe('Ready');
    expect(engineStatusLabel(makeEngine(), { validating: true })).toBe('Loading');

    expect(engineStatusTone('Ready')).toBe('ok');
    expect(engineStatusTone('Loading')).toBe('warn');
    expect(engineStatusTone('Not installed')).toBe('warn');
    expect(engineStatusTone('Unavailable')).toBe('error');
    expect(engineStatusTone('Error')).toBe('error');
  });

  it('treats only ready engines with the ready state as usable', () => {
    expect(isEngineReady(makeEngine())).toBe(true);
    expect(isEngineReady(makeEngine({ ready: false, state: 'not_installed' }))).toBe(false);
    expect(isEngineReady(makeEngine({ ready: true, state: 'not_installed' }))).toBe(false);
    expect(isEngineReady(null)).toBe(false);
    expect(isEngineReady(undefined)).toBe(false);
  });

  it('finds an engine in the catalog and returns null when absent or missing', () => {
    const engine = makeEngine();
    const models: AsrModelsResponse = { default: DEFAULT_ASR_ENGINE_ID, engines: [engine] };
    expect(findAsrEngine(models, engine.id)).toBe(engine);
    expect(findAsrEngine(models, 'missing')).toBeNull();
    expect(findAsrEngine(null, engine.id)).toBeNull();
  });

  it('returns honest fallback Whisper details when /models/asr is unavailable', () => {
    const fallback = fallbackWhisperInfo({
      id: 'openai/whisper-small',
      revision: 'rev',
      installed: true,
      dependencies_available: true,
      loaded: false,
      ready: true,
      state: 'ready',
    });
    expect(fallback).toMatchObject({
      id: DEFAULT_ASR_ENGINE_ID,
      name: 'Whisper Small',
      status: 'Ready',
    });
    expect(fallback.language).toMatch(/Mandarin/);
    expect(fallback.script).toMatch(/Traditional Chinese/);

    expect(fallbackWhisperInfo(null).status).toBe('Error');
    expect(
      fallbackWhisperInfo({
        id: 'openai/whisper-small',
        revision: 'rev',
        installed: false,
        dependencies_available: true,
        loaded: false,
        ready: false,
        state: 'not_installed',
      }).status,
    ).toBe('Not installed');
  });
});
