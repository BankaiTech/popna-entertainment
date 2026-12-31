// Inside the LCO Desk Android app, in place of PWAFeatures (no service worker or "Install app" banner there):
//  - offline banner
//  - "Update available" when a newer APK is on lcodesk.in (checked at start and when the app comes back,
//    at most every 6 hours)
//  - notifications: a tap opens its page; one that arrives while the app is open shows as a message
import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { App } from '@capacitor/app';
import { PushNotifications } from '@capacitor/push-notifications';
import { refreshAppPush } from '@/lib/push';
import { Download, WifiOff } from 'lucide-react';
import { useLt } from '@/lib/lt';
import { openExternal } from '@/lib/native';
import { checkForUpdate, snoozeUpdate, type UpdateInfo } from '@/lib/native/updates';
import { showError, showInfo } from '@/utils/toast';

const CHECK_EVERY_MS = 6 * 3600 * 1000;

export function NativeAppFeatures() {
  const tr = useLt();
  const [online, setOnline] = useState(typeof navigator !== 'undefined' ? navigator.onLine : true);
  const [update, setUpdate] = useState<UpdateInfo | null>(null);
  const [started, setStarted] = useState(false);
  const lastCheck = useRef(0);
  const navigate = useNavigate();

  useEffect(() => {
    refreshAppPush();
    const tapped = PushNotifications.addListener('pushNotificationActionPerformed', (a) => {
      const url = String(a.notification?.data?.url || '');
      // Only pages of this app (a notification cannot send anyone to another site).
      if (url.startsWith('/') && !url.startsWith('//')) navigate(url);
    });
    const received = PushNotifications.addListener('pushNotificationReceived', (n) => {
      const text = [n.title, n.body].filter(Boolean).join(': ');
      if (text) showInfo(text);
    });
    return () => {
      tapped.then((h) => h.remove()).catch(() => undefined);
      received.then((h) => h.remove()).catch(() => undefined);
    };
  }, [navigate]);

  const check = useCallback(async () => {
    if (Date.now() - lastCheck.current < CHECK_EVERY_MS) return;
    lastCheck.current = Date.now();
    const u = await checkForUpdate();
    if (u) setUpdate(u);
  }, []);

  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    check();
    const resume = App.addListener('resume', () => { check(); });
    return () => {
      window.removeEventListener('online', on);
      window.removeEventListener('offline', off);
      resume.then((h) => h.remove()).catch(() => undefined);
    };
  }, [check]);

  const download = async () => {
    if (!update) return;
    try {
      await openExternal(update.release.apkUrl);
      setStarted(true);
    } catch {
      showError(tr('Could not open the download. Open lcodesk.in in the browser to get the app.'));
    }
  };

  const later = () => {
    if (!update) return;
    snoozeUpdate(update.release.versionCode);
    setUpdate(null);
  };

  return (
    <>
      {!online && (
        <div role="status"
          className="fixed top-0 left-0 right-0 z-[100] flex items-center justify-center gap-2 bg-amber-500 text-white py-2 px-4 text-sm font-medium safe-area-inset-top">
          <WifiOff className="w-4 h-4 shrink-0" />
          {tr('You are offline. Some features may be limited.')}
        </div>
      )}
      {update && (
        <div className="fixed inset-0 z-[120] bg-black/50 flex items-end sm:items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="app-update-title">
          <div className="w-full max-w-sm rounded-2xl bg-white dark:bg-gray-900 p-5 shadow-xl space-y-3">
            <div className="flex items-center gap-3">
              <span className="grid place-items-center w-10 h-10 rounded-full bg-blue-100 dark:bg-blue-900/50 text-blue-700 dark:text-blue-300">
                <Download className="w-5 h-5" />
              </span>
              <div>
                <h2 id="app-update-title" className="font-semibold text-gray-900 dark:text-gray-100">{tr('Update available')}</h2>
                <p className="text-xs text-gray-500">
                  {tr('LCO Desk {{new}} (you have {{old}})', { new: update.release.versionName, old: update.current.name })}
                </p>
              </div>
            </div>
            {update.release.notes && <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-line">{update.release.notes}</p>}
            {update.required && (
              <p className="text-sm font-medium text-amber-700 dark:text-amber-400">{tr('This update is needed to keep using the app.')}</p>
            )}
            {started ? (
              <ol className="list-decimal pl-5 text-sm text-gray-700 dark:text-gray-300 space-y-1">
                <li>{tr('The download opens in your browser. Wait for it to finish.')}</li>
                <li>{tr('Tap the downloaded file and choose Install.')}</li>
                <li>{tr('First time only: if the phone asks, allow "Install unknown apps" for the browser.')}</li>
              </ol>
            ) : null}
            <div className="flex gap-2 pt-1">
              {!update.required && (
                <button type="button" onClick={later}
                  className="flex-1 min-h-[44px] rounded-xl border border-gray-300 dark:border-gray-600 text-sm font-medium">{tr('Later')}</button>
              )}
              <button type="button" onClick={download}
                className="flex-1 min-h-[44px] rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold">
                {started ? tr('Download again') : tr('Update now')}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
