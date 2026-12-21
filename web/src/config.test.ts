import { afterEach, describe, expect, it, vi } from 'vitest';

import { parseLiveFlag } from './config';

describe('parseLiveFlag', () => {
  it('is off when unset', () => {
    expect(parseLiveFlag(undefined)).toBe(false);
  });

  it.each(['true', 'TRUE', ' true ', '1'])('is on for %o', (value) => {
    expect(parseLiveFlag(value)).toBe(true);
  });

  it.each(['false', '0', '', 'yes', 'on'])('is off for %o', (value) => {
    expect(parseLiveFlag(value)).toBe(false);
  });
});

describe('APP_CONFIG environment substitution', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it('reads the Live flag from the build environment', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_LINGUATW_LIVE_MODE', 'true');
    const { APP_CONFIG } = await import('./config');
    expect(APP_CONFIG.liveModeEnabled).toBe(true);
  });

  it('defaults the Live flag to off', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_LINGUATW_LIVE_MODE', 'false');
    const { APP_CONFIG } = await import('./config');
    expect(APP_CONFIG.liveModeEnabled).toBe(false);
  });

  it('reads the API base URL from the build environment', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_LINGUATW_API_BASE_URL', 'http://192.168.1.20:8000');
    const { APP_CONFIG } = await import('./config');
    expect(APP_CONFIG.apiBaseUrl).toBe('http://192.168.1.20:8000');
  });
});
