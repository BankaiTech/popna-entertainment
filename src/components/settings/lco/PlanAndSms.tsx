/**
 * Settings > Plan & SMS (owner / manager).
 * Subscription + renewal, SMS used this month, a live estimate of SMS needed per month
 * (from today's customers and reminder settings), buying SMS, and payment history.
 */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CalendarClock, MessageSquare, Calculator, Receipt, AlertTriangle, RefreshCw, CheckCircle2, XCircle, Clock, X } from 'lucide-react';
import { PAYMENTS_CHANGED_EVENT, platformBillingApi, type MyPlan, type PlatformPayment } from '@/api/platformBilling';
import UpiPayPanel, { StoreAppNotice } from '@/components/billing/UpiPayPanel';
import { isStoreApp } from '@/lib/storeApp';
import { formatDateIN, formatDateTimeIN } from '@/lib/subscription';
import { clearPayResult, readPayResult } from '@/lib/paymentResult';
import { useLt } from '@/lib/lt';
import { useToastMessage } from '@/lib/useToastMessage';
import { cn } from '@/lib/utils';
import SmsStoppedNote from '@/components/SmsStoppedNote';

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

/** Result of the last payment (set when the gateway / UPI claim comes back). Shown once, until closed. */
function PaymentResultBanner({ end, payments }: { end: string | null; payments: PlatformPayment[] }) {
  const tr = useLt();
  const [saved, setR] = useState(readPayResult);
  // "Waiting" / "being confirmed": follow the payment itself once LCO Desk approves or rejects it.
  let r = saved;
  if (saved && (saved.status === 'pending' || saved.status === 'checking')) {
    const p = payments
      .filter((x) => x.kind === saved.kind && new Date(x.createdAt).getTime() >= saved.at - 10 * 60 * 1000
        && (saved.quantity == null || x.quantity === saved.quantity)
        && (saved.planCustomers == null || (x.planCustomers ?? null) === saved.planCustomers))
      .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())[0];
    if (p?.status === 'approved') r = { ...saved, status: 'paid', planCustomers: p.planCustomers ?? saved.planCustomers };
    else if (p?.status === 'rejected') r = { ...saved, status: 'failed' };
  }
  const upiRejected = saved?.status === 'pending' && r?.status === 'failed';
  useEffect(() => {
    const again = () => setR(readPayResult());
    window.addEventListener(PAYMENTS_CHANGED_EVENT, again);
    return () => window.removeEventListener(PAYMENTS_CHANGED_EVENT, again);
  }, []);
  if (!r) return null;
  const close = () => { clearPayResult(); setR(null); };
  const tone = r.status === 'paid' ? 'bg-green-50 dark:bg-green-900/20 text-green-900 dark:text-green-200 border-green-200 dark:border-green-900'
    : r.status === 'failed' ? 'bg-red-50 dark:bg-red-900/20 text-red-900 dark:text-red-200 border-red-200 dark:border-red-900'
      : 'bg-amber-50 dark:bg-amber-900/20 text-amber-900 dark:text-amber-200 border-amber-200 dark:border-amber-900';
  const Icon = r.status === 'paid' ? CheckCircle2 : r.status === 'failed' ? XCircle : Clock;
  let text: string;
  if (r.status === 'paid') {
    text = r.kind === 'sms'
      ? tr('Payment received. {{n}} SMS added.', { n: r.quantity ?? 0 })
      : r.planCustomers
        ? tr('Payment received. Plan for up to {{n}} customers active till {{date}}.', { n: r.planCustomers.toLocaleString('en-IN'), date: end ? formatDateIN(end) : '-' })
        : tr('Payment received. Active till {{date}}.', { date: end ? formatDateIN(end) : '-' });
  } else if (upiRejected) {
    text = tr('LCO Desk could not confirm this UPI payment. See the note under Your payments to LCO Desk.');
  } else if (r.status === 'failed') {
    text = tr('Payment not completed. Nothing was charged. You can try again.');
  } else if (r.status === 'checking') {
    text = tr('Payment is being confirmed. Check again in a few minutes.');
  } else {
    text = tr('Waiting for LCO Desk to check your UPI payment. Usually within a few hours.');
  }
  return (
    <div role="status" className={cn('flex items-start gap-2 rounded-lg border p-3 text-sm', tone)}>
      <Icon className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
      <p className="flex-1">{text}</p>
      <button type="button" onClick={close} aria-label={tr('Close')} className="shrink-0 opacity-80 hover:opacity-100">
        <X className="w-4 h-4" />
      </button>
    </div>
  );
}

/** Renewing happens on the pricing page (pick a plan and period, pay there). This shows where things stand. */
export function RenewSection({ plan }: { plan: MyPlan; onChanged?: () => void }) {
  const tr = useLt();
  const pp = plan.subscription.plan;
  // Monthly fee = the plan they pay for now (or the one for their customers); special fee from the server.
  const nowPlan = (pp?.choices ?? []).find((c) => c.current)
    ?? (pp?.choices ?? []).find((c) => c.planCustomers === pp?.nextPlanCustomers);
  const oneMonth = nowPlan
    ? nowPlan.options.find((o) => o.months === 1)
    : (plan.subscription.renewalOptions ?? []).find((o) => o.months === 1);
  const canRenew = pp?.basis === 'customers' || (plan.subscription.renewalOptions ?? []).length > 0;
  const state = plan.subscription.state;
  const firstPayment = !!plan.subscription.awaitingFirstPayment;
  const stateLabel = firstPayment ? tr('Waiting for payment')
    : state === 'expired' ? tr('Expired') : state === 'not_started' ? tr('Not started') : tr('Active');

  return (
    <Section icon={CalendarClock} title={tr('LCO Desk subscription')}>
      <PaymentResultBanner end={plan.subscription.end} payments={plan.payments ?? []} />
      <div className="space-y-2">
        <Row label={tr('Status')} value={
          <span className={cn('px-2 py-0.5 rounded-full text-xs font-medium',
            state === 'active' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300'
              : firstPayment ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300'
              : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300')}>{stateLabel}</span>
        } />
        {!firstPayment && <Row label={tr('Valid till')} value={plan.subscription.end ? formatDateIN(plan.subscription.end) : '-'} />}
        {plan.subscription.daysLeft != null && plan.subscription.daysLeft >= 0 && (
          <Row label={tr('Days left')} value={plan.subscription.daysLeft} />
        )}
        <Row label={tr('Monthly fee')} value={oneMonth ? rupees(oneMonth.amount) : tr('Not set')} />
        {pp && pp.basis === 'special' && <Row label={tr('Price')} value={tr('Special price')} />}
        {pp && pp.basis === 'customers' && (
          <>
            {pp.planCustomers != null && (
              <Row label={tr('Your plan')} value={tr('Up to {{n}} customers', { n: pp.planCustomers.toLocaleString('en-IN') })} />
            )}
            <Row label={tr('Active customers')} value={pp.activeCustomers.toLocaleString('en-IN')} />
            {!firstPayment && <Row label={tr('SMS included every month')} value={pp.smsIncluded.toLocaleString('en-IN')} />}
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
            : tr(firstPayment ? 'Your plan: ₹{{amount}} / month for up to {{max}} customers, with {{sms}} SMS included every month.'
              : 'From your next renewal: ₹{{amount}} / month for up to {{max}} customers, with {{sms}} SMS included every month.', {
              amount: Number(pp.nextMonthly).toLocaleString('en-IN'), max: pp.nextPlanCustomers.toLocaleString('en-IN'),
              sms: pp.nextSms.toLocaleString('en-IN') })}
        </p>
      )}
      {pp?.basis === 'customers' && (
        <p className="text-xs text-muted-foreground">
          {tr('Price is by customers and is checked when you renew. Counted: active customers, plus any that paid in the last {{days}} days.', { days: pp.countedNoteDays })}
        </p>
      )}

      {isStoreApp() ? (
        <StoreAppNotice />
      ) : canRenew ? (
        <Link to="/renew" className="flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
          <RefreshCw className="w-4 h-4" aria-hidden /> {firstPayment ? tr('Choose plan and pay') : tr('Renew')}
          <span className="hidden sm:inline font-normal opacity-90">· {tr('Pick a plan and pay')}</span>
        </Link>
      ) : (
        <p className="text-sm text-muted-foreground">{tr('Your monthly fee is not set yet. Contact LCO Desk to renew.')}</p>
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
  const [error, setError] = useToastMessage('error');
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
      <SmsStoppedNote />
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

      {!isStoreApp() && (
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
      )}

      <RenewSection plan={plan} onChanged={load} />
      <PaymentHistory payments={plan.payments} />
    </div>
  );
}
