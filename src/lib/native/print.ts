/**
 * Printing inside the Android app. The web code prints in two ways that a browser view inside an app cannot do:
 *   1. window.open('', '_blank') + document.write(html) + print()   (invoices, pay-sticker sheets, POS receipts)
 *   2. window.print() on the page itself                             (pages with a Print button)
 * In the app, (1) gets a stand-in window that collects the HTML and hands it to Android's print screen
 * (LcoNative.printHtml); the app page is never replaced. (2) prints the app screen (LcoNative.printPage).
 * Other window.open calls (real links) are untouched. In a normal browser nothing here runs.
 */
import { isNativeApp, LcoNative } from '@/lib/native';
import { showError } from '@/utils/toast';
import { tr } from '@/lib/lt';

const failed = () => showError(tr('Could not open printing on this phone.'));

export function printHtmlNative(html: string, jobName = 'LCO Desk') {
  LcoNative.printHtml({ html, jobName }).catch(failed);
}

/** The few parts of a window the print helpers use: document.open / write / close, title, onload, focus,
 *  print, close. print() (or onload calling it) sends what was written to Android's print screen, once. */
function printWindow(): Window {
  let html = '';
  let title = '';
  let printedHtml: string | null = null;
  let onload: (() => void) | null = null;

  const doPrint = () => {
    if (!html || printedHtml === html) return; // nothing new since the last print
    printedHtml = html;
    printHtmlNative(html, title.trim() || 'LCO Desk');
  };

  const doc = {
    open() { html = ''; printedHtml = null; return doc; },
    write(...parts: string[]) { html += parts.join(''); },
    writeln(...parts: string[]) { html += `${parts.join('')}\n`; },
    close() {
      // A real window fires onload after close(); helpers either set onload -> print(), call print()
      // themselves, or (sticker sheets) print from a script inside the page, which does not run here.
      setTimeout(() => {
        if (onload) onload();
        setTimeout(doPrint, 400);
      }, 0);
    },
    get title() { return title; },
    set title(t: string) { title = t; },
  };

  const w = {
    document: doc,
    print: doPrint,
    focus() { /* nothing to focus */ },
    close() { /* nothing to close */ },
    closed: false,
    get onload() { return onload; },
    set onload(fn: (() => void) | null) { onload = fn; },
    addEventListener(type: string, fn: () => void) { if (type === 'load') onload = fn; },
    removeEventListener() { /* not needed */ },
  };
  return w as unknown as Window;
}

let installed = false;

export function installNativePrint() {
  if (installed || !isNativeApp()) return;
  installed = true;

  const open = window.open.bind(window);
  window.open = ((url?: string | URL, target?: string, features?: string) => {
    const u = url == null ? '' : String(url);
    if (u === '' || u === 'about:blank') return printWindow();
    return open(u, target, features);
  }) as typeof window.open;

  window.print = () => {
    LcoNative.printPage({ jobName: document.title || 'LCO Desk' }).catch(failed);
  };
}
