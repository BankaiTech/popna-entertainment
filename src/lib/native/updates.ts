/**
 * App updates without the Play Store: the APK is shared from our own site.
 * scripts/release-android.ps1 uploads the APK and https://lcodesk.in/downloads/android-release.json:
 *   { "versionCode": 101, "versionName": "2.0.1", "apkUrl": "https://lcodesk.in/downloads/lcodesk-2.0.1.apk",
 *     "notes": "…", "minVersionCode": 100 }
 * The app compares it with its own versionCode (android/app/build.gradle). Below minVersionCode the update
 * can't be put off (an old app that no longer works with the server).
 * Read with native HTTP (CapacitorHttp): a normal fetch from the app to lcodesk.in would be blocked by CORS.
 */
import { CapacitorHttp } from '@capacitor/core';
import { App } from '@capacitor/app';
import { isNativeApp } from '@/lib/native';

export const RELEASE_URL = 'https://lcodesk.in/downloads/android-release.json';

export interface AppRelease {
  versionCode: number;
  versionName: string;
  apkUrl: string;
  notes?: string;
  minVersionCode?: number;
}

export interface UpdateInfo { release: AppRelease; current: { code: number; name: string }; required: boolean }

const SNOOZE_KEY = 'lcodesk.update.snoozed';
const SNOOZE_MS = 24 * 3600 * 1000;

function parseRelease(data: unknown): AppRelease | null {
  const d = (typeof data === 'string' ? JSON.parse(data) : data) as Partial<AppRelease> | null;
  if (!d || !Number.isInteger(d.versionCode) || typeof d.versionName !== 'string' || typeof d.apkUrl !== 'string') return null;
  // Only our own site: a changed file must not send people to download an APK from somewhere else.
  if (!/^https:\/\/lcodesk\.in\/downloads\/[\w.-]+\.apk$/.test(d.apkUrl)) return null;
  return {
    versionCode: d.versionCode as number,
    versionName: d.versionName,
    apkUrl: d.apkUrl,
    notes: typeof d.notes === 'string' ? d.notes.slice(0, 500) : undefined,
    minVersionCode: Number.isInteger(d.minVersionCode) ? d.minVersionCode : undefined,
  };
}

/** null = up to date, not the app, offline, or snoozed (unless required). Never throws. */
export async function checkForUpdate(): Promise<UpdateInfo | null> {
  if (!isNativeApp()) return null;
  try {
    const [info, res] = await Promise.all([
      App.getInfo(),
      CapacitorHttp.get({ url: `${RELEASE_URL}?t=${Date.now()}`, headers: { 'Cache-Control': 'no-cache' }, connectTimeout: 10_000, readTimeout: 10_000 }),
    ]);
    if (res.status !== 200) return null;
    const release = parseRelease(res.data);
    const code = Number(info.build);
    if (!release || !Number.isFinite(code) || release.versionCode <= code) return null;
    const required = !!release.minVersionCode && code < release.minVersionCode;
    if (!required) {
      const snoozed = JSON.parse(localStorage.getItem(SNOOZE_KEY) || 'null') as { code: number; at: number } | null;
      if (snoozed && snoozed.code === release.versionCode && Date.now() - snoozed.at < SNOOZE_MS) return null;
    }
    return { release, current: { code, name: info.version }, required };
  } catch {
    return null;
  }
}

export function snoozeUpdate(versionCode: number) {
  try { localStorage.setItem(SNOOZE_KEY, JSON.stringify({ code: versionCode, at: Date.now() })); } catch { /* ignore */ }
}
