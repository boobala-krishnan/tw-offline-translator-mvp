import type { AppMode, BackendHealth, LiveSessionState } from '../mode';
import { TrashIcon } from './icons';

export interface TopBarProps {
  mode: AppMode;
  health: BackendHealth;
  modelsNotReady?: boolean;
  sessionState: LiveSessionState;
  isSingleRecording?: boolean;
  onOpenSettings: () => void;
  onClear: () => void;
  hasEntries: boolean;
}

export function TopBar({
  mode,
  health,
  modelsNotReady = false,
  sessionState,
  isSingleRecording = false,
  onOpenSettings,
  onClear,
  hasEntries,
}: TopBarProps) {
  const isMicActive =
    isSingleRecording ||
    sessionState === 'listening' ||
    sessionState === 'cold_start' ||
    sessionState === 'backlog';

  let dotClass = 'dot dot--ok';
  let statusText = 'Local · Ready';

  if (mode === 'demo') {
    dotClass = 'dot dot--muted';
    statusText = 'Demo · Offline';
  } else if (isMicActive) {
    dotClass = 'dot dot--error dot--pulse';
    statusText = 'Local · Mic active';
  } else if (health === 'checking') {
    dotClass = 'dot dot--warn dot--pulse';
    statusText = 'Local · Checking…';
  } else if (health === 'unreachable') {
    dotClass = 'dot dot--error';
    statusText = 'Local · Offline';
  } else if (modelsNotReady) {
    dotClass = 'dot dot--warn';
    statusText = 'Local · Not ready';
  }

  return (
    <header className="topbar">
      <div className="topbar__row">
        <div className="topbar__brand">
          <div className="topbar__logo" aria-hidden="true">
            TW
          </div>
          <div className="topbar__meta">
            <div className="topbar__title-row">
              <h1 className="topbar__title">LinguaTW</h1>
              <span className="topbar__pair">繁→EN</span>
            </div>

            <button
              type="button"
              onClick={onOpenSettings}
              aria-label="Open settings, backend status, and privacy details"
              className="topbar__status-btn"
            >
              <span className={dotClass} aria-hidden="true" />
              <span className="topbar__status-text">{statusText}</span>
              <svg
                className="topbar__chevron"
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
              >
                <path
                  fillRule="evenodd"
                  d="M5.23 7.21a.75.75 0 011.06.02L10 11.17l3.71-3.94a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
                  clipRule="evenodd"
                />
              </svg>
            </button>
          </div>
        </div>

        <div className="topbar__actions">
          <button
            type="button"
            onClick={onClear}
            disabled={!hasEntries}
            title="Clear conversation"
            aria-label="Clear conversation"
            className="icon-btn"
          >
            <TrashIcon width={18} height={18} />
          </button>

          <button
            type="button"
            onClick={onOpenSettings}
            title="Settings and privacy"
            aria-label="Settings and privacy"
            className="icon-btn"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
              focusable="false"
            >
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9c.26.6.77 1.02 1.42 1.09H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z" />
            </svg>
          </button>
        </div>
      </div>
    </header>
  );
}
