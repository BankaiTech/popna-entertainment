// Start Cashfree checkout so UPI apps (GPay / PhonePe) open properly.
//
// Inside the installed LCO Desk app on Android, Cashfree's page (another site) would show in the app's small
// built-in browser. So there we hand the checkout to Chrome: Chrome opens lcodesk.in/pay/go, which starts the
// checkout. The payment session id travels in the #hash, so it never reaches any server log.
// If Chrome is missing or Android blocks the hand-off, the page is still visible after a moment and we start
// the checkout right here instead (the old behaviour). iPhone and normal browsers: checkout right here.
import { openCheckout } from '@/api/onlinePay';

type Mode = 'sandbox' | 'production';

export const inInstalledApp = () => {
  try {
    return window.matchMedia('(display-mode: standalone)').matches
      || (navigator as Navigator & { standalone?: boolean }).standalone === true;
  } catch {
    return false;
  }
};

const isAndroid = () => /Android/i.test(navigator.userAgent);

export function goUrl(sessionId: string, mode: Mode) {
  return `${window.location.origin}/pay/go#s=${encodeURIComponent(sessionId)}&m=${mode}`;
}

export async function startCheckout(sessionId: string, mode: Mode) {
  if (!(inInstalledApp() && isAndroid())) {
    await openCheckout(sessionId, mode);
    return;
  }
  const url = new URL(goUrl(sessionId, mode));
  const intent = `intent://${url.host}${url.pathname}${url.hash}#Intent;scheme=https;package=com.android.chrome;`
    + `S.browser_fallback_url=${encodeURIComponent(url.href)};end`;
  window.location.href = intent;
  // Still here and visible after 2.5 s: the hand-off did not happen. Pay inside the app instead.
  await new Promise((r) => setTimeout(r, 2500));
  if (document.visibilityState === 'visible') await openCheckout(sessionId, mode);
}
