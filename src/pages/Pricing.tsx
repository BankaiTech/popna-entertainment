// Public pricing page (no login): plans by number of customers, SMS included, every feature in every plan.
// Prices come from GET /api/pricing (the same numbers the server charges); built-in defaults show until then.
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { isInstalledApp } from '@/lib/installedApp';
import {
  Banknote, Bluetooth, Check, Languages, MapPin, MessageSquare, QrCode, Smartphone, Users, WifiOff, X,
} from 'lucide-react';
import { useLt } from '@/lib/lt';
import { cn } from '@/lib/utils';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import Logo from '@/components/Logo';
import { DEFAULT_PRICES, MONTH_CHOICES, fetchPrices, quote, signupSize, type Months, type PriceList } from '@/api/pricing';
import { platformBillingApi, type MyPlan } from '@/api/platformBilling';
import { useAuthStore } from '@/store/useAuthStore';
import { formatDateIN } from '@/lib/subscription';
import { savePayResult } from '@/lib/paymentResult';
import UpiPayPanel, { StoreAppNotice } from '@/components/billing/UpiPayPanel';
import { isStoreApp } from '@/lib/storeApp';

const inr = (n: number) => `₹${Math.round(n).toLocaleString('en-IN')}`;
const num = (n: number) => n.toLocaleString('en-IN');
const signupLink = (customers: number) => `/login?signup=1&size=${signupSize(customers)}`;

const PLAN_NAMES = ['Starter', 'Growth', 'Pro'];

export default function Pricing() {
  const tr = useLt();
  const [list, setList] = useState<PriceList>(DEFAULT_PRICES);
  const [months, setMonths] = useState<Months>(12);
  const [count, setCount] = useState('1500');
  const navigate = useNavigate();
  const { isAuthenticated, role } = useAuthStore();
  // Logged in as owner / manager: show their plan and let them pay for one (opened from Plan & SMS > Renew).
  const canRenew = isAuthenticated && role === 'admin';
  const isStaff = isAuthenticated && (role === 'admin' || role === 'employee');
  const [mine, setMine] = useState<MyPlan | null>(null);

  useEffect(() => {
    document.title = 'LCO Desk – Pricing';
    fetchPrices().then(setList).catch(() => { /* keep the built-in prices */ });
  }, []);
  useEffect(() => {
    if (!canRenew) return;
    platformBillingApi.myPlan().then((p) => {
      setMine(p);
      const n = p.subscription.plan?.activeCustomers;
      if (n != null) setCount(String(n));
    }).catch(() => setMine(null));
  }, [canRenew]);

  const pp = mine?.subscription.plan;
  const choiceFor = (customers: number) => pp?.choices?.find((c) => c.planCustomers === customers);
  // Pay sheet (on this page). The amount shown is the server's own price; the server works it out again on payment.
  const [pay, setPay] = useState<null | { planCustomers: number | null; months: Months; amount: number; sms: number | null }>(null);
  const payFor = (customers: number) => {
    const opt = choiceFor(customers)?.options.find((o) => o.months === months);
    if (!opt) return;
    setPay({ planCustomers: customers, months, amount: Number(opt.amount), sms: choiceFor(customers)!.sms });
  };
  const special = pp?.basis === 'special' ? mine?.subscription.renewalOptions ?? [] : [];
  const specialOpt = special.find((o) => o.months === months);
  const payDone = (how?: 'upi' | 'online') => {
    if (how === 'upi') savePayResult({ status: 'pending', kind: 'renewal', quantity: pay?.months, planCustomers: pay?.planCustomers });
    setPay(null);
    navigate('/admin/settings?tab=plan');
  };

  const periodLabel = (m: Months) => (m === 1 ? tr('Monthly') : tr('{{n}} months', { n: m }));
  const calc = useMemo(() => quote(list, Number(count) || 0, months), [list, count, months]);
  const top = list.tiers[list.tiers.length - 1];

  const everyPlan = [
    tr('Bill and collect for cable TV and internet customers'),
    tr('Collection by agents with GPS location'),
    tr('Printed receipts with Bluetooth printers, in Tamil too'),
    tr('Receipts by SMS and WhatsApp'),
    tr('Automatic due reminders by SMS'),
    tr('Customer app: dues, payment history, complaints'),
    tr('Complaints with technician and map location'),
    tr('Cut-off list for unpaid customers'),
    tr('Stock with barcode, sales and purchase'),
    tr('Reports, staff roles and audit trail'),
  ];

  const different = [
    { icon: MessageSquare, title: tr('SMS included in the price'),
      text: tr('Every plan includes SMS for receipts and reminders. No separate SMS bill until you use them up.') },
    { icon: QrCode, title: tr('Receipts no one can fake'),
      text: tr('Every receipt has a QR code. Customers scan it to check the payment is real.') },
    { icon: Banknote, title: tr('Cash with staff, tracked'),
      text: tr('See how much cash each agent holds, and every handover from agent to manager to owner.') },
    { icon: WifiOff, title: tr('Works without internet'),
      text: tr('Agents collect and print receipts with no signal. Payments sync when the phone is back online.') },
    { icon: Bluetooth, title: tr('Tamil receipts from any Bluetooth printer'),
      text: tr('Print clear Tamil receipts straight from the phone, with no extra printer app.') },
    { icon: Languages, title: tr('6 languages'),
      text: tr('Tamil, English, Hindi, Telugu, Kannada and Malayalam. Each staff member picks their own.') },
    { icon: MapPin, title: tr('Live map of field staff'),
      text: tr('See where agents and technicians are while on duty, and where each payment was collected.') },
    { icon: Smartphone, title: tr('No installation needed'),
      text: tr('Works in the browser on any phone or computer. Add it to the home screen like an app.') },
  ];

  const faqs = [
    { q: tr('How are customers counted?'),
      a: tr('Active customers, plus any that paid in the last {{days}} days. The count is checked when you renew.', { days: list.countedNoteDays }) },
    { q: tr('What if I use more SMS than included?'),
      a: tr('Buy extra SMS at ₹{{rate}} each. Unused paid SMS do not expire.', { rate: list.extraSmsRate.toFixed(2) }) },
    { q: tr('My customers grew. What happens?'),
      a: tr('Nothing changes until your plan ends. At your next renewal you move to the plan for your new count.') },
    { q: tr('Can my customers pay online?'),
      a: tr('Yes. We can connect a payment gateway so customers pay from the app. Gateway charges apply.') },
  ];

  if (isStoreApp()) {
    return (
      <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950 p-6 flex flex-col items-center justify-center gap-4 text-center">
        <Logo size="sm" />
        <StoreAppNotice />
        <Link to={canRenew ? '/admin/settings?tab=plan' : '/login'} className="text-sm font-medium text-primary underline">{tr('Back')}</Link>
      </div>
    );
  }

  return (
    <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950 text-foreground">
      <header className="sticky top-0 z-10 bg-slate-50/90 dark:bg-slate-950/90 backdrop-blur border-b border-border">
        <div className="max-w-6xl mx-auto px-4 h-14 flex items-center justify-between gap-3">
          <a href={isInstalledApp() ? '/login' : '/'} aria-label="LCO Desk"><Logo size="sm" /></a>
          <div className="flex items-center gap-2">
            <LanguageSwitcher />
            {isStaff ? (
              <Link to={canRenew ? '/admin/settings?tab=plan' : '/admin/dashboard'}
                className="text-sm font-medium px-3 py-1.5 rounded-md border border-border bg-card hover:bg-muted">
                {tr('Back to app')}
              </Link>
            ) : (
              <Link to="/login?next=/renew" className="text-sm font-medium px-3 py-1.5 rounded-md border border-border bg-card hover:bg-muted">
                {tr('Log in')}
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 pb-16">
        <section className="text-center pt-10 pb-8">
          <h1 className="text-3xl sm:text-4xl font-bold tracking-tight">{tr('Simple prices. Every feature in every plan.')}</h1>
          <p className="mt-3 text-muted-foreground max-w-2xl mx-auto">
            {tr('Pay by the number of customers you have. SMS for receipts and reminders are included.')}
          </p>

          <div role="tablist" aria-label={tr('Billing period')}
            className="mt-6 inline-flex flex-wrap justify-center gap-1 rounded-full border border-border bg-card p-1">
            {MONTH_CHOICES.map((m) => (
              <button key={m} type="button" role="tab" aria-selected={months === m} onClick={() => setMonths(m)}
                className={cn('rounded-full px-4 py-1.5 text-sm font-medium transition-colors',
                  months === m ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>
                {periodLabel(m)}
                {m === 12 && (
                  <span className={cn('ml-1.5 text-xs font-semibold', months === m ? 'text-primary-foreground' : 'text-green-700 dark:text-green-400')}>
                    {tr('Pay for 10, get 2 free')}
                  </span>
                )}
              </button>
            ))}
          </div>
        </section>

        {canRenew && pp && mine && (
          <div className="mb-6 rounded-xl border border-blue-200 dark:border-blue-900 bg-blue-50 dark:bg-blue-950/50 p-4 text-sm text-blue-900 dark:text-blue-100 flex flex-wrap gap-x-4 gap-y-1">
            <span>{tr('You have {{n}} customers', { n: num(pp.activeCustomers) })}</span>
            {pp.planCustomers != null && <span>· {tr('Your plan')}: {tr('Up to {{n}} customers', { n: num(pp.planCustomers) })}</span>}
            {mine.subscription.end && <span>· {tr('Valid till')} {formatDateIN(mine.subscription.end)}</span>}
          </div>
        )}
        {canRenew && pp?.basis === 'special' && (
          <section className="mb-6 rounded-2xl border-2 border-primary bg-card p-6 flex flex-wrap items-center justify-between gap-4" aria-label={tr('Your special price')}>
            <div>
              <span className="rounded-full bg-primary px-3 py-0.5 text-xs font-semibold text-primary-foreground">{tr('Your special price')}</span>
              <p className="mt-3 text-3xl font-bold tracking-tight">
                {specialOpt ? inr(Number(specialOpt.amount) / months) : '-'}<span className="text-base font-normal text-muted-foreground"> {tr('/ month')}</span>
              </p>
              {specialOpt && months > 1 && (
                <p className="text-sm text-muted-foreground">{tr('{{total}} billed every {{n}} months', { total: inr(Number(specialOpt.amount)), n: months })}</p>
              )}
              <p className="mt-1 text-sm text-muted-foreground">{tr('Agreed with LCO Desk. Plans below are for information.')}</p>
            </div>
            {specialOpt ? (
              <button type="button" onClick={() => setPay({ planCustomers: null, months, amount: Number(specialOpt.amount), sms: null })}
                className="rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
                {tr('Pay {{amount}}', { amount: inr(Number(specialOpt.amount)) })}
              </button>
            ) : (
              <p className="text-sm text-muted-foreground">{tr('Your monthly fee is not set yet. Contact LCO Desk to renew.')}</p>
            )}
          </section>
        )}
        {pay && mine && (
          <div className="fixed inset-0 z-[60] bg-black/50 flex items-end sm:items-center justify-center" onClick={() => setPay(null)}>
            <div role="dialog" aria-modal="true" aria-label={tr('Renew')} onClick={(e) => e.stopPropagation()}
              className="w-full sm:max-w-md max-h-[90dvh] overflow-y-auto rounded-t-2xl sm:rounded-2xl bg-background p-5 space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-lg font-semibold">
                    {pay.planCustomers
                      ? `${tr(PLAN_NAMES[list.tiers.findIndex((t) => t.customers === pay.planCustomers)] ?? 'Enterprise')} · ${tr('Up to {{n}} customers', { n: num(pay.planCustomers) })}`
                      : tr('Your special price')}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {pay.months === 1 ? tr('1 month') : tr('{{n}} months', { n: pay.months })}
                    {pay.months === 12 && pay.planCustomers ? ` · ${tr('Pay for 10, get 2 free')}` : ''}
                    {pay.sms ? ` · ${tr('{{n}} SMS included every month', { n: num(pay.sms) })}` : ''}
                  </p>
                </div>
                <button type="button" onClick={() => setPay(null)} aria-label={tr('Close')} className="p-1 rounded hover:bg-muted"><X className="w-5 h-5" /></button>
              </div>
              <div className="flex items-baseline justify-between border-y border-border py-3">
                <span className="text-sm text-muted-foreground">{tr('Amount to pay')}</span>
                <span className="text-2xl font-bold">{inr(pay.amount)}</span>
              </div>
              <p className="text-xs text-muted-foreground">
                {mine.subscription.state === 'expired'
                  ? tr('Starts today. The new SMS start as soon as the payment is received.')
                  : tr('Added after your current end date. The new SMS start as soon as the payment is received.')}
              </p>
              <UpiPayPanel key={`${pay.planCustomers ?? 'fee'}-${pay.months}`}
                kind="renewal" quantity={pay.months} amount={pay.amount} planCustomers={pay.planCustomers}
                note={mine.pay.renewalNote} payeeName={mine.pay.payeeName} upiIds={mine.pay.upiIds}
                online={mine.pay.online} onlineMode={mine.pay.onlineMode} gateways={mine.pay.gateways}
                onClaimed={payDone} />
            </div>
          </div>
        )}
        {isAuthenticated && role === 'employee' && (
          <p className="mb-6 text-center text-sm text-muted-foreground">{tr('Only the owner or a manager can renew.')}</p>
        )}

        <section className="grid gap-4 md:grid-cols-3" aria-label={tr('Plans')}>
          {list.tiers.map((t, i) => {
            const q = quote(list, t.customers, months);
            const ch = choiceFor(t.customers);
            const renewMode = canRenew && pp?.basis === 'customers' && !!ch;
            const yours = renewMode && (ch!.current || (pp!.planCustomers == null && pp!.nextPlanCustomers === t.customers));
            const tooSmall = renewMode && !ch!.allowed;
            const popular = renewMode ? yours : i === 1;
            return (
              <div key={t.customers}
                className={cn('relative rounded-2xl border bg-card p-6 flex flex-col',
                  popular ? 'border-primary ring-2 ring-primary/30 shadow-md' : 'border-border',
                  tooSmall && 'bg-muted/40')}>
                {popular && (
                  <span className="absolute -top-3 left-6 rounded-full bg-primary px-3 py-0.5 text-xs font-semibold text-primary-foreground">
                    {renewMode ? (ch!.current ? tr('Your plan') : tr('For your customers')) : tr('Most popular')}
                  </span>
                )}
                <h2 className="text-lg font-semibold">{tr(PLAN_NAMES[i] ?? `Plan ${i + 1}`)}</h2>
                <p className="text-sm text-muted-foreground">{tr('Up to {{n}} customers', { n: num(t.customers) })}</p>
                <div className="mt-4 flex items-baseline gap-1">
                  <span className="text-4xl font-bold tracking-tight">{inr(q.perMonth)}</span>
                  <span className="text-muted-foreground">{tr('/ month')}</span>
                </div>
                <p className="mt-1 min-h-[2.5rem] text-sm text-muted-foreground">
                  {months === 1
                    ? tr('Billed monthly')
                    : tr('{{total}} billed every {{n}} months', { total: inr(q.total), n: months })}
                  {q.save > 0 && (
                    <span className="block font-medium text-green-700 dark:text-green-400">{tr('You save {{amount}}', { amount: inr(q.save) })}</span>
                  )}
                </p>
                <ul className="mt-4 space-y-2 text-sm flex-1">
                  <li className="flex gap-2"><MessageSquare className="w-4 h-4 mt-0.5 text-primary shrink-0" />
                    <span><b>{tr('{{n}} SMS included every month', { n: num(t.sms) })}</b></span></li>
                  <li className="flex gap-2"><Users className="w-4 h-4 mt-0.5 text-primary shrink-0" />
                    <span>{tr('All staff: owner, managers, agents, technicians')}</span></li>
                  <li className="flex gap-2"><Check className="w-4 h-4 mt-0.5 text-primary shrink-0" />
                    <span>{tr('Every feature included')}</span></li>
                  <li className="flex gap-2"><Check className="w-4 h-4 mt-0.5 text-primary shrink-0" />
                    <span>{tr('About {{amount}} per customer a month', { amount: `₹${(q.perMonth / t.customers).toFixed(2)}` })}</span></li>
                </ul>
                {tooSmall ? (
                  <p className="mt-6 rounded-lg bg-amber-50 dark:bg-amber-950/40 px-3 py-2.5 text-center text-sm text-amber-900 dark:text-amber-200">
                    {tr('You have {{n}} customers', { n: num(pp!.activeCustomers) })}
                  </p>
                ) : renewMode ? (
                  <button type="button" onClick={() => payFor(t.customers)}
                    className={cn('mt-6 inline-flex justify-center rounded-lg px-4 py-2.5 text-sm font-semibold',
                      popular ? 'bg-primary text-primary-foreground hover:bg-primary/90'
                        : 'border border-border bg-background hover:bg-muted')}>
                    {tr('Pay {{amount}}', { amount: inr(q.total) })}
                  </button>
                ) : isStaff ? null : (
                  <>
                    <Link to={signupLink(t.customers)}
                      className={cn('mt-6 inline-flex justify-center rounded-lg px-4 py-2.5 text-sm font-semibold',
                        popular ? 'bg-primary text-primary-foreground hover:bg-primary/90'
                          : 'border border-border bg-background hover:bg-muted')}>
                      {tr('Get started')}
                    </Link>
                    <Link to="/login?next=/renew" className="mt-2 text-center text-xs text-primary hover:underline">
                      {tr('Already using LCO Desk? Log in to renew')}
                    </Link>
                  </>
                )}
              </div>
            );
          })}
        </section>

        <section className="mt-4 rounded-2xl border border-border bg-card p-6 grid gap-6 md:grid-cols-2 items-start">
          <div>
            <h2 className="text-lg font-semibold">{tr('Enterprise')}</h2>
            <p className="text-sm text-muted-foreground">{tr('More than {{n}} customers', { n: num(top.customers) })}</p>
            <p className="mt-3 text-2xl font-bold tracking-tight">
              {tr('{{base}} + {{extra}} per extra 100 customers', { base: inr(top.prices[1]), extra: inr(list.per100AboveTop) })}
              <span className="text-base font-normal text-muted-foreground"> {tr('/ month')}</span>
            </p>
            <p className="mt-2 text-sm text-muted-foreground">{tr('SMS included every month: one for each customer.')}</p>
          </div>

          <div className="rounded-xl bg-muted/50 p-4">
            <label htmlFor="pricing-count" className="block text-sm font-medium">{tr('Your number of customers')}</label>
            <input id="pricing-count" type="number" min={0} inputMode="numeric" value={count}
              onChange={(e) => setCount(e.target.value.replace(/[^0-9]/g, '').slice(0, 6))}
              className="mt-1.5 w-full rounded-md border border-border bg-background px-3 py-2 text-base" />
            <dl className="mt-3 grid grid-cols-2 gap-y-1.5 text-sm">
              <dt className="text-muted-foreground">{tr('Your plan')}</dt>
              <dd className="text-right font-medium">
                {calc.custom ? tr('Enterprise') : tr(PLAN_NAMES[list.tiers.indexOf(calc.tier!)] ?? '')}
                {' · '}{tr('Up to {{n}} customers', { n: num(calc.covers) })}
              </dd>
              <dt className="text-muted-foreground">{periodLabel(months)}</dt>
              <dd className="text-right font-semibold">{inr(calc.total)}</dd>
              <dt className="text-muted-foreground">{tr('Per month')}</dt>
              <dd className="text-right">{inr(calc.perMonth)}</dd>
              <dt className="text-muted-foreground">{tr('SMS included every month')}</dt>
              <dd className="text-right">{num(calc.sms)}</dd>
            </dl>
            {canRenew && pp?.basis === 'customers' && pp.choices?.some((c) => c.custom) ? (
              (() => {
                const own = pp.choices!.find((c) => c.custom)!;
                return (
                  <button type="button" onClick={() => payFor(own.planCustomers)}
                    className="mt-4 inline-flex w-full justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
                    {tr('Pay {{amount}}', { amount: inr(quote(list, own.planCustomers, months).total) })}
                  </button>
                );
              })()
            ) : !isStaff && (
              <Link to={signupLink(Number(count) || 0)}
                className="mt-4 inline-flex w-full justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
                {tr('Get started')}
              </Link>
            )}
          </div>
        </section>

        <p className="mt-4 text-center text-sm text-muted-foreground">
          {tr('Extra SMS: ₹{{rate}} each.', { rate: list.extraSmsRate.toFixed(2) })}
          {' '}{tr('Payment gateway charges, if you use one, are extra.')}
        </p>

        <section className="mt-14">
          <h2 className="text-2xl font-bold text-center">{tr('What makes LCO Desk different')}</h2>
          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {different.map(({ icon: Icon, title, text }) => (
              <div key={title} className="rounded-xl border border-border bg-card p-5">
                <Icon className="w-6 h-6 text-primary" aria-hidden />
                <h3 className="mt-3 font-semibold">{title}</h3>
                <p className="mt-1 text-sm text-muted-foreground">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-14 grid gap-8 lg:grid-cols-2">
          <div>
            <h2 className="text-2xl font-bold">{tr('Included in every plan')}</h2>
            <ul className="mt-4 grid gap-2 sm:grid-cols-2 text-sm">
              {everyPlan.map((f) => (
                <li key={f} className="flex gap-2"><Check className="w-4 h-4 mt-0.5 text-green-600 dark:text-green-400 shrink-0" />{f}</li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="text-2xl font-bold">{tr('Questions')}</h2>
            <dl className="mt-4 space-y-4">
              {faqs.map(({ q, a }) => (
                <div key={q}>
                  <dt className="font-semibold">{q}</dt>
                  <dd className="mt-1 text-sm text-muted-foreground">{a}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="mt-14 rounded-2xl bg-primary/10 p-6 text-center">
          <p className="font-semibold">{tr('Used by cable TV and broadband operators across India')}</p>
          {!isStaff && <Link to={signupLink(Number(count) || 0)}
            className="mt-4 inline-flex rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
            {tr('Get started')}
          </Link>}
        </section>
      </main>
    </div>
  );
}
