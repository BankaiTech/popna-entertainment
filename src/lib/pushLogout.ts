// Kept apart from push.ts on purpose: the auth store imports this, and push.ts imports the API client
// (which imports the auth store). No API call here, so no import cycle.
import { isNativeApp } from '@/lib/native';
import { dropNativeOnLogout } from '@/lib/native/push';

/** On logout: this phone stops getting this user's notifications (the server drops it on the next send). */
export function dropPushOnLogout() {
  if (isNativeApp()) {
    dropNativeOnLogout();
    return;
  }
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
  navigator.serviceWorker.getRegistration()
    .then((reg) => reg?.pushManager?.getSubscription())
    .then((sub) => sub?.unsubscribe())
    .catch(() => undefined);
}
