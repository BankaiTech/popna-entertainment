// Live modem status from the operator's own connector (connector/lcodesk_connector.py on an office PC).
// Owner / manager only: connectors, online / offline counts, offline customers, devices not matched yet.
import { useCallback, useEffect, useState } from 'react';
import { Copy, Plus, Trash2, Wifi, WifiOff } from 'lucide-react';
import Button from '@/components/ui/Button';
import { Dialog, DialogBody, DialogHeader } from '@/components/ui/Dialog';
import { networkApi, shortDuration, type NetConnector, type NetDevice, type NetSummary } from '@/api/stock';
import { tr } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';
import CustomerSearch from './CustomerSearch';

const ago = (iso: string | null) => {
  if (!iso) return tr('never');
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return tr('just now');
  if (m < 60) return tr('{{n}} min ago', { n: m });
  if (m < 1440) return tr('{{n}} h ago', { n: Math.round(m / 60) });
  return tr('{{n}} days ago', { n: Math.round(m / 1440) });
};

export default function NetworkPanel() {
  const [sum, setSum] = useState<NetSummary | null>(null);
  const [view, setView] = useState<'offline' | 'online' | 'not_matched'>('offline');
  const [rows, setRows] = useState<{ count: number; results: NetDevice[] }>({ count: 0, results: [] });
  const [q, setQ] = useState('');
  const [newToken, setNewToken] = useState<NetConnector | null>(null);
  const [linking, setLinking] = useState<NetDevice | null>(null);

  const load = useCallback(() => {
    networkApi.summary().then(setSum).catch((e) => showError(e.message));
    const params: Record<string, unknown> = view === 'not_matched' ? { matched: 0 } : { online: view === 'online' ? 1 : 0, matched: 1 };
    if (q.trim()) params.search = q.trim();
    networkApi.devices(params).then(setRows).catch(() => setRows({ count: 0, results: [] }));
  }, [view, q]);
  useEffect(() => { const id = window.setTimeout(load, 250); return () => window.clearTimeout(id); }, [load]);

  const add = async () => {
    const name = window.prompt(tr('Name for this connector (e.g. Office PC)'), tr('Office PC'));
    if (!name) return;
    try { setNewToken(await networkApi.addConnector(name)); load(); } catch (e) { showError((e as Error).message); }
  };
  const remove = async (c: NetConnector) => {
    if (!window.confirm(tr('Delete {{name}}? It stops reporting at once.', { name: c.name }))) return;
    await networkApi.deleteConnector(c.id).catch((e) => showError(e.message));
    load();
  };

  const tiles: [string, number, string][] = sum ? [
    [tr('Online'), sum.online, 'text-green-700 dark:text-green-400'],
    [tr('Offline'), sum.offline, 'text-red-600 dark:text-red-400'],
    [tr('Switched off'), sum.disabled, 'text-gray-600'],
    [tr('Not matched'), sum.notMatched, 'text-amber-700 dark:text-amber-300'],
  ] : [];

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-border p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-semibold text-sm">{tr('Connectors')}</h3>
          <Button variant="outline" onClick={() => void add()}><Plus className="w-4 h-4 mr-1" />{tr('Add connector')}</Button>
        </div>
        {sum && sum.connectors.length === 0 && (
          <p className="text-sm text-muted-foreground">
            {tr('A connector is a small program on an office PC that reads your MikroTik PPPoE server and shows here who is online. Your router password stays on that PC.')}{' '}
            <a href="/connector/README.md" target="_blank" rel="noopener" className="text-blue-600 underline">{tr('Setup steps')}</a>
          </p>
        )}
        {sum?.connectors.map((c) => (
          <div key={c.id} className="flex items-center justify-between gap-2 text-sm">
            <div>
              <p className="font-medium">{c.name} <span className="font-mono text-xs text-muted-foreground">…{c.tokenHint}</span></p>
              <p className={`text-xs ${c.reporting ? 'text-green-700 dark:text-green-400' : 'text-red-600'}`}>
                {c.reporting ? tr('Reporting · {{n}} devices · {{when}}', { n: c.devices, when: ago(c.lastReportAt) })
                  : tr('Not reporting · last {{when}}', { when: ago(c.lastReportAt) })}
              </p>
            </div>
            <button type="button" onClick={() => void remove(c)} className="p-2 text-muted-foreground hover:text-red-600" aria-label={tr('Delete')}>
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        ))}
      </section>

      {sum && sum.total > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {tiles.map(([k, v, c]) => (
            <div key={k} className="rounded-xl border border-border p-3"><p className="text-xs text-muted-foreground">{k}</p><p className={`text-lg font-bold ${c}`}>{v}</p></div>
          ))}
        </div>
      )}

      {sum && sum.total > 0 && (
        <section className="space-y-2">
          <div className="flex flex-wrap gap-2">
            {([['offline', tr('Offline customers')], ['online', tr('Online')], ['not_matched', tr('Not matched')]] as [typeof view, string][]).map(([k, label]) => (
              <button key={k} type="button" onClick={() => setView(k)}
                className={`h-8 px-3 rounded-full text-xs font-medium border ${view === k ? 'bg-primary text-primary-foreground border-primary' : 'border-border'}`}>{label}</button>
            ))}
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search name, mobile, PPPoE name, MAC or IP')}
            className="w-full h-10 rounded-lg border border-border bg-background px-3 text-sm" />
          {view === 'not_matched' && rows.results.length > 0 && (
            <p className="text-xs text-muted-foreground">{tr('Tip: put the PPPoE name in the customer’s box / ONU number, or link it here once.')}</p>
          )}
          <ul className="divide-y divide-border rounded-xl border border-border">
            {rows.results.map((d) => (
              <li key={d.id} className="p-3 flex items-center justify-between gap-3 text-sm">
                <div className="min-w-0">
                  <p className="font-medium flex items-center gap-1.5">
                    {d.online ? <Wifi className="w-4 h-4 text-green-600 shrink-0" /> : <WifiOff className="w-4 h-4 text-red-500 shrink-0" />}
                    <span className="truncate">{d.customerName ?? d.key}</span>
                  </p>
                  <p className="text-xs text-muted-foreground truncate">
                    {[d.customerName ? d.key : null, d.customerArea, d.mac, d.ip,
                      d.online ? tr('up {{t}}', { t: shortDuration(d.uptimeSeconds) }) : tr('last online {{when}}', { when: ago(d.lastOnlineAt) }),
                      d.rxPower != null ? `${d.rxPower} dBm` : null, d.disabled ? tr('switched off') : null].filter(Boolean).join(' · ')}
                  </p>
                </div>
                {(view === 'not_matched' || d.linkedByHand) && (
                  <button type="button" onClick={() => setLinking(d)} className="shrink-0 text-xs text-blue-600">{d.customer ? tr('Change') : tr('Link')}</button>
                )}
              </li>
            ))}
            {rows.results.length === 0 && <li className="p-6 text-center text-muted-foreground">{tr('Nothing here.')}</li>}
          </ul>
          {rows.count > rows.results.length && <p className="text-xs text-muted-foreground">{tr('Showing {{n}} of {{total}}. Search to narrow down.', { n: rows.results.length, total: rows.count })}</p>}
        </section>
      )}

      {newToken?.token && (
        <Dialog open onClose={() => setNewToken(null)}>
          <DialogHeader title={tr('Connector token')} onClose={() => setNewToken(null)} />
          <DialogBody>
            <div className="p-4 sm:p-5 space-y-3 text-sm">
              <p className="font-medium text-red-700 dark:text-red-400">{tr('Copy it now: it is shown only once.')}</p>
              <div className="flex gap-2">
                <code className="flex-1 break-all rounded-lg bg-muted p-2 text-xs">{newToken.token}</code>
                <Button variant="outline" onClick={() => { void navigator.clipboard?.writeText(newToken.token ?? ''); showSuccess(tr('Copied')); }}>
                  <Copy className="w-4 h-4" /></Button>
              </div>
              <ol className="list-decimal pl-5 space-y-1">
                <li>{tr('On an always-on office PC, download the connector: lcodesk.in/connector/')}</li>
                <li>{tr('Put this token and your MikroTik details in config.ini (use a read-only router user).')}</li>
                <li>{tr('Run it. Devices appear here within 5 minutes.')}</li>
              </ol>
              <a href="/connector/README.md" target="_blank" rel="noopener" className="text-blue-600 underline">{tr('Full setup steps')}</a>
            </div>
          </DialogBody>
        </Dialog>
      )}

      {linking && (
        <Dialog open onClose={() => setLinking(null)}>
          <DialogHeader title={tr('Link {{key}} to a customer', { key: linking.key })} onClose={() => setLinking(null)} />
          <DialogBody>
            <div className="p-4 sm:p-5 space-y-3">
              <CustomerSearch onPick={async (c) => {
                try { await networkApi.link(linking.id, c.id); showSuccess(tr('Linked to {{name}}', { name: c.name })); setLinking(null); load(); }
                catch (e) { showError((e as Error).message); }
              }} />
              {linking.customer && (
                <button type="button" className="text-xs text-red-600 underline" onClick={async () => {
                  await networkApi.link(linking.id, null).catch(() => undefined); setLinking(null); load();
                }}>{tr('Remove link')}</button>
              )}
            </div>
          </DialogBody>
        </Dialog>
      )}
    </div>
  );
}
