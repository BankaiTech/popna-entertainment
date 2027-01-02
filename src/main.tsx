import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import './i18n';
import './styles/index.css';
import { Toaster } from 'react-hot-toast';
import { useAuthStore } from './store/useAuthStore';
import { useStore } from './store/useStore';
import { ErrorBoundary } from './components/ErrorBoundary';
import { startAppHealth } from './lib/appHealth';
import { detectStoreApp } from './lib/storeApp';
import { installNativeDownloads } from './lib/native/files';
import { installNativePrint } from './lib/native/print';
import { installNativeSystemBars } from './lib/native';

detectStoreApp();
installNativeDownloads(); // Android app only: downloads -> share screen
installNativePrint(); // Android app only: print windows -> Android print screen
installNativeSystemBars(); // Android app only: status bar area in the app's theme colour
import { ThemeProvider, ThemeRouteSync } from './components/ThemeProvider';
import { reportError } from './lib/errorReporter';
import { env } from './lib/env';

// Initialize auth synchronously (reads from localStorage only)
useAuthStore.getState().initialize();

// Global handlers: log uncaught errors but only redirect for fatal ones.
// Benign browser errors (ResizeObserver, Script error, etc.) are logged silently.
const BENIGN_PATTERNS = [
  'ResizeObserver',
  'Script error',
  'Loading chunk',
  'Loading CSS chunk',
  'Failed to fetch dynamically imported module',
  'NetworkError',
  'Load failed',
  'cancelled',
];
function isBenignError(msg: string): boolean {
  return BENIGN_PATTERNS.some((p) => msg.includes(p));
}
window.addEventListener('error', (event) => {
  const msg = event.error?.message ?? event.message ?? '';
  if (isBenignError(msg)) {
    console.warn('[Benign error ignored]', msg);
    return;
  }
  const err = event.error ?? new Error(event.message);
  reportError(err, 'Uncaught error');
});
window.addEventListener('unhandledrejection', (event) => {
  const reason = event.reason as { isAxiosError?: boolean; response?: { status?: number } } | undefined;
  if (reason?.isAxiosError && (reason.response?.status ?? 0) < 500) {
    console.warn('[API error not handled by a screen]', event.reason);
    return;
  }
  const msg = event.reason instanceof Error ? event.reason.message : String(event.reason);
  if (isBenignError(msg)) {
    console.warn('[Benign rejection ignored]', msg);
    return;
  }
  const err = event.reason instanceof Error ? event.reason : new Error(String(event.reason));
  reportError(err, 'Unhandled promise rejection');
});

// Defer app store init so first paint is not blocked; run after mount
const rootEl = document.getElementById('root');
if (rootEl) {
  startAppHealth();
  ReactDOM.createRoot(rootEl).render(
    <React.StrictMode>
      <ThemeProvider>
        <ErrorBoundary>
          <BrowserRouter>
            <ThemeRouteSync />
            <App />
            <Toaster position="top-right" toastOptions={{ duration: 3000 }} />
          </BrowserRouter>
        </ErrorBoundary>
      </ThemeProvider>
    </React.StrictMode>
  );
  if (env.USE_MOCK_API) {
    // Demo only: preload sample data. On the live server each screen loads just what it shows.
    Promise.resolve()
      .then(() => useStore.getState().initialize())
      .catch((err) => console.error('Store init failed:', err));
  } else {
    // Older versions kept a copy of the customer list in the browser; remove it.
    try { localStorage.removeItem('customers-data'); } catch { /* ignore */ }
  }
}
