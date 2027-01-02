/*
 * LinguaTW offline app-shell service worker.
 *
 * Scope: same-origin static assets only. Cross-origin requests (including the
 * local backend API at http://127.0.0.1:8000) are never intercepted or cached.
 * This keeps the app shell + Demo mode usable offline after the first
 * successful load. It does NOT make the backend or model inference available
 * offline; those run as a separate local service.
 */
const CACHE_NAME = 'linguatw-shell-v4';
// Backend API paths are never intercepted or cached, even when the web UI and
// backend share an origin (same host or a reverse proxy). Requests to another
// origin (the default local backend at 127.0.0.1:8000) are already ignored.
const API_PATH_PREFIXES = [
  '/api',
  '/audio',
  '/translate',
  '/health',
  '/models',
  '/demo',
  '/openapi.json',
];
const CORE_ASSETS = [
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/maskable-512.png',
  '/icons/apple-touch-icon.png',
];

function isBackendApiPath(pathname) {
  return API_PATH_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

async function precacheAppShell() {
  const cache = await caches.open(CACHE_NAME);
  await cache.addAll(CORE_ASSETS);

  // Cache index.html plus the hashed JS/CSS bundle it references, so the shell
  // can boot offline after the first visit.
  const indexResponse = await fetch('/index.html', { cache: 'reload' });
  if (!indexResponse.ok) {
    throw new Error(`index.html request failed with HTTP ${indexResponse.status}`);
  }
  const html = await indexResponse.clone().text();
  await cache.put('/index.html', indexResponse.clone());
  await cache.put('/', indexResponse);

  const assetUrls = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((match) => match[1]);
  await cache.addAll([...new Set(assetUrls)]);
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    precacheAppShell().then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') {
    return;
  }
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  if (isBackendApiPath(url.pathname)) {
    return;
  }

  if (request.mode === 'navigate') {
    // Network-first for navigation so updates show up online; fall back to the
    // cached shell when offline.
    event.respondWith(
      fetch(request)
        .then(async (response) => {
          if (response.ok) {
            const cache = await caches.open(CACHE_NAME);
            await cache.put('/index.html', response.clone());
          }
          return response;
        })
        .catch(async () => {
          const cache = await caches.open(CACHE_NAME);
          return (await cache.match('/index.html')) || (await cache.match('/')) || Response.error();
        }),
    );
    return;
  }

  // Build assets are content-hashed, so cache-first is safe for same-origin GETs.
  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) {
        return cached;
      }
      return fetch(request).then(async (response) => {
        if (response.ok && response.type === 'basic') {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(request, response.clone());
        }
        return response;
      });
    }),
  );
});
