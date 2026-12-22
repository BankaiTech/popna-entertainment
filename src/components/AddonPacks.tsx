// Broadband customer: OTT / IPTV add-on packs next to the main plan (Sun NXT 3 months, IPTV monthly...).
// Each pack has its own end date and is renewed on its own; the customer / agent can pay several together.
// Owner / manager only. Server: customers/views.py addons actions.
import { useCallback, useEffect, useState } from 'react';
import { Plus, Trash2, Tv } from 'lucide-react';
import Button from '@/components/ui/Button';
import { packsApi, type CustomerAddon } from '@/api/packs';
import { plansApi } from '@/api/api';
import type { Plan } from '@/models/types';
import { useLt } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';

const input = 'h-9 rounded-lg border border-border bg-background px-2 text-sm';
const rupees = (v: string | number) => `₹${Number(v || 0).toLocaleString('en-IN')}`;

export default function AddonPacks({ customerId }: { customerId: number }) {
  const tr = useLt();
  const [addons, setAddons] = useState<CustomerAddon[] | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [plan, setPlan] = useState('');
  const [ends, setEnds] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [a, p] = await Promise.all([packsApi.addons(customerId), plansApi.getAll()]);
      setAddons(a);
      setPlans(p.filter((x) => x.isAddon && x.isActive !== false));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not load packs'));
    }
  }, [customerId, tr]);
  useEffect(() => { load(); }, [load]);

  const run = async (fn: () => Promise<CustomerAddon[]>, done: string) => {
    setBusy(true);
    try {
      setAddons(await fn());
      showSuccess(done);
      return true;
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not save'));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const add = async () => {
    if (!plan) return;
    if (await run(() => packsApi.addAddon(customerId, Number(plan), ends || null), tr('Pack added'))) {
      setPlan('');
      setEnds('');
    }
  };

  const remove = (a: CustomerAddon) => {
    if (!window.confirm(tr('Stop {{name}} for this customer? Past receipts stay.', { name: a.name }))) return;
    run(() => packsApi.removeAddon(customerId, a.id), tr('Pack removed'));
  };

  const have = new Set((addons ?? []).map((a) => a.plan));
  const free = plans.filter((p) => !have.has(p.id));

  return (
    <div className="rounded-lg border border-border p-3 text-sm space-y-3">
      <p className="inline-flex items-center gap-2 font-medium">
        <Tv className="w-4 h-4 text-muted-foreground" aria-hidden="true" />{tr('OTT / IPTV packs')}
      </p>
      {addons === null ? (
        <p className="text-xs text-muted-foreground">{tr('Loading...')}</p>
      ) : addons.length === 0 ? (
        <p className="text-xs text-muted-foreground">{tr('No add-on packs on this connection.')}</p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {addons.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
              <div className="min-w-0 flex-1 basis-32">
                <p className="font-medium truncate">{a.name}</p>
                <p className="text-xs text-muted-foreground">{rupees(a.price)} · {tr('{{n}} days', { n: a.validityDays })}</p>
              </div>
              <label className="flex items-center gap-1 text-xs text-muted-foreground">
                {tr('Ends on')}
                <input type="date" className={input} value={a.validUntil ?? ''} disabled={busy}
                  onChange={(e) => run(() => packsApi.setAddonDate(customerId, a.id, e.target.value || null), tr('End date saved'))} />
              </label>
              <button type="button" onClick={() => remove(a)} disabled={busy} aria-label={tr('Remove')}
                className="p-1.5 rounded hover:bg-muted text-red-500"><Trash2 className="w-4 h-4" /></button>
            </li>
          ))}
        </ul>
      )}
      {plans.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          {tr('To add packs, first make them under Settings → Plans: pick a broadband provider and tick "Add-on pack (OTT / IPTV)".')}
        </p>
      ) : free.length > 0 && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex-1 basis-40">
            <span className="block text-xs text-muted-foreground mb-1">{tr('Add a pack')}</span>
            <select className={`${input} w-full`} value={plan} onChange={(e) => setPlan(e.target.value)}>
              <option value="">{tr('Choose…')}</option>
              {free.map((p) => (
                <option key={p.id} value={p.id}>{p.planName} · {rupees(p.priceWithGst ?? p.price)}</option>
              ))}
            </select>
          </label>
          <label>
            <span className="block text-xs text-muted-foreground mb-1">{tr('Ends on (if already running)')}</span>
            <input type="date" className={input} value={ends} onChange={(e) => setEnds(e.target.value)} />
          </label>
          <Button type="button" size="sm" onClick={add} disabled={!plan || busy}>
            <Plus className="w-4 h-4 mr-1" />{tr('Add')}
          </Button>
        </div>
      )}
    </div>
  );
}
