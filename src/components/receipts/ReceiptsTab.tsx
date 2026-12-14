// Customers → Receipts: every receipt in a period, so the office (or an agent, for their own) can
// find one fast and print / WhatsApp it again. Cancelling stays owner/manager only, with a reason.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2, ReceiptText, Search } from 'lucide-react';
import { paymentsApi, type PaymentReceipt } from '@/api/collections';
import OfficeCheckBadge from '@/components/billing/OfficeCheckBadge';
import ReceiptPanel from '@/components/receipt/ReceiptPanel';
import { Dialog, DialogBody, DialogFooter, DialogHeader } from '@/components/ui/Dialog';
import { fromPayment } from '@/lib/receipt/receipt';
import { useLt } from '@/lib/lt';
import { useAuthStore } from '@/store/useAuthStore';
import { useOrganizationStore } from '@/store/useOrganizationStore';
import { onlineOrdersApi, type RefundedOrder } from '@/api/onlinePay';
import { showError, showSuccess, showWarning } from '@/utils/toast';

type Range = 'today' | 'yesterday' | '7d' | 'month' | 'custom';
const ist = (d: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(d);
const daysAgo = (n: number) => { const d = new Date(); d.setDate(d.getDate() - n); return ist(d); };
const money = (v: number | string) => `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const digits = (v: string) => v.replace(/\D/g, '');

function rangeDates(r: Range, from: string, to: string): [string, string] {
  const today = ist(new Date());
  if (r === 'today') return [today, today];
  if (r === 'yesterday') { const y = daysAgo(1); return [y, y]; }
  if (r === '7d') return [daysAgo(6), today];
  if (r === 'month') return [`${today.slice(0, 7)}-01`, today];
  return [from || today, to || from || today];
}

export default function ReceiptsTab() {
  const tr = useLt();
  const isOffice = useAuthStore((s) => s.role === 'admin');
  const onlinePay = useOrganizationStore((s) => Boolean(s.currentOrganization?.onlinePayEnabled));
  // Customers who paid online after the bill was already paid (e.g. cash the same day): refunded automatically.
  const [refunds, setRefunds] = useState<RefundedOrder[]>([]);
  useEffect(() => {
    if (!isOffice || !onlinePay) return;
    onlineOrdersApi.refunded().then(setRefunds).catch(() => setRefunds([]));
  }, [isOffice, onlinePay]);
  const [range, setRange] = useState<Range>('today');
  const [from, setFrom] = useState(ist(new Date()));
  const [to, setTo] = useState(ist(new Date()));
  const [q, setQ] = useState('');
  const [method, setMethod] = useState('');
  const [who, setWho] = useState('');
  const [showCancelled, setShowCancelled] = useState(false);
  const [rows, setRows] = useState<PaymentReceipt[] | null>(null);
  const [open, setOpen] = useState<PaymentReceipt | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const [a, b] = rangeDates(range, from, to);
  const load = useCallback(async () => {
    setRows(null);
    try {
      const r = await paymentsApi.between(a, b);
      setRows(r.rows);
      if (r.capped) showWarning(tr('Too many receipts in this period. Showing the newest {{n}}. Pick fewer days.', { n: r.rows.length }));
    } catch (e) {
      setRows([]);
      showError(tr((e as Error).message || 'Could not load receipts.'));
    }
  }, [a, b, tr]);
  useEffect(() => { void load(); }, [load]);

  const people = useMemo(() => [...new Set((rows ?? []).map((p) => p.collectedByName).filter(Boolean))].sort(), [rows]);
  const needle = q.trim().toLowerCase();
  const dq = digits(needle).replace(/^91(?=\d{10}$)/, '');
  const shown = useMemo(() => (rows ?? []).filter((p) => {
    if (!showCancelled && p.status === 'cancelled') return false;
    if (method && p.method !== method) return false;
    if (who && p.collectedByName !== who) return false;
    if (!needle) return true;
    return p.customerName.toLowerCase().includes(needle) || p.receiptNo.toLowerCase().includes(needle)
      || (p.customerStb ?? '').toLowerCase().includes(needle)
      || (dq.length >= 3 && digits(p.customerMobile ?? '').includes(dq));
  }), [rows, showCancelled, method, who, needle, dq]);
  const valid = shown.filter((p) => p.status !== 'cancelled');
  const total = valid.reduce((s, p) => s + Number(p.amount), 0);

  const shownReceipt = useMemo(() => (open ? fromPayment(open, { mobile: open.customerMobile, lang: open.customerLang, copy: true }) : null), [open]);

  const cancel = async () => {
    if (!open) return;
    if (reason.trim().length < 3) { showError(tr('Write why this payment is cancelled.')); return; }
    setBusy(true);
    try {
      await paymentsApi.cancel(open.id, reason.trim());
      showSuccess(tr('Payment cancelled. The bill is open again.'));
      setOpen(null); setCancelling(false); setReason('');
      await load();
    } catch (e) {
      showError(tr((e as Error).message || 'Could not cancel the payment.'));
    } finally { setBusy(false); }
  };

  const sel = 'h-9 rounded-lg border border-border bg-background px-2 text-sm';
  const ranges: [Range, string][] = [['today', tr('Today')], ['yesterday', tr('Yesterday')], ['7d', tr('Last 7 days')], ['month', tr('This month')], ['custom', tr('Pick dates')]];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label={tr('Period')}>
        {ranges.map(([k, label]) => (
          <button key={k} type="button" onClick={() => setRange(k)} aria-pressed={range === k}
            className={`h-8 px-3 rounded-full text-sm border ${range === k ? 'bg-blue-600 border-blue-600 text-white' : 'border-border text-gray-700 dark:text-gray-200'}`}>
            {label}
          </button>
        ))}
      </div>
      {range === 'custom' && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="inline-flex items-center gap-1.5">{tr('From')}<input type="date" className={sel} value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="inline-flex items-center gap-1.5">{tr('To')}<input type="date" className={sel} value={to} min={from} onChange={(e) => setTo(e.target.value)} /></label>
        </div>
      )}
      {refunds.length > 0 && (
        <details className="rounded-lg border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/40 p-3 text-sm text-amber-900 dark:text-amber-200">
          <summary className="cursor-pointer font-medium">
            {tr('{{n}} online payments refunded (bill was already paid)', { n: refunds.length })}
          </summary>
          <ul className="mt-2 space-y-1">
            {refunds.map((r) => (
              <li key={r.orderId} className="flex justify-between gap-2">
                <span className="min-w-0 truncate">{r.customerName}{r.paidAt ? ` · ${new Date(r.paidAt).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })}` : ''}</span>
                <span className="shrink-0">{money(r.amount)} · {r.status === 'refunded' ? tr('Refunded') : tr('Refund starting')}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none" />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Name, mobile, box or receipt no.')}
            aria-label={tr('Search receipts')} autoComplete="off" className="w-full h-9 rounded-lg border border-border bg-background pl-8 pr-2 text-sm" />
        </div>
        <select className={sel} value={method} onChange={(e) => setMethod(e.target.value)} aria-label={tr('Mode')}>
          <option value="">{tr('All modes')}</option><option value="cash">{tr('Cash')}</option><option value="upi">UPI</option>
          <option value="card">{tr('Card')}</option><option value="other">{tr('Other')}</option>
          {onlinePay && <option value="online">{tr('Online')}</option>}
        </select>
        {isOffice && people.length > 1 && (
          <select className={sel} value={who} onChange={(e) => setWho(e.target.value)} aria-label={tr('Collected by')}>
            <option value="">{tr('Everyone')}</option>{people.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        )}
        <label className="inline-flex items-center gap-1.5 text-sm px-1">
          <input type="checkbox" className="w-4 h-4" checked={showCancelled} onChange={(e) => setShowCancelled(e.target.checked)} />{tr('Show cancelled')}
        </label>
      </div>

      <div className="flex items-baseline justify-between rounded-lg bg-muted/40 px-3 py-2 text-sm">
        <span>{tr('Receipts: {{n}}', { n: valid.length })}</span>
        <span className="font-bold">{tr('Total')} {money(total)}</span>
      </div>

      {rows === null ? (
        <p className="py-8 text-center text-muted-foreground"><Loader2 className="w-5 h-5 inline animate-spin" /></p>
      ) : shown.length === 0 ? (
        <p className="py-8 text-center text-muted-foreground">{tr('No receipts in this period.')}</p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card">
          {shown.map((p) => {
            const cancelled = p.status === 'cancelled';
            const at = new Date(p.offlineCollectedAt || p.collectedAt);
            return (
              <li key={p.id}>
                <button type="button" onClick={() => { setOpen(p); setCancelling(false); setReason(''); }}
                  className="w-full text-left px-3 py-2.5 flex items-start gap-3 hover:bg-muted/40">
                  <ReceiptText className="w-4 h-4 mt-0.5 shrink-0 text-blue-600" />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium truncate">{p.customerName}</span>
                    <span className="block text-xs text-muted-foreground">
                      {p.receiptNo} · {at.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })} {at.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}
                      {' · '}{p.method === 'cash' ? tr('Cash') : p.method === 'online' ? tr('Online') : p.method.toUpperCase()}
                      {' · '}{p.collectedByName || tr('Customer paid')}
                    </span>
                    {cancelled && <span className="block text-xs text-red-600">{tr('Cancelled')}: {p.cancelReason}</span>}
                    <OfficeCheckBadge value={p.officeCheck} cancelled={cancelled} />
                  </span>
                  <span className={`shrink-0 font-bold ${cancelled ? 'line-through text-muted-foreground' : ''}`}>{money(p.amount)}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {open && shownReceipt && (
        <Dialog open onClose={() => !busy && setOpen(null)}>
          <DialogHeader title={`${tr('Receipt')} ${open.receiptNo}`} onClose={() => !busy && setOpen(null)} />
          <DialogBody>
            <div className="p-4 sm:p-5 space-y-3">
              <ReceiptPanel receipt={shownReceipt} />
              {isOffice && open.status !== 'cancelled' && cancelling && (
                <div className="rounded-lg border border-red-200 dark:border-red-900 p-3 space-y-2">
                  <label className="block text-sm font-medium" htmlFor="cancel-reason">{tr('Write why this payment is cancelled.')}</label>
                  <input id="cancel-reason" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
                    className="w-full h-10 rounded-lg border border-border bg-background px-3 text-sm" />
                </div>
              )}
            </div>
          </DialogBody>
          {isOffice && open.status !== 'cancelled' && open.method !== 'online' && (
            <DialogFooter>
              {!cancelling ? (
                <button type="button" onClick={() => setCancelling(true)} className="text-sm font-medium text-red-600 hover:underline">{tr('Cancel payment')}</button>
              ) : (
                <div className="flex gap-2 w-full justify-end">
                  <button type="button" disabled={busy} onClick={() => setCancelling(false)} className="h-10 px-4 rounded-lg border border-border text-sm">{tr('Keep it')}</button>
                  <button type="button" disabled={busy} onClick={() => void cancel()}
                    className="h-10 px-4 rounded-lg bg-red-600 hover:bg-red-700 text-white text-sm font-semibold disabled:opacity-50">
                    {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : tr('Cancel payment')}
                  </button>
                </div>
              )}
            </DialogFooter>
          )}
        </Dialog>
      )}
    </div>
  );
}
