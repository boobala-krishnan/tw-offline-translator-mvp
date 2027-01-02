import { MAX_RECORDING_SECONDS } from '../audio/wav';
import {
  formatElapsed,
  type AppMode,
  type LiveSessionState,
  type LocalCaptureMode,
  type SessionLimits,
} from '../mode';
import { MicIcon, StopIcon } from './icons';

export interface LivePanelProps {
  mode: AppMode;
  captureMode: LocalCaptureMode;
  liveModeEnabled: boolean;
  sessionState: LiveSessionState;
  isLiveRequesting?: boolean;
  elapsedSeconds: number;
  acceptedCount: number;
  skippedCount: number;
  activeSegmentLabel?: string;
  limits: SessionLimits;
  isSingleRecording?: boolean;
  isSingleRequesting?: boolean;
  isSingleProcessing?: boolean;
  singleElapsedMs?: number;
  canRecord?: boolean;
  blockedReason?: string | null;
  onChangeCaptureMode: (next: LocalCaptureMode) => void;
  onStartLive: () => void;
  onStopLive: () => void;
  onCancelLive: () => void;
  onToggleSingleClip: () => void;
  onPlayDemo?: () => void;
}

const SINGLE_MAX_MS = MAX_RECORDING_SECONDS * 1000;

export function LivePanel({
  mode,
  captureMode,
  liveModeEnabled,
  sessionState,
  isLiveRequesting = false,
  elapsedSeconds,
  acceptedCount,
  skippedCount,
  activeSegmentLabel,
  limits,
  isSingleRecording = false,
  isSingleRequesting = false,
  isSingleProcessing = false,
  singleElapsedMs = 0,
  canRecord = true,
  blockedReason = null,
  onChangeCaptureMode,
  onStartLive,
  onStopLive,
  onCancelLive,
  onToggleSingleClip,
  onPlayDemo,
}: LivePanelProps) {
  const isDemo = mode === 'demo';
  const isSingle = !isDemo && (!liveModeEnabled || captureMode === 'single');
  const isListening =
    !isDemo &&
    !isSingle &&
    (sessionState === 'listening' ||
      sessionState === 'cold_start' ||
      sessionState === 'backlog');
  const isDraining = !isDemo && !isSingle && sessionState === 'draining';
  const isLiveBusy = isLiveRequesting || isListening || isDraining;
  const isSingleBusy = isSingleRecording || isSingleRequesting || isSingleProcessing;

  const clampedSingleMs = Math.min(SINGLE_MAX_MS, Math.max(0, singleElapsedMs));
  const singleProgressPct = isSingleRecording
    ? Math.min(100, (clampedSingleMs / SINGLE_MAX_MS) * 100)
    : 0;

  const metaText = isDemo
    ? `${acceptedCount} sample ${acceptedCount === 1 ? 'phrase' : 'phrases'}`
    : isSingle
      ? isSingleRecording
        ? `${(clampedSingleMs / 1000).toFixed(1)}s / ${MAX_RECORDING_SECONDS}s`
        : 'One clip per tap'
      : `${formatElapsed(elapsedSeconds)} / ${formatElapsed(limits.maxSessionSeconds)} · ${acceptedCount}/${limits.maxAcceptedSegments}`;

  return (
    <footer className="dock">
      {/* Top Dock Row: Sub-mode Toggle + Elapsed/Quota */}
      <div className="dock__top">
        {isDemo ? (
          <span className="dock__label">Demo mode</span>
        ) : liveModeEnabled ? (
          <div className="segmented" role="group" aria-label="Local capture mode">
            <button
              type="button"
              onClick={() => onChangeCaptureMode('live')}
              disabled={isLiveBusy || isSingleBusy}
              aria-pressed={captureMode === 'live'}
              className={`segmented__btn${
                captureMode === 'live' ? ' segmented__btn--active' : ''
              }`}
            >
              Live <span className="segmented__tag">beta</span>
            </button>
            <button
              type="button"
              onClick={() => onChangeCaptureMode('single')}
              disabled={isLiveBusy || isSingleBusy}
              aria-pressed={captureMode === 'single'}
              className={`segmented__btn${
                captureMode === 'single' ? ' segmented__btn--active' : ''
              }`}
            >
              Single clip
            </button>
          </div>
        ) : (
          <span className="dock__label">Single clip</span>
        )}

        <span
          className="dock__meta"
          role={isListening || isSingleRecording ? 'timer' : undefined}
          aria-label={isListening ? 'Live session time' : isSingleRecording ? 'Recording time' : undefined}
        >
          {metaText}
        </span>
      </div>

      {/* Single-clip recording progress bar */}
      {isSingle && isSingleRecording ? (
        <div
          className="dock__progress"
          role="progressbar"
          aria-label="Recording time"
          aria-valuemin={0}
          aria-valuemax={SINGLE_MAX_MS}
          aria-valuenow={Math.round(clampedSingleMs)}
        >
          <div
            className="dock__progress-bar"
            style={{ width: `${singleProgressPct}%` }}
          />
        </div>
      ) : null}

      {/* Live Status Strip */}
      <div role="status" aria-live="polite" className="dock__status">
        {isListening ? (
          <>
            <div className="dock__status-main">
              <span className="ping-dot ping-dot--live" aria-hidden="true">
                <span className="ping-dot__ring" />
                <span className="ping-dot__core" />
              </span>
              <span className="dock__status-text">
                {activeSegmentLabel ?? 'Listening…'}
              </span>
            </div>
            <span className="dock__status-side">
              {skippedCount > 0 ? `${skippedCount} silent skipped` : 'Mic open'}
            </span>
          </>
        ) : isLiveRequesting ? (
          <>
            <div className="dock__status-main">
              <span className="spinner" aria-hidden="true" />
              <span className="dock__status-text">Waiting for mic permission…</span>
            </div>
            <span className="dock__status-side">Live</span>
          </>
        ) : isDraining ? (
          <>
            <div className="dock__status-main">
              <span className="dot dot--warn dot--pulse" aria-hidden="true" />
              <span className="dock__status-text">
                {activeSegmentLabel ?? 'Mic off · finishing last segment…'}
              </span>
            </div>
            <span className="dock__status-side">Draining</span>
          </>
        ) : isSingle && isSingleRecording ? (
          <>
            <div className="dock__status-main">
              <span className="ping-dot ping-dot--live" aria-hidden="true">
                <span className="ping-dot__ring" />
                <span className="ping-dot__core" />
              </span>
              <span className="dock__status-text">Recording — speak naturally</span>
            </div>
            <span className="dock__status-side">Max {MAX_RECORDING_SECONDS}s</span>
          </>
        ) : isSingle && isSingleProcessing ? (
          <div className="dock__status-main">
            <span className="spinner" aria-hidden="true" />
            <span className="dock__status-text">Transcribing &amp; translating on the local backend…</span>
          </div>
        ) : isSingle && isSingleRequesting ? (
          <div className="dock__status-main">
            <span className="spinner" aria-hidden="true" />
            <span className="dock__status-text">Waiting for mic permission…</span>
          </div>
        ) : (
          <span className="dock__status-text">
            {isDemo
              ? 'Interactive offline preview · canned phrasebook'
              : isSingle
                ? 'Record one WAV clip, tap Stop to translate'
                : sessionState === 'hidden_stopped'
                  ? 'Mic released · tap Start to resume'
                  : `Ready · ${acceptedCount} translated${skippedCount > 0 ? ` · ${skippedCount} skipped` : ''}`}
          </span>
        )}
      </div>

      {/* Blocked reason (backend checking / offline / not ready) */}
      {!isDemo && !isLiveBusy && !isSingleBusy && blockedReason ? (
        <p className="dock__blocked">{blockedReason}</p>
      ) : null}

      {/* Primary Thumb-Zone Action Row (56px height) */}
      <div className="dock__actions">
        {isDemo ? (
          <button
            type="button"
            onClick={onPlayDemo}
            className="primary-btn"
          >
            Add demo phrase
          </button>
        ) : isListening ? (
          <button
            type="button"
            onClick={onStopLive}
            className="primary-btn primary-btn--stop"
          >
            <StopIcon width={18} height={18} />
            Stop listening
          </button>
        ) : isLiveRequesting ? (
          <>
            <button
              type="button"
              disabled
              className="primary-btn primary-btn--flex"
            >
              <span className="spinner spinner--light" aria-hidden="true" />
              Allow mic…
            </button>
            <button
              type="button"
              onClick={onCancelLive}
              className="secondary-dock-btn"
            >
              Cancel
            </button>
          </>
        ) : isDraining ? (
          <>
            <button
              type="button"
              disabled
              className="primary-btn primary-btn--flex"
            >
              Finishing last clip…
            </button>
            <button
              type="button"
              onClick={onCancelLive}
              className="secondary-dock-btn"
            >
              Cancel
            </button>
          </>
        ) : isSingle ? (
          <button
            type="button"
            onClick={onToggleSingleClip}
            disabled={!isSingleRecording && (!canRecord || isSingleProcessing || isSingleRequesting)}
            className={`primary-btn${isSingleRecording ? ' primary-btn--stop' : ''}`}
          >
            {isSingleRecording ? (
              <>
                <StopIcon width={18} height={18} />
                Stop &amp; translate
              </>
            ) : isSingleProcessing ? (
              <>
                <span className="spinner spinner--light" aria-hidden="true" />
                Working on local backend…
              </>
            ) : isSingleRequesting ? (
              <>
                <span className="spinner spinner--light" aria-hidden="true" />
                Waiting for permission…
              </>
            ) : (
              <>
                <MicIcon width={20} height={20} />
                Record single clip
              </>
            )}
          </button>
        ) : (
          <button
            type="button"
            onClick={onStartLive}
            disabled={!canRecord}
            className="primary-btn"
          >
            <MicIcon width={20} height={20} />
            Start listening
          </button>
        )}
      </div>

      <p className="dock__footnote">
        {isDemo
          ? 'Sample phrases only · not produced by a model · mic disabled'
          : isSingle
            ? `One WAV clip per recording · max ${MAX_RECORDING_SECONDS}s · sent only to your local backend`
            : isListening
              ? 'Automatic utterance segments · not word-by-word streaming'
              : `Up to ${Math.round(limits.maxSessionSeconds / 60)} min · ${limits.maxAcceptedSegments} segments · sent only to your local backend`}
      </p>
    </footer>
  );
}
