// After `vite build --outDir dist-app`: make the folder the Android app loads.
// The app opens index.html, so app.html becomes index.html. Frontsite pages are not in this build.
import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const out = path.resolve('dist-app');
const app = path.join(out, 'app.html');
if (!existsSync(app)) {
  console.error('dist-app/app.html missing: run vite build --outDir dist-app first.');
  process.exit(1);
}
const index = path.join(out, 'index.html');
renameSync(app, index);
// No edge-to-edge in the app: without viewport-fit=cover Android places the app between the status bar and the
// gesture bar, so no screen slides under the clock / battery. (The website keeps viewport-fit=cover.)
const html = readFileSync(index, 'utf8');
const fixed = html.replace(/,\s*viewport-fit=cover/, '');
if (fixed === html) {
  console.error('app.html viewport tag changed: could not remove viewport-fit=cover. Fix scripts/build-app.mjs.');
  process.exit(1);
}
writeFileSync(index, fixed);
// The app ships its files inside the APK: no service worker (it would only serve stale copies),
// and nothing the website needs only for Google / the Play Store link.
for (const f of ['sw.js', 'registerSW.js', 'manifest.webmanifest', '.well-known', 'robots.txt', 'sitemap.xml']) {
  rmSync(path.join(out, f), { recursive: true, force: true });
}
for (const f of (await import('node:fs')).readdirSync(out)) {
  if (/^workbox-.*\.js$/.test(f)) rmSync(path.join(out, f), { force: true });
}
console.log('dist-app ready for the Android app (index.html).');
