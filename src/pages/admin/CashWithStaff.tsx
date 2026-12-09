// Owner / manager: cash each staff member is holding, and "Received" when they hand it over.
// Cash with a person = cash they collected + cash handed to them - cash they handed over. UPI is not counted.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Banknote, History, Loader2, RefreshCw, Undo2 } from 'lucide-react';
import { useLt } from '@/lib/lt';
import { useAuthStore } from '@/store/useAuthStore';
import { cashApi, type CashHandover, type CashRow } from '@/api/cash';
import { showError, showSuccess } from '@/utils/toast';
import { Sheet, SheetButton } from '@/components/complaints/Sheet';
import i18n from '@/i18n';

const rs = (v: string | number) => `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const when = (iso: string) => new Date(iso).toLocaleString(`${(i18n.language || 'en').slice(0, 2)}-IN`,
  { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
const fieldCls = 'w-full rounded-xl border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-3 py-2.5 text-sm';

export default function CashWithStaff() {
  const tr = useLt();
  const [rows, setRows] = useState<CashRow[] | null>(null);
  const [total, setTotal] = useState('0');
  const [history, setHistory] = useState<CashHandover[]>([]);
  const [receiving, setReceiving] = useState<CashRow | null>(null);
  const [cancelling, setCancelling] = useState<CashHandover | null>(null);
  // Only the owner can cancel (the server checks); managers get a clear message if they try.
  const isOffice = useAuthStore((s) => s.role === 'admin');

  const load = useCallback(async () => {
    try {
      const [s, h] = await Promise.all([cashApi.summary(), cashApi.history()]);
      setRows(s.rows);
      setTotal(s.totalInHand ?? '0');
      setHistory(h);
    } catch (e) {
      setRows((r) => r ?? []);
      showError(tr((e as Error).message));
    }
  }, [tr]);
  useEffect(() => { void load(); }, [load]);

  const roleLabel = (r: string) => ({ manager: tr('Manager'), agent: tr('Collection agent'), technician: tr('Technician') } as Record<string, string>)[r] ?? r;

  return (
    <div className="space-y-4 max-w-3xl">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white">{tr('Cash with staff')}</h1>
          <p className="text-sm text-gray-500">{tr('Cash your staff collected and have not handed over yet. UPI goes straight to your account, so it is not counted.')}</p>
        </div>
        <button type="button" onClick={() => void load()} aria-label={tr('Refresh')}
          className="p-2.5 rounded-xl border border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-300">
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      <div className="rounded-2xl bg-gradient-to-br from-emerald-600 to-teal-700 text-white p-5">
        <p className="text-sm text-white/85">{tr('Total cash with staff')}</p>
        <p className="text-3xl font-extrabold mt-1">{rs(total)}</p>
      </div>

      {rows === null ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <div key={i} className="h-20 rounded-xl bg-gray-200/70 dark:bg-gray-800 animate-pulse" />)}</div>
      ) : rows.length === 0 ? (
        <p className="py-10 text-center text-gray-500">{tr('No staff have collected cash yet.')}</p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {rows.map((r) => {
            const hold = Number(r.inHand);
            return (
              <li key={r.userId} className="rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 p-4 flex flex-col gap-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold text-gray-900 dark:text-white break-words">{r.name}{!r.isActive && <span className="text-xs text-gray-500"> · {tr('Inactive')}</span>}</p>
                    <p className="text-xs text-gray-500">{roleLabel(r.role)}</p>
                  </div>
                  <div className="text-right shrink-0">
                    <p className={`text-xl font-bold ${hold < 0 ? 'text-red-600' : hold > 0 ? 'text-gray-900 dark:text-white' : 'text-gray-500'}`}>{rs(hold)}</p>
                    <p className="text-[11px] text-gray-500">{tr('with them')}</p>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-2 text-xs">
                  <div><dt className="text-gray-500">{tr('Cash collected today')}</dt><dd className="font-medium">{rs(r.todayCollected)}</dd></div>
                  <div><dt className="text-gray-500">{tr('Last handed over')}</dt><dd className="font-medium">{r.lastHandoverAt ? when(r.lastHandoverAt) : '—'}</dd></div>
                </dl>
                {hold < 0 && (
                  <p className="text-xs text-red-700 dark:text-red-300">{tr('More was handed over than collected (a payment was cancelled later). Settle this with them.')}</p>
                )}
                <button type="button" disabled={hold <= 0} onClick={() => setReceiving(r)}
                  className="inline-flex items-center justify-center gap-2 min-h-[42px] rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
                  <Banknote className="w-4 h-4" />{tr('Received cash')}
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <section>
        <h2 className="text-sm font-semibold text-gray-700 dark:text-gray-200 inline-flex items-center gap-1.5 mb-2"><History className="w-4 h-4" />{tr('Handover history')}</h2>
        {history.length === 0 ? <p className="text-sm text-gray-500">{tr('Nothing yet.')}</p> : (
          <ul className="divide-y divide-gray-100 dark:divide-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900">
            {history.slice(0, 50).map((h) => (
              <li key={h.id} className="flex items-center gap-3 px-3 py-2.5 text-sm">
                <div className="min-w-0 flex-1">
                  <p className={`font-medium break-words ${h.status === 'cancelled' ? 'line-through text-gray-400' : ''}`}>
                    {tr('{{from}} gave {{to}}', { from: h.agentName, to: h.receivedByName })}
                  </p>
                  <p className="text-xs text-gray-500">{when(h.createdAt)}{h.note ? ` · ${h.note}` : ''}
                    {h.status === 'cancelled' && <span className="text-red-600"> · {tr('Cancelled')}: {h.cancelReason}</span>}</p>
                </div>
                <p className={`font-bold shrink-0 ${h.status === 'cancelled' ? 'line-through text-gray-400' : ''}`}>{rs(h.amount)}</p>
                {isOffice && h.status === 'valid' && (
                  <button type="button" onClick={() => setCancelling(h)} aria-label={tr('Cancel')}
                    className="p-2 rounded-lg text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-800"><Undo2 className="w-4 h-4" /></button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {receiving && <ReceiveSheet row={receiving} onClose={() => setReceiving(null)} onDone={() => { setReceiving(null); void load(); }} />}
      {cancelling && <CancelSheet h={cancelling} onClose={() => setCancelling(null)} onDone={() => { setCancelling(null); void load(); }} />}
    </div>
  );
}

function ReceiveSheet({ row, onClose, onDone }: { row: CashRow; onClose: () => void; onDone: () => void }) {
  const tr = useLt();
  const max = Number(row.inHand);
  const [amount, setAmount] = useState(String(max));
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const n = Number(amount || 0);
  const bad = !(n > 0) || n > max;
  const left = useMemo(() => Math.max(max - n, 0), [max, n]);

  const save = async () => {
    if (bad) return;
    setSaving(true);
    try {
      await cashApi.receive(row.userId, n, note.trim());
      showSuccess(tr('Saved: received {{amount}} from {{name}}', { amount: rs(n), name: row.name }));
      onDone();
    } catch (e) {
      showError(tr((e as Error).message));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Sheet title={tr('Received cash')} subtitle={tr('From {{name}} · holding {{amount}}', { name: row.name, amount: rs(max) })}
      onClose={onClose} dismissable={false}
      footer={<>
        <SheetButton kind="secondary" onClick={onClose}>{tr('Cancel')}</SheetButton>
        <SheetButton kind="success" onClick={save} disabled={saving || bad}>
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Banknote className="w-4 h-4" />}{tr('Save')}
        </SheetButton>
      </>}>
      <div className="space-y-3">
        <div>
          <label htmlFor="cash-amount" className="text-sm font-medium">{tr('Amount you received (₹)')}</label>
          <input id="cash-amount" type="number" inputMode="decimal" min={1} max={max} step="0.01" value={amount}
            onChange={(e) => setAmount(e.target.value)} className={`${fieldCls} mt-1 text-lg font-semibold`} />
          <p className={`text-xs mt-1 ${n > max ? 'text-red-600' : 'text-gray-500'}`}>
            {n > max ? tr('More than the cash with this person ({{amount}}).', { amount: rs(max) })
              : tr('{{amount}} stays with them.', { amount: rs(left) })}
          </p>
        </div>
        <div>
          <label htmlFor="cash-note" className="text-sm font-medium">{tr('Note (optional)')}</label>
          <input id="cash-note" value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} className={`${fieldCls} mt-1`} />
        </div>
        <p className="text-xs text-gray-500">{tr('Count the cash first. This is saved with your name and the time, and the staff member sees it.')}</p>
      </div>
    </Sheet>
  );
}

function CancelSheet({ h, onClose, onDone }: { h: CashHandover; onClose: () => void; onDone: () => void }) {
  const tr = useLt();
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      await cashApi.cancel(h.id, reason.trim());
      showSuccess(tr('Saved'));
      onDone();
    } catch (e) {
      showError(tr((e as Error).message));
    } finally {
      setSaving(false);
    }
  };
  return (
    <Sheet title={tr('Cancel this handover?')} subtitle={`${h.agentName} · ${rs(h.amount)} · ${when(h.createdAt)}`}
      onClose={onClose} dismissable={false}
      footer={<>
        <SheetButton kind="secondary" onClick={onClose}>{tr('Keep')}</SheetButton>
        <SheetButton kind="danger" onClick={save} disabled={saving || reason.trim().length < 3}>{tr('Cancel handover')}</SheetButton>
      </>}>
      <div className="space-y-2">
        <p className="text-sm text-gray-600 dark:text-gray-300">{tr('Use this only for a wrong entry. The cash goes back to their total.')}</p>
        <label htmlFor="cash-cancel" className="text-sm font-medium">{tr('Reason')}</label>
        <input id="cash-cancel" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} className={fieldCls} />
      </div>
    </Sheet>
  );
}
