// Platform admin: make blank QR pay stickers and print them (A4, 3 x 7 labels of 63.5 x 38.1 mm, or send the
// PDF to a printing shop for rolls). Each QR opens lcodesk.in/p/<code>; agents link a sticker to a customer on site.
import { useCallback, useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { Loader2, Printer, QrCode } from 'lucide-react';
import Button from '@/components/ui/Button';
import Input from '@/components/ui/Input';
import { stickerAdminApi, stickerLabel, type StickerRow } from '@/api/onlinePay';
import { useLt } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';

const PAY_BASE = 'https://lcodesk.in/p/';
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

async function printSheet(rows: StickerRow[], title: string) {
  const labels = await Promise.all(rows.map(async (r) => {
    const qr = await QRCode.toDataURL(PAY_BASE + r.code, { errorCorrectionLevel: 'M', margin: 1, width: 240 });
    return `<div class="l"><img src="${qr}" alt=""><div class="t"><b>${stickerLabel(r.number)}</b>`
      + `<span class="ta">ஸ்கேன் செய்து கேபிள் கட்டணம் செலுத்துங்கள்</span><span>Scan to pay your cable bill</span>`
      + `<code>${esc(r.code)}</code></div></div>`;
  }));
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)}</title><style>
    @page { size: A4; margin: 15.1mm 7.2mm; }
    * { box-sizing: border-box; } body { margin: 0; font-family: Arial, 'Noto Sans Tamil', sans-serif; }
    .g { display: grid; grid-template-columns: repeat(3, 63.5mm); grid-auto-rows: 38.1mm; column-gap: 2.5mm; }
    .l { display: flex; align-items: center; gap: 2mm; padding: 2mm 3mm; overflow: hidden; break-inside: avoid; }
    .l img { width: 30mm; height: 30mm; }
    .t { display: flex; flex-direction: column; gap: .8mm; font-size: 7pt; line-height: 1.15; }
    .t b { font-size: 15pt; letter-spacing: .5pt; } .t .ta { font-size: 6.5pt; } .t code { font-size: 7pt; color: #333; }
    @media screen { body { padding: 10mm; background: #eee; } .g { background: #fff; padding: 4mm; width: max-content; }
      .l { outline: 1px dashed #bbb; } }
  </style></head><body><div class="g">${labels.join('')}</div>
  <script>window.onload = () => setTimeout(() => window.print(), 300);</script></body></html>`;
  const w = window.open('', '_blank');
  if (!w) throw new Error('Allow pop-ups for this site to print the stickers.');
  w.document.open();
  w.document.write(html);
  w.document.close();
}

export default function PayStickers() {
  const tr = useLt();
  const [count, setCount] = useState('105');
  const [label, setLabel] = useState('');
  const [from, setFrom] = useState('1');
  const [to, setTo] = useState('105');
  const [rows, setRows] = useState<StickerRow[] | null>(null);
  const [lastNumber, setLastNumber] = useState(0);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (start: number, end: number) => {
    setBusy(true);
    try {
      const r = await stickerAdminApi.list(start, end);
      setRows(r.results);
      setLastNumber(r.lastNumber);
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not load stickers.'));
    } finally {
      setBusy(false);
    }
  }, [tr]);

  useEffect(() => { load(1, 105); }, [load]);

  const make = async () => {
    const n = Math.floor(Number(count));
    if (!(n >= 1 && n <= 2000)) { showError(tr('Make 1 to 2000 stickers at a time.')); return; }
    setBusy(true);
    try {
      const r = await stickerAdminApi.batch(n, label.trim());
      showSuccess(tr('Stickers {{first}} to {{last}} made.', { first: stickerLabel(r.first), last: stickerLabel(r.last) }));
      setFrom(String(r.first));
      setTo(String(r.last));
      await load(r.first, r.last);
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not make stickers.'));
      setBusy(false);
    }
  };

  const print = async () => {
    const usable = (rows ?? []).filter((r) => !r.isVoid);
    if (!usable.length) { showError(tr('No stickers in this range.')); return; }
    try {
      await printSheet(usable, `LCO Desk stickers ${stickerLabel(usable[0].number)}-${stickerLabel(usable[usable.length - 1].number)}`);
    } catch (e) {
      showError(e instanceof Error ? tr(e.message) : tr('Could not open the print page.'));
    }
  };

  const linked = (rows ?? []).filter((r) => r.linked).length;

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-xl font-bold flex items-center gap-2"><QrCode className="w-5 h-5" aria-hidden="true" />{tr('Pay stickers')}</h1>
        <p className="text-sm text-muted-foreground mt-1">
          {tr("Blank QR stickers for the back of set-top boxes. An agent links one to a customer on site; the customer scans it to pay the operator online.")}
        </p>
      </div>

      <section className="rounded-xl border border-border p-4 space-y-3">
        <h2 className="font-semibold">{tr('Make new stickers')}</h2>
        <div className="grid sm:grid-cols-[8rem_1fr_auto] gap-3 items-end">
          <label className="block text-sm">
            <span className="block font-medium mb-1">{tr('How many')}</span>
            <Input type="number" min={1} max={2000} inputMode="numeric" value={count} onChange={(e) => setCount(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
            <Input value={label} maxLength={40} onChange={(e) => setLabel(e.target.value)} placeholder={tr('e.g. Roll 1 for Popna')} />
          </label>
          <Button onClick={make} disabled={busy}>{tr('Make')}</Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {tr('Numbers continue from the last sticker ({{n}}). An A4 sheet holds 21 labels.', { n: stickerLabel(lastNumber) || '0' })}
        </p>
      </section>

      <section className="rounded-xl border border-border p-4 space-y-3">
        <h2 className="font-semibold">{tr('Print')}</h2>
        <div className="flex flex-wrap gap-3 items-end">
          <label className="block text-sm w-28">
            <span className="block font-medium mb-1">{tr('From')}</span>
            <Input type="number" min={1} inputMode="numeric" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="block text-sm w-28">
            <span className="block font-medium mb-1">{tr('To')}</span>
            <Input type="number" min={1} inputMode="numeric" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <Button variant="outline" onClick={() => load(Number(from), Number(to))} disabled={busy}>{tr('Show')}</Button>
          <Button onClick={print} disabled={busy || !rows?.length}>
            <Printer className="w-4 h-4 mr-1.5" aria-hidden="true" />{tr('Print / save PDF')}
          </Button>
        </div>
        {busy && <p className="text-sm text-muted-foreground inline-flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />{tr('Loading…')}</p>}
        {rows && !busy && (
          <p className="text-sm text-muted-foreground">
            {tr('{{n}} stickers in this range, {{linked}} already on a connection.', { n: rows.length, linked })}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          {tr('The code under each number lets an agent type the sticker in if the camera cannot read the QR. Keep unprinted sheets safe.')}
        </p>
      </section>
    </div>
  );
}
