// Platform admin: slow (> 5 s) and failed requests the app reported from real devices.
import { useCallback, useEffect, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { appHealthApi, type AppHealth as Health, type Bucket } from '@/api/appHealth';
import { useLt } from '@/lib/lt';
import { showError } from '@/utils/toast';
import WhatsAppDeliveries from './WhatsAppDeliveries';

const secs = (ms: number | null | undefined) => (ms == null ? '—' : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`);
const when = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });

function Top({ title, rows, field, empty = '—', label }: { title: string; rows: Bucket[]; field: string; empty?: string; label?: (v: string) => string }) {
  const tr = useLt();
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <section className="rounded-xl border border-border bg-card p-4">
      <h3 className="font-semibold text-sm mb-2">{title}</h3>
      {rows.length === 0 ? <p className="text-sm text-muted-foreground">{empty}</p> : (
        <ul className="space-y-1.5">
          {rows.map((r, i) => {
            const v = String(r[field] ?? '') || '—';
            return (
              <li key={i} className="text-sm">
                <div className="flex justify-between gap-2"><span className="truncate" title={v}>{label ? label(v) : v}</span>
                  <span className="shrink-0 font-semibold">{r.count}{r.failed ? <span className="text-red-600 dark:text-red-400 font-normal"> · {tr('{{n}} failed', { n: r.failed })}</span> : null}</span></div>
                <div className="h-1.5 rounded bg-muted mt-1"><div className="h-1.5 rounded bg-blue-500" style={{ width: `${(r.count / max) * 100}%` }} /></div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export default function AppHealth() {
  const tr = useLt();
  const [days, setDays] = useState(7);
  const [org, setOrg] = useState('');
  const [kind, setKind] = useState('');
  const [data, setData] = useState<Health | null>(null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);

  const load = useCallback(async () => {
    setBusy(true);
    try { setData(await appHealthApi.get({ days, organization: org, kind })); }
    catch (e) { showError(tr((e as Error).message)); }
    finally { setBusy(false); }
  }, [days, org, kind, tr]);
  useEffect(() => { void load(); }, [load]);

  const maxHour = Math.max(1, ...(data?.by_hour ?? [0]));
  const mobile = (data?.by_network ?? []).filter((n) => !['wifi', 'ethernet', 'unknown'].includes(String(n.network))).reduce((a, n) => a + n.count, 0);
  const sel = 'h-9 rounded-lg border border-border bg-background px-2 text-sm';

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold inline-flex items-center gap-2"><Activity className="w-6 h-6 text-blue-600" />{tr('App health')}</h1>
          <p className="text-sm text-muted-foreground">{tr('Slow (over 5 seconds) and failed requests, reported by the app on real phones and computers.')}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select className={sel} value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={tr('Period')}>
            <option value={1}>{tr('Last 24 hours')}</option><option value={7}>{tr('Last 7 days')}</option><option value={30}>{tr('Last 30 days')}</option>
          </select>
          <select className={sel} value={kind} onChange={(e) => setKind(e.target.value)} aria-label={tr('Type')}>
            <option value="">{tr('Failed and slow')}</option><option value="failed">{tr('Failed only')}</option><option value="slow">{tr('Slow only')}</option>
          </select>
          <select className={sel} value={org} onChange={(e) => setOrg(e.target.value)} aria-label={tr('Operator')}>
            <option value="">{tr('All operators')}</option>
            {(data?.by_operator ?? []).filter((o) => o.organization_id).map((o) => (
              <option key={String(o.organization_id)} value={String(o.organization_id)}>{String(o.organization__name)}</option>
            ))}
          </select>
          <button type="button" onClick={() => { setReload((n) => n + 1); void load(); }} disabled={busy}
            className="h-9 px-3 rounded-lg border border-border inline-flex items-center gap-1.5 text-sm disabled:opacity-50">
            <RefreshCw className={`w-4 h-4 ${busy ? 'animate-spin' : ''}`} />{tr('Refresh')}
          </button>
        </div>
      </div>

      <WhatsAppDeliveries days={days} reload={reload} />

      {!data ? <p className="py-10 text-center text-muted-foreground">{tr('Loading…')}</p> : data.total === 0 ? (
        <p className="py-10 text-center text-muted-foreground">{tr('No slow or failed requests were reported in this period.')}</p>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            {[
              [tr('Reports'), String(data.total), ''],
              [tr('Failed'), String(data.failed), 'text-red-600 dark:text-red-400'],
              [tr('Slow'), `${data.slow} · ${tr('median')} ${secs(data.slow_median_ms)}`, 'text-amber-700 dark:text-amber-300'],
              [tr('On mobile data'), `${mobile} (${Math.round((mobile / data.total) * 100)}%)`, ''],
              [tr('Phone offline or app in background'), `${data.offline} ${tr('offline')} · ${data.background} ${tr('background')}`, ''],
            ].map(([k, v, c]) => (
              <div key={k} className="rounded-xl border border-border bg-card p-3">
                <p className="text-xs text-muted-foreground">{k}</p><p className={`text-lg font-bold ${c}`}>{v}</p>
              </div>
            ))}
          </div>

          <section className="rounded-xl border border-border bg-card p-4">
            <h3 className="font-semibold text-sm mb-2">{tr('By hour of day')}</h3>
            <div className="flex items-end gap-1 h-24" role="img" aria-label={tr('By hour of day')}>
              {data.by_hour.map((n, h) => (
                <div key={h} className="flex-1 flex flex-col items-center justify-end h-full" title={`${h}:00 — ${n}`}>
                  <div className="w-full rounded-t bg-blue-500" style={{ height: `${(n / maxHour) * 100}%`, minHeight: n ? 2 : 0 }} />
                  <span className="text-[9px] text-muted-foreground mt-0.5">{h % 3 === 0 ? h : ''}</span>
                </div>
              ))}
            </div>
          </section>

          <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-3">
            <Top title={tr('Screens')} rows={data.by_page} field="page" />
            <Top title={tr('Server addresses')} rows={data.by_path} field="path" />
            <Top title={tr('Errors')} rows={data.by_error} field="error" label={(v) => (v === '—' ? tr('Slow (no error)') : v)} />
            <Top title={tr('Network')} rows={data.by_network} field="network" />
            <Top title={tr('Devices')} rows={data.by_device} field="device" />
            <Top title={tr('Who')} rows={data.by_role} field="role" label={(v) => (v === '—' ? tr('Not logged in') : v)} />
            <Top title={tr('Operators')} rows={data.by_operator} field="organization__name" label={(v) => (v === '—' ? tr('Not logged in') : v)} />
            <Top title={tr('App versions')} rows={data.by_version} field="app_version" />
          </div>

          <section className="rounded-xl border border-border bg-card overflow-x-auto">
            <h3 className="font-semibold text-sm p-4 pb-2">{tr('Latest reports')}</h3>
            <table className="w-full text-sm">
              <thead className="text-xs text-muted-foreground text-left">
                <tr>{[tr('When'), tr('Operator'), tr('Who'), tr('Screen'), tr('Server address'), tr('Result'), tr('Waited'), tr('Network'), tr('Device'), tr('Version')].map((h) => <th key={h} className="px-3 py-2 font-medium whitespace-nowrap">{h}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.latest.map((r) => (
                  <tr key={r.id}>
                    <td className="px-3 py-2 whitespace-nowrap">{when(r.occurred_at)}</td>
                    <td className="px-3 py-2">{r.organization__name ?? '—'}</td>
                    <td className="px-3 py-2">{r.role || '—'}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.page || '—'}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.method} {r.path}</td>
                    <td className={`px-3 py-2 whitespace-nowrap ${r.kind === 'failed' ? 'text-red-600 dark:text-red-400' : 'text-amber-700 dark:text-amber-300'}`}>
                      {r.kind === 'failed' ? r.error : tr('Slow')}
                      {!r.online && <span className="ml-1 text-xs text-muted-foreground">({tr('offline')})</span>}
                      {r.background && <span className="ml-1 text-xs text-muted-foreground">({tr('background')})</span>}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">{secs(r.duration_ms)}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{r.network}{r.rtt_ms != null ? ` · ${r.rtt_ms} ms` : ''}</td>
                    <td className="px-3 py-2">{r.device}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-xs">{r.app_version || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
