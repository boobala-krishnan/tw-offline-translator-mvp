export type ModelState = 'ready' | 'not_installed' | 'runtime_unavailable';

export interface ModelStatus {
  id: string;
  revision: string;
  installed: boolean;
  dependencies_available: boolean;
  loaded: boolean;
  ready: boolean;
  state: ModelState;
}

export interface ModelsStatus {
  asr: ModelStatus;
  translation: ModelStatus;
}

export interface AsrEngineInfo {
  id: string;
  name: string;
  family: string;
  runtime: string;
  language: string;
  script: string;
  offline: boolean;
  download_bytes: number;
  download_label: string;
  ram_note: string;
  source: string;
  license: string;
  attribution: string;
  installed: boolean;
  dependencies_available: boolean;
  loaded: boolean;
  ready: boolean;
  state: ModelState;
  setup: string;
}

export interface AsrModelsResponse {
  default: string;
  engines: AsrEngineInfo[];
}

export interface DeviceStatus {
  requested: string;
  resolved: string;
}

export interface HealthResponse {
  status: 'ok' | 'degraded';
  service: 'linguatw-backend';
  version: string;
  mode: 'local';
  models_ready: boolean;
  setup_required: boolean;
  download_allowed: boolean;
  setup_command: string;
  models: ModelsStatus;
  device: DeviceStatus;
}

export interface DemoResponse {
  mode: 'demo';
  demo: true;
  transcript_zh_tw: string;
  translation_en: string;
  index: number;
  total_phrases: number;
  note: string;
}

export interface TranslateResponse {
  mode: 'local';
  input_text: string;
  translation_en: string;
  model: string;
  timing_ms: { total: number };
}

export interface AudioTimingMs {
  decode: number;
  asr: number;
  translation: number;
  total: number;
}

export interface AudioResponse {
  mode: 'local';
  transcript_zh_tw: string;
  translation_en: string;
  asr_model: string;
  /** Additive engine fields; optional for compatibility with older backends. */
  asr_engine?: string;
  asr_engine_name?: string;
  asr_runtime?: string;
  translation_model: string;
  audio_duration_ms: number;
  traditional_conversion: 'opencc-s2twp' | 'none';
  timing_ms: AudioTimingMs;
  client_segment_id?: string | null;
  sequence?: number | null;
}

export interface ErrorDetail {
  code: string;
  message: string;
  retryable: boolean;
}

export interface ErrorEnvelope {
  error: ErrorDetail;
}
