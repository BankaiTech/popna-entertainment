// Customer app: "Pay ₹X online" to the operator's own Cashfree merchant (full balance only), and the result
// after Cashfree sends the customer back (?order_id=...). Server: portal/views.py pay, billing/online.py.
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { CheckCircle2, Clock, Loader2, RotateCcw, XCircle } from 'lucide-react';
import { customerPortalApi, type PortalPayInfo } from '@/api/customerPortal';
import type { OrderView } from '@/api/onlinePay';
import { startCheckout } from '@/lib/payHandoff';
import PackPicker, { defaultPicks, packsTotal } from '@/components/PackPicker';
import ReceiptButton from './ReceiptButton';
import { useLt } from '@/lib/lt';
import { fmtDate, rupees } from './portalShared';

const POLL_MS = 2500;
const POLL_FOR_MS = 120_000;

/** internet: broadband may also renew early (last 15 days before expiry), even with no bill yet. */
export default function PayOnline({ unpaid, internet = false, onPaid }: { unpaid: boolean; internet?: boolean; onPaid: () => void }) {
  const tr = useLt();
  const [params, setParams] = useSearchParams();
  const returnedOrder = params.get('order_id');
  const [info, setInfo] = useState<PortalPayInfo | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState('');
  const [result, setResult] = useState<OrderView | null>(null);
  const [checking, setChecking] = useState(!!returnedOrder);
  const pollStart = useRef(0);
  const [picked, setPicked] = useState<string[]>([]);
  const hasPacks = !!info?.packs && info.packs.length > 1;
  const amount = hasPacks ? String(packsTotal(info!.packs!, picked)) : info?.amount || '0';

  useEffect(() => {
    if (!unpaid && !internet) { setInfo(null); return; }
    customerPortalApi.payInfo()
      .then((d) => { setInfo(d); setPicked(defaultPicks(d.packs)); })
      .catch(() => setInfo({ state: 'unavailable' }));
  }, [unpaid, internet]);

  // Back from Cashfree: ask until LCO Desk (which asks Cashfree) has an answer.
  const check = useCallback(async (orderId: string) => {
    try {
      const r = await customerPortalApi.payStatus(orderId);
      setResult(r);
      if (r.status === 'created' && Date.now() - pollStart.current < POLL_FOR_MS) {
        setTimeout(() => check(orderId), POLL_MS);
        return;
      }
      setChecking(false);
      if (r.status === 'paid') onPaid();
    } catch {
      setChecking(false);
    }
  }, [onPaid]);

  useEffect(() => {
    if (!returnedOrder) return;
    pollStart.current = Date.now();
    setChecking(true);
    check(returnedOrder);
  }, [returnedOrder, check]);

  const dismiss = () => {
    if (result?.status === 'paid') onPaid();
    setResult(null);
    params.delete('order_id');
    setParams(params, { replace: true });
  };

  const pay = async () => {
    setStarting(true);
    setStartError('');
    try {
      const o = await customerPortalApi.startPay(hasPacks ? picked : undefined);
      const out = await startCheckout(o.paymentSessionId, o.mode);
      if (out.how === 'closed') {  // installed app: Cashfree's popup closed
        if (!out.finished) {
          const r = await customerPortalApi.payStatus(o.orderId).catch(() => null);
          if (!r || r.status === 'created') {
            setStartError(tr('Payment not completed. If money was taken from your account, it will show here within a few minutes.'));
            setStarting(false);
            return;
          }
        }
        setStarting(false);
        params.set('order_id', o.orderId);
        setParams(params, { replace: true });
      }
    } catch (e) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      setStartError(tr(msg || 'Could not start the payment. Please try again in a minute.'));
      setStarting(false);
    }
  };

  // ── result of a payment that just came back ──
  if (returnedOrder && (checking || result)) {
    const s = result?.status;
    const box = 'rounded-2xl border p-4 flex gap-3 items-start';
    if (checking || s === 'created') {
      return (
        <div className={`${box} border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-900`} role="status">
          {checking ? <Loader2 className="w-6 h-6 animate-spin text-blue-600 shrink-0" /> : <Clock className="w-6 h-6 text-amber-500 shrink-0" />}
          <div className="text-sm">
            <p className="font-semibold">{checking ? tr('Checking your payment…') : tr('Still confirming your payment')}</p>
            {!checking && <p className="text-gray-600 dark:text-gray-300 mt-1">{tr('If money left your account, you will get an SMS receipt within a few minutes. Please do not pay again.')}</p>}
            {!checking && <button type="button" onClick={dismiss} className="mt-2 text-blue-600 dark:text-blue-400 font-medium">{tr('Back')}</button>}
          </div>
        </div>
      );
    }
    if (s === 'paid') {
      return (
        <div className={`${box} border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/40`} role="status">
          <CheckCircle2 className="w-6 h-6 text-emerald-600 shrink-0" />
          <div className="text-sm">
            <p className="font-semibold text-emerald-800 dark:text-emerald-200">{tr('Payment received')} · {rupees(result!.amount)}</p>
            <p className="text-gray-700 dark:text-gray-300 mt-1">
              {tr('Receipt')}: {result!.receiptNo} · {tr('You will also get the receipt on WhatsApp or SMS.')}
            </p>
            <div className="mt-2 flex items-center gap-4">
              {result!.paymentId && result!.receiptNo && <ReceiptButton paymentId={result!.paymentId} receiptNo={result!.receiptNo} />}
              <button type="button" onClick={dismiss} className="text-emerald-700 dark:text-emerald-300 font-medium">{tr('Back')}</button>
            </div>
          </div>
        </div>
      );
    }
    if (s === 'refund_pending' || s === 'refunded') {
      return (
        <div className={`${box} border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/40`} role="status">
          <RotateCcw className="w-6 h-6 text-amber-600 shrink-0" />
          <div className="text-sm">
            <p className="font-semibold">{tr('This bill was already paid')}</p>
            <p className="text-gray-700 dark:text-gray-300 mt-1">{tr('Your {{amount}} will be returned to your account automatically in 5–7 working days.', { amount: rupees(result!.amount) })}</p>
            <button type="button" onClick={dismiss} className="mt-2 text-amber-700 dark:text-amber-300 font-medium">{tr('Back')}</button>
          </div>
        </div>
      );
    }
    return (
      <div className={`${box} border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40`} role="status">
        <XCircle className="w-6 h-6 text-red-600 shrink-0" />
        <div className="text-sm">
          <p className="font-semibold">{tr('Payment not completed')}</p>
          <p className="text-gray-700 dark:text-gray-300 mt-1">{tr('No money was taken. You can try again.')}</p>
          <button type="button" onClick={dismiss} className="mt-2 text-red-700 dark:text-red-300 font-medium">{tr('Try again')}</button>
        </div>
      </div>
    );
  }

  if (!unpaid && !(internet && info?.state === 'due')) return null;
  if (!info || info.state !== 'due') {
    return (
      <p className="text-xs text-gray-500 px-1">
        {tr('Pay your collector or at the office. You will get a receipt SMS after paying.')}
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {hasPacks && (
        <div className="space-y-2">
          <p className="text-sm font-medium px-1">{tr('Choose what to pay')}</p>
          <PackPicker packs={info.packs!} picked={picked} onChange={setPicked} disabled={starting} />
        </div>
      )}
      <button
        type="button"
        onClick={pay}
        disabled={starting || (hasPacks && picked.length === 0)}
        className="w-full h-12 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white font-semibold text-base inline-flex items-center justify-center gap-2"
      >
        {starting && <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />}
        {starting ? tr('Opening payment…')
          : hasPacks && picked.length === 0 ? tr('Choose at least one pack')
            : internet ? tr('Renew online · {{amount}}', { amount: rupees(amount) })
              : tr('Pay {{amount}} online', { amount: rupees(amount) })}
      </button>
      {internet && info.renewsTo && !hasPacks && (
        <p className="text-sm text-gray-700 dark:text-gray-200 px-1">
          {tr('After paying: valid till {{date}}', { date: fmtDate(info.renewsTo) })}
        </p>
      )}
      {startError && <p className="text-sm text-red-600" role="alert">{startError}</p>}
      <p className="text-xs text-gray-500 px-1">
        {tr('GPay, PhonePe, Paytm, any UPI app, or card. Secured by Cashfree.')} {tr('Payments go directly to your cable operator.')}
      </p>
    </div>
  );
}
