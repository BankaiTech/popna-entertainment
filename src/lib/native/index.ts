/**
 * Running inside the LCO Desk Android app (Capacitor) or in a normal browser.
 * The same web code runs in both; only the few things a browser view inside an app cannot do
 * (Bluetooth Classic printers, file downloads, Web Push, links for customers) take the native path here.
 */
import { Capacitor, registerPlugin } from '@capacitor/core';

export const isNativeApp = (): boolean => Capacitor.isNativePlatform();

/** Inside the app the page address is the app's own (https://app.lcodesk.in, never on the internet).
 *  Anything shown to customers or other people (receipt QR codes, shared links) must use the real site. */
export const PUBLIC_WEB_ORIGIN = 'https://lcodesk.in';
export const webOrigin = (): string => (isNativeApp() ? PUBLIC_WEB_ORIGIN : window.location.origin);

export interface PairedPrinter { name: string; address: string; likelyPrinter: boolean }

interface LcoNativePlugin {
  listPrinters(): Promise<{ printers: PairedPrinter[] }>;
  print(options: { address: string; data: string }): Promise<{ sent: number }>;
  disconnectPrinter(): Promise<void>;
  openBluetoothSettings(): Promise<void>;
  openExternal(options: { url: string }): Promise<void>;
  printHtml(options: { html: string; jobName?: string }): Promise<void>;
  printPage(options?: { jobName?: string }): Promise<void>;
  setSystemBars(options: { color: string; darkIcons: boolean }): Promise<void>;
}

// android/app/src/main/java/in/lcodesk/app/LcoNativePlugin.java
export const LcoNative = registerPlugin<LcoNativePlugin>('LcoNative');

/** Error codes from the native plugin -> English text (translated with tr() where shown). */
export const NATIVE_PRINT_ERRORS: Record<string, string> = {
  NO_BLUETOOTH: 'This phone has no Bluetooth.',
  BLUETOOTH_OFF: 'Bluetooth is off. Turn it on and try again.',
  PERMISSION_DENIED: 'Allow "Nearby devices" for LCO Desk to use the Bluetooth printer.',
  NO_PRINTER: 'Choose a printer first.',
  CONNECT_FAILED: 'Could not connect to the printer. Check it is on, paired, and not connected to another phone.',
  BAD_DATA: 'Could not print. Check the printer is on and near the phone.',
};

export function nativeErrorText(e: unknown, fallback: string): string {
  const code = (e as { code?: string })?.code;
  return (code && NATIVE_PRINT_ERRORS[code]) || fallback;
}

// Same colours as the app's top bar (bg-white / dark:bg-gray-950), so the status bar area blends in.
const BAR_LIGHT = '#ffffff';
const BAR_DARK = '#030712';

/** The app sits between the phone's status bar and gesture bar (no edge-to-edge). Colour those bar areas like
 *  the app's top bar and keep following the light / dark theme (ThemeProvider toggles the "dark" class). */
export function installNativeSystemBars() {
  if (!isNativeApp()) return;
  let last = '';
  const apply = () => {
    const dark = document.documentElement.classList.contains('dark');
    const key = dark ? 'dark' : 'light';
    if (key === last) return;
    last = key;
    LcoNative.setSystemBars({ color: dark ? BAR_DARK : BAR_LIGHT, darkIcons: !dark }).catch(() => { last = ''; });
  };
  apply();
  new MutationObserver(apply).observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  // Android may reset the bars when the phone's own dark mode changes while the app is in the background.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { last = ''; apply(); } });
}

/** Open a web link outside the app (phone browser / matching app). In a browser: a new tab. */
export async function openExternal(url: string): Promise<void> {
  if (isNativeApp()) {
    await LcoNative.openExternal({ url });
    return;
  }
  window.open(url, '_blank', 'noopener');
}
