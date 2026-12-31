import type { LiveBanner } from '../live/types';
import type { AppMode, LiveSessionState } from '../mode';

export interface StatusBannerProps {
  mode: AppMode;
  sessionState: LiveSessionState;
  queuedCount: number;
  maxQueueDepth: number;
  backlogWarnDepth?: number;
  errorTitle?: string;
  errorMessage?: string | null;
  errorHint?: string | null;
  infoBanner?: LiveBanner | null;
  onDismiss: () => void;
  onDismissInfo?: () => void;
  onRetry?: () => void;
  onOpenDemo?: () => void;
  onSwitchToLocal?: () => void;
  /** Explicit user action when the selected ASR engine is not ready. */
  onUseInstalledWhisper?: () => void;
}

export function StatusBanner({
  mode,
  sessionState,
  queuedCount,
  maxQueueDepth,
  backlogWarnDepth = 2,
  errorTitle = 'Live session stopped',
  errorMessage,
  errorHint,
  infoBanner,
  onDismiss,
  onDismissInfo,
  onRetry,
  onOpenDemo,
  onSwitchToLocal,
  onUseInstalledWhisper,
}: StatusBannerProps) {
  if (mode === 'demo') {
    return (
      <div className="banner banner--demo banner--center">
        <span>Offline demo · zero network requests</span>
        {onSwitchToLocal ? (
          <button type="button" onClick={onSwitchToLocal} className="banner__link">
            Switch to Local
          </button>
        ) : null}
      </div>
    );
  }

  if (sessionState === 'hidden_stopped') {
    return (
      <div role="status" className="banner banner--warn">
        <div className="banner__body">
          <div className="banner__title">Listening stopped</div>
          <div className="banner__detail">
            {infoBanner?.message ?? 'The app moved to the background, so the mic was released.'}
          </div>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          className="banner__btn banner__btn--warn"
        >
          OK
        </button>
      </div>
    );
  }

  if (sessionState === 'error' && errorMessage) {
    return (
      <div role="alert" className="banner banner--error">
        <div className="banner__body">
          <div className="banner__title">{errorTitle}</div>
          <div className="banner__detail">{errorMessage}</div>
          {errorHint ? <div className="banner__detail">{errorHint}</div> : null}
          <div className="banner__actions">
            {onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="banner__btn banner__btn--danger-solid"
              >
                Retry
              </button>
            ) : null}
            {onUseInstalledWhisper ? (
              <button
                type="button"
                onClick={onUseInstalledWhisper}
                className="banner__btn banner__btn--danger"
              >
                Use installed Whisper
              </button>
            ) : null}
            {onOpenDemo ? (
              <button
                type="button"
                onClick={onOpenDemo}
                className="banner__btn banner__btn--danger"
              >
                Open Demo
              </button>
            ) : null}
          </div>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss error"
          className="banner__close"
        >
          ✕
        </button>
      </div>
    );
  }

  if (sessionState === 'backlog' || (sessionState === 'listening' && queuedCount >= backlogWarnDepth)) {
    return (
      <div role="status" className="banner banner--warn banner--center">
        <span>
          <strong>{queuedCount} queued</strong> — backend is falling behind.
        </span>
        <span className="banner__quota">
          {queuedCount} / {maxQueueDepth}
        </span>
      </div>
    );
  }

  if (sessionState === 'cold_start') {
    return (
      <div role="status" className="banner banner--teal banner--center">
        <div className="banner__row">
          <span className="ping-dot" aria-hidden="true">
            <span className="ping-dot__ring" />
            <span className="ping-dot__core" />
          </span>
          <span>
            <strong>Warming up models</strong> — pause briefly after your first phrase.
          </span>
        </div>
      </div>
    );
  }

  if (infoBanner) {
    const toneClass =
      infoBanner.kind === 'mic' || infoBanner.kind === 'overflow'
        ? 'banner--error'
        : 'banner--warn';
    return (
      <div role="status" className={`banner ${toneClass} banner--center`}>
        <div className="banner__body">
          <span>{infoBanner.message}</span>
        </div>
        <button
          type="button"
          onClick={onDismissInfo ?? onDismiss}
          aria-label="Dismiss notice"
          className="banner__close"
        >
          ✕
        </button>
      </div>
    );
  }

  return null;
}
