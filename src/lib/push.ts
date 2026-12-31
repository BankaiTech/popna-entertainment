// Phone / browser notifications (Web Push). Backend: core/push.py, core/summary_views.py; worker: public/push-sw.js.
// Inside the Android app: Firebase instead (src/lib/native/push.ts), same switch and same server notifications.
import apiClient from '@/lib/apiClient';
import { unwrapApiData } from '@/lib/apiHelpers';
import { isNativeApp } from '@/lib/native';
import { disableNative, enableNative, nativePermission, refreshNative, savedToken } from '@/lib/native/push';

export type PushState =
  | 'unsupported'   // this browser can't
  | 'ios-install'   // iPhone: only works when LCO Desk is added to the Home Screen
  | 'off-server'    // server has no keys yet
  | 'blocked'       // the user said "Block" earlier: only the browser settings can undo it
  | 'off'
  | 'on';

const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
const standalone = () =>
  window.matchMedia?.('(display-mode: standalone)').matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const pad = '='.repeat((4 - (base64url.length % 4)) % 4);
  const raw = atob((base64url + pad).replace(/-/g, '+').replace(/_/g, '/'));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

async function registration() {
  if (!('serviceWorker' in navigator)) return undefined;
  return navigator.serviceWorker.getRegistration();
}

async function config(): Promise<{ enabled: boolean; publicKey: string; nativeEnabled: boolean }> {
  const d = unwrapApiData<{ enabled: boolean; public_key: string; native_enabled?: boolean }>(await apiClient.get('/push/config'));
  return { enabled: d.enabled, publicKey: d.public_key, nativeEnabled: !!d.native_enabled };
}

const saveNative = async (token: string, appVersion: string) => {
  await apiClient.post('/push/native-tokens', { token, platform: 'android', app_version: appVersion });
};
const removeNative = async (token: string) => {
  await apiClient.delete('/push/native-tokens', { data: { token } });
};

/** App start: Firebase may have changed this phone's token since last time. */
export function refreshAppPush() {
  if (isNativeApp()) refreshNative(saveNative).catch(() => undefined);
}

async function save(sub: PushSubscription) {
  const j = sub.toJSON();
  await apiClient.post('/push/subscriptions', { endpoint: j.endpoint, keys: j.keys });
}

export async function pushState(): Promise<PushState> {
  if (isNativeApp()) {
    if (!(await config()).nativeEnabled) return 'off-server';
    const perm = await nativePermission();
    if (perm === 'denied') return 'blocked';
    if (perm !== 'granted' || !savedToken()) return 'off';
    refreshNative(saveNative).catch(() => undefined); // same phone, maybe another login before
    return 'on';
  }
  const supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  if (!supported) return isIos() && !standalone() ? 'ios-install' : 'unsupported';
  const reg = await registration();
  if (!reg) return 'unsupported';
  if (!(await config()).enabled) return 'off-server';
  if (Notification.permission === 'denied') return 'blocked';
  const sub = await reg.pushManager.getSubscription();
  if (!sub) return 'off';
  save(sub).catch(() => undefined); // same phone, maybe another login before: make it this user's again
  return 'on';
}

/** Ask permission, subscribe, tell the server, send a test notification. */
export async function enablePush(): Promise<PushState> {
  if (isNativeApp()) {
    if (!(await config()).nativeEnabled) return 'off-server';
    const r = await enableNative(saveNative);
    if (r === 'on') apiClient.post('/push/test').catch(() => undefined);
    return r;
  }
  const reg = await registration();
  const cfg = await config();
  if (!reg || !cfg.enabled) return 'unsupported';
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') return permission === 'denied' ? 'blocked' : 'off';
  const sub = (await reg.pushManager.getSubscription())
    ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(cfg.publicKey) }));
  await save(sub);
  apiClient.post('/push/test').catch(() => undefined);
  return 'on';
}

export async function disablePush(): Promise<PushState> {
  if (isNativeApp()) {
    await disableNative(removeNative);
    return 'off';
  }
  const sub = await (await registration())?.pushManager.getSubscription();
  if (sub) {
    await apiClient.delete('/push/subscriptions', { data: { endpoint: sub.endpoint } }).catch(() => undefined);
    await sub.unsubscribe().catch(() => undefined);
  }
  return 'off';
}

export { dropPushOnLogout } from './pushLogout';
