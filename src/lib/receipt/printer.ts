/**
 * Thermal receipt printing.
 *  - "bluetooth": straight to a Bluetooth (BLE) printer from Chrome on Android. Most 58 / 80 mm printers.
 *  - "rawbt":     through the free RawBT app, for older "Bluetooth classic" printers Chrome cannot reach.
 *  - "browser":   the normal print dialog (desktop / USB / Wi-Fi printers, or Save as PDF).
 *  - "app":       inside the LCO Desk Android app: straight to a printer paired in phone Bluetooth settings
 *                 (Bluetooth Classic, native code). Replaces RawBT there.
 * The receipt is sent as a picture (ESC/POS raster), so Tamil prints correctly on printers without Tamil fonts.
 */

import { receiptRows, rupees, translatorFor, verifyUrl, type ReceiptData } from './receipt';
import { isNativeApp, LcoNative, NATIVE_PRINT_ERRORS } from '@/lib/native';
import { printHtmlNative } from '@/lib/native/print';
export type PrintMode = 'bluetooth' | 'rawbt' | 'browser' | 'app';
/** How the receipt is sent to a Bluetooth / RawBT printer:
 *  raster = picture with GS v 0 (most printers); bitimage = picture with ESC * (older printers, e.g. many Indian
 *  handheld / POS units); text = plain English text (printers that print no pictures at all). */
export type PrintEncoding = 'raster' | 'bitimage' | 'text';
export interface PrinterPrefs {
  mode: PrintMode; width: 58 | 80; deviceName?: string; encoding?: PrintEncoding;
  /** Bluetooth address of the paired printer (app mode). */
  address?: string;
}

const KEY = 'lcodesk.printer';

export const bluetoothSupported = () =>
  typeof navigator !== 'undefined' && 'bluetooth' in navigator && window.isSecureContext;
export const isAndroid = () => /Android/i.test(navigator.userAgent);

export function loadPrefs(): PrinterPrefs {
  const native = isNativeApp();
  try {
    const p = JSON.parse(localStorage.getItem(KEY) || 'null');
    if (p && ['bluetooth', 'rawbt', 'browser', 'app'].includes(p.mode) && [58, 80].includes(p.width)) {
      const encoding = ['raster', 'bitimage', 'text'].includes(p.encoding) ? p.encoding : 'raster';
      // The app prints through its own Bluetooth code or Android's print screen; a browser cannot use app mode.
      if (native && (p.mode === 'bluetooth' || p.mode === 'rawbt')) return { mode: 'app', width: p.width, encoding };
      if (!native && p.mode === 'app') return { mode: bluetoothSupported() ? 'bluetooth' : 'browser', width: p.width, encoding };
      return { ...p, encoding };
    }
  } catch { /* ignore */ }
  if (native) return { mode: 'app', width: 58 };
  return { mode: bluetoothSupported() ? 'bluetooth' : 'browser', width: 58 };
}

export function savePrefs(p: PrinterPrefs) {
  try { localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* private mode: only for this visit */ }
}

export const dotsFor = (width: 58 | 80): 384 | 576 => (width === 80 ? 576 : 384);

/* ---------------- ESC/POS raster ---------------- */

/** Canvas -> ESC/POS bytes: init, picture in bands, feed, cut. */
export function canvasToEscPos(canvas: HTMLCanvasElement, cut = true): Uint8Array {
  const ctx = canvas.getContext('2d') as CanvasRenderingContext2D;
  const { width: w, height: h } = canvas;
  const px = ctx.getImageData(0, 0, w, h).data;
  const rowBytes = Math.ceil(w / 8);
  const BAND = 128; // small bands: cheap printers have small buffers
  const parts: number[] = [0x1b, 0x40]; // ESC @  (reset)
  for (let y0 = 0; y0 < h; y0 += BAND) {
    const rows = Math.min(BAND, h - y0);
    parts.push(0x1d, 0x76, 0x30, 0x00, rowBytes & 0xff, (rowBytes >> 8) & 0xff, rows & 0xff, (rows >> 8) & 0xff);
    for (let y = y0; y < y0 + rows; y += 1) {
      for (let xb = 0; xb < rowBytes; xb += 1) {
        let byte = 0;
        for (let bit = 0; bit < 8; bit += 1) {
          const x = xb * 8 + bit;
          if (x < w) {
            const i = (y * w + x) * 4;
            const lum = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
            if (px[i + 3] > 128 && lum < 150) byte |= 0x80 >> bit;
          }
        }
        parts.push(byte);
      }
    }
  }
  parts.push(0x1b, 0x64, 0x04); // feed 4 lines
  if (cut) parts.push(0x1d, 0x56, 0x42, 0x00); // partial cut (printers without a cutter ignore it)
  return Uint8Array.from(parts);
}

/** Canvas -> ESC/POS with the older ESC * 24-dot bit-image command (column by column, 24 rows per line). */
export function canvasToBitImage(canvas: HTMLCanvasElement, cut = true): Uint8Array {
  const ctx = canvas.getContext('2d') as CanvasRenderingContext2D;
  const { width: w, height: h } = canvas;
  const px = ctx.getImageData(0, 0, w, h).data;
  const dark = (x: number, y: number) => {
    if (y >= h) return false;
    const i = (y * w + x) * 4;
    return px[i + 3] > 128 && 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2] < 150;
  };
  const parts: number[] = [0x1b, 0x40, 0x1b, 0x33, 24]; // reset, line spacing 24 dots
  for (let y0 = 0; y0 < h; y0 += 24) {
    parts.push(0x1b, 0x2a, 33, w & 0xff, (w >> 8) & 0xff); // ESC * m=33 (24-dot double density), width
    for (let x = 0; x < w; x += 1) {
      for (let k = 0; k < 3; k += 1) {
        let byte = 0;
        for (let bit = 0; bit < 8; bit += 1) if (dark(x, y0 + k * 8 + bit)) byte |= 0x80 >> bit;
        parts.push(byte);
      }
    }
    parts.push(0x0a);
  }
  parts.push(0x1b, 0x32, 0x1b, 0x64, 0x04); // default spacing, feed 4 lines
  if (cut) parts.push(0x1d, 0x56, 0x42, 0x00);
  return Uint8Array.from(parts);
}

/** Plain-text receipt (English, ASCII only) for printers that cannot print pictures. */
export function receiptToEscPosText(r: ReceiptData, width: 58 | 80): Uint8Array {
  const cols = width === 80 ? 48 : 32;
  const t = translatorFor('en');
  const ascii = (s: string) => s.replace(/₹\s?/g, 'Rs.').normalize('NFKD').replace(/[^\x20-\x7e]/g, '').trim();
  const row = (k: string, v: string) => {
    const a = ascii(k); const b = ascii(v);
    return a.length + b.length + 1 <= cols ? `${a}${' '.repeat(cols - a.length - b.length)}${b}` : `${a}:\n${' '.repeat(Math.max(0, cols - b.length))}${b}`;
  };
  const enc = (s: string) => Array.from(s, (c) => c.charCodeAt(0));
  const line = '-'.repeat(cols);
  const out: number[] = [0x1b, 0x40, 0x1b, 0x61, 1, 0x1b, 0x45, 1, ...enc(`${ascii(r.operatorName).slice(0, cols)}\n`), 0x1b, 0x45, 0];
  if (r.operatorPhone) out.push(...enc(`${ascii(t('Phone'))}: ${ascii(r.operatorPhone)}\n`));
  out.push(...enc(`${ascii(t('Payment receipt'))}${r.copy ? ' (COPY)' : ''}${r.pending ? ` (${ascii(t('Pending'))})` : ''}\n`), 0x1b, 0x61, 0);
  out.push(...enc(`${line}\n`));
  for (const [k, v] of receiptRows(r, t)) out.push(...enc(`${row(k, v)}\n`));
  out.push(...enc(`${line}\n`), 0x1b, 0x45, 1, ...enc(`${row(t('Amount paid'), rupees(r.amount))}\n`), 0x1b, 0x45, 0);
  if (r.discount > 0) out.push(...enc(`${row(t('Discount'), rupees(r.discount))}\n`));
  if (r.balanceAfter != null) out.push(...enc(`${row(t('Balance due'), rupees(r.balanceAfter))}\n`));
  out.push(...enc(`${row(t('Collected by'), r.collectedBy)}\n${line}\n`));
  if (r.verifyCode && !r.pending) out.push(...enc(`${ascii(t('Check this receipt'))}:\n${ascii(verifyUrl(r.verifyCode))}\n`));
  if (r.operatorGstin) out.push(...enc(`GSTIN: ${ascii(r.operatorGstin)}\n`));
  out.push(0x1b, 0x61, 1, ...enc(`${ascii(t('Thank you!'))}\n`), 0x1b, 0x61, 0, 0x1b, 0x64, 0x04);
  if (width === 80) out.push(0x1d, 0x56, 0x42, 0x00);
  return Uint8Array.from(out);
}

/* ---------------- Bluetooth (BLE) ---------------- */

// Services used by common thermal printers (generic Chinese 58/80 mm, Goojprt, Xprinter, MTP, etc.).
const PRINTER_SERVICES = [
  '000018f0-0000-1000-8000-00805f9b34fb',
  'e7810a71-73ae-499d-8c15-faa9aef0c3f2',
  '49535343-fe7d-4ae5-8fa9-9fafd205e455',
  '0000ff00-0000-1000-8000-00805f9b34fb',
  '0000ffe0-0000-1000-8000-00805f9b34fb',
  '0000fee7-0000-1000-8000-00805f9b34fb',
  '0000ae30-0000-1000-8000-00805f9b34fb',
];

/* Minimal Web Bluetooth types (not in TypeScript's DOM library yet). */
interface BtChar {
  properties: { write: boolean; writeWithoutResponse: boolean };
  writeValueWithResponse?: (v: BufferSource) => Promise<void>;
  writeValueWithoutResponse?: (v: BufferSource) => Promise<void>;
  writeValue: (v: BufferSource) => Promise<void>;
}
interface BtService { getCharacteristics: () => Promise<BtChar[]> }
interface BtServer { connected: boolean; getPrimaryServices: () => Promise<BtService[]> }
interface BtDevice { id: string; name?: string; gatt?: { connected: boolean; connect: () => Promise<BtServer> } }
interface Bt {
  requestDevice: (o: unknown) => Promise<BtDevice>;
  getDevices?: () => Promise<BtDevice[]>;
}

let current: { device: BtDevice; char: BtChar } | null = null;

async function findWritable(server: BtServer): Promise<BtChar> {
  for (const s of await server.getPrimaryServices()) {
    try {
      for (const c of await s.getCharacteristics()) {
        if (c.properties.writeWithoutResponse || c.properties.write) return c;
      }
    } catch { /* some services refuse listing: try the next */ }
  }
  throw new Error('This device is not a supported printer.');
}

/** The printer was found but Chrome can't send to it: almost always a Bluetooth Classic printer (most handheld /
 *  POS printers, e.g. Evolute, older 58 mm ones). Those print through RawBT on Android, or the normal print dialog. */
export class ClassicPrinterError extends Error {
  constructor() {
    super('This printer uses Bluetooth Classic. Chrome cannot print to it directly.');
    this.name = 'ClassicPrinterError';
  }
}
export const isClassicPrinterError = (e: unknown) => (e as Error)?.name === 'ClassicPrinterError';

async function open(device: BtDevice) {
  if (!device.gatt) throw new ClassicPrinterError();
  try {
    const server = await device.gatt.connect();
    current = { device, char: await findWritable(server) };
  } catch {
    current = null;
    throw new ClassicPrinterError();
  }
  return current;
}

/** Pick a printer (needs a tap: the phone shows its own list). */
export async function choosePrinter(): Promise<string> {
  const bt = (navigator as unknown as { bluetooth: Bt }).bluetooth;
  const device = await bt.requestDevice({ acceptAllDevices: true, optionalServices: PRINTER_SERVICES });
  await open(device);
  return device.name || 'Printer';
}

async function connected() {
  if (current?.device.gatt?.connected) return current;
  if (current) return open(current.device);
  // Chrome may remember the printer chosen before (getDevices); otherwise ask once.
  const bt = (navigator as unknown as { bluetooth: Bt }).bluetooth;
  const saved = loadPrefs().deviceName;
  const known = (await bt.getDevices?.().catch(() => [])) ?? [];
  const match = known.find((d) => d.name === saved) ?? known[0];
  if (match) {
    try { return await open(match); } catch { /* fall through to asking */ }
  }
  const name = await choosePrinter();
  savePrefs({ ...loadPrefs(), deviceName: name });
  const opened = current as { device: BtDevice; char: BtChar } | null;
  if (!opened) throw new Error('Could not connect to the printer.');
  return opened;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function sendBle(data: Uint8Array) {
  const { char } = await connected();
  const fast = char.properties.writeWithoutResponse && char.writeValueWithoutResponse;
  const size = fast ? 180 : 100;
  for (let i = 0; i < data.length; i += size) {
    const chunk = data.slice(i, i + size);
    if (fast) {
      await char.writeValueWithoutResponse!(chunk);
      await sleep(12); // let the printer's small buffer keep up
    } else if (char.writeValueWithResponse) {
      await char.writeValueWithResponse(chunk);
    } else {
      await char.writeValue(chunk);
    }
  }
}

/* ---------------- RawBT / browser ---------------- */

function toBase64(bytes: Uint8Array) {
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

function sendRawBt(data: Uint8Array) {
  // RawBT (Play Store: "RawBT print service") receives ESC/POS bytes from the browser.
  window.location.href = `intent:base64,${toBase64(data)}#Intent;scheme=rawbt;package=ru.a402d.rawbtprinter;end;`;
}

function receiptPageHtml(canvas: HTMLCanvasElement, widthMm: number) {
  return `<!doctype html><html><head><style>@page{margin:0}body{margin:0}img{width:${widthMm}mm;display:block}</style></head><body><img alt="" src="${canvas.toDataURL('image/png')}"></body></html>`;
}

function browserPrint(canvas: HTMLCanvasElement, widthMm: number) {
  if (isNativeApp()) {
    printHtmlNative(receiptPageHtml(canvas, widthMm), 'Receipt');
    return;
  }
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;';
  // Only our own picture goes in (a data: URL we just drew), never user text as HTML.
  frame.srcdoc = receiptPageHtml(canvas, widthMm);
  frame.onload = () => {
    const w = frame.contentWindow;
    if (!w) return;
    w.focus();
    w.print();
    setTimeout(() => frame.remove(), 60_000);
  };
  document.body.appendChild(frame);
}

export async function printCanvas(canvas: HTMLCanvasElement, prefs: PrinterPrefs = loadPrefs(), receipt?: ReceiptData) {
  if (prefs.mode === 'browser') return browserPrint(canvas, prefs.width === 80 ? 72 : 48);
  const cut = prefs.width === 80;
  const bytes = prefs.encoding === 'text' && receipt ? receiptToEscPosText(receipt, prefs.width)
    : prefs.encoding === 'bitimage' ? canvasToBitImage(canvas, cut) : canvasToEscPos(canvas, cut);
  if (prefs.mode === 'app') {
    if (!prefs.address) throw new Error(NATIVE_PRINT_ERRORS.NO_PRINTER);
    await LcoNative.print({ address: prefs.address, data: toBase64(bytes) });
    return;
  }
  if (prefs.mode === 'rawbt') return sendRawBt(bytes);
  if (!bluetoothSupported()) throw new Error('Bluetooth printing works in Chrome on Android. Use the RawBT app or the normal print.');
  return sendBle(bytes);
}

export function disconnectPrinter() {
  if (isNativeApp()) LcoNative.disconnectPrinter().catch(() => undefined);
  current = null;
}
