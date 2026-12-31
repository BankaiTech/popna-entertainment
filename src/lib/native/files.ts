/**
 * Files inside the Android app. A browser view inside an app ignores downloads (<a download>, blob links) and
 * the Web Share API, so in the app every download / file share goes to the phone's share screen instead:
 * "Save to Files", Drive, WhatsApp, email... The file is written to the app's cache folder first.
 * In a normal browser nothing here runs.
 */
import { Directory, Filesystem } from '@capacitor/filesystem';
import { Share } from '@capacitor/share';
import { isNativeApp } from '@/lib/native';
import { showError } from '@/utils/toast';
import { tr } from '@/lib/lt';

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '');
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}

const isCancel = (e: unknown) => /cancel/i.test(String((e as Error)?.message ?? e));

/** Write the file to the app cache and open the share screen. Closing the share screen is not an error. */
export async function shareFileNative(blob: Blob, filename: string, text?: string): Promise<void> {
  const name = filename.replace(/[^\w.\- ]/g, '_').trim() || 'file';
  const { uri } = await Filesystem.writeFile({ path: name, data: await blobToBase64(blob), directory: Directory.Cache });
  try {
    await Share.share({ files: [uri], ...(text ? { text } : {}), dialogTitle: name });
  } catch (e) {
    if (!isCancel(e)) throw e;
  }
}

// blob: links made with URL.createObjectURL, so a download can find its file even if the page frees the link
// right after clicking (several export helpers do).
const blobs = new Map<string, Blob>();

async function fileFor(href: string): Promise<Blob> {
  const known = blobs.get(href);
  if (known) return known;
  const res = await fetch(href); // data: links and the app's own files (e.g. /templates/*.csv)
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.blob();
}

function downloadInApp(a: HTMLAnchorElement) {
  const href = a.href;
  const name = a.getAttribute('download') || href.split('/').pop()?.split('?')[0] || 'file';
  const blob = blobs.get(href); // read now: the page may free the link as soon as click() returns
  (blob ? Promise.resolve(blob) : fileFor(href))
    .then((b) => shareFileNative(b, name))
    .catch(() => showError(tr('Could not save the file. Try again.')));
}

let installed = false;

/** Call once at start-up. Only does something inside the app. */
export function installNativeDownloads() {
  if (installed || !isNativeApp()) return;
  installed = true;

  const create = URL.createObjectURL.bind(URL);
  const revoke = URL.revokeObjectURL.bind(URL);
  URL.createObjectURL = (obj: Blob | MediaSource) => {
    const url = create(obj);
    if (obj instanceof Blob) blobs.set(url, obj);
    return url;
  };
  URL.revokeObjectURL = (url: string) => {
    // Kept a little longer: the share screen may still be reading it.
    setTimeout(() => blobs.delete(url), 60_000);
    revoke(url);
  };

  // Downloads started from code: a.click() on a link with "download".
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function patchedClick(this: HTMLAnchorElement) {
    if (this.hasAttribute('download')) {
      downloadInApp(this);
      return;
    }
    click.call(this);
  };

  // Downloads the user taps: <a href=... download>.
  document.addEventListener('click', (e) => {
    const a = (e.target as Element | null)?.closest?.('a[download]') as HTMLAnchorElement | null;
    if (!a || e.defaultPrevented) return;
    e.preventDefault();
    downloadInApp(a);
  }, true);
}
