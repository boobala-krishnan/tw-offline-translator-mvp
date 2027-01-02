/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { describe, expect, it, vi } from 'vitest';

const SW_SOURCE = readFileSync(resolve(process.cwd(), 'public/sw.js'), 'utf8');
const ORIGIN = 'https://app.example';

interface FakeRequest {
  method: string;
  url: string;
  mode?: string;
}

interface FetchEventLike {
  request: FakeRequest;
  respondWith: (response: Promise<unknown>) => void;
}

interface FakeResponse {
  ok: boolean;
  type: string;
  clone: () => FakeResponse;
}

type FetchListener = (event: FetchEventLike) => void;
type CachePut = (key: string | FakeRequest, value: unknown) => Promise<void>;

function makeResponse(): FakeResponse {
  const response: FakeResponse = {
    ok: true,
    type: 'basic',
    clone: () => response,
  };
  return response;
}

function loadWorker() {
  const listeners = new Map<string, (event: unknown) => void>();
  const cacheStore = new Map<string, unknown>();
  const put = vi.fn<CachePut>(async (key, value) => {
    cacheStore.set(typeof key === 'string' ? key : key.url, value);
  });
  const cache = {
    put,
    addAll: vi.fn(async () => undefined),
    match: vi.fn(async (key: string | FakeRequest) => {
      const url = typeof key === 'string' ? key : key.url;
      return cacheStore.get(url);
    }),
  };
  const match = vi.fn(async (key: string | FakeRequest) => {
    const url = typeof key === 'string' ? key : key.url;
    return cacheStore.get(url);
  });
  const fetchMock = vi.fn(async (_input: unknown) => makeResponse());
  const context = {
    URL,
    Response: { error: () => ({ ok: false, type: 'error' }) },
    caches: {
      open: vi.fn(async () => cache),
      keys: vi.fn(async () => []),
      delete: vi.fn(async () => true),
      match,
    },
    fetch: fetchMock,
    self: {
      location: { origin: ORIGIN },
      addEventListener: vi.fn((type: string, listener: (event: unknown) => void) => {
        listeners.set(type, listener);
      }),
      skipWaiting: vi.fn(async () => undefined),
      clients: { claim: vi.fn(async () => undefined) },
    },
  };
  runInNewContext(SW_SOURCE, context);
  const fetchListener = listeners.get('fetch') as FetchListener | undefined;
  if (!fetchListener) {
    throw new Error('service worker did not register a fetch listener');
  }
  return { fetchListener, fetchMock, cache, cacheStore };
}

async function dispatchFetch(worker: ReturnType<typeof loadWorker>, request: FakeRequest) {
  const promises: Promise<unknown>[] = [];
  const respondWith = vi.fn((promise: Promise<unknown>) => {
    promises.push(promise);
  });
  worker.fetchListener({ request, respondWith });
  if (promises.length > 0) {
    await promises[0];
  }
  return { respondWith, responded: promises.length > 0 };
}

describe('service worker API and audio exclusion', () => {
  it.each([
    '/health',
    '/models/asr',
    '/audio',
    '/translate',
    '/demo',
    '/openapi.json',
    '/api/health',
    '/api/audio',
    '/audio/extra',
  ])('never intercepts or caches same-origin backend path %s', async (path) => {
    const worker = loadWorker();
    const { respondWith, responded } = await dispatchFetch(worker, {
      method: 'GET',
      url: `${ORIGIN}${path}`,
    });

    expect(responded).toBe(false);
    expect(respondWith).not.toHaveBeenCalled();
    expect(worker.fetchMock).not.toHaveBeenCalled();
    expect(worker.cache.put).not.toHaveBeenCalled();
  });

  it('ignores cross-origin backend calls and non-GET API requests', async () => {
    const worker = loadWorker();
    const requests: FakeRequest[] = [
      { method: 'GET', url: 'http://127.0.0.1:8000/health' },
      { method: 'GET', url: 'http://192.168.1.20:8000/models/asr' },
      { method: 'POST', url: `${ORIGIN}/audio` },
      { method: 'POST', url: `${ORIGIN}/translate` },
    ];

    for (const request of requests) {
      const { responded } = await dispatchFetch(worker, request);
      expect(responded).toBe(false);
    }
    expect(worker.fetchMock).not.toHaveBeenCalled();
    expect(worker.cache.put).not.toHaveBeenCalled();
  });

  it('still serves same-origin static app-shell assets cache-first', async () => {
    const worker = loadWorker();
    const assetUrl = `${ORIGIN}/assets/index-abc123.js`;
    const { respondWith, responded } = await dispatchFetch(worker, {
      method: 'GET',
      url: assetUrl,
      mode: 'cors',
    });

    expect(responded).toBe(true);
    expect(respondWith).toHaveBeenCalledTimes(1);
    expect(worker.fetchMock).toHaveBeenCalledTimes(1);
    expect(worker.cache.put).toHaveBeenCalledTimes(1);
    expect(worker.cacheStore.has(assetUrl)).toBe(true);
  });

  it('only excludes API path boundaries, not unrelated static files sharing a prefix', async () => {
    const worker = loadWorker();
    const { responded } = await dispatchFetch(worker, {
      method: 'GET',
      url: `${ORIGIN}/healthcheck.js`,
      mode: 'cors',
    });

    expect(responded).toBe(true);
    expect(worker.fetchMock).toHaveBeenCalledTimes(1);
  });
});
