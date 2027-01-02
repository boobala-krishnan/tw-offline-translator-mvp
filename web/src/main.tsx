import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';

const container = document.getElementById('root');
if (!container) {
  throw new Error('Root element #root was not found');
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// PWA app-shell caching is production-only: the dev server stays uncached so
// edits show up immediately. The service worker never intercepts cross-origin
// requests or backend API paths (including same-origin /health and /models/asr).
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      // The web app still works online without the offline app shell.
    });
  });
}
