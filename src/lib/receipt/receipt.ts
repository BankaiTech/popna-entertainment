/**
 * Payment receipt: one set of data, used for the thermal print, WhatsApp text and the screen preview.
 * Printed in the customer's language (their SMS language, else the app language).
 */
import { webOrigin } from '@/lib/native';
import QRCode from 'qrcode';
import i18n from '@/i18n';
import type { PaymentReceipt } from '@/api/collections';

export interface ReceiptData {
  operatorName: string;
  operatorPhone?: string;
  /** Only when the operator has a GSTIN; otherwise no GSTIN line at all. */
  operatorGstin?: string;
  /** Real receipt number, or a provisional one while it waits to sync (offline). */
  receiptNo: string;
  pending: boolean;
  amount: number;
  discount: number;
  method: string;
  period?: string;
  /** Several months paid together (cable): printed as one "Months" line. */
  periods?: string[];
  customerName: string;
  customerMobile?: string;
  stb?: string;
  plan?: string;
  balanceAfter?: number | null;
  collectedBy: string;
  at: Date;
  verifyCode?: string | null;
  /** Saved payment (not a pending offline one): its PDF receipt can be fetched and shared */
  paymentId?: number;
  cancelled?: boolean;
  /** A reprint: marked "Copy" so it is not mistaken for a second payment. */
  copy?: boolean;
  lang: string;
}

export type Tl = (text: string, vars?: Record<string, string | number>) => string;

/** Translate into a fixed language (the customer's), not the screen's. */
export function translatorFor(lang: string): Tl {
  return (text, vars) =>
    i18n.t(text, { lng: lang, defaultValue: text, nsSeparator: false, keySeparator: false, ...vars }) as string;
}

/** Make sure the customer's language file is loaded before drawing. */
export async function ensureLanguage(lang: string) {
  if (!i18n.hasResourceBundle(lang, 'translation')) {
    try { await i18n.loadLanguages(lang); } catch { /* falls back to English text */ }
  }
}

export const receiptLanguage = (customerLang?: string | null) => {
  if (customerLang === 'ta' || customerLang === 'en') return customerLang;
  const ui = (i18n.language || 'en').slice(0, 2);
  return ui === 'ta' ? 'ta' : 'en';
};

// Printed on receipts as a QR code: always the public site (inside the app the page address is the app's own).
export const verifyUrl = (code: string) => `${webOrigin()}/r/${encodeURIComponent(code)}`;

export const rupees = (n: number) =>
  `₹${n.toLocaleString('en-IN', { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;

/* Offline receipts need the operator's name and phone and the collector's name: remember them from the
   last receipt this phone saved online (per login). */
const OP_KEY = 'lcodesk.receiptHeader';
interface RememberedHeader { operatorName: string; operatorPhone: string; operatorGstin?: string; collectedBy: string }

export function rememberHeader(username: string | null, p: PaymentReceipt) {
  if (!username || !p.operatorName) return;
  try {
    const all = JSON.parse(localStorage.getItem(OP_KEY) || '{}');
    all[username] = { operatorName: p.operatorName, operatorPhone: p.operatorPhone || '', operatorGstin: (p.operatorGstin || '').trim(), collectedBy: p.collectedByName };
    localStorage.setItem(OP_KEY, JSON.stringify(all));
  } catch { /* private mode */ }
}

export function rememberedHeader(username: string | null): RememberedHeader | null {
  if (!username) return null;
  try { return JSON.parse(localStorage.getItem(OP_KEY) || '{}')[username] ?? null; } catch { return null; }
}

export function fromPayment(p: PaymentReceipt, opts: { mobile?: string; lang?: string; copy?: boolean } = {}): ReceiptData {
  return {
    operatorName: p.operatorName || '',
    operatorPhone: p.operatorPhone || '',
    operatorGstin: (p.operatorGstin || '').trim(),
    receiptNo: p.receiptNo,
    pending: false,
    amount: Number(p.amount),
    discount: Number(p.discount || 0),
    method: p.method,
    period: p.period,
    periods: p.periods,
    customerName: p.customerName,
    customerMobile: opts.mobile,
    stb: p.customerStb || '',
    plan: p.planName || '',
    balanceAfter: p.balanceAfter == null ? null : Number(p.balanceAfter),
    collectedBy: p.collectedByName,
    at: new Date(p.offlineCollectedAt || p.collectedAt),
    verifyCode: p.verifyCode,
    paymentId: p.id,
    cancelled: p.status === 'cancelled',
    copy: opts.copy,
    lang: receiptLanguage(opts.lang),
  };
}

const monthName = (period: string | undefined, lang: string) => {
  if (!period) return '';
  const d = new Date(`${period.slice(0, 7)}-01T00:00:00`);
  return Number.isNaN(d.getTime()) ? period : d.toLocaleDateString(`${lang}-IN`, { month: 'long', year: 'numeric' });
};

/** Short form for several months on one line (fits a 58 mm printer): "Nov 2026, Dec 2026". */
const shortMonth = (period: string, lang: string) => {
  const d = new Date(`${period.slice(0, 7)}-01T00:00:00`);
  return Number.isNaN(d.getTime()) ? period : d.toLocaleDateString(`${lang}-IN`, { month: 'short', year: 'numeric' });
};

const methodLabel = (m: string, t: Tl) => (m === 'cash' ? t('Cash') : m === 'upi' ? t('UPI') : m === 'online' ? t('Online') : m.toUpperCase());

export const whenText = (d: Date, lang: string) =>
  `${d.toLocaleDateString('en-IN')} ${d.toLocaleTimeString(`${lang}-IN`, { hour: 'numeric', minute: '2-digit' })}`;

/** Label / value rows shared by the print and WhatsApp. */
export function receiptRows(r: ReceiptData, t: Tl): [string, string][] {
  const rows: [string, string][] = [
    [t('Receipt'), r.receiptNo],
    [t('Date'), whenText(r.at, r.lang)],
    [t('Customer'), r.customerName],
  ];
  if (r.stb) rows.push([t('Box number'), r.stb]);
  if (r.plan) rows.push([t('Plan'), r.plan]);
  if (r.periods && r.periods.length > 1) rows.push([t('For months'), r.periods.map((p) => shortMonth(p, r.lang)).join(', ')]);
  else if (r.period) rows.push([t('For month'), monthName(r.period, r.lang)]);
  rows.push([t('Mode'), methodLabel(r.method, t)]);
  return rows;
}

/* ---------------- WhatsApp (free: opens WhatsApp with the text typed, staff taps Send) ---------------- */

export function whatsappText(r: ReceiptData): string {
  const t = translatorFor(r.lang);
  const lines = [`*${r.operatorName}*`, `*${t('Payment receipt')}*${r.pending ? ` (${t('Pending')})` : ''}`, ''];
  for (const [k, v] of receiptRows(r, t)) lines.push(`${k}: ${v}`);
  lines.push(`*${t('Amount paid')}: ${rupees(r.amount)}*`);
  if (r.discount > 0) lines.push(`${t('Discount')}: ${rupees(r.discount)}`);
  if (r.balanceAfter != null) lines.push(`${t('Balance due')}: ${rupees(r.balanceAfter)}`);
  lines.push(`${t('Collected by')}: ${r.collectedBy}`);
  if (r.verifyCode && !r.pending) lines.push('', `${t('Check this receipt')}: ${verifyUrl(r.verifyCode)}`);
  if (r.pending) lines.push('', t('Saved without internet. The receipt number will be confirmed soon.'));
  lines.push('', t('Thank you!'));
  if (r.operatorPhone) lines.push(`${t('Phone')}: ${r.operatorPhone}`);
  if (r.operatorGstin) lines.push(`GSTIN: ${r.operatorGstin}`);
  return lines.join('\n');
}

export function whatsappUrl(r: ReceiptData): string {
  const digits = (r.customerMobile || '').replace(/\D/g, '').slice(-10);
  const to = digits.length === 10 ? `91${digits}` : '';
  return `https://wa.me/${to}?text=${encodeURIComponent(whatsappText(r))}`;
}

/* ---------------- Drawing (58 mm = 384 dots, 80 mm = 576 dots) ---------------- */

const FONT = '"Noto Sans Tamil", "Noto Sans", "Latha", system-ui, sans-serif';

type Op =
  | { k: 'text'; text: string; size: number; bold?: boolean; align: 'left' | 'center' | 'right' }
  | { k: 'row'; label: string; value: string; size: number; bold?: boolean }
  | { k: 'line' }
  | { k: 'gap'; h: number }
  | { k: 'qr'; img: HTMLImageElement; size: number }
  | { k: 'box'; text: string; size: number };

function wrap(ctx: CanvasRenderingContext2D, text: string, maxW: number): string[] {
  const out: string[] = [];
  for (const para of text.split('\n')) {
    let line = '';
    for (const word of para.split(/(\s+)/)) {
      const tryLine = line + word;
      if (ctx.measureText(tryLine).width <= maxW || !line.trim()) {
        line = tryLine;
      } else {
        out.push(line.trim());
        line = word.trimStart();
      }
      // a single very long word (e.g. a box number): hard-break it
      while (ctx.measureText(line).width > maxW && line.length > 1) {
        let cut = line.length - 1;
        while (cut > 1 && ctx.measureText(line.slice(0, cut)).width > maxW) cut -= 1;
        out.push(line.slice(0, cut));
        line = line.slice(cut);
      }
    }
    out.push(line.trim());
  }
  return out.filter((l, _i, all) => l || all.length === 1);
}

const loadImage = (src: string) => new Promise<HTMLImageElement>((resolve, reject) => {
  const img = new Image();
  img.onload = () => resolve(img);
  img.onerror = reject;
  img.src = src;
});

/** Draw the receipt as a black-and-white picture, ready for a thermal printer or the screen. */
export async function drawReceipt(r: ReceiptData, widthDots: 384 | 576 = 384): Promise<HTMLCanvasElement> {
  await ensureLanguage(r.lang);
  const t = translatorFor(r.lang);
  const big = widthDots >= 576;
  const S = (n: number) => Math.round(n * (big ? 1.25 : 1));

  const ops: Op[] = [];
  ops.push({ k: 'text', text: r.operatorName, size: S(30), bold: true, align: 'center' });
  if (r.operatorPhone) ops.push({ k: 'text', text: `${t('Phone')}: ${r.operatorPhone}`, size: S(22), align: 'center' });
  if (r.operatorGstin) ops.push({ k: 'text', text: `GSTIN: ${r.operatorGstin}`, size: S(22), align: 'center' });
  ops.push({ k: 'line' });
  ops.push({ k: 'text', text: t('Payment receipt'), size: S(26), bold: true, align: 'center' });
  if (r.copy) ops.push({ k: 'text', text: `(${t('Copy (reprint)')})`, size: S(22), align: 'center' });
  if (r.cancelled) ops.push({ k: 'box', text: t('CANCELLED'), size: S(28) });
  if (r.pending) ops.push({ k: 'box', text: t('Saved without internet. The receipt number will be confirmed soon.'), size: S(20) });
  ops.push({ k: 'gap', h: 6 });
  for (const [label, value] of receiptRows(r, t)) ops.push({ k: 'row', label, value, size: S(22) });
  ops.push({ k: 'line' });
  ops.push({ k: 'text', text: t('Amount paid'), size: S(22), align: 'center' });
  ops.push({ k: 'text', text: rupees(r.amount), size: S(46), bold: true, align: 'center' });
  if (r.discount > 0) ops.push({ k: 'row', label: t('Discount'), value: rupees(r.discount), size: S(22) });
  if (r.balanceAfter != null) {
    ops.push({ k: 'row', label: t('Balance due'), value: rupees(r.balanceAfter), size: S(24), bold: true });
  }
  ops.push({ k: 'row', label: t('Collected by'), value: r.collectedBy, size: S(22) });
  if (r.verifyCode && !r.pending) {
    const url = verifyUrl(r.verifyCode);
    const qrSize = S(170);
    const dataUrl = await QRCode.toDataURL(url, { width: qrSize, margin: 1, errorCorrectionLevel: 'M' });
    ops.push({ k: 'line' });
    ops.push({ k: 'qr', img: await loadImage(dataUrl), size: qrSize });
    ops.push({ k: 'text', text: t('Scan to check this receipt'), size: S(20), align: 'center' });
  }
  ops.push({ k: 'line' });
  ops.push({ k: 'text', text: t('Thank you!'), size: S(24), bold: true, align: 'center' });
  ops.push({ k: 'text', text: 'LCO Desk', size: S(16), align: 'center' });

  const pad = 8;
  const inner = widthDots - pad * 2;
  const canvas = document.createElement('canvas');
  canvas.width = widthDots;
  const ctx = canvas.getContext('2d') as CanvasRenderingContext2D;
  const font = (size: number, bold?: boolean) => `${bold ? '700' : '500'} ${size}px ${FONT}`;
  const lh = (size: number) => Math.round(size * 1.35);

  // Pass 1 measures, pass 2 draws (same code, so the height is always right).
  const layout = (draw: boolean) => {
    let y = pad;
    for (const op of ops) {
      if (op.k === 'gap') { y += op.h; continue; }
      if (op.k === 'line') {
        if (draw) { ctx.fillRect(pad, y + 8, inner, 2); }
        y += 18;
        continue;
      }
      if (op.k === 'qr') {
        if (draw) ctx.drawImage(op.img, Math.round((widthDots - op.size) / 2), y, op.size, op.size);
        y += op.size + 4;
        continue;
      }
      if (op.k === 'box') {
        ctx.font = font(op.size, true);
        const lines = wrap(ctx, op.text, inner - 20);
        const h = lines.length * lh(op.size) + 12;
        if (draw) {
          ctx.lineWidth = 3;
          ctx.strokeRect(pad + 1, y, inner - 2, h);
          ctx.textAlign = 'center';
          lines.forEach((l, i) => ctx.fillText(l, widthDots / 2, y + 6 + (i + 0.8) * lh(op.size)));
        }
        y += h + 8;
        continue;
      }
      if (op.k === 'text') {
        ctx.font = font(op.size, op.bold);
        for (const l of wrap(ctx, op.text, inner)) {
          if (draw) {
            ctx.textAlign = op.align;
            const x = op.align === 'center' ? widthDots / 2 : op.align === 'right' ? widthDots - pad : pad;
            ctx.fillText(l, x, y + op.size);
          }
          y += lh(op.size);
        }
        continue;
      }
      // label ........ value ; if both do not fit, the value goes on its own line, right-aligned
      ctx.font = font(op.size, op.bold);
      const lw = ctx.measureText(op.label).width;
      const vw = ctx.measureText(op.value).width;
      if (lw + vw + 16 <= inner) {
        if (draw) {
          ctx.textAlign = 'left'; ctx.fillText(op.label, pad, y + op.size);
          ctx.textAlign = 'right'; ctx.fillText(op.value, widthDots - pad, y + op.size);
        }
        y += lh(op.size);
      } else {
        for (const l of wrap(ctx, op.label, inner)) {
          if (draw) { ctx.textAlign = 'left'; ctx.fillText(l, pad, y + op.size); }
          y += lh(op.size);
        }
        for (const l of wrap(ctx, op.value, inner - 16)) {
          if (draw) { ctx.textAlign = 'right'; ctx.fillText(l, widthDots - pad, y + op.size); }
          y += lh(op.size);
        }
      }
    }
    return y + pad + 24; // room for the paper tear
  };

  canvas.height = layout(false);
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#000';
  ctx.strokeStyle = '#000';
  ctx.textBaseline = 'alphabetic';
  layout(true);
  return canvas;
}
