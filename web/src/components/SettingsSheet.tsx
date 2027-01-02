import { useEffect } from 'react';
import {
  DEFAULT_ASR_ENGINE_ID,
  engineStatusLabel,
  engineStatusTone,
  fallbackWhisperInfo,
  isEngineReady,
  type AsrCatalogState,
  type AsrStatusLabel,
} from '../asr';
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
  asrCatalog: AsrCatalogState;
  selectedAsrEngine: string;
  validatingAsrEngineId?: string | null;
  warmingAsrEngineId?: string | null;
  asrSelectionError?: string | null;
  whisperReady: boolean;
  modelsReady?: boolean;
  onClose: () => void;
  onChangeMode: (next: AppMode) => void;
  onRecheckBackend: () => void;
  onRetryAsrModels: () => void;
  onSelectAsrEngine: (engineId: string) => void;
  onUseInstalledWhisper: () => void;
  onToggleOrder: () => void;
  onToggleTheme: () => void;
  onToggleShowTimings: (next: boolean) => void;
}

function statusClassName(label: AsrStatusLabel): string {
  return `asr-status asr-status--${engineStatusTone(label)}`;
}

interface AsrModelSectionProps {
  connection?: ConnectionState;
  asrCatalog: AsrCatalogState;
  selectedAsrEngine: string;
  validatingAsrEngineId?: string | null;
  warmingAsrEngineId?: string | null;
  asrSelectionError?: string | null;
  whisperReady: boolean;
  onSelectAsrEngine: (engineId: string) => void;
  onUseInstalledWhisper: () => void;
  onRetryAsrModels: () => void;
}

function UseWhisperAction({
  selectedAsrEngine,
  whisperReady,
}: {
  selectedAsrEngine: string;
  whisperReady: boolean;
}) {
  if (selectedAsrEngine === DEFAULT_ASR_ENGINE_ID) {
    return null;
  }
  if (whisperReady) {
    return null;
  }
  return (
    <p className="sheet__note">
      Whisper is not ready either. Run <code>python -m linguatw.setup_models</code> on
      the backend host.
    </p>
  );
}

function AsrModelSection({
  connection,
  asrCatalog,
  selectedAsrEngine,
  validatingAsrEngineId = null,
  warmingAsrEngineId = null,
  asrSelectionError = null,
  whisperReady,
  onSelectAsrEngine,
  onUseInstalledWhisper,
  onRetryAsrModels,
}: AsrModelSectionProps) {
  const defaultAsr = connection?.status === 'online' ? connection.health.models.asr : null;
  const fallback = fallbackWhisperInfo(defaultAsr);
  const useWhisperButton =
    selectedAsrEngine !== DEFAULT_ASR_ENGINE_ID && whisperReady ? (
      <button type="button" onClick={onUseInstalledWhisper} className="sheet__action-btn">
        Use installed Whisper
      </button>
    ) : null;

  if (asrCatalog.status === 'loading') {
    return (
      <div className="sheet__model-panel" role="status">
        <div className="asr-option__head">
          <span className="asr-option__name">Checking local speech models…</span>
          <span className={statusClassName('Loading')}>Loading</span>
        </div>
        <p className="sheet__note">
          Reading local model status from the backend. No download is started.
        </p>
        {asrSelectionError ? (
          <p className="sheet__note" role="alert">
            {asrSelectionError}
          </p>
        ) : null}
      </div>
    );
  }

  if (asrCatalog.status === 'ready') {
    const engines = asrCatalog.models.engines;
    const selectedEngine = engines.find((engine) => engine.id === selectedAsrEngine) ?? null;
    const selectedReady = isEngineReady(selectedEngine);
    const selectedLabel: AsrStatusLabel = selectedEngine
      ? engineStatusLabel(selectedEngine, {
          validating: validatingAsrEngineId === selectedEngine.id,
        })
      : 'Error';

    return (
      <>
        <div
          className="asr-list"
          role="radiogroup"
          aria-labelledby="asr-model-heading"
        >
          {engines.map((engine) => {
            const selected = engine.id === selectedAsrEngine;
            const validating = validatingAsrEngineId === engine.id;
            const warming =
              selected && isEngineReady(engine) && warmingAsrEngineId === engine.id;
            const status = engineStatusLabel(engine, { validating });
            const ready = isEngineReady(engine);
            const detailsId = `asr-details-${engine.id}`;
            return (
              <label
                key={engine.id}
                className={`asr-option${selected ? ' asr-option--selected' : ''}`}
              >
                <input
                  type="radio"
                  name="asr-model"
                  value={engine.id}
                  checked={selected}
                  onChange={() => onSelectAsrEngine(engine.id)}
                  className="asr-option__radio"
                  aria-label={engine.name}
                  aria-describedby={detailsId}
                />
                <span className="asr-option__body" id={detailsId}>
                  <span className="asr-option__head">
                    <span className="asr-option__name">{engine.name}</span>
                    <span className={statusClassName(status)}>{status}</span>
                  </span>
                  <span className="asr-option__meta">{engine.language}</span>
                  <span className="asr-option__meta">
                    {engine.script} · {engine.download_label}
                  </span>
                  {warming ? (
                    <span className="asr-option__hint">
                      Warm-up: loads on the next translation; the first request may be
                      slower.
                    </span>
                  ) : null}
                  {!ready ? (
                    <span className="asr-option__hint">
                      Setup: <code>{engine.setup}</code>
                    </span>
                  ) : null}
                </span>
              </label>
            );
          })}
        </div>

        {asrSelectionError ? (
          <div className="sheet__warning sheet__warning--error" role="alert">
            {asrSelectionError}
          </div>
        ) : null}

        {!selectedReady ? (
          <div className="sheet__warning sheet__warning--error" role="status">
            <div className="sheet__warning-head">
              <span>Selected model is not ready</span>
              <span className={statusClassName(selectedLabel)}>{selectedLabel}</span>
            </div>
            <p className="sheet__note">
              {!selectedEngine
                ? `The selected speech model (${selectedAsrEngine}) is not recognized by this backend. Recording stays disabled; no automatic fallback is used.`
                : selectedEngine.state === 'not_installed'
                  ? `${selectedEngine.name} is not installed on the backend host. Recording stays disabled; no automatic fallback to Whisper is used.`
                  : selectedEngine.state === 'runtime_unavailable'
                    ? `${selectedEngine.name} cannot run because its local runtime is unavailable on the backend host. Recording stays disabled; no automatic fallback to Whisper is used.`
                    : `${selectedEngine.name} is not ready. Recording stays disabled until a ready model is selected.`}
            </p>
            {selectedEngine && !selectedReady ? (
              <code className="asr-setup-command">{selectedEngine.setup}</code>
            ) : null}
            {useWhisperButton ?? (
              <UseWhisperAction
                selectedAsrEngine={selectedAsrEngine}
                whisperReady={whisperReady}
              />
            )}
          </div>
        ) : null}
      </>
    );
  }

  if (asrCatalog.status === 'unsupported') {
    return (
      <div className="sheet__card" role="status">
        <div className="sheet__card-head">
          <span>Model selection unavailable</span>
          <span className={statusClassName('Error')}>Error</span>
        </div>
        <p className="sheet__note">
          This backend does not expose <code>/models/asr</code> (older backend). The
          default Whisper model is used; update the backend to choose TinyASR.
        </p>
        <div className="asr-option asr-option--static asr-option--selected">
          <input
            type="radio"
            name="asr-model"
            checked
            readOnly
            disabled
            className="asr-option__radio"
            aria-label={`${fallback.name} (backend default)`}
          />
          <span className="asr-option__body">
            <span className="asr-option__head">
              <span className="asr-option__name">{fallback.name}</span>
              <span className={statusClassName(fallback.status)}>{fallback.status}</span>
            </span>
            <span className="asr-option__meta">{fallback.language}</span>
            <span className="asr-option__meta">
              {fallback.script} · {fallback.downloadLabel}
            </span>
          </span>
        </div>
        {selectedAsrEngine !== DEFAULT_ASR_ENGINE_ID ? (
          <div className="sheet__warning sheet__warning--error" role="alert">
            <p className="sheet__note">
              The selected speech model ({selectedAsrEngine}) cannot be verified on this
              older backend. Recording stays disabled; choose the installed default
              explicitly.
            </p>
            {useWhisperButton ?? (
              <UseWhisperAction
                selectedAsrEngine={selectedAsrEngine}
                whisperReady={whisperReady}
              />
            )}
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="sheet__card" role="alert">
      <div className="sheet__card-head">
        <span>Speech model list unavailable</span>
        <span className={statusClassName('Error')}>Error</span>
      </div>
      <p className="sheet__note">
        {asrCatalog.error.message}
        {asrCatalog.error.hint ? ` ${asrCatalog.error.hint}` : ''}
      </p>
      <button
        type="button"
        onClick={onRetryAsrModels}
        className="sheet__action-btn"
      >
        Retry model list
      </button>
      <div className="asr-option asr-option--static">
        <input
          type="radio"
          name="asr-model"
          checked={selectedAsrEngine === DEFAULT_ASR_ENGINE_ID}
          readOnly
          disabled
          className="asr-option__radio"
          aria-label={`${fallback.name} (default Whisper)`}
        />
        <span className="asr-option__body">
          <span className="asr-option__head">
            <span className="asr-option__name">{fallback.name}</span>
            <span className={statusClassName(fallback.status)}>{fallback.status}</span>
          </span>
          <span className="asr-option__meta">{fallback.language}</span>
          <span className="asr-option__meta">
            {fallback.script} · {fallback.downloadLabel}
          </span>
        </span>
      </div>
      {selectedAsrEngine !== DEFAULT_ASR_ENGINE_ID ? (
        <div className="sheet__warning sheet__warning--error" role="status">
          <div className="sheet__warning-head">
            <span>Selected model is not verified</span>
            <span className={statusClassName('Error')}>Error</span>
          </div>
          <p className="sheet__note">
            The speech model list could not be loaded, so {selectedAsrEngine} cannot be
            verified. Recording stays disabled; no automatic fallback is used.
          </p>
          {useWhisperButton ?? (
            <UseWhisperAction
              selectedAsrEngine={selectedAsrEngine}
              whisperReady={whisperReady}
            />
          )}
        </div>
      ) : null}
    </div>
  );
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
  asrCatalog,
  selectedAsrEngine,
  validatingAsrEngineId = null,
  warmingAsrEngineId = null,
  asrSelectionError = null,
  whisperReady,
  modelsReady,
  onClose,
  onChangeMode,
  onRecheckBackend,
  onRetryAsrModels,
  onSelectAsrEngine,
  onUseInstalledWhisper,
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

  const effectiveModelsReady =
    modelsReady ?? (connection?.status === 'online' ? connection.health.models_ready : false);
  const modelsNotReady =
    connection?.status === 'online' && !effectiveModelsReady;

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
              <span className="sheet__mode-desc">On your backend host</span>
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
            Inference runs on the backend host at this address — not on the phone unless the
            backend itself runs on the phone. On a phone, <code>127.0.0.1</code> points to the
            phone itself; use <code>adb reverse</code> or a reachable LAN address.
          </p>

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

        {/* Speech recognition model */}
        <section className="sheet__section" aria-labelledby="asr-model-heading">
          <h3 id="asr-model-heading" className="sheet__section-title">
            Speech recognition model
          </h3>
          <p className="sheet__note">
            Local mode only. Translation model selection stays separate.
          </p>
          <AsrModelSection
            connection={connection}
            asrCatalog={asrCatalog}
            selectedAsrEngine={selectedAsrEngine}
            validatingAsrEngineId={validatingAsrEngineId}
            warmingAsrEngineId={warmingAsrEngineId}
            asrSelectionError={asrSelectionError}
            whisperReady={whisperReady}
            onSelectAsrEngine={onSelectAsrEngine}
            onUseInstalledWhisper={onUseInstalledWhisper}
            onRetryAsrModels={onRetryAsrModels}
          />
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
