import type { CapacitorConfig } from '@capacitor/cli';

// LCO Desk Android app (see android/README-APP.md). Its own package name: the old PWABuilder app (in.lcodesk.twa)
// is a different app, so both can be installed side by side until operators remove the old one.
const config: CapacitorConfig = {
  appId: 'in.lcodesk.app',
  appName: 'LCO Desk',
  // Made by `npm run build:android` (app.html renamed to index.html, no frontsite pages).
  webDir: 'dist-app',
  server: {
    androidScheme: 'https',
    // The app's own address inside the phone. Never leaves the phone; the API must allow it in
    // CORS_ALLOWED_ORIGINS (https://app.lcodesk.in). Links shown to customers use https://lcodesk.in.
    hostname: 'app.lcodesk.in',
  },
  android: {
    allowMixedContent: false,
  },
  plugins: {
    // Not edge-to-edge: the app build drops viewport-fit=cover (scripts/build-app.mjs), so Android keeps the
    // whole app between the status bar and the gesture bar on every screen. The bar areas get the app's theme
    // colour from LcoNative.setSystemBars (src/lib/native/index.ts).
    SystemBars: {
      insetsHandling: 'native',
      initialViewportFitValueHint: 'contain',
    },
    PushNotifications: {
      presentationOptions: ['badge', 'sound', 'alert'],
    },
  },
};

export default config;
