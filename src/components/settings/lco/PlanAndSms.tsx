/**
 * Settings > Plan & SMS (owner / manager).
 * Subscription + renewal, SMS used this month, a live estimate of SMS needed per month
 * (from today's customers and reminder settings), buying SMS, and payment history.
 */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CalendarClock, MessageSquare, Calculator, Receipt, AlertTriangle, RefreshCw } from 'lucide-react';
import { PAYMENTS_CHANGED_EVENT, platformBillingApi, type MyPlan, type PlatformPayment } from '@/api/platformBilling';
import UpiPayPanel from '@/components/billing/UpiPayPanel';
import { formatDateIN, formatDateTimeIN } from '@/lib/subscription';
import { useLt } from '@/lib/lt';
import { cn } from '@/lib/utils';

const rupees = (v: number | string) =>
  `₹${Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

function Section({ icon: Icon, title, children }: { icon: typeof MessageSquare; title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border p-4 sm:p-5 space-y-4 min-w-0">
      <h3 className="font-semibold flex items-center gap-2"><Icon className="w-5 h-5 text-primary shrink-0" />{title}</h3>
      {children}
    </section>
  );
}

function Row({ label, value, strong }: { label: string; value: React.ReactNode; strong?: boolean }) {
  return (
    <div className={cn('flex justify-between gap-4 text-sm', strong && 'font-semibold pt-2 border-t border-border')}>
      <span className={strong ? '' : 'text-muted-foreground'}>{label}</span>
      <span className="text-right">{value}</span>
    </div>
  );
}

/** ?plan=1500&months=12 from the pricing page ("Pay" on a plan card). Numbers only; checked again on the server. */
function pickedFromUrl(): { plan: number | null; months: number | null } {
  const q = new URLSearchParams(window.location.search);
  const num = (v: string | null) => (v && /^\d{1,7}$/.test(v) ? Number(v) : null);
  return { plan: num(q.get('plan')), months: num(q.get('months')) };
}

export function RenewSection({ plan, onChanged }: { plan: MyPlan; onChanged: () => void }) {
  const tr = useLt();
  const pp = plan.subscription.plan;
  const choices = (pp?.choices ?? []).filter((c) => c.allowed);
  const [picked] = useState(pickedFromUrl);
  // Plan: the one picked on the pricing page, else the one they pay for now, else the one for their customers.
  const [planCustomers, setPlanCustomers] = useState<number | null>(() => {
    if (!choices.length) return null;
    const ok = (n: number | null) => (n != null && choices.some((c) => c.planCustomers === n) ? n : null);
    return ok(picked.plan) ?? ok(pp?.planCustomers ?? null) ?? choices[0].planCustomers;
  });
  const choice = choices.find((c) => c.planCustomers === planCustomers);
  // Options for the chosen plan (customer-count prices), or the server's options (special fee).
  const options = choice
    ? choice.options.map((o) => ({ ...o, perMonth: (Number(o.amount) / o.months).toFixed(2) }))
    : (plan.subscription.renewalOptions ?? []);
  const best = options.reduce((a, o) => (Number(o.save) > Number(a?.save ?? 0) ? o : a), options[0]);
  const [months, setMonths] = useState(() =>
    (picked.months && options.some((o) => o.months === picked.months) ? picked.months : best?.months ?? 1));
  const chosen = options.find((o) => o.months === months) ?? options[0];
  // Monthly fee shown = the plan they pay for now (or the one for their customers), not the one being picked.
  const nowPlan = (pp?.choices ?? []).find((c) => c.current)
    ?? (pp?.choices ?? []).find((c) => c.planCustomers === pp?.nextPlanCustomers);
  const oneMonth = nowPlan
    ? nowPlan.options.find((o) => o.months === 1)
    : (plan.subscription.renewalOptions ?? []).find((o) => o.months === 1);
  const state = plan.subscription.state;
  const stateLabel = state === 'expired' ? tr('Expired') : state === 'not_started' ? tr('Not started') : tr('Active');

  return (
    <Section icon={CalendarClock} title={tr('LCO Desk subscription')}>
      {pp?.basis === 'customers' && (
        <Link to="/pricing" className="flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
          <RefreshCw className="w-4 h-4" /> {tr('Renew')}
          <span className="hidden sm:inline font-normal opacity-90">· {tr('See all plans')}</span>
        </Link>
      )}
      <div className="space-y-2">
        <Row label={tr('Status')} value={
          <span className={cn('px-2 py-0.5 rounded-full text-xs font-medium',
            state === 'active' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300'
              : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300')}>{stateLabel}</span>
        } />
        <Row label={tr('Valid till')} value={plan.subscription.end ? formatDateIN(plan.subscription.end) : '-'} />
        {plan.subscription.daysLeft != null && plan.subscription.daysLeft >= 0 && (
          <Row label={tr('Days left')} value={plan.subscription.daysLeft} />
        )}
        <Row label={tr('Monthly fee')} value={oneMonth ? rupees(oneMonth.amount) : tr('Not set')} />
        {pp && pp.basis === 'customers' && (
          <>
            {pp.planCustomers != null && (
              <Row label={tr('Your plan')} value={tr('Up to {{n}} customers', { n: pp.planCustomers.toLocaleString('en-IN') })} />
            )}
            <Row label={tr('Active customers')} value={pp.activeCustomers.toLocaleString('en-IN')} />
            <Row label={tr('SMS included every month')} value={pp.smsIncluded.toLocaleString('en-IN')} />
          </>
        )}
        <Row label={tr('Your ID')} value={<span className="font-mono">{plan.organizationId}</span>} />
      </div>

      {pp?.basis === 'customers' && (pp.planCustomers == null || pp.overPlan) && (
        <p className="rounded-lg bg-blue-50 dark:bg-blue-900/20 p-3 text-sm text-blue-900 dark:text-blue-200">
          {pp.overPlan
            ? tr('You now have {{n}} customers; your plan covers {{max}}. From your next renewal: ₹{{amount}} / month with {{sms}} SMS included every month.', {
              n: pp.activeCustomers.toLocaleString('en-IN'), max: (pp.planCustomers ?? 0).toLocaleString('en-IN'),
              amount: Number(pp.nextMonthly).toLocaleString('en-IN'), sms: pp.nextSms.toLocaleString('en-IN') })
            : tr('From your next renewal: ₹{{amount}} / month for up to {{max}} customers, with {{sms}} SMS included every month.', {
              amount: Number(pp.nextMonthly).toLocaleString('en-IN'), max: pp.nextPlanCustomers.toLocaleString('en-IN'),
              sms: pp.nextSms.toLocaleString('en-IN') })}
        </p>
      )}
      {pp?.basis === 'customers' && (
        <p className="text-xs text-muted-foreground">
          {tr('Price is by customers and is checked when you renew. Counted: active customers, plus any that paid in the last {{days}} days.', { days: pp.countedNoteDays })}
        </p>
      )}

      {!chosen ? (
        <p className="text-sm text-muted-foreground">{tr('Your monthly fee is not set yet. Contact LCO Desk to renew.')}</p>
      ) : (
        <div className="space-y-3">
          {choice && (
            <div className="rounded-lg border border-border p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <span className="block text-xs text-muted-foreground">{tr('Plan')}</span>
                <span className="block text-sm font-semibold">
                  {tr('Up to {{n}} customers', { n: choice.planCustomers.toLocaleString('en-IN') })}
                  {' · '}{tr('{{n}} SMS included every month', { n: choice.sms.toLocaleString('en-IN') })}
                </span>
              </div>
              {choices.length > 1 && (
                <div className="flex flex-wrap gap-1.5" role="group" aria-label={tr('Plan')}>
                  {choices.map((c) => (
                    <button key={c.planCustomers} type="button" onClick={() => setPlanCustomers(c.planCustomers)}
                      aria-pressed={c.planCustomers === planCustomers}
                      className={cn('rounded-full border px-3 py-1 text-xs font-medium',
                        c.planCustomers === planCustomers ? 'border-primary bg-primary/10 text-primary' : 'border-border')}>
                      {c.planCustomers.toLocaleString('en-IN')}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          <div>
            <span className="block text-sm font-medium mb-1.5">{tr('Renew for')}</span>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {options.map((o) => {
                const save = Number(o.save);
                return (
                  <button key={o.months} type="button" onClick={() => setMonths(o.months)}
                    className={cn('relative rounded-lg border p-2.5 text-left',
                      months === o.months ? 'border-primary bg-primary/10 ring-1 ring-primary' : 'border-border bg-card')}>
                    {o.months === best?.months && save > 0 && (
                      <span className="absolute -top-2 right-2 rounded-full bg-green-600 px-2 py-0.5 text-[10px] font-semibold text-white">
                        {tr('Best value')}
                      </span>
                    )}
                    <span className="block text-sm font-medium">
                      {o.months === 1 ? tr('1 month') : tr('{{n}} months', { n: o.months })}
                    </span>
                    {o.months === 12 && choice && (
                      <span className="block text-[11px] font-medium text-green-700 dark:text-green-400">{tr('Pay for 10, get 2 free')}</span>
                    )}
                    <span className="block text-base font-bold">{rupees(o.amount)}</span>
                    <span className="block text-xs text-muted-foreground">
                      {tr('₹{{amount}} / month', { amount: Number(o.perMonth).toLocaleString('en-IN', { minimumFractionDigits: Number.isInteger(Number(o.perMonth)) ? 0 : 2, maximumFractionDigits: 2 }) })}
                    </span>
                    {save > 0 && (
                      <span className="block text-xs font-medium text-green-700 dark:text-green-400">
                        {tr('Save ₹{{amount}}', { amount: save.toLocaleString('en-IN', { maximumFractionDigits: 2 }) })}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
          <Row label={tr('Amount to pay')} value={rupees(chosen.amount)} strong />
          <UpiPayPanel
            key={`renew-${planCustomers ?? 'fee'}-${chosen.months}`}
            kind="renewal" quantity={chosen.months} amount={Number(chosen.amount)} note={plan.pay.renewalNote}
            planCustomers={choice ? planCustomers : null}
            payeeName={plan.pay.payeeName} upiIds={plan.pay.upiIds} onClaimed={onChanged}
            online={plan.pay.online} onlineMode={plan.pay.onlineMode} gateways={plan.pay.gateways}
          />
        </div>
      )}
    </Section>
  );
}

function PaymentHistory({ payments }: { payments: PlatformPayment[] }) {
  const tr = useLt();
  if (payments.length === 0) return null;
  const status = (s: PlatformPayment['status']) => ({
    created: [tr('Not completed'), 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300'],
    pending: [tr('Waiting for check'), 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300'],
    approved: [tr('Approved'), 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300'],
    rejected: [tr('Rejected'), 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300'],
  } as const)[s];
  return (
    <Section icon={Receipt} title={tr('Your payments to LCO Desk')}>
      <ul className="divide-y divide-border -my-2">
        {payments.map((p) => {
          const [label, cls] = status(p.status);
          return (
            <li key={p.id} className="py-2.5 flex flex-wrap items-center justify-between gap-2 text-sm">
              <div className="min-w-0">
                <p className="font-medium">
                  {p.kind === 'sms' ? tr('{{n}} SMS', { n: p.quantity }) : (p.quantity === 1 ? tr('Renewal 1 month') : tr('Renewal {{n}} months', { n: p.quantity }))}
                  {' · '}{rupees(p.amount)}
                </p>
                <p className="text-xs text-muted-foreground">
                  {formatDateTimeIN(p.createdAt)}
                  {p.gateway !== 'upi_qr' ? <> · {tr('Paid online')}</> : p.utr && <> · UTR <span className="font-mono">{p.utr}</span></>}
                </p>
                {p.status === 'rejected' && p.adminNote && <p className="text-xs text-red-600">{p.adminNote}</p>}
              </div>
              <span className={cn('text-xs px-2 py-0.5 rounded-full', cls)}>{label}</span>
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

export default function PlanAndSms() {
  const tr = useLt();
  const [plan, setPlan] = useState<MyPlan | null>(null);
  const [error, setError] = useState('');
  const [qty, setQty] = useState(0);

  const load = useCallback(async () => {
    try {
      const p = await platformBillingApi.myPlan();
      setPlan(p);
      setQty((q) => q || Math.max(100, Math.ceil(p.estimate.extra / 50) * 50));
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Could not load'));
    }
  }, [tr]);
  useEffect(() => { load(); }, [load]);
  // Reload after an online payment is checked (see useCashfreeReturn).
  useEffect(() => {
    window.addEventListener(PAYMENTS_CHANGED_EVENT, load);
    return () => window.removeEventListener(PAYMENTS_CHANGED_EVENT, load);
  }, [load]);

  if (error) return <p className="text-sm text-red-600">{error}</p>;
  if (!plan) return <p className="text-sm text-muted-foreground py-8 text-center">{tr('Loading...')}</p>;

  const { sms, estimate } = plan;
  const rate = Number(sms.rate);
  const freeLeft = Math.max(0, sms.freeLimit - sms.freeUsed);
  const pct = sms.freeLimit ? Math.min(100, Math.round((sms.freeUsed / sms.freeLimit) * 100)) : 100;
  const packs = Array.from(new Set([Math.max(50, Math.ceil(estimate.extra / 50) * 50), 500, 1000, 2000])).sort((a, b) => a - b);
  const qtyValid = Number.isInteger(qty) && qty >= 1 && qty <= 100000;

  return (
    <div className="space-y-4 sm:space-y-5">
      <div>
        <h2 className="text-base sm:text-lg font-semibold">{tr('Plan & SMS')}</h2>
        <p className="text-sm text-muted-foreground mt-1">
          {tr('{{free}} SMS included every month. After that, ₹{{rate}} per SMS from SMS you buy.', { free: sms.freeLimit.toLocaleString('en-IN'), rate: rate.toFixed(2) })}
        </p>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 sm:gap-5">
        <Section icon={MessageSquare} title={tr('SMS this month')}>
          <div>
            <div className="flex justify-between text-sm mb-1.5">
              <span>{tr('Free SMS used')}</span>
              <span className="font-medium">{sms.freeUsed} / {sms.freeLimit}</span>
            </div>
            <div className="h-2.5 rounded-full bg-muted overflow-hidden">
              <div className={cn('h-full rounded-full', pct >= 100 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-green-500')} style={{ width: `${pct}%` }} />
            </div>
          </div>
          <div className="space-y-2">
            <Row label={tr('Free SMS left this month')} value={freeLeft} />
            <Row label={tr('Paid SMS used this month')} value={sms.creditsUsed} />
            <Row label={tr('Paid SMS balance')} value={<span className="font-semibold">{sms.creditsLeft}</span>} />
          </div>
          {sms.blocked > 0 && (
            <div className="flex gap-2 rounded-lg bg-red-50 dark:bg-red-900/20 p-3 text-sm text-red-800 dark:text-red-300">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <p>
                {tr('{{n}} SMS were not sent this month because the balance ran out. Buy SMS, then retry them from the', { n: sms.blocked })}{' '}
                <Link to="/admin/sms-log?status=failed" className="underline font-medium">{tr('SMS Log')}</Link>.
              </p>
            </div>
          )}
        </Section>

        <Section icon={Calculator} title={tr('SMS you need per month')}>
          <div className="space-y-2">
            <Row label={tr('Cable customers with mobile')} value={estimate.cableCustomers} />
            {estimate.internetSmsAvailable && (
              <Row label={tr('Internet customers with SMS allowed')} value={estimate.internetCustomers} />
            )}
            <Row label={tr('Payment receipts')} value={estimate.receipts} />
            <Row label={estimate.reminderStages > 1 ? tr('Due reminders (2 per customer)') : tr('Due reminders (1 per customer)')} value={estimate.reminders} />
            <Row label={tr('Total per month')} value={estimate.total} strong />
            <Row label={tr('Free')} value={`- ${estimate.free}`} />
            <Row label={tr('SMS to buy per month')} value={estimate.extra} strong />
            <Row label={tr('Cost per month')} value={rupees(estimate.extraCost)} strong />
          </div>
          <p className="text-xs text-muted-foreground">
            {estimate.internetSmsAvailable
              ? tr('Worked out from your active customers and your reminder settings. It changes when you add customers or turn internet SMS on or off.')
              : tr('Worked out from your active cable customers and your reminder settings. It changes when you add customers.')}
          </p>
        </Section>
      </div>

      <Section icon={MessageSquare} title={tr('Buy SMS')}>
        <div className="flex flex-wrap gap-2">
          {packs.map((n) => (
            <button key={n} type="button" onClick={() => setQty(n)}
              className={cn('h-10 px-4 rounded-lg border text-sm font-medium',
                qty === n ? 'border-primary bg-primary/10 text-primary' : 'border-border bg-card')}>
              {n} SMS
            </button>
          ))}
        </div>
        <label className="block max-w-xs">
          <span className="block text-sm font-medium mb-1">{tr('Number of SMS')}</span>
          <input type="number" min={1} max={100000} inputMode="numeric" value={qty || ''}
            onChange={(e) => setQty(Math.floor(Number(e.target.value)))}
            className="w-full h-10 rounded-lg border border-border bg-background px-3 text-sm" />
        </label>
        <Row label={tr('{{n}} SMS × ₹{{rate}}', { n: qtyValid ? qty : 0, rate: rate.toFixed(2) })}
          value={rupees(qtyValid ? qty * rate : 0)} strong />
        {qtyValid && (
          <UpiPayPanel
            key={`sms-${qty}`}
            kind="sms" quantity={qty} amount={Math.round(qty * rate * 100) / 100} note={plan.pay.smsNote}
            payeeName={plan.pay.payeeName} upiIds={plan.pay.upiIds} onClaimed={load}
            online={plan.pay.online} onlineMode={plan.pay.onlineMode} gateways={plan.pay.gateways}
          />
        )}
      </Section>

      <RenewSection plan={plan} onChanged={load} />
      <PaymentHistory payments={plan.payments} />
    </div>
  );
}
