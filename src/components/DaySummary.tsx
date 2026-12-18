// Owner / manager dashboard: one day's numbers (today live, past days as saved at 8 PM) and the
// "send me this at 8 PM" phone notification switch. Backend: core/daily_summary.py.
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bell, BellOff, Loader2 } from 'lucide-react';
import { dailySummaryApi, type DaySummaryResponse } from '@/api/dailySummary';
import { disablePush, enablePush, pushState, type PushState } from '@/lib/push';
import { useLt } from '@/lib/lt';
import i18n from '@/i18n';
import { showError, showSuccess } from '@/utils/toast';

const rs = (v: string | number | undefined) => `₹${Number(v ?? 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

function PushSwitch() {
  const tr = useLt();
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { pushState().then(setState).catch(() => setState('unsupported')); }, []);
  if (state === null || state === 'off-server') return null; // not set up on the server yet: say nothing

  const toggle = async () => {
    setBusy(true);
    try {
      const next = state === 'on' ? await disablePush() : await enablePush();
      setState(next);
      if (next === 'on') showSuccess(tr('Done. You will get this summary on this phone at 8 PM.'));
      if (next === 'blocked') showError(tr('Notifications are blocked for this site. Allow them in the browser settings.'));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not turn on notifications.'));
    } finally {
      setBusy(false);
    }
  };

  const hint: Partial<Record<PushState, string>> = {
    'ios-install': tr('On iPhone: tap Share, then "Add to Home Screen", and open LCO Desk from there to get notifications.'),
    unsupported: tr('This browser cannot show notifications. Use Chrome on Android, or the installed app.'),
    blocked: tr('Notifications are blocked for this site. Allow them in the browser settings.'),
  };
  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/50 p-3 text-sm">
      <span className="inline-flex items-center gap-2 min-w-0">
        {state === 'on' ? <Bell className="w-4 h-4 text-green-600 shrink-0" aria-hidden="true" />
          : <BellOff className="w-4 h-4 text-muted-foreground shrink-0" aria-hidden="true" />}
        <span>{hint[state] ?? (state === 'on' ? tr('8 PM summary on this phone: On') : tr('Get this summary on this phone at 8 PM'))}</span>
      </span>
      {(state === 'on' || state === 'off') && (
        <button type="button" onClick={toggle} disabled={busy}
          className={`min-h-[36px] px-3 rounded-lg text-sm font-semibold ${state === 'on'
            ? 'border border-border hover:bg-muted' : 'bg-blue-600 hover:bg-blue-700 text-white'}`}>
          {busy ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : state === 'on' ? tr('Turn off') : tr('Turn on')}
        </button>
      )}
    </div>
  );
}

export default function DaySummaryCard() {
  const tr = useLt();
  const [params] = useSearchParams();
  const [date, setDate] = useState(() => params.get('summary') || todayIso());
  const [res, setRes] = useState<DaySummaryResponse | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    dailySummaryApi.get(date).then((r) => { if (alive) setRes(r); }).catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [date]);

  // Opened from the 8 PM notification: bring this card into view.
  useEffect(() => {
    if (params.get('summary')) document.getElementById('day-summary')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [params]);

  const locale = `${(i18n.language || 'en').slice(0, 2)}-IN`;
  const dayLabel = (iso: string) => (iso === todayIso() ? tr('Today')
    : new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { weekday: 'short', day: 'numeric' }));
  const days = [todayIso(), ...(res?.recent ?? []).map((r) => r.date)];
  if (!days.includes(date)) days.splice(1, 0, date);
  const s = res?.summary;

  return (
    <section id="day-summary" className="rounded-xl border border-border p-4 scroll-mt-20">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h2 className="font-semibold">{tr('Day summary')}</h2>
        <div className="flex gap-1 overflow-x-auto" role="tablist" aria-label={tr('Day summary')}>
          {days.map((d) => (
            <button key={d} type="button" role="tab" aria-selected={d === date} onClick={() => setDate(d)}
              className={`shrink-0 px-2.5 py-1 rounded-full text-xs font-medium border ${d === date
                ? 'bg-blue-600 border-blue-600 text-white' : 'border-border hover:bg-muted'}`}>
              {dayLabel(d)}
            </button>
          ))}
        </div>
      </div>

      {failed && <p className="text-sm text-red-600">{tr('Could not load the summary.')}</p>}
      {!s && !failed && <p className="text-sm text-muted-foreground">{tr('Loading…')}</p>}
      {s && (
        <div className="space-y-4 text-sm">
          <div className={`grid gap-3 text-center ${Number(s.collected.online) > 0 ? 'grid-cols-2 sm:grid-cols-4' : 'grid-cols-3'}`}>
            <div><p className="text-xs text-muted-foreground">{tr('Collected')}</p>
              <p className="text-lg font-bold">{rs(s.collected.total)}</p>
              <p className="text-xs text-muted-foreground">{tr('{{n}} receipts', { n: s.collected.count })}</p></div>
            <div><p className="text-xs text-muted-foreground">{tr('Cash')}</p><p className="text-lg font-bold">{rs(s.collected.cash)}</p></div>
            <div><p className="text-xs text-muted-foreground">{tr('UPI')}</p><p className="text-lg font-bold">{rs(s.collected.upi)}</p></div>
            {Number(s.collected.online) > 0 && (
              <div><p className="text-xs text-muted-foreground">{tr('Online')}</p><p className="text-lg font-bold">{rs(s.collected.online)}</p></div>
            )}
          </div>

          {s.by_staff.length > 0 && (
            <ul className="divide-y divide-border">
              {s.by_staff.map((r, i) => (
                <li key={`${r.name}-${i}`} className="py-1.5 flex justify-between gap-2">
                  <span className="min-w-0 truncate">{r.online ? tr('Online (customers paid)') : r.name}
                    <span className="text-muted-foreground"> · {r.count}</span></span>
                  <span className="font-semibold shrink-0">{rs(r.total)}</span>
                </li>
              ))}
            </ul>
          )}

          {s.cancelled.count > 0 && (
            <p role="alert" className="rounded-lg bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 p-2 text-red-800 dark:text-red-200">
              {tr('{{n}} receipts cancelled ({{amount}}). Check the reasons in Receipts.', { n: s.cancelled.count, amount: rs(s.cancelled.total) })}
            </p>
          )}

          <div className="grid sm:grid-cols-3 gap-3">
            <Link to="/admin/cash" className="rounded-lg border border-border p-3 hover:bg-muted">
              <p className="text-xs text-muted-foreground">{tr('Cash with staff now')}</p>
              <p className="font-bold">{rs(s.cash_with_staff.total)}</p>
              {s.cash_with_staff.rows.slice(0, 3).map((r) => (
                <p key={r.name} className="text-xs text-muted-foreground truncate">{r.name}: {rs(r.in_hand)}</p>
              ))}
            </Link>
            <Link to="/admin/collect" className="rounded-lg border border-border p-3 hover:bg-muted">
              <p className="text-xs text-muted-foreground">{tr('Still to pay this month')}</p>
              <p className="font-bold">{rs(s.month.pending_amount)}</p>
              <p className="text-xs text-muted-foreground">{tr('{{n}} of {{total}} bills', { n: s.month.pending_count, total: s.month.bills })}</p>
            </Link>
            <Link to="/admin/complaints" className="rounded-lg border border-border p-3 hover:bg-muted">
              <p className="text-xs text-muted-foreground">{tr('Open complaints')}</p>
              <p className="font-bold">{s.complaints_open}</p>
              <p className="text-xs text-muted-foreground">{tr('Collected this month')}: {rs(s.month.collected)}</p>
            </Link>
          </div>
          {res?.live && date === todayIso() && (
            <p className="text-xs text-muted-foreground">{tr('Live numbers. Saved for the day at 8 PM.')}</p>
          )}
        </div>
      )}
      <PushSwitch />
    </section>
  );
}
