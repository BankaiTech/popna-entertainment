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
    // Android 15+ draws the app under the status / navigation bars. The web app already pads with
    // env(safe-area-inset-*) (viewport-fit=cover in app.html); 'native' makes those values correct.
    SystemBars: {
      insetsHandling: 'native',
      initialViewportFitValueHint: 'cover',
    },
    PushNotifications: {
      presentationOptions: ['badge', 'sound', 'alert'],
    },
  },
};

export default config;
