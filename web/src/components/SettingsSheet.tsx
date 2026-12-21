import { useEffect } from 'react';
import type { ConnectionState } from '../connection';
import type { AppMode, BackendHealth, CardOrder, PhoneTheme } from '../mode';
import { ShieldIcon } from './icons';

export interface SettingsSheetProps {
  open: boolean;
  mode: AppMode;
  health: BackendHealth;
  connection?: ConnectionState;
  backendUrl: string;
  order: CardOrder;
  theme: PhoneTheme;
  showTimings: boolean;
  appVersion?: string;
  onClose: () => void;
  onChangeMode: (next: AppMode) => void;
  onRecheckBackend: () => void;
  onToggleOrder: () => void;
  onToggleTheme: () => void;
  onToggleShowTimings: (next: boolean) => void;
}

export function SettingsSheet({
  open,
  mode,
  health,
  connection,
  backendUrl,
  order,
  theme,
  showTimings,
  appVersion = '0.1.0',
  onClose,
  onChangeMode,
  onRecheckBackend,
  onToggleOrder,
  onToggleTheme,
  onToggleShowTimings,
}: SettingsSheetProps) {
  useEffect(() => {
    if (!open) return undefined;
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const modelsNotReady =
    connection?.status === 'online' && !connection.health.models_ready;

  const badgeClass =
    health === 'ready' && !modelsNotReady
      ? 'sheet__badge'
      : health === 'checking' || modelsNotReady
        ? 'sheet__badge sheet__badge--warn'
        : 'sheet__badge sheet__badge--error';

  const dotClass =
    health === 'ready' && !modelsNotReady
      ? 'dot dot--sm dot--ok'
      : health === 'checking'
        ? 'dot dot--sm dot--warn dot--pulse'
        : modelsNotReady
          ? 'dot dot--sm dot--warn'
          : 'dot dot--sm dot--error';

  const badgeLabel =
    health === 'ready'
      ? modelsNotReady
        ? 'Models not ready'
        : 'Models ready'
      : health === 'checking'
        ? 'Checking…'
        : 'Unreachable';

  return (
    <div
      className="sheet-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Settings and privacy"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="sheet">
        <div className="sheet__handle-wrap" aria-hidden="true">
          <div className="sheet__handle" />
        </div>

        <div className="sheet__header">
          <div>
            <h2 className="sheet__title">Settings &amp; Privacy</h2>
            <p className="sheet__subtitle">
              Session only · nothing saved on disk
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="sheet__close"
          >
            ✕
          </button>
        </div>

        {/* Privacy Summary */}
        <section className="sheet__card" aria-label="Privacy details">
          <div className="sheet__privacy-title">
            <ShieldIcon width={16} height={16} className="sheet__privacy-icon" />
            <span>Privacy-first by design</span>
          </div>
          <ul className="sheet__list">
            <li>No cloud inference or translation fallback</li>
            <li>No telemetry, analytics, ads, or remote fonts</li>
            <li>Audio blobs are released after upload or discard</li>
          </ul>
        </section>

        {/* Mode Picker */}
        <section className="sheet__section">
          <h3 className="sheet__section-title">Inference Mode</h3>
          <div className="sheet__mode-grid">
            <button
              type="button"
              onClick={() => {
                onChangeMode('local');
                onClose();
              }}
              aria-pressed={mode === 'local'}
              className={`sheet__mode-btn${
                mode === 'local' ? ' sheet__mode-btn--active' : ''
              }`}
            >
              <span className="sheet__mode-title">Local backend</span>
              <span className="sheet__mode-desc">Your FastAPI server</span>
            </button>

            <button
              type="button"
              onClick={() => {
                onChangeMode('demo');
                onClose();
              }}
              aria-pressed={mode === 'demo'}
              className={`sheet__mode-btn${
                mode === 'demo' ? ' sheet__mode-btn--active' : ''
              }`}
            >
              <span className="sheet__mode-title">Demo (offline)</span>
              <span className="sheet__mode-desc">Canned phrases, no mic</span>
            </button>
          </div>
        </section>

        {/* Backend Connection */}
        <section className="sheet__card" aria-label="Local backend status">
          <div className="sheet__card-head">
            <span>Local backend</span>
            <span className={badgeClass}>
              <span className={dotClass} aria-hidden="true" />
              {badgeLabel}
            </span>
          </div>

          <div className="sheet__url">{backendUrl}</div>

          {connection?.status === 'online' ? (
            <details className="sheet__details">
              <summary>Model details</summary>
              <ul className="sheet__model-list">
                <li className="sheet__model-row">
                  <span>
                    <strong>ASR</strong>{' '}
                    <span className="sheet__model-id">
                      {connection.health.models.asr.id}
                    </span>
                  </span>
                  <span>{connection.health.models.asr.state}</span>
                </li>
                <li className="sheet__model-row">
                  <span>
                    <strong>MT</strong>{' '}
                    <span className="sheet__model-id">
                      {connection.health.models.translation.id}
                    </span>
                  </span>
                  <span>{connection.health.models.translation.state}</span>
                </li>
              </ul>
            </details>
          ) : null}

          <p className="sheet__note">
            Mobile browsers require <code>https://</code> or{' '}
            <code>adb reverse</code> for live mic capture (
            <code>AudioWorklet</code>). Background recording is unsupported.
          </p>

          <button
            type="button"
            onClick={onRecheckBackend}
            className="sheet__action-btn"
          >
            Re-check connection
          </button>
        </section>

        {/* Preferences */}
        <section className="sheet__section">
          <h3 className="sheet__section-title">Preferences</h3>
          <div className="sheet__prefs">
            <div className="sheet__pref-row">
              <span>Appearance</span>
              <button
                type="button"
                onClick={onToggleTheme}
                className="sheet__pref-btn"
              >
                {theme}
              </button>
            </div>

            <div className="sheet__pref-row">
              <span>Card order</span>
              <button
                type="button"
                onClick={onToggleOrder}
                className="sheet__pref-btn sheet__pref-btn--plain"
              >
                {order === 'newest_bottom' ? 'Newest at bottom' : 'Newest first'}
              </button>
            </div>

            <label className="sheet__pref-row sheet__pref-row--click">
              <span>Show inference timings</span>
              <input
                type="checkbox"
                checked={showTimings}
                onChange={(e) => onToggleShowTimings(e.target.checked)}
                className="sheet__checkbox"
              />
            </label>
          </div>
        </section>

        <p className="sheet__footer">
          LinguaTW {appVersion} · Local beta · Zero persistence
        </p>
      </div>
    </div>
  );
}
