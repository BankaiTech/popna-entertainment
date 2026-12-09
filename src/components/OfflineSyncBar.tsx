// Payments collected with no internet: sends them when the signal is back, and shows what is waiting.
// A payment the server refused (e.g. the office already took it) stays here with the reason until sorted out.
import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CloudOff, Loader2, RefreshCw, Trash2 } from 'lucide-react';
import { useLt } from '@/lib/lt';
import { useAuthStore } from '@/store/useAuthStore';
import {
  onQueueChange, queuedPayments, removeQueued, retryQueued, syncQueue, type QueuedPayment,
} from '@/lib/offline/payments';
import { showSuccess } from '@/utils/toast';
import { Sheet, SheetButton } from '@/components/complaints/Sheet';

const money = (n: number) => `₹${n.toLocaleString('en-IN')}`;

export default function OfflineSyncBar() {
  const tr = useLt();
  const username = useAuthStore((s) => s.username);
  const [items, setItems] = useState<QueuedPayment[]>([]);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setItems((await queuedPayments()).filter((q) => q.owner === username));
  }, [username]);

  const sync = useCallback(async (quiet = true) => {
    if (!username || (typeof navigator !== 'undefined' && navigator.onLine === false)) return;
    setBusy(true);
    try {
      const r = await syncQueue(username);
      if (r.saved.length) {
        showSuccess(tr('{{n}} offline payments saved: {{receipts}}', {
          n: r.saved.length, receipts: r.saved.map((p) => p.receiptNo).join(', '),
        }));
      } else if (!quiet && r.waiting) {
        showSuccess(tr('Still no internet. Will try again.'));
      }
    } finally {
      setBusy(false);
      void refresh();
    }
  }, [username, refresh, tr]);

  useEffect(() => {
    void refresh();
    void sync();
    const onOnline = () => void sync();
    const onVisible = () => { if (document.visibilityState === 'visible') void sync(); };
    window.addEventListener('online', onOnline);
    document.addEventListener('visibilitychange', onVisible);
    const off = onQueueChange(() => void refresh());
    return () => {
      window.removeEventListener('online', onOnline);
      document.removeEventListener('visibilitychange', onVisible);
      off();
    };
  }, [refresh, sync]);

  // While something waits, try every minute (some phones never fire "online").
  const waiting = items.filter((i) => i.state === 'waiting');
  const failed = items.filter((i) => i.state === 'failed');
  useEffect(() => {
    if (!waiting.length) return undefined;
    const t = window.setInterval(() => void sync(), 60_000);
    return () => window.clearInterval(t);
  }, [waiting.length, sync]);

  if (!items.length) return null;

  const total = waiting.reduce((s, i) => s + i.amount, 0);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}
        className={`w-full mb-3 flex items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-sm ${failed.length
          ? 'border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/50 dark:text-red-200'
          : 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200'}`}>
        {failed.length ? <AlertTriangle className="w-4 h-4 shrink-0" /> : <CloudOff className="w-4 h-4 shrink-0" />}
        <span className="flex-1 min-w-0">
          {waiting.length > 0 && tr('{{n}} payments ({{amount}}) waiting for internet', { n: waiting.length, amount: money(total) })}
          {waiting.length > 0 && failed.length > 0 && ' · '}
          {failed.length > 0 && tr('{{n}} could not be saved. Tap to see why.', { n: failed.length })}
        </span>
        {busy ? <Loader2 className="w-4 h-4 animate-spin shrink-0" /> : <RefreshCw className="w-4 h-4 shrink-0" />}
      </button>

      {open && (
        <Sheet title={tr('Payments saved on this phone')} onClose={() => setOpen(false)}
          subtitle={tr('They are sent automatically when there is internet. Keep the app installed until they are sent.')}
          footer={<>
            <SheetButton kind="secondary" onClick={() => setOpen(false)}>{tr('Close')}</SheetButton>
            <SheetButton onClick={() => void sync(false)} disabled={busy || !waiting.length}>
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}{tr('Send now')}
            </SheetButton>
          </>}>
          <ul className="space-y-2">
            {items.map((i) => (
              <li key={i.clientRef} className={`rounded-xl border p-3 text-sm ${i.state === 'failed'
                ? 'border-red-200 dark:border-red-900' : 'border-gray-200 dark:border-gray-700'}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold break-words">{i.customerName}</p>
                    <p className="text-xs text-gray-500">
                      {new Date(i.offlineCollectedAt).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}
                      {' · '}{i.method === 'cash' ? tr('Cash') : tr('UPI')}
                    </p>
                  </div>
                  <p className="font-bold shrink-0">{money(i.amount)}</p>
                </div>
                {i.state === 'failed' ? (
                  <div className="mt-2 space-y-2">
                    <p className="text-xs text-red-700 dark:text-red-300">{tr(i.error || 'Could not save the payment.')}</p>
                    <p className="text-xs text-gray-500">{tr('Tell the office. When the bill is fixed, tap Try again. You still hold this cash.')}</p>
                    {confirmRemove === i.clientRef ? (
                      <div className="flex gap-2">
                        <SheetButton kind="secondary" onClick={() => setConfirmRemove(null)}>{tr('Keep')}</SheetButton>
                        <SheetButton kind="danger" onClick={() => { void removeQueued(i.clientRef); setConfirmRemove(null); }}>
                          <Trash2 className="w-4 h-4" />{tr('Remove, the office entered it')}
                        </SheetButton>
                      </div>
                    ) : (
                      <div className="flex gap-2">
                        <SheetButton kind="secondary" onClick={() => setConfirmRemove(i.clientRef)}>{tr('Remove')}</SheetButton>
                        <SheetButton onClick={() => { void retryQueued(i.clientRef).then(() => sync(false)); }}>{tr('Try again')}</SheetButton>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">{tr('Waiting for internet')}</p>
                )}
              </li>
            ))}
          </ul>
        </Sheet>
      )}
    </>
  );
}
