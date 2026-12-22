// Platform admin (App health): what Meta did with our WhatsApp messages after accepting them — delivered,
// read, or not delivered and why (from the WhatsApp webhook, core/whatsapp_webhook.py).
import { useEffect, useState } from 'react';
import { whatsappDeliveriesApi, type WaDeliveries } from '@/api/appHealth';
import { useLt } from '@/lib/lt';

const KIND: Record<string, string> = {
  day_summary: 'Day summary (owner)', test: 'Test message', payment_receipt: 'Payment receipt', due_reminder: 'Renewal reminder',
};
const when = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });

export default function WhatsAppDeliveries({ days, reload }: { days: number; reload: number }) {
  const tr = useLt();
  const [d, setD] = useState<WaDeliveries | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    whatsappDeliveriesApi.get(days).then((r) => { if (live) { setD(r); setError(''); } })
      .catch((e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [days, reload]);

  if (error) return <p className="text-sm text-red-600">{tr(error)}</p>;
  if (!d) return null;
  const s = d.by_status;
  const tiles: [string, number, string][] = [
    [tr('WhatsApp sent'), d.total, ''],
    [tr('Delivered'), s.delivered + s.read, 'text-green-700 dark:text-green-400'],
    [tr('Read'), s.read, 'text-blue-700 dark:text-blue-400'],
    [tr('Not delivered'), s.failed, 'text-red-600 dark:text-red-400'],
    [tr('No report yet'), s.accepted + s.sent, 'text-amber-700 dark:text-amber-300'],
  ];

  return (
    <section className="rounded-xl border border-border bg-card p-4 space-y-3">
      <h3 className="font-semibold text-sm">{tr('WhatsApp messages')}</h3>
      {!d.webhook_ready && (
        <p className="text-sm rounded-lg bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200 p-3">
          {tr('The WhatsApp webhook is not set up, so Meta cannot tell us if messages were delivered. Add WHATSAPP_APP_SECRET and WHATSAPP_WEBHOOK_VERIFY_TOKEN to the server .env (docs/NOTIFICATIONS.md).')}
        </p>
      )}
      {d.webhook_ready && d.no_news > 0 && (
        <p className="text-sm rounded-lg bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200 p-3">
          {tr('{{n}} messages have had no report from Meta for over 10 minutes. Check the webhook in Meta (callback URL, "messages" subscribed).', { n: d.no_news })}
        </p>
      )}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        {tiles.map(([k, v, c]) => (
          <div key={k} className="rounded-xl border border-border p-3">
            <p className="text-xs text-muted-foreground">{k}</p><p className={`text-lg font-bold ${c}`}>{v}</p>
          </div>
        ))}
      </div>
      {d.by_error.length > 0 && (
        <div>
          <p className="text-xs font-medium text-muted-foreground mb-1">{tr('Why not delivered')}</p>
          <ul className="text-sm space-y-1">
            {d.by_error.map((e) => (
              <li key={e.error} className="flex justify-between gap-2"><span className="text-red-700 dark:text-red-400">{e.error}</span><span className="font-semibold shrink-0">{e.count}</span></li>
            ))}
          </ul>
        </div>
      )}
      {d.failed.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-muted-foreground text-left">
              <tr>{[tr('When'), tr('Operator'), tr('Type'), tr('Language'), tr('Mobile'), tr('Reason')].map((h) => <th key={h} className="px-2 py-1.5 font-medium whitespace-nowrap">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-border">
              {d.failed.map((r) => (
                <tr key={r.id}>
                  <td className="px-2 py-1.5 whitespace-nowrap">{when(r.when)}</td>
                  <td className="px-2 py-1.5">{r.operator || '—'}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{tr(KIND[r.kind] ?? r.kind)}</td>
                  <td className="px-2 py-1.5">{r.language}</td>
                  <td className="px-2 py-1.5 font-mono text-xs">••••{r.to_last4}</td>
                  <td className="px-2 py-1.5 text-red-700 dark:text-red-400">{r.error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
