// Public pricing page (no login): plans by number of customers, SMS included, every feature in every plan.
// Prices come from GET /api/pricing (the same numbers the server charges); built-in defaults show until then.
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Banknote, Bluetooth, Check, Languages, MapPin, MessageSquare, QrCode, Smartphone, Users, WifiOff,
} from 'lucide-react';
import { useLt } from '@/lib/lt';
import { cn } from '@/lib/utils';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import Logo from '@/components/Logo';
import { DEFAULT_PRICES, MONTH_CHOICES, fetchPrices, quote, signupSize, type Months, type PriceList } from '@/api/pricing';

const inr = (n: number) => `₹${Math.round(n).toLocaleString('en-IN')}`;
const num = (n: number) => n.toLocaleString('en-IN');
const signupLink = (customers: number) => `/login?signup=1&size=${signupSize(customers)}`;

const PLAN_NAMES = ['Starter', 'Growth', 'Pro'];

export default function Pricing() {
  const tr = useLt();
  const [list, setList] = useState<PriceList>(DEFAULT_PRICES);
  const [months, setMonths] = useState<Months>(12);
  const [count, setCount] = useState('1500');

  useEffect(() => {
    document.title = 'LCO Desk – Pricing';
    fetchPrices().then(setList).catch(() => { /* keep the built-in prices */ });
  }, []);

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

  return (
    <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950 text-foreground">
      <header className="sticky top-0 z-10 bg-slate-50/90 dark:bg-slate-950/90 backdrop-blur border-b border-border">
        <div className="max-w-6xl mx-auto px-4 h-14 flex items-center justify-between gap-3">
          <Link to="/login" aria-label="LCO Desk"><Logo size="sm" /></Link>
          <div className="flex items-center gap-2">
            <LanguageSwitcher />
            <Link to="/login" className="text-sm font-medium px-3 py-1.5 rounded-md border border-border bg-card hover:bg-muted">
              {tr('Log in')}
            </Link>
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
                    {tr('2 months free')}
                  </span>
                )}
              </button>
            ))}
          </div>
        </section>

        <section className="grid gap-4 md:grid-cols-3" aria-label={tr('Plans')}>
          {list.tiers.map((t, i) => {
            const q = quote(list, t.customers, months);
            const popular = i === 1;
            return (
              <div key={t.customers}
                className={cn('relative rounded-2xl border bg-card p-6 flex flex-col',
                  popular ? 'border-primary ring-2 ring-primary/30 shadow-md' : 'border-border')}>
                {popular && (
                  <span className="absolute -top-3 left-6 rounded-full bg-primary px-3 py-0.5 text-xs font-semibold text-primary-foreground">
                    {tr('Most popular')}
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
                <Link to={signupLink(t.customers)}
                  className={cn('mt-6 inline-flex justify-center rounded-lg px-4 py-2.5 text-sm font-semibold',
                    popular ? 'bg-primary text-primary-foreground hover:bg-primary/90'
                      : 'border border-border bg-background hover:bg-muted')}>
                  {tr('Get started')}
                </Link>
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
            <Link to={signupLink(Number(count) || 0)}
              className="mt-4 inline-flex w-full justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
              {tr('Get started')}
            </Link>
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
          <p className="font-semibold">{tr('Trusted by Popna Entertainments, Chengalpattu')}</p>
          <Link to={signupLink(Number(count) || 0)}
            className="mt-4 inline-flex rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
            {tr('Get started')}
          </Link>
        </section>
      </main>
    </div>
  );
}
