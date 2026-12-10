// True when LCO Desk runs as the installed app (home-screen PWA, Android app, iPhone home screen),
// not in a normal browser tab. The installed app shows only the app: no links to the public site.
const KEY = 'lcodesk_installed';

export function isInstalledApp(): boolean {
  try {
    const mm = (q: string) => typeof window.matchMedia === 'function' && window.matchMedia(q).matches;
    const yes = mm('(display-mode: standalone)') || mm('(display-mode: fullscreen)') || mm('(display-mode: minimal-ui)')
      || (navigator as Navigator & { standalone?: boolean }).standalone === true
      || document.referrer.startsWith('android-app://');
    if (yes) sessionStorage.setItem(KEY, '1');
    return yes || sessionStorage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}
