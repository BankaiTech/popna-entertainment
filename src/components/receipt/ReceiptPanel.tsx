// Receipt after a collection (or a reprint): picture preview, Print, WhatsApp, and printer setup.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Bluetooth, Loader2, MessageCircle, Printer, Settings2, Check, FileDown } from 'lucide-react';
import { useLt } from '@/lib/lt';
import { drawReceipt, whatsappText, whatsappUrl, type ReceiptData } from '@/lib/receipt/receipt';
import { canSharePdf, pdfName, savePdf, sharePdf } from '@/lib/receipt/pdfShare';
import { paymentsApi } from '@/api/collections';
import {
  bluetoothSupported, choosePrinter, disconnectPrinter, dotsFor, isAndroid, isClassicPrinterError, loadPrefs,
  printCanvas, savePrefs, type PrinterPrefs, type PrintMode,
} from '@/lib/receipt/printer';
import { showError, showSuccess } from '@/utils/toast';
import { isNativeApp, LcoNative, nativeErrorText, type PairedPrinter } from '@/lib/native';

export default function ReceiptPanel({ receipt, compact = false }: { receipt: ReceiptData; compact?: boolean }) {
  const tr = useLt();
  const [prefs, setPrefs] = useState<PrinterPrefs>(loadPrefs);
  const [img, setImg] = useState('');
  const [canvas, setCanvas] = useState<HTMLCanvasElement | null>(null);
  const [printing, setPrinting] = useState(false);
  const [setup, setSetup] = useState(false);
  // Bluetooth Classic printer found (Chrome can't print to it): show how to print with RawBT / normal print.
  const [classic, setClassic] = useState(false);
  // App only: printers paired in phone Bluetooth settings (null = list not open).
  const native = isNativeApp();
  const [paired, setPaired] = useState<PairedPrinter[] | null>(null);
  const [listing, setListing] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  // The list opens below the receipt: bring it into view so the first Print tap is not a dead end.
  useEffect(() => { if (paired) listRef.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, [paired]);
  const loadPaired = useCallback(async () => {
    setListing(true);
    try {
      const { printers } = await LcoNative.listPrinters();
      // Devices that say "printer" first; phones / earbuds still listed, as cheap printers often say nothing.
      setPaired([...printers].sort((a, b) => Number(b.likelyPrinter) - Number(a.likelyPrinter)));
    } catch (e) {
      setPaired(null);
      showError(tr(nativeErrorText(e, 'Could not connect to the printer.')));
    } finally {
      setListing(false);
    }
  }, [tr]);
  // PDF receipt of a saved payment, fetched ahead so the share screen opens straight from the tap
  // (phones only allow sharing right after a tap, not after a slow download).
  const [pdf, setPdf] = useState<File | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  useEffect(() => {
    if (!receipt.paymentId || receipt.pending || (typeof navigator !== 'undefined' && navigator.onLine === false)) return undefined;
    let alive = true;
    setPdfLoading(true);
    paymentsApi.receiptPdf(receipt.paymentId)
      .then((b) => { if (alive) setPdf(new File([b], pdfName(receipt.receiptNo), { type: 'application/pdf' })); })
      .catch(() => undefined)  // no PDF: WhatsApp falls back to the text receipt
      .finally(() => { if (alive) setPdfLoading(false); });
    return () => { alive = false; };
  }, [receipt.paymentId, receipt.pending, receipt.receiptNo]);

  const shareWhatsApp = async (e: React.MouseEvent) => {
    if (!canSharePdf(pdf)) return;  // let the link open WhatsApp with the text receipt
    e.preventDefault();
    if (!(await sharePdf(pdf, whatsappText(receipt)))) window.open(whatsappUrl(receipt), '_blank', 'noopener');
  };

  useEffect(() => {
    let alive = true;
    drawReceipt(receipt, dotsFor(prefs.width)).then((c) => {
      if (!alive) return;
      setCanvas(c);
      setImg(c.toDataURL('image/png'));
    }).catch(() => setImg(''));
    return () => { alive = false; };
  }, [receipt, prefs.width]);

  const update = (p: Partial<PrinterPrefs>) => {
    const next = { ...prefs, ...p };
    if (p.mode && p.mode !== prefs.mode) disconnectPrinter();
    setPrefs(next);
    savePrefs(next);
  };

  const print = useCallback(async (use: PrinterPrefs = prefs) => {
    if (!canvas) return;
    if (use.mode === 'app' && !use.address) {
      // First print in the app: open the setup with the paired printers to choose from.
      setSetup(true);
      loadPaired();
      return;
    }
    setPrinting(true);
    try {
      await printCanvas(canvas, use, receipt);
      setClassic(false);
      if (use.mode === 'bluetooth' || use.mode === 'app') showSuccess(tr('Sent to the printer'));
    } catch (e) {
      if (isClassicPrinterError(e)) { setClassic(true); return; }
      if (use.mode === 'app') {
        showError(tr(nativeErrorText(e, 'Could not print. Check the printer is on and near the phone.')));
        return;
      }
      const msg = (e as Error)?.message || '';
      // The phone's own "choose a device" box was closed: not an error.
      if (!/cancel|User cancelled|chooser/i.test(msg)) showError(tr(msg || 'Could not print. Check the printer is on and near the phone.'));
    } finally {
      setPrinting(false);
    }
  }, [canvas, prefs, tr, receipt, loadPaired]);

  const chooseNative = (p: PairedPrinter) => {
    disconnectPrinter();
    const next: PrinterPrefs = { ...prefs, mode: 'app', address: p.address, deviceName: p.name };
    setPrefs(next);
    savePrefs(next);
    setPaired(null);
    showSuccess(tr('Printer connected: {{name}}', { name: p.name }));
  };

  const pick = async () => {
    try {
      const name = await choosePrinter();
      update({ mode: 'bluetooth', deviceName: name });
      showSuccess(tr('Printer connected: {{name}}', { name }));
      setClassic(false);
    } catch (e) {
      if (isClassicPrinterError(e)) { setClassic(true); return; }
      const msg = (e as Error)?.message || '';
      if (!/cancel|User cancelled|chooser/i.test(msg)) showError(tr(msg || 'Could not connect to the printer.'));
    }
  };

  const modes: { key: PrintMode; label: string; hint: string; show: boolean }[] = [
    // The app: its own Bluetooth printing, and Android's print screen for "Normal print" (no RawBT / Web Bluetooth).
    { key: 'app', label: tr('Bluetooth printer'), hint: tr('Printers paired in phone Bluetooth settings. Most 58 / 80 mm printers.'), show: native },
    { key: 'bluetooth', label: tr('Bluetooth printer'), hint: tr('Newer (BLE) printers, straight from Chrome on Android.'), show: !native && bluetoothSupported() },
    { key: 'rawbt', label: tr('RawBT app'), hint: tr('Handheld / POS printers (Bluetooth Classic), or if your printer does not connect. Install "RawBT" from Play Store once.'), show: !native && isAndroid() },
    { key: 'browser', label: tr('Normal print'), hint: native ? tr('Wi-Fi printer, or save as PDF.') : tr('Computer printer, or save as PDF.'), show: true },
  ];

  return (
    <div className="space-y-3">
      {!compact && (
        <div className="mx-auto max-w-[260px] rounded-lg border border-gray-200 dark:border-gray-700 bg-white shadow-sm overflow-hidden">
          {img ? <img src={img} alt={tr('Receipt preview')} className="w-full block" />
            : <div className="h-64 grid place-items-center text-gray-400"><Loader2 className="w-5 h-5 animate-spin" /></div>}
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={() => print()} disabled={!canvas || printing}
          className="inline-flex items-center justify-center gap-2 min-h-[44px] rounded-xl bg-gray-900 dark:bg-gray-100 text-white dark:text-gray-900 text-sm font-semibold disabled:opacity-50">
          {printing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
          {printing ? tr('Printing…') : tr('Print')}
        </button>
        <a href={whatsappUrl(receipt)} target="_blank" rel="noopener noreferrer" onClick={shareWhatsApp}
          className="inline-flex items-center justify-center gap-2 min-h-[44px] rounded-xl bg-[#1fa855] hover:bg-[#178a45] text-white text-sm font-semibold">
          <MessageCircle className="w-4 h-4" />{canSharePdf(pdf) ? tr('WhatsApp PDF') : tr('WhatsApp')}
        </a>
      </div>
      {receipt.paymentId && !receipt.pending && (
        <button type="button" disabled={!pdf} onClick={() => pdf && savePdf(pdf, pdf.name)}
          className="w-full inline-flex items-center justify-center gap-2 min-h-[40px] rounded-xl border border-gray-300 dark:border-gray-600 text-sm font-medium disabled:opacity-50">
          {pdfLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileDown className="w-4 h-4" />}
          {tr('Download PDF receipt')}
        </button>
      )}

      {classic && (
        <div role="alert" className="rounded-xl border border-amber-300 bg-amber-50 dark:bg-amber-950/40 dark:border-amber-700 p-3 text-sm space-y-2">
          <p className="font-semibold">{tr('This printer needs another way to print')}</p>
          {isAndroid() ? (
            <>
              <p className="text-gray-700 dark:text-gray-300">{tr('It uses Bluetooth Classic (most handheld / POS printers). Print to it with the free RawBT app:')}</p>
              <ol className="list-decimal pl-5 text-gray-700 dark:text-gray-300 space-y-0.5">
                <li>{tr('Pair the printer in the phone\'s Bluetooth settings (PIN is often 0000 or 1234).')}</li>
                <li>{tr('Install RawBT, open it once and pick the printer.')}</li>
                <li>{tr('Tap "Print with RawBT" below.')}</li>
              </ol>
              <p className="text-xs text-gray-600 dark:text-gray-400">{tr('If RawBT sends the receipt but nothing prints, open Printer below and choose Printer type: Older printer.')}</p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button type="button" onClick={() => { const next = { ...prefs, mode: 'rawbt' as const }; update({ mode: 'rawbt' }); setClassic(false); print(next); }}
                  className="min-h-[40px] rounded-lg bg-gray-900 dark:bg-gray-100 text-white dark:text-gray-900 px-3 font-medium">{tr('Print with RawBT')}</button>
                <a href="https://play.google.com/store/apps/details?id=ru.a402d.rawbtprinter" target="_blank" rel="noopener noreferrer"
                  className="min-h-[40px] inline-flex items-center rounded-lg border border-gray-300 dark:border-gray-600 px-3 font-medium">{tr('Get RawBT')}</a>
              </div>
            </>
          ) : (
            <>
              <p className="text-gray-700 dark:text-gray-300">{tr('It uses Bluetooth Classic, which a computer browser cannot reach. Add it in Windows with its driver (or a USB cable) and use Normal print, or print from the phone with RawBT.')}</p>
              <button type="button" onClick={() => { const next = { ...prefs, mode: 'browser' as const }; update({ mode: 'browser' }); setClassic(false); print(next); }}
                className="min-h-[40px] rounded-lg bg-gray-900 dark:bg-gray-100 text-white dark:text-gray-900 px-3 font-medium">{tr('Use normal print')}</button>
            </>
          )}
        </div>
      )}

      <button type="button" onClick={() => setSetup((v) => !v)} aria-expanded={setup}
        className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-medium text-gray-600 dark:text-gray-300">
        <Settings2 className="w-3.5 h-3.5" />
        {tr('Printer')}: {modes.find((m) => m.key === prefs.mode)?.label} · {prefs.width} mm
        {(prefs.mode === 'bluetooth' || prefs.mode === 'app') && prefs.deviceName ? ` · ${prefs.deviceName}` : ''}
      </button>

      {setup && (
        <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-3 space-y-3 text-sm">
          <fieldset className="space-y-2">
            <legend className="text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">{tr('How to print')}</legend>
            {modes.filter((m) => m.show).map((m) => (
              <label key={m.key} className={`flex items-start gap-2 rounded-lg border p-2.5 cursor-pointer ${prefs.mode === m.key
                ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/50' : 'border-gray-200 dark:border-gray-700'}`}>
                <input type="radio" name="print-mode" className="mt-1" checked={prefs.mode === m.key} onChange={() => update({ mode: m.key })} />
                <span><span className="block font-medium">{m.label}</span><span className="block text-xs text-gray-500">{m.hint}</span></span>
              </label>
            ))}
          </fieldset>
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium uppercase tracking-wide text-gray-500">{tr('Paper')}</span>
            {([58, 80] as const).map((w) => (
              <button key={w} type="button" onClick={() => update({ width: w })} aria-pressed={prefs.width === w}
                className={`px-3 py-1.5 rounded-lg border text-xs font-semibold ${prefs.width === w
                  ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 dark:border-gray-600'}`}>{w} mm</button>
            ))}
          </div>
          {prefs.mode !== 'browser' && (
            <fieldset className="space-y-1.5">
              <legend className="text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">{tr('Printer type')}</legend>
              {([
                ['raster', tr('Standard'), tr('Most printers. Prints in every language.')],
                ['bitimage', tr('Older printer'), tr('If the printer gets the receipt but prints nothing. Prints in every language.')],
                ['text', tr('Text only (English)'), tr('Last option, for printers that print no pictures. English, no QR code.')],
              ] as const).map(([key, label, hint]) => (
                <label key={key} className={`flex items-start gap-2 rounded-lg border p-2 cursor-pointer ${(prefs.encoding ?? 'raster') === key
                  ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/50' : 'border-gray-200 dark:border-gray-700'}`}>
                  <input type="radio" name="print-encoding" className="mt-1" checked={(prefs.encoding ?? 'raster') === key} onChange={() => update({ encoding: key })} />
                  <span><span className="block font-medium">{label}</span><span className="block text-xs text-gray-500">{hint}</span></span>
                </label>
              ))}
            </fieldset>
          )}
          {prefs.mode === 'bluetooth' && (
            <button type="button" onClick={pick}
              className="w-full inline-flex items-center justify-center gap-2 min-h-[40px] rounded-lg border border-blue-300 dark:border-blue-800 text-blue-700 dark:text-blue-300 text-sm font-medium">
              {prefs.deviceName ? <Check className="w-4 h-4" /> : <Bluetooth className="w-4 h-4" />}
              {prefs.deviceName ? tr('Change printer ({{name}})', { name: prefs.deviceName }) : tr('Connect printer')}
            </button>
          )}
          {prefs.mode === 'app' && (
            <div className="space-y-2">
              <button type="button" onClick={loadPaired} disabled={listing}
                className="w-full inline-flex items-center justify-center gap-2 min-h-[40px] rounded-lg border border-blue-300 dark:border-blue-800 text-blue-700 dark:text-blue-300 text-sm font-medium disabled:opacity-50">
                {listing ? <Loader2 className="w-4 h-4 animate-spin" /> : prefs.deviceName ? <Check className="w-4 h-4" /> : <Bluetooth className="w-4 h-4" />}
                {prefs.deviceName ? tr('Change printer ({{name}})', { name: prefs.deviceName }) : tr('Choose printer')}
              </button>
              {paired && (
                <div ref={listRef} className="rounded-lg border border-gray-200 dark:border-gray-700 divide-y divide-gray-200 dark:divide-gray-700">
                  {paired.length === 0 ? (
                    <p className="p-2.5 text-xs text-gray-600 dark:text-gray-300">{tr('No paired printer. Pair it in phone Bluetooth settings first (PIN is often 0000 or 1234), then come back.')}</p>
                  ) : paired.map((p) => (
                    <button key={p.address} type="button" onClick={() => chooseNative(p)}
                      className={`w-full text-left p-2.5 flex items-center gap-2 min-h-[44px] ${prefs.address === p.address ? 'bg-blue-50 dark:bg-blue-950/50' : ''}`}>
                      <Printer className="w-4 h-4 shrink-0 text-gray-500" />
                      <span className="flex-1 min-w-0"><span className="block font-medium truncate">{p.name}</span>
                        <span className="block text-xs text-gray-500">{p.address}</span></span>
                      {prefs.address === p.address && <Check className="w-4 h-4 text-blue-600" />}
                    </button>
                  ))}
                  <button type="button" onClick={() => LcoNative.openBluetoothSettings().catch(() => undefined)}
                    className="w-full p-2.5 text-xs font-medium text-blue-700 dark:text-blue-300 text-left">{tr('Pair a new printer (Bluetooth settings)')}</button>
                </div>
              )}
            </div>
          )}
          <p className="text-xs text-gray-500">{tr('Turn on the printer and Bluetooth first. Your choice is saved on this phone.')}</p>
        </div>
      )}
    </div>
  );
}
