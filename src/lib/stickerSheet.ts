// Printable sheet of QR pay stickers (A4, 3 x 7 labels of 63.5 x 38.1 mm). Pure HTML, no app imports, so it can
// be rendered and checked on its own. Used by src/pages/superadmin/PayStickers.tsx.

export interface StickerLabel {
  /** Big printed number, e.g. "00042" */
  number: string;
  /** Typed fallback code under the number */
  code: string;
  /** QR image (data URL) for lcodesk.in/p/<code> */
  qr: string;
}

export const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

// The QR is a web link, not a UPI QR: the scanner inside GPay / PhonePe may reject it, the phone camera opens it.
// So every sticker says so in a dark band, Tamil first (customers' language), English under it.
const CAMERA_ICON = '<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true"><path fill="#fff" '
  + 'd="M9 3 7.2 5H4a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3.2L15 3H9zm3 5a4.5 4.5 0 1 1 0 9 '
  + '4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg>';

/** brand: operator name printed on each label (owner-printed stickers), so customers see who they pay. */
export function stickerSheetHtml(labels: StickerLabel[], title: string, autoPrint = true, brand = '') {
  const op = brand ? `<i class="op">${esc(brand)}</i>` : '';
  const cells = labels.map((l) => `<div class="l">
    <div class="top"><img src="${l.qr}" alt=""><div class="t">${op}<b>${esc(l.number)}</b>
      <span class="ta">ஸ்கேன் செய்து பில் கட்டுங்கள் / ரீசார்ஜ் செய்யுங்கள்</span><span>Scan to pay your bill or recharge</span>
      <code>${esc(l.code)}</code></div></div>
    <div class="cam">${CAMERA_ICON}<div><span class="ta">மொபைல் கேமரா மூலம் ஸ்கேன் செய்யுங்கள்</span>
      <span>Scan with your phone camera</span></div></div>
  </div>`);
  return `<!doctype html><html lang="ta"><head><meta charset="utf-8"><title>${esc(title)}</title><style>
    @page { size: A4; margin: 15.1mm 7.2mm; }
    * { box-sizing: border-box; } body { margin: 0; font-family: Arial, 'Noto Sans Tamil', 'Latha', sans-serif; }
    .g { display: grid; grid-template-columns: repeat(3, 63.5mm); grid-auto-rows: 38.1mm; column-gap: 2.5mm; }
    .l { display: flex; flex-direction: column; justify-content: center; gap: 1mm; padding: 1.5mm 2.5mm;
      overflow: hidden; break-inside: avoid; }
    .top { display: flex; align-items: center; gap: 2mm; }
    .top img { width: 25mm; height: 25mm; flex: none; }
    .t { display: flex; flex-direction: column; gap: .7mm; font-size: 6.5pt; line-height: 1.15; }
    .t .op { font-style: normal; font-weight: 700; font-size: 6.8pt; max-width: 31mm; white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis; }
    .t b { font-size: 14pt; letter-spacing: .5pt; } .t .ta { font-size: 6.3pt; } .t code { font-size: 6.5pt; color: #333; }
    .cam { display: flex; align-items: center; gap: 1.5mm; background: #000; color: #fff; border-radius: 1.2mm;
      padding: .9mm 2mm; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .cam svg { flex: none; }
    .cam div { display: flex; flex-direction: column; line-height: 1.15; }
    .cam .ta { font-size: 7.2pt; font-weight: 700; } .cam span:last-child { font-size: 6.3pt; font-weight: 700; }
    @media screen { body { padding: 10mm; background: #eee; } .g { background: #fff; padding: 4mm; width: max-content; }
      .l { outline: 1px dashed #bbb; } }
  </style></head><body><div class="g">${cells.join('')}</div>
  ${autoPrint ? '<script>window.onload = () => setTimeout(() => window.print(), 300);</script>' : ''}</body></html>`;
}

/** Open the print tab straight away (inside the click, so pop-up blockers allow it), fill it when ready. */
export function openPrintTab(): Window {
  const w = window.open('', '_blank');
  if (!w) throw new Error('Allow pop-ups for this site to print the stickers.');
  w.document.write('<p style="font-family:sans-serif;padding:2rem">Preparing stickers…</p>');
  return w;
}

export function writePrintTab(w: Window, html: string) {
  w.document.open();
  w.document.write(html);
  w.document.close();
}
