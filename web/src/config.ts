/**
 * Optional API base URL. Vite embeds VITE_* variables at build/dev time and
 * only statically replaces direct `import.meta.env.VITE_*` references — do not
 * route them through a helper or `import.meta.env` is left undefined at runtime.
 * Defaults to http://127.0.0.1:8000 (same machine as the browser).
 */
export function parseLiveFlag(value: string | undefined): boolean {
  if (value === undefined) {
    return false;
  }
  const normalized = value.trim().toLowerCase();
  return normalized === 'true' || normalized === '1';
}

export const APP_CONFIG = {
  apiBaseUrl: import.meta.env.VITE_LINGUATW_API_BASE_URL ?? 'http://127.0.0.1:8000',
  /**
   * Build-time beta flag. Off by default until the Phase 0 latency gate and a
   * manual speech test pass (see docs/adr/0006-live-translation-client-vad.md).
   */
  liveModeEnabled: parseLiveFlag(import.meta.env.VITE_LINGUATW_LIVE_MODE),
  version: '0.1.0',
} as const;
