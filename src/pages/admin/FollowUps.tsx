// Who to chase today (owner / manager): broadband packs ending in 7 days or already ended (main plan and each
// OTT / IPTV pack), and cable customers with 2+ months unpaid. Call or WhatsApp straight from the list; the
// WhatsApp text has the customer's own pay link. Server: billing/followups.py.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { MessageCircle, Phone, PhoneCall } from 'lucide-react';
import { packsApi, type FollowUpList, type FollowUpRow } from '@/api/packs';
import { formatDateIN } from '@/lib/subscription';
import { ensureLanguage, translatorFor } from '@/lib/receipt/receipt';
import { useOrganizationStore } from '@/store/useOrganizationStore';
import { showError } from '@/utils/toast';
import { useLt } from '@/lib/lt';

const TABS: FollowUpList[] = ['expiring', 'expired', 'unpaid'];
const rupees = (v: string | number) => `₹${Number(v || 0).toLocaleString('en-IN')}`;

export default function FollowUps() {
  const tr = useLt();
  const org = useOrganizationStore((s) => s.currentOrganization);
  const [tab, setTab] = useState<FollowUpList>('expiring');
  const [data, setData] = useState<Partial<Record<FollowUpList, { count: number; total: string; results: FollowUpRow[] }>>>({});
  const [loading, setLoading] = useState(true);
  const [area, setArea] = useState('');
  const msgLang = org?.appLanguage || 'ta';

  const load = useCallback(async (which: FollowUpList) => {
    setLoading(true);
    try {
      const r = await packsApi.followUps(which);
      setData((d) => ({ ...d, [which]: r }));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not load the list'));
    } finally {
      setLoading(false);
    }
  }, [tr]);
  useEffect(() => { load(tab); }, [tab, load]);
  useEffect(() => { ensureLanguage(msgLang); }, [msgLang]);

  const rows = data[tab]?.results ?? [];
  const areas = useMemo(() => [...new Set(rows.map((r) => r.area).filter(Boolean))], [rows]);
  const shown = rows.filter((r) => !area || r.area === area);
  const shownTotal = shown.reduce((s, r) => s + Number(r.total || 0), 0);

  // WhatsApp text in the operator's app language (most customers read it), with the pay link when online pay is on.
  const whatsapp = (r: FollowUpRow) => {
    const t = translatorFor(msgLang);
    const operator = org?.name ?? '';
    let text: string;
    if (tab === 'unpaid') {
      text = t('Hello {{name}}, your cable bill of {{amount}} for {{months}} months is pending. Please pay soon to avoid disconnection.',
        { name: r.name, amount: rupees(r.total), months: r.months ?? r.items.length });
    } else {
      const packs = r.items.map((i) => `${i.name} (${formatDateIN(i.validUntil!)})`).join(', ');
      text = tab === 'expired'
        ? t('Hello {{name}}, your {{packs}} has ended. Renew for {{amount}}.', { name: r.name, packs, amount: rupees(r.total) })
        : t('Hello {{name}}, your {{packs}} is ending soon. Renew for {{amount}}.', { name: r.name, packs, amount: rupees(r.total) });
    }
    if (r.payLink) text += `\n${t('Pay online: {{link}}', { link: r.payLink })}`;
    text += `\n- ${operator}`;
    const digits = r.mobile.replace(/\D/g, '').slice(-10);
    return `https://wa.me/91${digits}?text=${encodeURIComponent(text)}`;
  };

  const label: Record<FollowUpList, string> = {
    expiring: tr('Ending in 7 days'),
    expired: tr('Ended'),
    unpaid: tr('Cable: 2+ months unpaid'),
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg sm:text-xl font-bold flex items-center gap-2"><PhoneCall className="w-5 h-5" /> {tr('Follow-ups')}</h1>
        <p className="text-sm text-muted-foreground">
          {tr('Broadband plans and OTT / IPTV packs ending or ended, and cable customers not paid for 2 months or more. Call or send WhatsApp with their pay link.')}
        </p>
      </div>

      <div className="flex flex-wrap gap-2 items-center">
        {TABS.map((t) => (
          <button key={t} type="button" onClick={() => { setTab(t); setArea(''); }}
            className={`px-3 py-1.5 rounded-full text-sm border ${tab === t ? 'bg-blue-600 text-white border-blue-600' : 'border-border'}`}>
            {label[t]}{data[t] ? ` (${data[t]!.count})` : ''}
          </button>
        ))}
        {areas.length > 0 && (
          <select value={area} onChange={(e) => setArea(e.target.value)} aria-label={tr('Area')}
            className="h-9 rounded-lg border border-border bg-background px-2 text-sm">
            <option value="">{tr('All areas')}</option>
            {areas.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        )}
      </div>

      {!loading && shown.length > 0 && (
        <p className="text-sm">
          {shown.length === 1 ? tr('1 customer') : tr('{{n}} customers', { n: shown.length })} · <b>{rupees(shownTotal)}</b>
        </p>
      )}

      {loading && !data[tab] ? (
        <p className="py-10 text-center text-muted-foreground">{tr('Loading…')}</p>
      ) : shown.length === 0 ? (
        <p className="py-10 text-center text-muted-foreground">{tr('Nobody to follow up. 🎉')}</p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border">
          {shown.map((r) => (
            <li key={r.id} className="p-3 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1 basis-48 text-sm">
                <p className="font-semibold truncate">{r.name}</p>
                <p className="text-xs text-muted-foreground">
                  {r.mobile}{r.area ? ` · ${r.area}` : ''}{r.box ? ` · ${r.box}` : ''}
                </p>
                <ul className="mt-1 space-y-0.5">
                  {r.items.map((i, n) => (
                    <li key={n} className={`text-xs ${tab === 'expiring' ? 'text-amber-700 dark:text-amber-400' : 'text-red-600 dark:text-red-400'}`}>
                      {i.name}
                      {i.validUntil ? ` · ${tab === 'expired' ? tr('Ended') : tr('Ends')} ${formatDateIN(i.validUntil)}` : ''}
                      {i.period ? ` · ${new Date(`${i.period}T00:00:00`).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })}` : ''}
                      {i.amount ? ` · ${rupees(i.amount)}` : ''}
                    </li>
                  ))}
                </ul>
                <p className="text-sm font-bold mt-1">{rupees(r.total)}</p>
              </div>
              <div className="flex gap-2 shrink-0">
                <a href={`tel:${r.mobile}`} className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-border text-sm">
                  <Phone className="w-4 h-4" /> {tr('Call')}
                </a>
                <a href={whatsapp(r)} target="_blank" rel="noreferrer"
                  className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-green-300 text-green-700 dark:border-green-800 dark:text-green-400 text-sm">
                  <MessageCircle className="w-4 h-4" /> {tr('WhatsApp')}
                </a>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
