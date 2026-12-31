// Collection list: customers with money due, by area, earliest due date first. Tap to collect.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { CloudOff, Search, Wallet } from 'lucide-react';
import { customersApi } from '@/api/api';
import CollectPaymentDialog from '@/components/CollectPaymentDialog';
import StartDutySheet from '@/components/duty/StartDutySheet';
import { useDutyStore } from '@/store/useDutyStore';
import ServiceStatusBadge from '@/components/ServiceStatusBadge';
import { formatDateIN } from '@/lib/subscription';
import { showError } from '@/utils/toast';
import type { Customer } from '@/models/types';
import { tr } from '@/lib/lt';
import { useAuthStore } from '@/store/useAuthStore';
import { cacheCustomers, cachedCustomers, isNetworkError, onQueueChange } from '@/lib/offline/payments';

const CollectRoute = () => {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [area, setArea] = useState('');
  const [category, setCategory] = useState<'' | 'cable' | 'internet'>('');
  const [q, setQ] = useState('');
  const [collecting, setCollecting] = useState<Customer | null>(null);
  // Off duty and the operator requires duty: ask to start it here, then open this customer.
  const [needDutyFor, setNeedDutyFor] = useState<Customer | null>(null);
  const username = useAuthStore((s) => s.username);
  const isField = useAuthStore((s) => s.role === 'employee');
  const duty = useDutyStore((s) => s.status);
  const reloadDuty = useDutyStore((s) => s.load);

  const startCollect = (c: Customer) => {
    // Unknown duty state (no internet yet): open the payment; the server checks duty when it is sent.
    if (isField && duty?.required && !duty.onDuty) setNeedDutyFor(c);
    else setCollecting(c);
  };
  // Set when the list comes from the phone (no internet): when it was last loaded.
  const [offlineSince, setOfflineSince] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await customersApi.getAll();
      setCustomers(list);
      setOfflineSince(null);
      if (username) void cacheCustomers(username, list);
    } catch (err) {
      const saved = username && isNetworkError(err) ? await cachedCustomers(username) : null;
      if (saved) {
        setCustomers(saved.customers);
        setOfflineSince(saved.savedAt);
      } else {
        showError(err instanceof Error ? err.message : tr('Could not load customers'));
      }
    } finally {
      setLoading(false);
    }
  }, [username]);

  useEffect(() => {
    load();
  }, [load]);

  // An offline payment changes the saved list (balance): show it straight away.
  useEffect(() => onQueueChange(() => { if (offlineSince) void load(); }), [load, offlineSince]);

  const due = useMemo(
    () =>
      customers
        .filter((c) => c.status === 'Active' && (c.paymentStatus !== 'paid' || (c.packsDue ?? 0) > 0 || (c.olderDue ?? 0) > 0))
        .sort((a, b) => (a.dueDate ?? '9999').localeCompare(b.dueDate ?? '9999')),
    [customers],
  );
  const areas = useMemo(() => [...new Set(due.map((c) => c.area).filter(Boolean))].sort() as string[], [due]);
  const needle = q.trim().toLowerCase();
  const digits = needle.replace(/\D/g, '').replace(/^91(?=\d{10}$)/, '');
  const matches = (c: Customer) => {
    if (!needle) return true;
    const ids = [c.boxNumber, c.stbNumber, c.canCafId].map((v) => (v ?? '').toLowerCase());
    return c.name.toLowerCase().includes(needle)
      || ids.some((v) => v && v.includes(needle))
      || (digits.length >= 3 && (c.mobile ?? '').replace(/\D/g, '').includes(digits));
  };
  // Searching looks through every active customer, so one who already paid is found too (marked Paid).
  const pool = needle ? customers.filter((c) => c.status === 'Active').sort((a, b) =>
    Number(a.paymentStatus === 'paid') - Number(b.paymentStatus === 'paid') || (a.dueDate ?? '9999').localeCompare(b.dueDate ?? '9999')) : due;
  const shown = pool.filter((c) => (!area || c.area === area) && (!category || c.category === category) && matches(c));
  const totalDue = shown.reduce((s, c) => s + (c.paymentStatus === 'paid' ? 0 : (c.balanceAmount ?? 0)) + (c.olderDue ?? 0), 0);

  return (
    <div className="space-y-4 max-w-2xl mx-auto">
      <div className="flex items-end justify-between gap-2">
        <div>
          <h1 className="text-lg sm:text-xl font-bold flex items-center gap-2"><Wallet className="w-5 h-5" /> {tr('Collect')}</h1>
          <p className="text-sm text-muted-foreground">{tr('{{n}} customers · ₹{{amount}} due', { n: shown.length, amount: totalDue.toLocaleString('en-IN') })}</p>
        </div>
      </div>

      {offlineSince && (
        <p role="status" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/40 dark:border-amber-900 p-3 text-sm text-amber-900 dark:text-amber-200">
          <CloudOff className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{tr('No internet. Showing the list saved on {{when}}. You can still collect; payments are sent when the signal is back.', {
            when: new Date(offlineSince).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }),
          })}</span>
        </p>
      )}

      <div className="grid grid-cols-2 gap-2">
        <select value={area} onChange={(e) => setArea(e.target.value)} className="h-10 rounded-lg border border-border bg-background px-2 text-sm">
          <option value="">{tr('All areas')}</option>
          {areas.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <select value={category} onChange={(e) => setCategory(e.target.value as typeof category)} className="h-10 rounded-lg border border-border bg-background px-2 text-sm">
          <option value="">{tr('Cable + Internet')}</option>
          <option value="cable">{tr('Cable')}</option>
          <option value="internet">{tr('Internet')}</option>
        </select>
        <label className="col-span-2 relative">
          <Search className="w-4 h-4 absolute left-3 top-3 text-muted-foreground" />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Name, mobile or box number')}
            aria-label={tr('Search customers')} enterKeyHint="search" autoComplete="off"
            className="w-full h-10 rounded-lg border border-border bg-background pl-9 pr-3 text-sm" />
        </label>
      </div>

      {loading ? (
        <p className="py-10 text-center text-muted-foreground">{tr('Loading…')}</p>
      ) : shown.length === 0 ? (
        <p className="py-10 text-center text-muted-foreground">{needle ? tr('No customer found.') : tr('Nothing due here.')}</p>
      ) : (
        <ul className="space-y-2">
          {shown.map((c) => (
            <li key={c.id} className="rounded-xl border border-border p-3 flex items-center justify-between gap-3">
              <div className="min-w-0 text-sm">
                <p className="font-semibold truncate flex items-center gap-2">{c.name} <ServiceStatusBadge status={c.serviceStatus} /></p>
                <p className="text-xs text-muted-foreground truncate">
                  {c.area ?? tr('No area')} · {c.connectionType}{c.boxNumber ? ` · ${tr('Box')} ${c.boxNumber}` : ''}{needle && c.mobile ? ` · ${c.mobile}` : ''}
                </p>
                {(c.olderDue ?? 0) > 0 && (
                  <p className="text-xs font-medium text-amber-700 dark:text-amber-400">
                    {tr('+ ₹{{amount}} from earlier months', { amount: (c.olderDue ?? 0).toLocaleString('en-IN') })}
                  </p>
                )}
                {c.dueDate && (
                  <p className="text-xs text-muted-foreground">
                    {c.category === 'internet' ? tr('Expires') : tr('Cut-off')} {formatDateIN(c.dueDate)}
                  </p>
                )}
              </div>
              {c.paymentStatus === 'paid' && !(c.packsDue ?? 0) && !(c.olderDue ?? 0) ? (
                c.category !== 'internet' ? (
                  // Tappable: a paid cable customer can still bring old dues from before LCO Desk.
                  <button type="button" onClick={() => startCollect(c)} title={tr('Add old due')}
                    className="shrink-0 px-3 py-1.5 rounded-lg bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200 text-sm font-semibold">
                    {tr('Paid')}
                  </button>
                ) : (
                  <span className="shrink-0 px-3 py-1.5 rounded-lg bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200 text-sm font-semibold">
                    {tr('Paid')}
                  </span>
                )
              ) : (
                <button type="button" onClick={() => startCollect(c)}
                  className="shrink-0 px-3 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold">
                  {(c.olderDue ?? 0) > 0
                    ? `₹${((c.paymentStatus === 'paid' ? 0 : (c.balanceAmount ?? 0)) + (c.olderDue ?? 0)).toLocaleString('en-IN')}`
                    : c.paymentStatus === 'paid' ? tr('Packs')
                    : (c.balanceAmount ?? 0) > 0 ? `₹${(c.balanceAmount ?? 0).toLocaleString('en-IN')}` : tr('Mark paid')}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {collecting && (
        <CollectPaymentDialog customer={collecting} onClose={() => setCollecting(null)} onCollected={load}
          onNeedDuty={isField ? () => {
            // Duty ended elsewhere (other phone, owner): refresh and ask here instead of failing.
            const c = collecting;
            setCollecting(null);
            void reloadDuty().catch(() => undefined);
            setNeedDutyFor(c);
          } : undefined} />
      )}

      {needDutyFor && (
        <StartDutySheet customerName={needDutyFor.name} onClose={() => setNeedDutyFor(null)}
          onStarted={() => { setCollecting(needDutyFor); setNeedDutyFor(null); }} />
      )}
    </div>
  );
};

export default CollectRoute;
