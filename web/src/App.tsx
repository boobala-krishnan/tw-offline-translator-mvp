import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, createApiClient, normalizeBaseUrl, type LinguaTwApi } from './api/client';
import type { AudioResponse } from './api/types';
import {
  DEFAULT_ASR_ENGINE_ID,
  engineStateLabel,
  findAsrEngine,
  isEngineReady,
  type AsrCatalogState,
  type AsrStatusLabel,
} from './asr';
import {
  createLiveSessionId,
  startLiveCapture as defaultStartLiveCapture,
  type LiveCapture,
  type StartLiveCapture,
} from './audio/live';
import {
  startRecording as defaultStartRecording,
  type ActiveRecording,
  type StartRecording,
} from './audio/recorder';
import { MAX_RECORDING_SECONDS } from './audio/wav';
import { ConversationList } from './components/ConversationList';
import { LivePanel } from './components/LivePanel';
import { SettingsSheet } from './components/SettingsSheet';
import { StatusBanner } from './components/StatusBanner';
import { TopBar } from './components/TopBar';
import { APP_CONFIG } from './config';
import type { ConnectionState } from './connection';
import { detectRepetition, type ConversationEntry } from './conversation';
import { DEMO_PHRASES, nextDemoPhrase } from './demo/phrasebook';
import { describeApiError, describeRecorderError, type UiError } from './errors';
import {
  MAX_ACCEPTED_SEGMENTS,
  SegmentQueue,
  type QueueFailure,
} from './live/segment-queue';
import {
  INITIAL_LIVE_VIEW,
  LIVE_SESSION_MAX_MS,
  LIVE_TIMER_TICK_MS,
  type LiveBanner,
  type LiveSessionView,
} from './live/types';
import {
  DEFAULT_SESSION_LIMITS,
  type BackendHealth,
  type CardOrder,
  type LiveSessionState,
  type LocalSubmode,
  type Mode,
  type PhoneTheme,
  type RecordingState,
} from './mode';

const MAX_RECORDING_MS = MAX_RECORDING_SECONDS * 1000;

type LiveDrainReason = 'manual' | 'limit10' | 'overflow' | 'mic';

export interface AppProps {
  /** Override the API client (used by tests). */
  api?: LinguaTwApi;
  /** Override microphone capture (used by tests). */
  startRecording?: StartRecording;
  /** Override live microphone capture (used by tests). */
  startLiveCapture?: StartLiveCapture;
  /** Override the configured API base URL. */
  apiBaseUrl?: string;
  /** Override the build-time live-mode flag (used by tests). */
  liveModeEnabled?: boolean;
}

function toBackendHealth(connection: ConnectionState): BackendHealth {
  if (connection.status === 'checking') {
    return 'checking';
  }
  if (connection.status === 'offline') {
    return 'unreachable';
  }
  return 'ready';
}

function deriveLiveSessionState(
  live: LiveSessionView,
  liveBanner: LiveBanner | null,
  activeError: UiError | null,
): LiveSessionState {
  if (liveBanner?.kind === 'hidden') {
    return 'hidden_stopped';
  }
  if (activeError !== null) {
    return 'error';
  }
  if (live.phase === 'draining') {
    return 'draining';
  }
  if (live.phase === 'listening') {
    if (live.pendingCount >= DEFAULT_SESSION_LIMITS.backlogWarnDepth) {
      return 'backlog';
    }
    if (
      live.inFlightSequence === 0 &&
      live.acceptedCount === 0 &&
      live.skippedCount === 0
    ) {
      return 'cold_start';
    }
    return 'listening';
  }
  return 'idle';
}

function describeActiveLiveLabel(live: LiveSessionView): string | undefined {
  if (live.phase === 'listening') {
    if (live.pendingCount >= DEFAULT_SESSION_LIMITS.backlogWarnDepth) {
      return `${live.pendingCount} queued — backend is busy`;
    }
    if (live.inFlightSequence !== null) {
      if (live.inFlightSequence === 0 && live.acceptedCount === 0 && live.skippedCount === 0) {
        return 'Warming up models…';
      }
      return `Translating segment ${live.acceptedCount + 1}…`;
    }
    return 'Listening…';
  }
  if (live.phase === 'draining') {
    const remaining = live.pendingCount + (live.inFlightSequence !== null ? 1 : 0);
    return remaining > 0
      ? `Mic off · finishing ${remaining} ${remaining === 1 ? 'segment' : 'segments'}…`
      : 'Mic off · finishing last segment…';
  }
  return undefined;
}

function describeLiveQueueFailure(failure: QueueFailure, baseUrl: string): UiError {
  const { error, reason } = failure;
  if (reason === 'timeout') {
    return {
      code: 'timeout',
      message: 'Backend timed out — try again shortly.',
      hint: 'Live mode does not retry timeouts automatically because the previous request may still be finishing locally. Wait a few seconds, then tap Retry.',
    };
  }
  if (reason === 'contract') {
    return {
      code: error.code || 'invalid_response',
      message: error.message,
      hint: 'Check that the backend version matches this app, then retry.',
    };
  }
  const described = describeApiError(error, baseUrl);
  if (reason === 'validation' && !described.hint) {
    return {
      ...described,
      hint: 'The backend rejected the live segment request. Retry, or switch to Single clip mode.',
    };
  }
  return described;
}

export default function App({
  api: apiProp,
  startRecording: startRecordingProp,
  startLiveCapture: startLiveCaptureProp,
  apiBaseUrl,
  liveModeEnabled: liveModeEnabledProp,
}: AppProps) {
  const baseUrl = useMemo(() => normalizeBaseUrl(apiBaseUrl ?? APP_CONFIG.apiBaseUrl), [apiBaseUrl]);
  const api = useMemo(() => apiProp ?? createApiClient(baseUrl), [apiProp, baseUrl]);
  const startRecording = startRecordingProp ?? defaultStartRecording;
  const startLiveCapture = startLiveCaptureProp ?? defaultStartLiveCapture;
  const effectiveLiveEnabled = liveModeEnabledProp ?? APP_CONFIG.liveModeEnabled;

  const [mode, setMode] = useState<Mode>('local');
  const [connection, setConnection] = useState<ConnectionState>({ status: 'checking' });
  const [recordingState, setRecordingState] = useState<RecordingState>('idle');
  const [elapsedMs, setElapsedMs] = useState(0);
  const [error, setError] = useState<UiError | null>(null);
  const [entries, setEntries] = useState<ConversationEntry[]>([]);
  const [nextDemoIndex, setNextDemoIndex] = useState(0);
  const [announcement, setAnnouncement] = useState('');

  const [localSubmode, setLocalSubmode] = useState<LocalSubmode>('single');
  const [live, setLive] = useState<LiveSessionView>(INITIAL_LIVE_VIEW);
  const [liveElapsedMs, setLiveElapsedMs] = useState(0);
  const [liveError, setLiveError] = useState<UiError | null>(null);
  const [liveBanner, setLiveBanner] = useState<LiveBanner | null>(null);
  const [theme, setTheme] = useState<PhoneTheme>('light');
  const [order, setOrder] = useState<CardOrder>('newest_bottom');
  const [showTimings, setShowTimings] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [asrCatalog, setAsrCatalog] = useState<AsrCatalogState>({ status: 'loading' });
  const [selectedAsrEngine, setSelectedAsrEngine] = useState(DEFAULT_ASR_ENGINE_ID);
  const [validatingAsrEngineId, setValidatingAsrEngineId] = useState<string | null>(null);
  const [asrWarmupEngineId, setAsrWarmupEngineId] = useState<string | null>(null);
  const [asrSelectionError, setAsrSelectionError] = useState<string | null>(null);

  const toastTimerRef = useRef<number | null>(null);

  const modeRef = useRef<Mode>('local');
  const localSubmodeRef = useRef<LocalSubmode>('single');
  const entryCounter = useRef(0);
  const activeRecording = useRef<ActiveRecording | null>(null);
  const startedAt = useRef(0);
  const autoStopRequested = useRef(false);
  const healthRequestId = useRef(0);
  const asrRequestId = useRef(0);
  const asrSelectRequestId = useRef(0);
  /** Incremented whenever the current capture is invalidated (mode switch, new capture). */
  const captureGeneration = useRef(0);
  /** Incremented for every microphone start attempt; stale attempts are cancelled. */
  const startAttempt = useRef(0);

  const liveRef = useRef<LiveSessionView>(INITIAL_LIVE_VIEW);
  const liveCaptureRef = useRef<LiveCapture | null>(null);
  const liveQueueRef = useRef<SegmentQueue | null>(null);
  const liveSessionTokenRef = useRef(0);
  const liveSeenIdsRef = useRef<Set<string>>(new Set());
  const liveStartedAtRef = useRef(0);
  const liveDrainReasonRef = useRef<LiveDrainReason | null>(null);
  const liveLimitStopRef = useRef(false);

  const catalogModels = asrCatalog.status === 'ready' ? asrCatalog.models : null;
  const selectedEngineInfo = findAsrEngine(catalogModels, selectedAsrEngine);
  const healthOnline = connection.status === 'online';
  const translationReady =
    healthOnline && connection.health.models.translation.ready;
  const selectedAsrReady =
    asrCatalog.status === 'ready'
      ? isEngineReady(selectedEngineInfo)
      : selectedAsrEngine === DEFAULT_ASR_ENGINE_ID &&
        healthOnline &&
        connection.health.models.asr.ready;
  const localModelsReady = healthOnline && translationReady && selectedAsrReady;
  const whisperReady =
    asrCatalog.status === 'ready'
      ? isEngineReady(findAsrEngine(catalogModels, DEFAULT_ASR_ENGINE_ID))
      : healthOnline && connection.health.models.asr.ready;
  const selectedAsrParam =
    selectedAsrEngine === DEFAULT_ASR_ENGINE_ID ? undefined : selectedAsrEngine;
  const selectedAsrLabel =
    selectedEngineInfo?.name ??
    (selectedAsrEngine === DEFAULT_ASR_ENGINE_ID ? 'Whisper Small' : selectedAsrEngine);
  const selectedAsrStatus: AsrStatusLabel = (() => {
    if (asrCatalog.status === 'ready') {
      if (!selectedEngineInfo) return 'Error';
      if (validatingAsrEngineId === selectedEngineInfo.id) return 'Loading';
      if (!isEngineReady(selectedEngineInfo)) {
        return engineStateLabel(selectedEngineInfo.state);
      }
      if (asrWarmupEngineId === selectedEngineInfo.id) return 'Loading';
      return 'Ready';
    }
    if (asrCatalog.status === 'loading' && selectedAsrEngine === DEFAULT_ASR_ENGINE_ID) {
      return 'Loading';
    }
    if (selectedAsrEngine === DEFAULT_ASR_ENGINE_ID && healthOnline) {
      return engineStateLabel(connection.health.models.asr.state);
    }
    return 'Error';
  })();

  const patchLive = useCallback((patch: Partial<LiveSessionView>) => {
    const next = { ...liveRef.current, ...patch };
    liveRef.current = next;
    setLive(next);
  }, []);

  const addEntry = useCallback((entry: Omit<ConversationEntry, 'id' | 'createdAt'>) => {
    entryCounter.current += 1;
    const complete: ConversationEntry = {
      ...entry,
      id: `entry-${entryCounter.current}`,
      createdAt: Date.now(),
    };
    setEntries((previous) => [...previous, complete]);
  }, []);

  const loadAsrCatalog = useCallback(async () => {
    asrRequestId.current += 1;
    const requestId = asrRequestId.current;
    try {
      const models = await api.getAsrModels();
      if (asrRequestId.current !== requestId) return;
      setAsrCatalog({ status: 'ready', models });
      setAsrSelectionError(null);
    } catch (caught) {
      if (asrRequestId.current !== requestId) return;
      if (caught instanceof ApiError && (caught.code === 'not_found' || caught.status === 404)) {
        setAsrCatalog({ status: 'unsupported' });
      } else {
        setAsrCatalog({ status: 'error', error: describeApiError(caught, baseUrl) });
      }
    }
  }, [api, baseUrl]);

  const refreshHealth = useCallback(async () => {
    healthRequestId.current += 1;
    const requestId = healthRequestId.current;
    setConnection({ status: 'checking' });
    void loadAsrCatalog();
    try {
      const health = await api.getHealth();
      if (healthRequestId.current === requestId) {
        setConnection({ status: 'online', health });
      }
    } catch (caught) {
      if (healthRequestId.current === requestId) {
        const description = describeApiError(caught, baseUrl);
        setConnection({ status: 'offline', message: description.message });
      }
    }
  }, [api, baseUrl, loadAsrCatalog]);

  // Check backend readiness on mount; ignore results that arrive after unmount.
  useEffect(() => {
    let cancelled = false;
    healthRequestId.current += 1;
    const requestId = healthRequestId.current;
    api.getHealth().then(
      (health) => {
        if (!cancelled && healthRequestId.current === requestId) {
          setConnection({ status: 'online', health });
        }
      },
      (caught: unknown) => {
        if (!cancelled && healthRequestId.current === requestId) {
          const description = describeApiError(caught, baseUrl);
          setConnection({ status: 'offline', message: description.message });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, baseUrl]);

  // Load local ASR metadata (GET /models/asr; metadata/cache checks only, no loads).
  useEffect(() => {
    let cancelled = false;
    asrRequestId.current += 1;
    const requestId = asrRequestId.current;
    api.getAsrModels().then(
      (models) => {
        if (!cancelled && asrRequestId.current === requestId) {
          setAsrCatalog({ status: 'ready', models });
          setAsrSelectionError(null);
        }
      },
      (caught: unknown) => {
        if (!cancelled && asrRequestId.current === requestId) {
          if (
            caught instanceof ApiError &&
            (caught.code === 'not_found' || caught.status === 404)
          ) {
            setAsrCatalog({ status: 'unsupported' });
          } else {
            setAsrCatalog({ status: 'error', error: describeApiError(caught, baseUrl) });
          }
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, baseUrl]);

  // Sync class-based dark mode on document root when theme changes.
  useEffect(() => {
    const apply = () => {
      const prefersDark =
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-color-scheme: dark)').matches;
      const isDark = theme === 'dark' || (theme === 'system' && prefersDark);
      document.documentElement.classList.toggle('dark', isDark);
    };
    apply();
    if (theme !== 'system' || typeof window.matchMedia !== 'function') {
      return undefined;
    }
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    mq.addEventListener('change', apply);
    return () => mq.removeEventListener('change', apply);
  }, [theme]);

  // Clear pending toast timer on unmount.
  useEffect(
    () => () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    },
    [],
  );

  const showToast = useCallback((message: string) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToast(message);
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 1500);
  }, []);

  const markAsrUsed = useCallback((result: AudioResponse) => {
    const usedEngine = result.asr_engine;
    setAsrWarmupEngineId((current) => {
      if (current === null) return current;
      if (usedEngine !== undefined) {
        return current === usedEngine ? null : current;
      }
      return current === DEFAULT_ASR_ENGINE_ID ? null : current;
    });
  }, []);

  // Validate a model switch against the backend before updating preference.
  const selectAsrEngine = useCallback(
    async (engineId: string) => {
      asrSelectRequestId.current += 1;
      const requestId = asrSelectRequestId.current;
      setValidatingAsrEngineId(engineId);
      setAsrSelectionError(null);
      try {
        const models = await api.getAsrModels();
        if (asrSelectRequestId.current !== requestId) return;
        const engine = findAsrEngine(models, engineId);
        if (!engine) {
          setAsrSelectionError(
            'Invalid selection: this backend does not recognize the chosen speech recognition model.',
          );
          setAnnouncement('Speech model selection was rejected. The previous model is unchanged.');
          return;
        }
        setAsrCatalog({ status: 'ready', models });
        setSelectedAsrEngine(engine.id);
        const ready = isEngineReady(engine);
        setAsrWarmupEngineId(ready ? engine.id : null);
        if (ready) {
          showToast(`Speech model: ${engine.name}`);
          setAnnouncement(
            `Speech recognition model switched to ${engine.name}. The model loads on the next translation.`,
          );
        } else {
          setAnnouncement(
            `${engine.name} is not ready (${engineStateLabel(engine.state)}). Recording stays disabled; no automatic fallback.`,
          );
        }
      } catch (caught) {
        if (asrSelectRequestId.current !== requestId) return;
        if (caught instanceof ApiError && (caught.code === 'not_found' || caught.status === 404)) {
          setAsrCatalog({ status: 'unsupported' });
          setAsrSelectionError(
            'This backend does not support speech recognition model selection (/models/asr). Update the backend to switch engines.',
          );
        } else {
          const described = describeApiError(caught, baseUrl);
          setAsrSelectionError(
            `Could not validate the selected speech model: ${described.message}`,
          );
        }
        setAnnouncement('Speech model switch could not be validated. The previous model is unchanged.');
      } finally {
        if (asrSelectRequestId.current === requestId) {
          setValidatingAsrEngineId(null);
        }
      }
    },
    [api, baseUrl, showToast],
  );

  const handleCopy = useCallback(
    async (text: string, label: string) => {
      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error('Clipboard API unavailable');
        }
        await navigator.clipboard.writeText(text);
        showToast(label);
        setAnnouncement('Copied to clipboard.');
      } catch {
        showToast('Copy unavailable');
        setAnnouncement('Copy failed. Select the text and copy it manually.');
      }
    },
    [showToast],
  );

  // Release the microphone if the app unmounts mid-capture (single clip or live).
  useEffect(
    () => () => {
      const active = activeRecording.current;
      activeRecording.current = null;
      if (active) {
        void active.cancel();
      }
      liveSessionTokenRef.current += 1;
      const capture = liveCaptureRef.current;
      liveCaptureRef.current = null;
      if (capture) {
        void capture.cancel();
      }
      const queue = liveQueueRef.current;
      liveQueueRef.current = null;
      if (queue) {
        queue.cancel();
      }
    },
    [],
  );

  // Elapsed-time ticker while recording.
  useEffect(() => {
    if (recordingState !== 'recording') {
      return undefined;
    }
    const timer = window.setInterval(() => {
      setElapsedMs(performance.now() - startedAt.current);
    }, 100);
    return () => window.clearInterval(timer);
  }, [recordingState]);

  // Live session elapsed-time ticker (only while the microphone is open).
  useEffect(() => {
    if (live.phase !== 'listening') {
      return undefined;
    }
    const timer = window.setInterval(() => {
      const elapsed = performance.now() - liveStartedAtRef.current;
      setLiveElapsedMs(Math.min(LIVE_SESSION_MAX_MS, Math.max(0, elapsed)));
    }, LIVE_TIMER_TICK_MS);
    return () => window.clearInterval(timer);
  }, [live.phase]);

  const finishLiveSession = useCallback(
    (token: number) => {
      if (liveSessionTokenRef.current !== token) {
        return;
      }
      liveSessionTokenRef.current += 1;
      const capture = liveCaptureRef.current;
      liveCaptureRef.current = null;
      if (capture) {
        void capture.cancel();
      }
      const queue = liveQueueRef.current;
      liveQueueRef.current = null;
      if (queue) {
        queue.cancel();
      }
      liveDrainReasonRef.current = null;
      liveLimitStopRef.current = false;
      patchLive({
        phase: 'idle',
        pendingCount: 0,
        inFlightSequence: null,
        inFlightClientSegmentId: null,
        draining: false,
      });
    },
    [patchLive],
  );

  const abortLiveSession = useCallback(
    (options?: { resetCounts?: boolean; resetElapsed?: boolean; clearError?: boolean }) => {
      liveSessionTokenRef.current += 1;
      const capture = liveCaptureRef.current;
      liveCaptureRef.current = null;
      if (capture) {
        void capture.cancel();
      }
      const queue = liveQueueRef.current;
      liveQueueRef.current = null;
      if (queue) {
        queue.cancel();
      }
      liveDrainReasonRef.current = null;
      liveLimitStopRef.current = false;
      patchLive({
        phase: 'idle',
        pendingCount: 0,
        inFlightSequence: null,
        inFlightClientSegmentId: null,
        draining: false,
        ...(options?.resetCounts ? { acceptedCount: 0, skippedCount: 0 } : {}),
      });
      if (options?.resetElapsed) {
        setLiveElapsedMs(0);
      }
      if (options?.clearError) {
        setLiveError(null);
      }
    },
    [patchLive],
  );

  const handleLiveStart = useCallback(async () => {
    if (!effectiveLiveEnabled) {
      return;
    }
    if (modeRef.current !== 'local' || localSubmodeRef.current !== 'live') {
      return;
    }
    if (liveRef.current.phase !== 'idle') {
      return;
    }
    if (!localModelsReady) {
      return;
    }

    const token = liveSessionTokenRef.current + 1;
    liveSessionTokenRef.current = token;
    liveDrainReasonRef.current = null;
    liveLimitStopRef.current = false;
    liveSeenIdsRef.current = new Set();
    setLiveError(null);
    setLiveBanner(null);
    setLiveElapsedMs(0);
    const requestingView: LiveSessionView = { ...INITIAL_LIVE_VIEW, phase: 'requesting' };
    liveRef.current = requestingView;
    setLive(requestingView);
    setAnnouncement('Requesting microphone access for live translation.');

    const queue = new SegmentQueue({
      api,
      ...(selectedAsrParam ? { asrModel: selectedAsrParam } : {}),
      callbacks: {
        onUpdate: (snapshot) => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          patchLive({
            pendingCount: snapshot.pendingCount,
            inFlightSequence: snapshot.inFlightSequence,
            inFlightClientSegmentId: snapshot.inFlightClientSegmentId,
            acceptedCount: snapshot.acceptedCount,
            skippedCount: snapshot.skippedCount,
            draining: snapshot.draining,
          });
        },
        onAccepted: (result, segment, acceptedNumber) => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          if (liveSeenIdsRef.current.has(segment.clientSegmentId)) {
            return;
          }
          liveSeenIdsRef.current.add(segment.clientSegmentId);
          markAsrUsed(result);
          addEntry({
            source: 'live',
            clientSegmentId: segment.clientSegmentId,
            transcriptZhTw: result.transcript_zh_tw,
            translationEn: result.translation_en,
            meta: {
              asrModel: result.asr_model,
              ...(result.asr_engine ? { asrEngine: result.asr_engine } : {}),
              ...(result.asr_engine_name ? { asrEngineName: result.asr_engine_name } : {}),
              ...(result.asr_runtime ? { asrRuntime: result.asr_runtime } : {}),
              translationModel: result.translation_model,
              audioDurationMs: result.audio_duration_ms,
              totalMs: result.timing_ms.total,
              traditionalConversion: result.traditional_conversion,
              live: {
                sequence: segment.sequence,
                liveNumber: acceptedNumber,
                sessionElapsedMs: segment.sessionElapsedMs,
                segmentDurationMs: segment.durationMs,
              },
            },
          });
          setAnnouncement(`Live segment ${acceptedNumber} translated.`);
        },
        onSkipped: (_segment, skippedCount) => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          patchLive({ skippedCount });
          setAnnouncement('No speech detected in a live segment; skipped.');
        },
        onFatal: (failure) => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          finishLiveSession(token);
          setLiveError(describeLiveQueueFailure(failure, baseUrl));
          setAnnouncement('Live translation stopped. See the error message for next steps.');
          if (
            [
              'backend_unreachable',
              'backend_busy',
              'model_not_installed',
              'runtime_unavailable',
              'unknown_asr_model',
              'not_found',
            ].includes(failure.error.code)
          ) {
            void refreshHealth();
          }
        },
        onOverflow: () => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          const capture = liveCaptureRef.current;
          liveCaptureRef.current = null;
          if (capture) {
            void capture.cancel();
          }
          liveDrainReasonRef.current = 'overflow';
          patchLive({ phase: 'draining', pendingCount: 0, draining: true });
          setLiveBanner({
            kind: 'overflow',
            message:
              'Backend is falling behind. Live capture stopped; waiting for the current translation…',
          });
          setAnnouncement(
            'Backend is falling behind. Live capture stopped to avoid dropping audio. You can cancel the current request.',
          );
        },
        onLimitReached: () => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          // The queue stops notifying once the session token advances below,
          // so publish the final accepted count before closing the session.
          patchLive({ acceptedCount: MAX_ACCEPTED_SEGMENTS });
          finishLiveSession(token);
          setLiveBanner({
            kind: 'limit',
            message: `Live session limit reached: ${MAX_ACCEPTED_SEGMENTS} translated segments. Start a new session to continue.`,
          });
          setAnnouncement(
            `Live session limit reached: ${MAX_ACCEPTED_SEGMENTS} translated segments. Live listening stopped.`,
          );
        },
        onDrained: () => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          const reason = liveDrainReasonRef.current;
          finishLiveSession(token);
          if (reason === 'limit10') {
            setLiveBanner({
              kind: 'limit',
              message: '10-minute live session limit reached. Live listening stopped.',
            });
            setAnnouncement(
              '10-minute live session limit reached. Live listening stopped after finishing queued translations.',
            );
          } else if (reason === 'overflow') {
            setLiveBanner({
              kind: 'overflow',
              message:
                'Backend is falling behind. Live capture stopped; the in-flight translation finished.',
            });
          } else {
            setAnnouncement('Live session stopped. Queued translations finished.');
          }
        },
      },
    });
    liveQueueRef.current = queue;

    try {
      const capture = await startLiveCapture({
        sessionId: createLiveSessionId(),
        onSegment: (segment) => {
          if (liveSessionTokenRef.current !== token || !liveQueueRef.current) {
            segment.blob = null;
            return;
          }
          liveQueueRef.current.enqueue(segment);
        },
        onEnded: () => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          if (liveRef.current.phase !== 'listening') {
            return;
          }
          const current = liveCaptureRef.current;
          liveCaptureRef.current = null;
          if (current) {
            void current.cancel();
          }
          liveDrainReasonRef.current = 'mic';
          patchLive({ phase: 'draining', draining: true });
          setLiveBanner({ kind: 'mic', message: 'Microphone disconnected — live listening stopped.' });
          setAnnouncement(
            'Microphone disconnected. Live listening stopped; finishing queued translations.',
          );
          void queue.drain();
        },
        onError: () => {
          if (liveSessionTokenRef.current !== token) {
            return;
          }
          finishLiveSession(token);
          setLiveError({
            code: 'recording_failed',
            message: 'A live audio segment could not be encoded.',
            hint: 'Try again, or switch to Single clip mode.',
          });
          setAnnouncement('Live translation stopped because an audio segment could not be encoded.');
        },
      });

      if (
        liveSessionTokenRef.current !== token ||
        liveRef.current.phase !== 'requesting' ||
        modeRef.current !== 'local' ||
        localSubmodeRef.current !== 'live'
      ) {
        await capture.cancel();
        return;
      }
      liveCaptureRef.current = capture;
      liveStartedAtRef.current = performance.now();
      setLiveElapsedMs(0);
      patchLive({ phase: 'listening' });
      setAnnouncement('Live listening started. Speak naturally and pause briefly between phrases.');
    } catch (caught) {
      if (liveSessionTokenRef.current !== token) {
        return;
      }
      liveSessionTokenRef.current += 1;
      liveQueueRef.current = null;
      queue.cancel();
      patchLive({
        phase: 'idle',
        pendingCount: 0,
        inFlightSequence: null,
        inFlightClientSegmentId: null,
        draining: false,
      });
      setLiveError(describeRecorderError(caught));
      setAnnouncement('Live listening could not start. See the error message for next steps.');
    }
  }, [
    addEntry,
    api,
    baseUrl,
    effectiveLiveEnabled,
    finishLiveSession,
    localModelsReady,
    markAsrUsed,
    patchLive,
    refreshHealth,
    selectedAsrParam,
    startLiveCapture,
  ]);

  const handleLiveStop = useCallback(
    async (reason: 'manual' | 'limit10' = 'manual') => {
      if (liveRef.current.phase !== 'listening') {
        return;
      }
      const token = liveSessionTokenRef.current;
      const capture = liveCaptureRef.current;
      const queue = liveQueueRef.current;
      if (!capture || !queue) {
        return;
      }
      // Release the microphone immediately; the VAD flush is handed to the
      // queue while it is still accepting, then drain() stops new work.
      liveCaptureRef.current = null;
      liveDrainReasonRef.current = reason;
      patchLive({ phase: 'draining', draining: true });
      if (reason === 'limit10') {
        setLiveBanner({
          kind: 'limit',
          message: '10-minute live session limit reached — finishing queued translations.',
        });
        setAnnouncement(
          '10-minute live session limit reached. Microphone released; finishing queued translations.',
        );
      } else {
        setAnnouncement('Microphone released. Finishing queued translations — click Cancel to abort.');
      }

      try {
        await capture.stop();
      } catch {
        if (liveSessionTokenRef.current === token) {
          finishLiveSession(token);
          setLiveError({
            code: 'recording_failed',
            message: 'The live audio could not be finalized.',
            hint: 'Try again, or switch to Single clip mode.',
          });
          setAnnouncement('Live translation stopped because the audio could not be finalized.');
        }
        return;
      }
      if (liveSessionTokenRef.current !== token) {
        return;
      }
      await queue.drain();
    },
    [finishLiveSession, patchLive],
  );

  const handleLiveStopClick = useCallback(() => {
    void handleLiveStop('manual');
  }, [handleLiveStop]);

  // Auto-stop cleanly at the 10-minute limit: flush and drain like manual Stop.
  useEffect(() => {
    if (live.phase !== 'listening' || liveElapsedMs < LIVE_SESSION_MAX_MS) {
      return;
    }
    if (liveLimitStopRef.current) {
      return;
    }
    liveLimitStopRef.current = true;
    void handleLiveStop('limit10');
  }, [handleLiveStop, live.phase, liveElapsedMs]);

  const handleLiveCancel = useCallback(() => {
    const phase = liveRef.current.phase;
    if (phase === 'idle') {
      return;
    }
    const wasOverflow = liveDrainReasonRef.current === 'overflow';
    abortLiveSession({ clearError: true });
    if (wasOverflow) {
      setLiveBanner({
        kind: 'overflow',
        message:
          'Backend is falling behind. Live capture stopped and the in-flight request was cancelled.',
      });
    }
    setAnnouncement('Live session cancelled. Microphone released and queued audio discarded.');
  }, [abortLiveSession]);

  const handleLiveRetry = useCallback(() => {
    if (liveRef.current.phase !== 'idle') {
      return;
    }
    setLiveError(null);
    if (localModelsReady) {
      void handleLiveStart();
    } else {
      void refreshHealth();
    }
  }, [handleLiveStart, localModelsReady, refreshHealth]);

  // Tab hidden: release the microphone immediately, abort queued/in-flight
  // work, and keep a persistent banner for when the user returns.
  useEffect(() => {
    const handleVisibilityChange = (): void => {
      if (document.visibilityState !== 'hidden') {
        return;
      }
      if (modeRef.current !== 'local' || localSubmodeRef.current !== 'live') {
        return;
      }
      if (liveRef.current.phase === 'idle') {
        return;
      }
      abortLiveSession({ clearError: true });
      setLiveBanner({ kind: 'hidden', message: 'Listening stopped because this tab was hidden.' });
      setAnnouncement(
        'Listening stopped because this tab was hidden. Microphone released and queued audio discarded.',
      );
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => document.removeEventListener('visibilitychange', handleVisibilityChange);
  }, [abortLiveSession]);

  const stopRecording = useCallback(async () => {
    const active = activeRecording.current;
    if (!active) {
      return;
    }
    const generation = captureGeneration.current;
    activeRecording.current = null;
    setRecordingState('processing');
    setElapsedMs(Math.min(MAX_RECORDING_MS, Math.max(0, performance.now() - startedAt.current)));
    setAnnouncement('Processing locally. This can take a while on CPU.');
    const isCurrent = (): boolean => captureGeneration.current === generation;
    try {
      const audio = await active.stop();
      if (!isCurrent()) {
        return;
      }
      const result = selectedAsrParam
        ? await api.analyzeAudio(audio, 'linguatw-recording.wav', {
            asrModel: selectedAsrParam,
          })
        : await api.analyzeAudio(audio, 'linguatw-recording.wav');
      if (!isCurrent()) {
        return;
      }
      markAsrUsed(result);
      if (modeRef.current === 'local') {
        addEntry({
          source: 'local',
          transcriptZhTw: result.transcript_zh_tw,
          translationEn: result.translation_en,
          meta: {
            asrModel: result.asr_model,
            ...(result.asr_engine ? { asrEngine: result.asr_engine } : {}),
            ...(result.asr_engine_name ? { asrEngineName: result.asr_engine_name } : {}),
            ...(result.asr_runtime ? { asrRuntime: result.asr_runtime } : {}),
            translationModel: result.translation_model,
            audioDurationMs: result.audio_duration_ms,
            totalMs: result.timing_ms.total,
            traditionalConversion: result.traditional_conversion,
          },
        });
      }
      setError(null);
      setAnnouncement('Transcript and English translation are ready.');
    } catch (caught) {
      if (!isCurrent()) {
        return;
      }
      setError(
        caught instanceof ApiError ? describeApiError(caught, baseUrl) : describeRecorderError(caught),
      );
      setAnnouncement('Translation did not complete. See the error message for next steps.');
      if (
        caught instanceof ApiError &&
        [
          'backend_unreachable',
          'model_not_installed',
          'runtime_unavailable',
          'unknown_asr_model',
          'not_found',
        ].includes(caught.code)
      ) {
        void refreshHealth();
      }
    } finally {
      if (isCurrent()) {
        setRecordingState('idle');
      }
    }
  }, [addEntry, api, baseUrl, markAsrUsed, refreshHealth, selectedAsrParam]);

  // Auto-stop once the clip reaches the documented maximum length.
  useEffect(() => {
    if (
      recordingState === 'recording' &&
      elapsedMs >= MAX_RECORDING_MS &&
      !autoStopRequested.current
    ) {
      autoStopRequested.current = true;
      void stopRecording();
    }
  }, [elapsedMs, recordingState, stopRecording]);

  const handleStart = useCallback(async () => {
    if (recordingState !== 'idle' || mode !== 'local') {
      return;
    }
    if (!localModelsReady) {
      return;
    }
    setError(null);
    autoStopRequested.current = false;
    startAttempt.current += 1;
    const attempt = startAttempt.current;
    setRecordingState('requesting');
    setAnnouncement('Requesting microphone access.');
    try {
      const active = await startRecording();
      if (attempt !== startAttempt.current || modeRef.current !== 'local') {
        await active.cancel();
        return;
      }
      captureGeneration.current += 1;
      activeRecording.current = active;
      startedAt.current = performance.now();
      setElapsedMs(0);
      setRecordingState('recording');
      setAnnouncement('Recording started. Speak a short phrase in Taiwan Mandarin.');
    } catch (caught) {
      if (attempt !== startAttempt.current) {
        return;
      }
      activeRecording.current = null;
      setRecordingState('idle');
      setError(describeRecorderError(caught));
      setAnnouncement('Recording could not start. See the error message for next steps.');
    }
  }, [localModelsReady, mode, recordingState, startRecording]);

  const switchMode = useCallback(
    (next: Mode) => {
      if (next === modeRef.current) {
        return;
      }
      modeRef.current = next;
      captureGeneration.current += 1;
      startAttempt.current += 1;
      const active = activeRecording.current;
      activeRecording.current = null;
      if (active) {
        void active.cancel();
      }
      abortLiveSession({ resetCounts: true, resetElapsed: true, clearError: true });
      setRecordingState('idle');
      setElapsedMs(0);
      setError(null);
      setMode(next);
      setAnnouncement(
        next === 'demo'
          ? 'Demo mode selected. Canned phrases only; no microphone or backend is used.'
          : 'Local backend mode selected.',
      );
      if (next === 'local') {
        void refreshHealth();
      }
    },
    [abortLiveSession, refreshHealth],
  );

  const switchLocalSubmode = useCallback(
    (next: LocalSubmode) => {
      if (next === localSubmodeRef.current) {
        return;
      }
      localSubmodeRef.current = next;
      setLocalSubmode(next);
      // Switching capture mode aborts any active single-clip or live capture.
      captureGeneration.current += 1;
      startAttempt.current += 1;
      const active = activeRecording.current;
      activeRecording.current = null;
      if (active) {
        void active.cancel();
      }
      setRecordingState('idle');
      setElapsedMs(0);
      setError(null);
      abortLiveSession({ resetCounts: true, resetElapsed: true, clearError: true });
      setAnnouncement(
        next === 'live'
          ? 'Live translation selected. Near-live utterance segments; not word-by-word streaming.'
          : 'Single clip selected. One WAV clip per recording.',
      );
    },
    [abortLiveSession],
  );

  const handleStop = useCallback(() => {
    void stopRecording();
  }, [stopRecording]);

  const addDemoPhrase = useCallback(() => {
    const { phrase, resolvedIndex } = nextDemoPhrase(nextDemoIndex);
    addEntry({
      source: 'demo',
      transcriptZhTw: phrase.transcriptZhTw,
      translationEn: phrase.translationEn,
    });
    setNextDemoIndex((resolvedIndex + 1) % DEMO_PHRASES.length);
    setAnnouncement('Demo phrase added. Demo output is a fixed phrasebook, not a model translation.');
  }, [addEntry, nextDemoIndex]);

  const clearConversation = useCallback(() => {
    setEntries([]);
    setAnnouncement('Conversation cleared from this tab.');
  }, []);

  const dismissBanner = useCallback(() => {
    setError(null);
    setLiveError(null);
    setLiveBanner(null);
  }, []);
  const openDemo = useCallback(() => switchMode('demo'), [switchMode]);
  const switchToLocal = useCallback(() => switchMode('local'), [switchMode]);
  const retryHealth = useCallback(() => void refreshHealth(), [refreshHealth]);
  const handleSelectAsrEngine = useCallback(
    (engineId: string) => {
      void selectAsrEngine(engineId);
    },
    [selectAsrEngine],
  );
  const handleUseInstalledWhisper = useCallback(() => {
    if (!whisperReady) {
      return;
    }
    if (asrCatalog.status !== 'ready') {
      setSelectedAsrEngine(DEFAULT_ASR_ENGINE_ID);
      setAsrWarmupEngineId(null);
      setAsrSelectionError(null);
      showToast('Speech model: Whisper Small');
      setAnnouncement('Switched to the installed default Whisper model.');
      return;
    }
    void selectAsrEngine(DEFAULT_ASR_ENGINE_ID);
  }, [asrCatalog.status, selectAsrEngine, showToast, whisperReady]);

  const showLivePanel = effectiveLiveEnabled && mode === 'local' && localSubmode === 'live';
  const health = toBackendHealth(connection);
  const modelsNotReady = connection.status === 'online' && !localModelsReady;
  const showUseWhisperAction =
    selectedAsrEngine !== DEFAULT_ASR_ENGINE_ID && whisperReady;

  const activeError = showLivePanel ? liveError : error;
  const sessionState = deriveLiveSessionState(live, liveBanner, activeError);
  const activeSegmentLabel = showLivePanel ? describeActiveLiveLabel(live) : undefined;

  let blockedReason: string | null = null;
  if (mode === 'local') {
    if (connection.status === 'checking') {
      blockedReason = 'Checking backend readiness…';
    } else if (connection.status === 'offline') {
      blockedReason = 'Local backend unreachable. Tap status above or try Demo mode.';
    } else if (!localModelsReady) {
      if (selectedAsrEngine !== DEFAULT_ASR_ENGINE_ID && !selectedAsrReady) {
        blockedReason = `Speech recognition model ${selectedAsrLabel} is not ready (${selectedAsrStatus}). Open Settings to finish setup or choose installed Whisper.`;
      } else {
        blockedReason = 'Backend models are not ready yet. Demo mode works offline.';
      }
    }
  }

  const visibleEntries = useMemo(
    () =>
      entries.map((entry) => ({
        ...entry,
        repetitionDetected:
          entry.repetitionDetected ??
          (entry.source !== 'demo' && detectRepetition(entry.translationEn)),
      })),
    [entries],
  );

  const handleToggleSingleClip = useCallback(() => {
    if (recordingState === 'recording') {
      handleStop();
    } else if (recordingState === 'idle') {
      void handleStart();
    }
  }, [handleStart, handleStop, recordingState]);

  const handleRetryBanner = useCallback(() => {
    if (showLivePanel) {
      handleLiveRetry();
    } else {
      setError(null);
      if (localModelsReady) {
        void handleStart();
      } else {
        void refreshHealth();
      }
    }
  }, [handleLiveRetry, handleStart, localModelsReady, refreshHealth, showLivePanel]);

  const handleToggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'light' ? 'dark' : prev === 'dark' ? 'system' : 'light'));
  }, []);

  const handleToggleOrder = useCallback(() => {
    setOrder((prev) => (prev === 'newest_bottom' ? 'newest_first' : 'newest_bottom'));
  }, []);

  return (
    <div className="mobile-shell">
      <TopBar
        mode={mode}
        health={health}
        modelsNotReady={modelsNotReady}
        sessionState={sessionState}
        isSingleRecording={recordingState === 'recording'}
        hasEntries={visibleEntries.length > 0}
        onOpenSettings={() => setSettingsOpen(true)}
        onClear={clearConversation}
      />

      <StatusBanner
        mode={mode}
        sessionState={sessionState}
        queuedCount={live.pendingCount}
        maxQueueDepth={DEFAULT_SESSION_LIMITS.maxQueueDepth}
        backlogWarnDepth={DEFAULT_SESSION_LIMITS.backlogWarnDepth}
        errorTitle={showLivePanel ? 'Live session stopped' : 'Recording failed'}
        errorMessage={activeError?.message ?? null}
        errorHint={activeError?.hint ?? null}
        infoBanner={liveBanner}
        onDismiss={dismissBanner}
        onDismissInfo={() => setLiveBanner(null)}
        onRetry={handleRetryBanner}
        onOpenDemo={openDemo}
        onSwitchToLocal={switchToLocal}
        onUseInstalledWhisper={showUseWhisperAction ? handleUseInstalledWhisper : undefined}
      />

      <p className="sr-only" role="status" aria-live="polite">
        {announcement}
      </p>

      <ConversationList
        entries={visibleEntries}
        order={order}
        forceShowTimings={showTimings}
        mode={mode}
        captureMode={localSubmode}
        onCopy={(text, label) => void handleCopy(text, label)}
      />

      <LivePanel
        mode={mode}
        captureMode={localSubmode}
        liveModeEnabled={effectiveLiveEnabled}
        sessionState={sessionState}
        isLiveRequesting={showLivePanel && live.phase === 'requesting'}
        elapsedSeconds={Math.floor(liveElapsedMs / 1000)}
        acceptedCount={showLivePanel ? live.acceptedCount : visibleEntries.length}
        skippedCount={showLivePanel ? live.skippedCount : 0}
        activeSegmentLabel={activeSegmentLabel}
        limits={DEFAULT_SESSION_LIMITS}
        isSingleRecording={recordingState === 'recording'}
        isSingleRequesting={recordingState === 'requesting'}
        isSingleProcessing={recordingState === 'processing'}
        singleElapsedMs={elapsedMs}
        canRecord={localModelsReady}
        blockedReason={blockedReason}
        onChangeCaptureMode={switchLocalSubmode}
        onStartLive={() => void handleLiveStart()}
        onStopLive={handleLiveStopClick}
        onCancelLive={handleLiveCancel}
        onToggleSingleClip={handleToggleSingleClip}
        onPlayDemo={addDemoPhrase}
      />

      <SettingsSheet
        open={settingsOpen}
        mode={mode}
        health={health}
        connection={connection}
        backendUrl={baseUrl}
        order={order}
        theme={theme}
        showTimings={showTimings}
        appVersion={APP_CONFIG.version}
        asrCatalog={asrCatalog}
        selectedAsrEngine={selectedAsrEngine}
        validatingAsrEngineId={validatingAsrEngineId}
        warmingAsrEngineId={asrWarmupEngineId}
        asrSelectionError={asrSelectionError}
        whisperReady={whisperReady}
        modelsReady={localModelsReady}
        onClose={() => setSettingsOpen(false)}
        onChangeMode={switchMode}
        onRecheckBackend={retryHealth}
        onRetryAsrModels={retryHealth}
        onSelectAsrEngine={handleSelectAsrEngine}
        onUseInstalledWhisper={handleUseInstalledWhisper}
        onToggleOrder={handleToggleOrder}
        onToggleTheme={handleToggleTheme}
        onToggleShowTimings={setShowTimings}
      />

      {toast ? (
        <div role="status" className="toast">
          {toast}
        </div>
      ) : null}
    </div>
  );
}
