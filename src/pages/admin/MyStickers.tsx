// Owner / manager: make and print their own QR pay stickers (A4, 21 labels a sheet). Stickers made here belong
// to this operator from the start, so only its own agents can link them to customers. Server: billing/pay_views.py.
import { useCallback, useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { Loader2, Printer, QrCode } from 'lucide-react';
import Button from '@/components/ui/Button';
import Input from '@/components/ui/Input';
import { myStickersApi, stickerLabel, type MyStickerBatch } from '@/api/onlinePay';
import { openPrintTab, stickerSheetHtml, writePrintTab } from '@/lib/stickerSheet';
import { useLt } from '@/lib/lt';
import i18n from '@/i18n';
import { showError, showSuccess } from '@/utils/toast';

const PAY_BASE = 'https://lcodesk.in/p/';
const SHEET = 21;
const day = (iso: string) => new Date(iso).toLocaleDateString(`${(i18n.language || 'en').slice(0, 2)}-IN`,
  { day: 'numeric', month: 'short', year: 'numeric' });

/** Fetch our stickers in [first, last] and print them (void ones skipped). Returns how many were printed. */
async function printRange(w: Window, first: number, last: number) {
  const { operator, results } = await myStickersApi.list(first, Math.min(last, first + 499));
  const rows = results.filter((r) => !r.isVoid);
  if (!rows.length) { w.close(); return 0; }
  const labels = await Promise.all(rows.map(async (r) => ({
    number: stickerLabel(r.number),
    code: r.code,
    qr: await QRCode.toDataURL(PAY_BASE + r.code, { errorCorrectionLevel: 'M', margin: 1, width: 240 }),
  })));
  const title = `${operator} stickers ${labels[0].number}-${labels[labels.length - 1].number}`;
  writePrintTab(w, stickerSheetHtml(labels, title, true, operator));
  return rows.length;
}

export default function MyStickers() {
  const tr = useLt();
  const [batches, setBatches] = useState<MyStickerBatch[] | null>(null);
  const [unused, setUnused] = useState(0);
  const [limits, setLimits] = useState({ batchMax: 500, unusedMax: 1000 });
  const [count, setCount] = useState(String(SHEET));
  const [note, setNote] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await myStickersApi.batches();
      setBatches(r.batches);
      setUnused(r.unused);
      setLimits({ batchMax: r.batchMax, unusedMax: r.unusedMax });
    } catch (e) {
      setBatches((b) => b ?? []);
      showError(tr((e as Error).message));
    }
  }, [tr]);
  useEffect(() => { load(); }, [load]);

  // Every print opens its tab inside the click (phones block pop-ups opened later), then fills it.
  const run = async (job: (w: Window) => Promise<void>) => {
    let w: Window;
    try { w = openPrintTab(); } catch (e) { showError(tr((e as Error).message)); return; }
    setBusy(true);
    try { await job(w); } catch (e) { w.close(); showError(tr((e as Error).message)); } finally { setBusy(false); }
  };

  const make = () => {
    const n = Number(count);
    if (!(n >= 1 && n <= limits.batchMax)) { showError(tr('Make 1 to {{n}} stickers at a time.', { n: limits.batchMax })); return; }
    if (unused + n > limits.unusedMax) {
      showError(tr('You already have {{n}} unused stickers. Use those first.', { n: unused }));
      return;
    }
    run(async (w) => {
      const r = await myStickersApi.make(n, note.trim());
      showSuccess(tr('Stickers {{first}} to {{last}} made.', { first: stickerLabel(r.first), last: stickerLabel(r.last) }));
      setNote('');
      await printRange(w, r.first, r.last);
      await load();
    });
  };

  const reprint = (first: number, last: number) => run(async (w) => {
    const printed = await printRange(w, first, last);
    if (!printed) showError(tr('None of your stickers are in this range.'));
  });

  const reprintTyped = () => {
    const a = Number(from), b = Number(to || from);
    if (!(a >= 1 && b >= a)) { showError(tr('Enter the sticker numbers to print.')); return; }
    if (b - a >= limits.batchMax) { showError(tr('Make 1 to {{n}} stickers at a time.', { n: limits.batchMax })); return; }
    reprint(a, b);
  };

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-xl font-bold flex items-center gap-2"><QrCode className="w-5 h-5" aria-hidden="true" />{tr('Pay stickers')}</h1>
        <p className="text-sm text-muted-foreground mt-1">
          {tr('Print QR stickers for the back of your customers\' set-top boxes. Your agent links each sticker to a customer on site; the customer scans it with the phone camera and pays you online.')}
        </p>
      </div>

      <section className="rounded-xl border border-border p-4 space-y-3">
        <h2 className="font-semibold">{tr('Make new stickers')}</h2>
        <div className="grid sm:grid-cols-[8rem_1fr_auto] gap-3 items-end">
          <label className="block text-sm">
            <span className="block font-medium mb-1">{tr('How many')}</span>
            <Input type="number" min={1} max={limits.batchMax} inputMode="numeric" value={count} onChange={(e) => setCount(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
            <Input value={note} maxLength={40} onChange={(e) => setNote(e.target.value)} placeholder={tr('e.g. Area 1')} />
          </label>
          <Button onClick={make} disabled={busy}>
            <Printer className="w-4 h-4 mr-1.5" aria-hidden="true" />{tr('Make and print')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {tr('One A4 label sheet holds 21 stickers (63.5 × 38.1 mm labels). Print on a laser printer or take the PDF to a print shop.')}
        </p>
        <p className="text-xs text-muted-foreground">
          {tr('{{n}} unused stickers (not on a box yet). You can keep up to {{max}}.', { n: unused, max: limits.unusedMax })}
        </p>
      </section>

      <section className="rounded-xl border border-border p-4 space-y-3">
        <h2 className="font-semibold">{tr('Your stickers')}</h2>
        {batches === null ? (
          <p className="text-sm text-muted-foreground inline-flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" />{tr('Loading…')}</p>
        ) : batches.length === 0 ? (
          <p className="text-sm text-muted-foreground">{tr('No stickers yet.')}</p>
        ) : (
          <ul className="divide-y divide-border">
            {batches.map((b) => (
              <li key={b.first} className="py-3 flex flex-wrap items-center gap-x-4 gap-y-1">
                <div className="min-w-0 flex-1">
                  <p className="font-mono font-semibold">
                    {stickerLabel(b.first)}{b.last !== b.first ? ` – ${stickerLabel(b.last)}` : ''}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {tr('{{n}} stickers, {{onBox}} on a box', { n: b.count, onBox: b.onBox })}
                    {b.void ? ` · ${tr('{{n}} removed', { n: b.void })}` : ''}
                    {' · '}{b.madeHere ? day(b.madeAt) : tr('Given by LCO Desk')}
                    {b.note ? ` · ${b.note}` : ''}
                  </p>
                </div>
                <Button variant="outline" size="sm" onClick={() => reprint(b.first, b.last)} disabled={busy}>
                  <Printer className="w-4 h-4 mr-1.5" aria-hidden="true" />{tr('Print again')}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-border p-4 space-y-3">
        <h2 className="font-semibold">{tr('Print one or a few again')}</h2>
        <p className="text-xs text-muted-foreground">
          {tr('For a torn or faded sticker: print the same number again. It keeps working for the same customer.')}
        </p>
        <div className="flex flex-wrap gap-3 items-end">
          <label className="block text-sm w-28">
            <span className="block font-medium mb-1">{tr('From')}</span>
            <Input type="number" min={1} inputMode="numeric" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="block text-sm w-28">
            <span className="block font-medium mb-1">{tr('To')}</span>
            <Input type="number" min={1} inputMode="numeric" value={to} onChange={(e) => setTo(e.target.value)} placeholder={from} />
          </label>
          <Button variant="outline" onClick={reprintTyped} disabled={busy}>
            <Printer className="w-4 h-4 mr-1.5" aria-hidden="true" />{tr('Print')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {tr('Lost sticker? Remove it from the customer (it stops working) and link a new one.')}
        </p>
      </section>
    </div>
  );
}
