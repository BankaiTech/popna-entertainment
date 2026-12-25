// Every serial-numbered piece: where it is now (in stock, with staff, at a customer, faulty...), with filters.
// "To collect" = given free / on rent to customers who are no longer active.
import { useCallback, useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { UNIT_STATUS_LABEL, stockApi, type StockUnit } from '@/api/stock';
import { useAuthStore } from '@/store/useAuthStore';
import { tr } from '@/lib/lt';
import DeviceDialog, { STATUS_TONE } from './DeviceDialog';

type Filter = 'all' | 'in_stock' | 'with_staff' | 'mine' | 'issued' | 'to_collect' | 'faulty' | 'sold';

export default function DevicesPanel() {
  const office = useAuthStore((s) => s.role) === 'admin';
  const [filter, setFilter] = useState<Filter>(office ? 'all' : 'mine');
  const [q, setQ] = useState('');
  const [rows, setRows] = useState<StockUnit[]>([]);
  const [open, setOpen] = useState<StockUnit | null>(null);

  const load = useCallback(() => {
    const params: Record<string, unknown> = {};
    if (filter === 'to_collect') params.to_collect = 1;
    else if (filter === 'mine') params.mine = 1;
    else if (filter !== 'all') params.status = filter;
    if (q.trim()) params.search = q.trim();
    stockApi.units(params).then(setRows).catch(() => setRows([]));
  }, [filter, q]);
  useEffect(() => { const id = window.setTimeout(load, 250); return () => window.clearTimeout(id); }, [load]);

  const filters: [Filter, string][] = [
    ...(office ? [['all', tr('All')] as [Filter, string]] : []),
    ['mine', tr('With me')], ['in_stock', tr('In stock')], ['with_staff', tr('With staff')],
    ['issued', tr('With customers')], ['to_collect', tr('To collect')], ['faulty', tr('Faulty')], ['sold', tr('Sold')],
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {filters.map(([k, label]) => (
          <button key={k} type="button" onClick={() => setFilter(k)}
            className={`h-8 px-3 rounded-full text-xs font-medium border ${filter === k ? 'bg-primary text-primary-foreground border-primary' : 'border-border'}`}>
            {label}
          </button>
        ))}
      </div>
      <label className="relative block">
        <Search className="w-4 h-4 absolute left-3 top-3 text-muted-foreground" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Serial, MAC or customer')}
          className="w-full h-10 rounded-lg border border-border bg-background pl-9 pr-3 text-sm" />
      </label>
      {filter === 'to_collect' && rows.length > 0 && (
        <p className="text-sm rounded-lg bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200 p-3">
          {tr('These customers are inactive but still have your device. Collect them back.')}
        </p>
      )}
      <ul className="divide-y divide-border rounded-xl border border-border">
        {rows.map((u) => (
          <li key={u.id}>
            <button type="button" onClick={() => setOpen(u)} className="w-full text-left p-3 hover:bg-muted/30 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="font-mono text-sm">{u.serial}{u.mac ? <span className="text-muted-foreground"> · {u.mac}</span> : null}</p>
                <p className="text-xs text-muted-foreground truncate">{[u.itemName, u.customerName, u.heldByName].filter(Boolean).join(' · ')}</p>
              </div>
              <span className={`shrink-0 px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_TONE[u.status]}`}>{tr(UNIT_STATUS_LABEL[u.status])}</span>
            </button>
          </li>
        ))}
        {rows.length === 0 && <li className="p-6 text-center text-sm text-muted-foreground">{tr('No devices here.')}</li>}
      </ul>
      {open && <DeviceDialog unit={open} onClose={() => { setOpen(null); load(); }} />}
    </div>
  );
}
