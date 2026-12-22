// Public page opened by the QR on a printed / WhatsApp receipt: shows the receipt is genuine.
// No login. Shows only what is on the receipt itself, with the customer's name partly hidden.
import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import axios from 'axios';
import { BadgeCheck, Ban, Loader2, SearchX } from 'lucide-react';
import { env } from '@/lib/env';
import { useLt } from '@/lib/lt';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import Logo from '@/components/Logo';
import i18n from '@/i18n';

interface Verified {
  status: 'valid' | 'cancelled';
  receiptNo: string;
  amount: string;
  method: string;
  collectedAt: string;
  period: string;
  customer: string;
  operator: string;
  operatorPhone: string;
  operatorGstin?: string;
  /** Several packs paid together (broadband): every pack with its amount, and the total */
  packs?: { name: string; amount: string; receiptNo: string; cancelled: boolean }[];
  total?: string;
}

export default function VerifyReceipt() {
  const tr = useLt();
  const { code = '' } = useParams();
  const [data, setData] = useState<Verified | null>(null);
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>('loading');

  useEffect(() => {
    // Plain request (not the app's API client): works logged out, or logged in as staff or customer.
    axios.get(`${env.API_BASE_URL}/receipts/verify/${encodeURIComponent(code)}`, { timeout: 15_000 })
      .then((r) => {
        const d = r.data;
        setData({
          status: d.status, receiptNo: d.receipt_no, amount: d.amount, method: d.method, collectedAt: d.collected_at,
          period: d.period, customer: d.customer, operator: d.operator, operatorPhone: d.operator_phone, operatorGstin: d.operator_gstin || '',
          packs: Array.isArray(d.packs) && d.packs.length > 1
            ? d.packs.map((x: { name: string; amount: string; receipt_no: string; cancelled: boolean }) =>
              ({ name: x.name, amount: x.amount, receiptNo: x.receipt_no, cancelled: x.cancelled }))
            : undefined,
          total: d.total,
        });
        setState('ok');
      })
      .catch((e) => setState(axios.isAxiosError(e) && e.response?.status === 404 ? 'missing' : 'error'));
  }, [code]);

  const locale = `${(i18n.language || 'en').slice(0, 2)}-IN`;
  const valid = data?.status === 'valid';

  return (
    <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950 flex flex-col">
      <header className="flex items-center justify-between px-4 h-14 max-w-md mx-auto w-full">
        <Logo />
        <LanguageSwitcher />
      </header>
      <main className="flex-1 px-4 pb-10 max-w-md mx-auto w-full">
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 shadow-sm p-6 text-center">
          {state === 'loading' && (
            <p className="py-10 text-gray-600 inline-flex items-center gap-2"><Loader2 className="w-5 h-5 animate-spin" />{tr('Checking receipt…')}</p>
          )}
          {(state === 'missing' || state === 'error') && (
            <div className="py-6 space-y-3">
              <SearchX className="w-12 h-12 mx-auto text-red-600" />
              <h1 className="text-xl font-bold text-gray-900">{state === 'missing' ? tr('Receipt not found') : tr('Could not check now')}</h1>
              <p className="text-sm text-gray-600">
                {state === 'missing'
                  ? tr('This code does not match any receipt. If you paid money, ask your cable operator for a proper receipt.')
                  : tr('Please check your internet and try again.')}
              </p>
            </div>
          )}
          {state === 'ok' && data && (
            <div className="space-y-4">
              {valid ? <BadgeCheck className="w-14 h-14 mx-auto text-green-600" /> : <Ban className="w-14 h-14 mx-auto text-red-600" />}
              <div>
                <h1 className={`text-xl font-bold ${valid ? 'text-green-700 dark:text-green-400' : 'text-red-700 dark:text-red-400'}`}>
                  {valid ? tr('Genuine receipt') : tr('This receipt was cancelled')}
                </h1>
                <p className="text-sm text-gray-600 mt-1">{data.operator}</p>
                {data.operatorGstin && <p className="text-xs text-gray-500">GSTIN: {data.operatorGstin}</p>}
              </div>
              <p className={`text-4xl font-extrabold text-gray-900 ${valid ? '' : 'line-through'}`}>
                ₹{Number(data.packs ? data.total : data.amount).toLocaleString('en-IN')}
              </p>
              {data.packs && (
                <ul className="text-sm text-left border-t border-gray-100 dark:border-slate-800 pt-3 space-y-1.5">
                  {data.packs.map((x) => (
                    <li key={x.receiptNo} className={`flex justify-between gap-3 ${x.cancelled ? 'line-through text-gray-400' : 'text-gray-900'}`}>
                      <span className="min-w-0">{x.name} <span className="font-mono text-xs text-gray-500">{x.receiptNo}</span></span>
                      <span className="shrink-0 font-semibold">₹{Number(x.amount).toLocaleString('en-IN')}</span>
                    </li>
                  ))}
                </ul>
              )}
              <dl className="text-sm text-left grid grid-cols-2 gap-y-2 border-t border-gray-100 dark:border-slate-800 pt-4">
                <dt className="text-gray-500">{tr('Receipt')}</dt><dd className="font-mono text-right text-gray-900">{data.receiptNo}</dd>
                <dt className="text-gray-500">{tr('Customer')}</dt><dd className="text-right text-gray-900">{data.customer}</dd>
                {!data.packs && (<>
                  <dt className="text-gray-500">{tr('For month')}</dt>
                  <dd className="text-right text-gray-900">{new Date(`${data.period}-01T00:00:00`).toLocaleDateString(locale, { month: 'long', year: 'numeric' })}</dd>
                </>)}
                <dt className="text-gray-500">{tr('Date')}</dt>
                <dd className="text-right text-gray-900">{new Date(data.collectedAt).toLocaleString(locale, { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })}</dd>
                <dt className="text-gray-500">{tr('Mode')}</dt><dd className="text-right text-gray-900">{data.method === 'cash' ? tr('Cash') : data.method === 'online' ? tr('Online') : data.method.toUpperCase()}</dd>
              </dl>
              {data.operatorPhone && (
                <a href={`tel:+91${data.operatorPhone}`} className="block text-sm font-medium text-blue-700 dark:text-blue-300">
                  {tr('Questions? Call {{phone}}', { phone: data.operatorPhone })}
                </a>
              )}
            </div>
          )}
        </div>
        <p className="mt-4 text-center text-xs text-gray-500">{tr('Receipts made with LCO Desk can be checked here.')}</p>
      </main>
    </div>
  );
}
