import type {
  AsrEngineInfo,
  AsrModelsResponse,
  ModelState,
  ModelStatus,
} from './api/types';
import type { UiError } from './errors';

export const DEFAULT_ASR_ENGINE_ID = 'whisper-small';
export const DEFAULT_ASR_ENGINE_NAME = 'Whisper Small';
export const DEFAULT_ASR_LANGUAGE =
  'zh (Mandarin), converted to zh-TW with OpenCC s2twp';
export const DEFAULT_ASR_SCRIPT = 'Traditional Chinese (Taiwan) after normalization';
export const DEFAULT_ASR_DOWNLOAD_LABEL = '~967 MB model weights';

export type AsrStatusLabel =
  | 'Ready'
  | 'Not installed'
  | 'Loading'
  | 'Unavailable'
  | 'Error';

export type AsrStatusTone = 'ok' | 'warn' | 'error';

export type AsrCatalogState =
  | { status: 'loading' }
  | { status: 'ready'; models: AsrModelsResponse }
  | { status: 'unsupported' }
  | { status: 'error'; error: UiError };

const STATE_LABELS: Record<ModelState, 'Ready' | 'Not installed' | 'Unavailable'> = {
  ready: 'Ready',
  not_installed: 'Not installed',
  runtime_unavailable: 'Unavailable',
};

export function engineStateLabel(state: ModelState): 'Ready' | 'Not installed' | 'Unavailable' {
  return STATE_LABELS[state];
}

export function isEngineReady(engine: AsrEngineInfo | null | undefined): boolean {
  return Boolean(engine && engine.ready && engine.state === 'ready');
}

export function engineStatusLabel(
  engine: AsrEngineInfo,
  options: { validating?: boolean; warming?: boolean } = {},
): AsrStatusLabel {
  if (options.validating) {
    return 'Loading';
  }
  if (engine.state !== 'ready') {
    return engineStateLabel(engine.state);
  }
  if (options.warming) {
    return 'Loading';
  }
  return 'Ready';
}

export function engineStatusTone(label: AsrStatusLabel): AsrStatusTone {
  if (label === 'Ready') return 'ok';
  if (label === 'Not installed' || label === 'Loading') return 'warn';
  return 'error';
}

export function findAsrEngine(
  models: AsrModelsResponse | null,
  engineId: string,
): AsrEngineInfo | null {
  return models?.engines.find((engine) => engine.id === engineId) ?? null;
}

export interface FallbackWhisperInfo {
  id: string;
  name: string;
  language: string;
  script: string;
  downloadLabel: string;
  status: AsrStatusLabel;
}

/** Details used only when an older backend lacks /models/asr. */
export function fallbackWhisperInfo(model?: ModelStatus | null): FallbackWhisperInfo {
  return {
    id: DEFAULT_ASR_ENGINE_ID,
    name: DEFAULT_ASR_ENGINE_NAME,
    language: DEFAULT_ASR_LANGUAGE,
    script: DEFAULT_ASR_SCRIPT,
    downloadLabel: DEFAULT_ASR_DOWNLOAD_LABEL,
    status: model ? engineStateLabel(model.state) : 'Error',
  };
}
