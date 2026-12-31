// Notifications inside the LCO Desk Android app: Firebase Cloud Messaging through @capacitor/push-notifications.
// The website keeps Web Push (src/lib/push.ts calls into this file only inside the app).
// Backend: core/push.py (send_native), POST/DELETE /api/push/native-tokens.
import { PushNotifications } from '@capacitor/push-notifications';
import { App } from '@capacitor/app';

// This phone's token while notifications are on (cleared on "Turn off" and on logout).
export const NATIVE_PUSH_KEY = 'lcodesk.push.native';

export const savedToken = (): string | null => {
  try { return localStorage.getItem(NATIVE_PUSH_KEY); } catch { return null; }
};
const remember = (token: string | null) => {
  try {
    if (token) localStorage.setItem(NATIVE_PUSH_KEY, token);
    else localStorage.removeItem(NATIVE_PUSH_KEY);
  } catch { /* ignore */ }
};

/** Ask Firebase for this phone's token (the 'registration' event after register()). */
function fetchToken(): Promise<string> {
  return new Promise((resolve, reject) => {
    const handles: Promise<{ remove: () => Promise<void> }>[] = [];
    const done = () => handles.forEach((h) => h.then((x) => x.remove()).catch(() => undefined));
    const timer = window.setTimeout(() => { done(); reject(new Error('Could not turn on notifications.')); }, 20_000);
    handles.push(PushNotifications.addListener('registration', (t) => {
      window.clearTimeout(timer); done(); resolve(t.value);
    }));
    handles.push(PushNotifications.addListener('registrationError', () => {
      window.clearTimeout(timer); done(); reject(new Error('Could not turn on notifications.'));
    }));
    PushNotifications.register().catch((e) => { window.clearTimeout(timer); done(); reject(e); });
  });
}

export type NativePermission = 'granted' | 'denied' | 'prompt';

export async function nativePermission(): Promise<NativePermission> {
  const p = await PushNotifications.checkPermissions();
  return p.receive === 'granted' ? 'granted' : p.receive === 'denied' ? 'denied' : 'prompt';
}

/** Ask permission (Android 13+ shows the system box) and get a token. null = the person said no. */
export async function enableNative(save: (token: string, appVersion: string) => Promise<void>): Promise<'on' | 'blocked' | 'off'> {
  let p = await PushNotifications.checkPermissions();
  if (p.receive === 'prompt' || p.receive === 'prompt-with-rationale') p = await PushNotifications.requestPermissions();
  if (p.receive !== 'granted') return p.receive === 'denied' ? 'blocked' : 'off';
  const token = await fetchToken();
  const version = await App.getInfo().then((i) => i.version).catch(() => '');
  await save(token, version);
  remember(token);
  return 'on';
}

/** Token may change (Firebase refresh, other login on this phone): send the current one again. */
export async function refreshNative(save: (token: string, appVersion: string) => Promise<void>): Promise<void> {
  if (!savedToken() || (await nativePermission()) !== 'granted') return;
  const token = await fetchToken();
  const version = await App.getInfo().then((i) => i.version).catch(() => '');
  await save(token, version);
  remember(token);
}

export async function disableNative(remove: (token: string) => Promise<void>): Promise<void> {
  const token = savedToken();
  if (token) await remove(token).catch(() => undefined);
  remember(null);
  await PushNotifications.unregister().catch(() => undefined);
}

/** Logout: no API call (the session is ending). Deleting the Firebase token makes the server drop it on the
 *  next send, so the next person who logs in on this phone does not get this user's notifications. */
export function dropNativeOnLogout() {
  if (!savedToken()) return;
  remember(null);
  PushNotifications.unregister().catch(() => undefined);
}
