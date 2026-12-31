// Running as the Play Store (or later App Store) app?
// Store rules: LCO Desk plans and SMS packs (digital services) can't be bought inside a store app with our own
// gateway, so the app shows a notice there instead. Customers paying their operator (a real-world service) is fine.
// Android opens the app with referrer android-app://in.lcodesk.twa (or ?app=android from the wrapper's start URL).
// Kept in sessionStorage: the Android app shares Chrome's storage, and a flag in localStorage would leak into the
// operator's normal browser tabs and hide payments there too.
// The Capacitor app (same package, in.lcodesk.twa) follows the same store rules, so it is ready for Play Store.
import { isNativeApp } from '@/lib/native';

const KEY = 'lcodesk_store_app';

export function detectStoreApp(): void {
  try {
    const q = new URLSearchParams(window.location.search).get('app');
    if (q === 'android' || q === 'ios') sessionStorage.setItem(KEY, q);
    else if ((document.referrer || '').startsWith('android-app://in.lcodesk.twa')) sessionStorage.setItem(KEY, 'android');
  } catch {
    /* storage blocked: treat as the website */
  }
}

export function isStoreApp(): boolean {
  if (isNativeApp()) return true;
  try {
    return !!sessionStorage.getItem(KEY);
  } catch {
    return false;
  }
}
