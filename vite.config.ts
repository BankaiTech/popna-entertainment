import fs from 'fs';
import type { Connect, Plugin } from 'vite';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import { VitePWA } from 'vite-plugin-pwa';
import { frontsitePatterns } from './scripts/frontsite-paths.mjs';

// Frontsite pages (/, /ta/, /pricing/ ...) are static HTML made after the build (scripts/build-site.mjs).
// The app is app.html: any other page address (/login, /admin/...) is the app, like S3's error document.
const FRONTSITE = frontsitePatterns();  // list lives in scripts/frontsite-paths.mjs

function appShell(): Plugin {
  const rewrite = (fromDist: boolean): Connect.NextHandleFunction => (req, _res, next) => {
    const [path, query] = (req.url || '/').split('?');
    const isPage = req.method === 'GET' && !path.startsWith('/api') && !path.startsWith('/@') && !/\.[a-z0-9]+$/i.test(path);
    if (isPage) {
      const staticPage = fromDist && fs.existsSync(`dist${path.endsWith('/') ? path : `${path}/`}index.html`);
      if (!staticPage) req.url = `/app.html${query ? `?${query}` : ''}`;
    }
    next();
  };
  return {
    name: 'lcodesk-app-shell',
    configureServer(server) { server.middlewares.use(rewrite(false)); },
    configurePreviewServer(server) { server.middlewares.use(rewrite(true)); },
  };
}

// Live builds never contain the demo customers / users: every import of mockData gets empty lists.
function noDemoData(): Plugin {
  const stub = path.resolve(__dirname, 'src/api/mockData.off.ts');
  return {
    name: 'lcodesk-no-demo-data',
    enforce: 'pre',
    resolveId(source) {
      return /(^|\/)mockData$/.test(source) ? stub : null;
    },
  };
}

export default defineConfig(({ mode, command }) => {
  const fileEnv = loadEnv(mode, process.cwd(), '');
  const mockFlag = fileEnv.VITE_USE_MOCK_API;
  // Fail closed: a build must say which backend it talks to. A missing .env must not ship the demo app.
  if (command === 'build') {
    if (mockFlag !== 'true' && mockFlag !== 'false') {
      throw new Error('VITE_USE_MOCK_API must be "false" (live) or "true" (demo) in .env / .env.local / .env.production. Build stopped.');
    }
    if (mockFlag === 'false' && !fileEnv.VITE_API_BASE_URL) {
      throw new Error('VITE_API_BASE_URL is missing (e.g. https://api.lcodesk.in/api). Build stopped.');
    }
  }
  const demo = mockFlag === 'true';
  // Shown in App health reports: which build a phone was running (old cached versions show up).
  const appVersion = `${process.env.npm_package_version ?? '1.0.0'}+${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '')}`;
  // Dev only: '/api' is forwarded to Django, so the browser sees one origin (no CORS setup needed).
  const devApiTarget = fileEnv.VITE_DEV_API_TARGET || 'http://127.0.0.1:8000';

  return {
  define: { __APP_VERSION__: JSON.stringify(appVersion) },
  plugins: [
    ...(demo ? [] : [noDemoData()]),
    react(),
    appShell(),
    VitePWA({
      registerType: 'prompt', // so we can show "New version available. Reload?" via useRegisterSW
      includeAssets: ['lcodesk-icon.png', 'lcodesk-icon-192.png', 'lcodesk-icon-512.png', 'favicon-32.png', 'apple-touch-icon.png'],
      manifest: false, // Managed manually via public/manifest.json
      workbox: {
        // The app shell only: frontsite pages are plain web pages, not part of the installed app.
        globPatterns: ['**/*.{js,css,ico,png,svg,json,woff2}', 'app.html'],
        // Allow large assets (e.g. hero image) to be precached; default is 2 MiB
        maximumFileSizeToCacheInBytes: 10 * 1024 * 1024, // 10 MiB
        navigateFallback: 'app.html',
        // Not for /api, /v1 or /.well-known/ (assetlinks.json for the Play Store app must come from the server),
        // nor /downloads/ (the Android app's APK and release file: a download must get the file, not app.html).
        navigateFallbackAllowlist: [/^(?!\/(api|v1|\.well-known|downloads)(\/|$))/],
        // Frontsite pages always come from the network (never the app shell).
        navigateFallbackDenylist: FRONTSITE,
        // API responses are NOT cached by the service worker on purpose: they contain customer data,
        // and on a shared phone the next staff member could otherwise read the previous user's data.
        runtimeCaching: [],
        // Phone notifications (owner's 9 PM summary): push + notification-click handlers.
        importScripts: ['push-sw.js'],
      },
      devOptions: {
        // Off in development: a dev service worker keeps old code and shows "New version" on every change.
        // Turn on only to test PWA install/offline: VITE_PWA_DEV=true in .env
        enabled: fileEnv.VITE_PWA_DEV === 'true',
        navigateFallbackDenylist: [/^\/api/, /^\/v1/],
      },
    }),
  ],
  build: {
    rollupOptions: { input: { app: path.resolve(__dirname, 'app.html') } },
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': { target: devApiTarget, changeOrigin: true },
    },
  },
  };
});
