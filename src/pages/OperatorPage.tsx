// Public business page of a cable / broadband operator: lcodesk.in/o/<code>. Backend: orgs/public_page.py.
// Made for payment gateway KYC (Cashfree checks the merchant's website): legal name, contact, prices, policies.
// Policies are in English on purpose: one legal text, the one the gateway reviews.
import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import axios from 'axios';
import { Mail, MapPin, Phone } from 'lucide-react';
import { env } from '@/lib/env';
import { toCamelCase } from '@/lib/apiHelpers';

interface PageData {
  code: string;
  name: string;
  legalName: string;
  address: string;
  phone: string;
  email: string;
  gstin: string;
  services: string[];
  onlinePayments: boolean;
  plans: { provider: string; name: string; category: string; price: string; gstIncluded: boolean }[];
}

const SERVICE = (c: string) => (c === 'internet' ? 'Broadband internet' : c === 'cable' ? 'Cable TV' : c);
const SERVICE_IN_TEXT = (c: string) => (c === 'internet' ? 'broadband internet' : c === 'cable' ? 'cable TV' : c);
const rupees = (v: string) => `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-16">
      <h2 className="text-lg font-bold text-gray-900 dark:text-gray-100 mb-2">{title}</h2>
      <div className="space-y-2 text-sm leading-6 text-gray-700 dark:text-gray-300">{children}</div>
    </section>
  );
}

export default function OperatorPage() {
  const { code = '' } = useParams();
  const [d, setD] = useState<PageData | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    // Business details are public on purpose, but not for search engines.
    const meta = document.createElement('meta');
    meta.name = 'robots';
    meta.content = 'noindex';
    document.head.appendChild(meta);
    axios.get(`${env.API_BASE_URL}/operators/${encodeURIComponent(code)}/page`, { timeout: 15_000 })
      .then((r) => { const x = toCamelCase(r.data) as PageData; setD(x); document.title = `${x.name} | Cable & broadband`; })
      .catch(() => setMissing(true));
    return () => { meta.remove(); };
  }, [code]);

  if (missing) {
    return <main className="min-h-[100dvh] grid place-items-center p-6 text-gray-600">Page not found.</main>;
  }
  if (!d) {
    return <main className="min-h-[100dvh] grid place-items-center p-6 text-gray-500" role="status">Loading…</main>;
  }

  const name = d.name;
  const services = d.services.map(SERVICE).join(' and ') || 'Cable TV';
  const servicesInText = d.services.map(SERVICE_IN_TEXT).join(' and ') || 'cable TV';
  const updated = '15 December 2026';

  return (
    <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950">
      <header className="bg-white dark:bg-slate-900 border-b border-gray-200 dark:border-slate-800">
        <div className="max-w-3xl mx-auto px-4 py-6">
          <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white">{name}</h1>
          <p className="text-gray-600 dark:text-gray-300 mt-1">{services} service provider</p>
          <nav className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm font-medium text-blue-700 dark:text-blue-300">
            <a href="#plans">Plans &amp; prices</a><a href="#contact">Contact us</a><a href="#terms">Terms</a>
            <a href="#privacy">Privacy</a><a href="#refunds">Refund &amp; cancellation</a><a href="#delivery">Service delivery</a>
          </nav>
        </div>
      </header>

      <main className="max-w-3xl mx-auto px-4 py-8 space-y-8">
        <Section id="about" title="About us">
          <p>{name} provides {servicesInText} connections to homes and businesses in its area.
            Customers pay monthly for the plan they choose{d.onlinePayments ? ', in cash, by UPI, or online by scanning the QR sticker on their set-top box' : ''}.</p>
          {d.legalName && <p>{name} is owned and run by {d.legalName}.</p>}
        </Section>

        <Section id="plans" title="Plans & prices">
          {d.plans.length === 0 ? <p>Please contact us for current plans and prices.</p> : (
            <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-slate-700">
              <table className="w-full text-left text-sm">
                <thead className="bg-gray-50 dark:bg-slate-800 text-gray-600 dark:text-gray-300">
                  <tr><th className="px-3 py-2">Plan</th><th className="px-3 py-2">Service</th><th className="px-3 py-2 text-right">Monthly price</th></tr>
                </thead>
                <tbody>
                  {d.plans.map((p, i) => (
                    <tr key={i} className="border-t border-gray-100 dark:border-slate-800">
                      <td className="px-3 py-2">{p.provider} {p.name}</td>
                      <td className="px-3 py-2">{SERVICE(p.category)}</td>
                      <td className="px-3 py-2 text-right whitespace-nowrap">{rupees(p.price)}{p.gstIncluded ? ' incl. GST' : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-xs text-gray-500">Prices can change when broadcasters or regulators change channel prices; customers are told before a change applies.</p>
        </Section>

        <Section id="contact" title="Contact us">
          <dl className="grid sm:grid-cols-[10rem_1fr] gap-x-4 gap-y-2">
            <dt className="text-gray-500">Business name</dt><dd className="font-medium text-gray-900 dark:text-gray-100">{name}</dd>
            {d.legalName && (<><dt className="text-gray-500">Legal name</dt><dd className="font-medium text-gray-900 dark:text-gray-100">{d.legalName}</dd></>)}
            {d.address && (<><dt className="text-gray-500">Address</dt>
              <dd className="inline-flex gap-1.5"><MapPin className="w-4 h-4 mt-1 shrink-0" aria-hidden="true" /><span className="whitespace-pre-line">{d.address}</span></dd></>)}
            {d.phone && (<><dt className="text-gray-500">Phone</dt>
              <dd><a className="inline-flex items-center gap-1.5 text-blue-700 dark:text-blue-300" href={`tel:+91${d.phone}`}><Phone className="w-4 h-4" aria-hidden="true" />{d.phone}</a></dd></>)}
            {d.email && (<><dt className="text-gray-500">Email</dt>
              <dd><a className="inline-flex items-center gap-1.5 text-blue-700 dark:text-blue-300 break-all" href={`mailto:${d.email}`}><Mail className="w-4 h-4" aria-hidden="true" />{d.email}</a></dd></>)}
            {d.gstin && (<><dt className="text-gray-500">GSTIN</dt><dd className="font-mono">{d.gstin}</dd></>)}
          </dl>
          <p>Office hours: Monday to Saturday, 9 AM to 7 PM. Complaints are taken by phone and attended by our technicians.</p>
        </Section>

        <Section id="terms" title="Terms of service">
          <p>These terms apply to {servicesInText} connections provided by {name}{d.legalName ? ` (${d.legalName})` : ''}.</p>
          <ul className="list-disc pl-5 space-y-1">
            <li>The monthly charge is as per the plan chosen by the customer. A bill is raised for each month (cable TV) or each renewal period (broadband).</li>
            <li>Payment is due by the due date on the bill. If a bill stays unpaid after the cut-off date, the service may be paused until it is paid.</li>
            <li>Every payment gets a receipt by SMS, with a QR code to check that the receipt is genuine.</li>
            <li>Online payments are processed securely by Cashfree Payments. We never see or store card or UPI PIN details.</li>
            <li>The set-top box, router and cables given with the connection must be kept safely and returned if the connection is closed, unless they were bought by the customer.</li>
            <li>Channel lists and channel prices follow the broadcasters and the rules of the Telecom Regulatory Authority of India (TRAI).</li>
          </ul>
        </Section>

        <Section id="privacy" title="Privacy policy">
          <p>We collect only what we need to provide and bill the service: your name, mobile number, address, connection and box details, and your payment history.</p>
          <ul className="list-disc pl-5 space-y-1">
            <li>We use these details to raise bills, send bill reminders and receipts by SMS, and attend to complaints.</li>
            <li>We do not sell or share your details with anyone for marketing.</li>
            <li>Online payment details (card, UPI, bank) are handled by Cashfree Payments and the banks; we do not store them.</li>
            <li>Our billing records are kept on secure servers with daily encrypted backups. To see or correct your details, contact us.</li>
          </ul>
        </Section>

        <Section id="refunds" title="Refund & cancellation policy">
          <ul className="list-disc pl-5 space-y-1">
            <li><b>Paid twice:</b> if the same bill is paid twice (for example in cash and also online), the extra online payment is refunded automatically to the same account or card within 5–7 working days.</li>
            <li><b>Money debited but payment failed:</b> the bank or Cashfree reverses it automatically, usually within 5–7 working days. If it does not, contact us with the transaction reference and we will follow it up.</li>
            <li><b>Wrong amount:</b> any amount paid above the bill is adjusted against the next bill or refunded on request within 7 working days.</li>
            <li><b>Monthly charges</b> for a period that has already started are not refundable.</li>
            <li><b>Cancelling the service:</b> tell us before your next billing date. No further bills are raised after that; any balance for the current period is payable. Equipment given with the connection is collected by our staff.</li>
          </ul>
        </Section>

        <Section id="delivery" title="Service delivery">
          <ul className="list-disc pl-5 space-y-1">
            <li>Services are delivered by cable / fibre connection at the customer's address. Nothing is shipped by post or courier.</li>
            <li>New connections are installed within 3 working days of booking, subject to the area being covered.</li>
            <li>Monthly payments are applied at once: the receipt is sent by SMS and the connection stays active for the paid period.</li>
          </ul>
        </Section>

        <p className="text-xs text-gray-500 border-t border-gray-200 dark:border-slate-800 pt-4">
          Last updated: {updated}. Billing and receipts by LCO Desk (lcodesk.in) on behalf of {name}.
        </p>
      </main>
    </div>
  );
}
