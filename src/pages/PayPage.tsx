// Public page opened by the QR sticker on a customer's box: lcodesk.in/p/<code>. No login, no app.
// Shows only the operator, a masked name, the last 4 of the box and the amount due; pays the full amount through
// Cashfree. Cashfree sends the phone back here with ?order_id=..., and we ask the server (which asks Cashfree).
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { BadgeCheck, AlertCircle, Clock, Loader2, Phone, QrCode, RotateCcw, SearchX } from 'lucide-react';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import Logo from '@/components/Logo';
import Button from '@/components/ui/Button';
import PackPicker, { defaultPicks, packsTotal } from '@/components/PackPicker';
import { payApi, stickerLabel, type OrderView, type PayInfo } from '@/api/onlinePay';
import { startCheckout } from '@/lib/payHandoff';
import { useLt } from '@/lib/lt';
import i18n from '@/i18n';

type View = 'loading' | 'missing' | 'error' | 'info' | 'checking' | 'result';
const POLL_MS = 3000;
const POLL_FOR_MS = 60_000;

export default function PayPage() {
  const tr = useLt();
  const { code = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const orderId = params.get('order_id') || '';
  const [view, setView] = useState<View>('loading');
  const [info, setInfo] = useState<PayInfo | null>(null);
  const [order, setOrder] = useState<OrderView | null>(null);
  const [paying, setPaying] = useState(false);
  const [problem, setProblem] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const hasPacks = !!info?.packs && info.packs.length > 1;
  const amount = hasPacks ? String(packsTotal(info!.packs!, picked)) : info?.amount;
  const pollStarted = useRef(0);

  const locale = `${(i18n.language || 'en').slice(0, 2)}-IN`;
  const rupees = (v?: string) => `₹${Number(v || 0).toLocaleString('en-IN')}`;
  const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' });
  const month = (iso?: string) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { month: 'long', year: 'numeric' }) : '');

  const loadInfo = useCallback(() => {
    setView('loading');
    payApi.info(code)
      .then((d) => { setInfo(d); setPicked(defaultPicks(d.packs)); setView('info'); })
      .catch((e) => setView(axios.isAxiosError(e) && e.response?.status === 404 ? 'missing' : 'error'));
  }, [code]);

  // Back from Cashfree: keep asking until the server has an answer (it asks Cashfree each time).
  useEffect(() => {
    if (!orderId) { loadInfo(); return undefined; }
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    pollStarted.current = Date.now();
    setView('checking');
    const ask = async () => {
      try {
        const o = await payApi.order(code, orderId);
        if (stop) return;
        setOrder(o);
        if (o.status !== 'created' || Date.now() - pollStarted.current > POLL_FOR_MS) { setView('result'); return; }
      } catch (e) {
        if (stop) return;
        if (axios.isAxiosError(e) && e.response?.status === 404) { setView('missing'); return; }
        // Server busy / no signal: stop after the same time limit and show "still confirming".
        if (Date.now() - pollStarted.current > POLL_FOR_MS) {
          setOrder((o) => o ?? { orderId, status: 'created', amount: '0' });
          setView('result');
          return;
        }
      }
      timer = setTimeout(ask, POLL_MS);
    };
    ask();
    return () => { stop = true; clearTimeout(timer); };
  }, [code, orderId, loadInfo]);

  const pay = async () => {
    setPaying(true);
    setProblem('');
    try {
      const o = await payApi.start(code, hasPacks ? picked : undefined);
      const out = await startCheckout(o.paymentSessionId, o.mode);
      if (out.how === 'closed') await afterPopup(o.orderId, out.finished);  // installed app: popup closed
    } catch (e) {
      const msg = axios.isAxiosError(e) ? (e.response?.data as { detail?: string } | undefined)?.detail : undefined;
      setProblem(msg ? tr(msg) : e instanceof Error ? tr(e.message) : tr('Could not start the payment. Please try again in a minute.'));
      setPaying(false);
    }
  };

  // Installed app: Cashfree's popup closed. Finished → check it like a return from Cashfree. Closed early →
  // one quick look (it may still have gone through), else back to the Pay button.
  const afterPopup = async (newOrderId: string, finished: boolean) => {
    if (!finished) {
      const o = await payApi.order(code, newOrderId).catch(() => null);
      if (!o || o.status === 'created') {
        setProblem(tr('Payment not completed. If money was taken from your account, it will show here within a few minutes.'));
        setPaying(false);
        return;
      }
    }
    setPaying(false);
    setParams({ order_id: newOrderId }, { replace: true });
  };

  const startAgain = () => { setParams({}, { replace: true }); setOrder(null); };

  const callOperator = info?.operatorPhone ? (
    <a href={`tel:+91${info.operatorPhone}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-700 dark:text-blue-300">
      <Phone className="w-4 h-4" aria-hidden="true" />{tr('Call your operator: {{phone}}', { phone: info.operatorPhone })}
    </a>
  ) : null;

  return (
    <div className="min-h-[100dvh] bg-slate-50 dark:bg-slate-950 flex flex-col">
      <header className="flex items-center justify-between px-4 h-14 max-w-md mx-auto w-full">
        <Logo />
        <LanguageSwitcher />
      </header>
      <main className="flex-1 px-4 pb-10 max-w-md mx-auto w-full">
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 shadow-sm p-6 text-center">
          {(view === 'loading' || view === 'checking') && (
            <p role="status" className="py-10 text-gray-600 dark:text-gray-300 inline-flex items-center gap-2">
              <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
              {view === 'checking' ? tr('Checking your payment…') : tr('Loading…')}
            </p>
          )}

          {(view === 'missing' || view === 'error') && (
            <div className="py-6 space-y-3">
              <SearchX className="w-12 h-12 mx-auto text-red-600" aria-hidden="true" />
              <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">
                {view === 'missing' ? tr('This QR code is not valid') : tr('Could not load now')}
              </h1>
              <p className="text-sm text-gray-600 dark:text-gray-300">
                {view === 'missing' ? tr('Please pay your cable operator directly.') : tr('Please check your internet and try again.')}
              </p>
              {view === 'error' && <Button onClick={loadInfo} variant="outline">{tr('Try again')}</Button>}
            </div>
          )}

          {view === 'info' && info && (
            <div className="space-y-4">
              {info.number != null && (
                <p className="text-xs text-gray-500 inline-flex items-center gap-1">
                  <QrCode className="w-3.5 h-3.5" aria-hidden="true" />{tr('Sticker {{n}}', { n: stickerLabel(info.number) })}
                </p>
              )}
              {info.state === 'unlinked' && (
                <>
                  <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">{tr('This sticker is not set up yet')}</h1>
                  <p className="text-sm text-gray-600 dark:text-gray-300">{tr('Ask your cable operator to link it to your connection.')}</p>
                </>
              )}
              {info.state !== 'unlinked' && (
                <div>
                  <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100">{info.operator}</h1>
                  <p className="text-sm text-gray-600 dark:text-gray-300 mt-1">
                    {info.customer}{info.boxLast4 ? ` · ${tr('Box')} ••••${info.boxLast4}` : ''}
                  </p>
                </div>
              )}
              {info.state === 'unavailable' && (
                <p className="text-sm text-gray-700 dark:text-gray-200">{tr('Online payment is not available for this connection. Please pay your operator.')}</p>
              )}
              {info.state === 'nothing_due' && (
                <div className="space-y-2 py-2">
                  <BadgeCheck className="w-12 h-12 mx-auto text-green-600" aria-hidden="true" />
                  <p className="text-base font-semibold text-green-700 dark:text-green-400">{tr('Nothing to pay right now.')}</p>
                  <p className="text-xs text-gray-500">{tr('Your next bill will show here when it is due.')}</p>
                </div>
              )}
              {info.state === 'due' && (
                <div className="space-y-4">
                  <div>
                    <p className="text-sm text-gray-600 dark:text-gray-300">
                      {info.service === 'internet' ? tr('Internet renewal') : tr('Cable bill for {{month}}', { month: month(info.period) })}
                    </p>
                    <p className="text-4xl font-extrabold text-gray-900 dark:text-gray-50 mt-1">{rupees(amount)}</p>
                    {info.service === 'internet' && info.renewsTo && !hasPacks && (
                      <p className="text-sm text-gray-700 dark:text-gray-200 mt-2">
                        {info.validUntil && <>{tr('Valid till {{date}}', { date: day(info.validUntil) })}<br /></>}
                        <b>{tr('After paying: valid till {{date}}', { date: day(info.renewsTo) })}</b>
                      </p>
                    )}
                  </div>
                  {hasPacks && (
                    <div className="space-y-2">
                      <p className="text-sm font-medium text-gray-700 dark:text-gray-200 text-left">{tr('Choose what to pay')}</p>
                      <PackPicker packs={info.packs!} picked={picked} onChange={setPicked} disabled={paying} />
                    </div>
                  )}
                  <Button onClick={pay} disabled={paying || (hasPacks && picked.length === 0)} className="w-full min-h-[52px] text-base">
                    {paying ? <><Loader2 className="w-5 h-5 mr-2 animate-spin" aria-hidden="true" />{tr('Opening payment…')}</>
                      : hasPacks && picked.length === 0 ? tr('Choose at least one pack')
                        : tr('Pay {{amount}}', { amount: rupees(amount) })}
                  </Button>
                  <p className="text-xs text-gray-500">{tr('GPay, PhonePe, Paytm, any UPI app, or card. Secured by Cashfree.')}</p>
                  {problem && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{problem}</p>}
                </div>
              )}
              {info.state !== 'unlinked' && callOperator}
            </div>
          )}

          {view === 'result' && order && (
            <div className="space-y-4">
              {order.status === 'paid' && (
                <>
                  <BadgeCheck className="w-14 h-14 mx-auto text-green-600" aria-hidden="true" />
                  <h1 className="text-xl font-bold text-green-700 dark:text-green-400">{tr('Payment received')}</h1>
                  <p className="text-4xl font-extrabold text-gray-900 dark:text-gray-50">{rupees(order.amount)}</p>
                  <dl className="text-sm text-left grid grid-cols-2 gap-y-2 border-t border-gray-100 dark:border-slate-800 pt-4">
                    <dt className="text-gray-500">{tr('Receipt')}</dt><dd className="font-mono text-right text-gray-900 dark:text-gray-100">{order.receiptNo}</dd>
                    {order.paidAt && (<>
                      <dt className="text-gray-500">{tr('Date')}</dt>
                      <dd className="text-right text-gray-900 dark:text-gray-100">{new Date(order.paidAt).toLocaleString(locale, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}</dd>
                    </>)}
                  </dl>
                  {order.verifyCode && (
                    <Link to={`/r/${order.verifyCode}`} className="block text-sm font-medium text-blue-700 dark:text-blue-300">{tr('View receipt')}</Link>
                  )}
                  <p className="text-xs text-gray-500">
                    {tr('You will also get the receipt on WhatsApp or SMS.')}
                  </p>
                </>
              )}
              {(order.status === 'refund_pending' || order.status === 'refunded') && (
                <>
                  <RotateCcw className="w-12 h-12 mx-auto text-amber-600" aria-hidden="true" />
                  <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">{tr('This bill was already paid')}</h1>
                  <p className="text-sm text-gray-600 dark:text-gray-300">
                    {tr('Your {{amount}} will be returned to your account automatically in 5–7 working days.', { amount: rupees(order.amount) })}
                  </p>
                </>
              )}
              {order.status === 'expired' && (
                <>
                  <AlertCircle className="w-12 h-12 mx-auto text-red-600" aria-hidden="true" />
                  <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">{tr('Payment not completed')}</h1>
                  <p className="text-sm text-gray-600 dark:text-gray-300">{tr('No money was taken. You can try again.')}</p>
                  <Button onClick={startAgain} className="w-full">{tr('Try again')}</Button>
                </>
              )}
              {order.status === 'created' && (
                <>
                  <Clock className="w-12 h-12 mx-auto text-amber-600" aria-hidden="true" />
                  <h1 className="text-xl font-bold text-gray-900 dark:text-gray-100">{tr('Still confirming your payment')}</h1>
                  <p className="text-sm text-gray-600 dark:text-gray-300">
                    {tr('If money left your account, you will get an SMS receipt within a few minutes. Please do not pay again.')}
                  </p>
                  <Button onClick={startAgain} variant="outline" className="w-full">{tr('Back')}</Button>
                </>
              )}
            </div>
          )}
        </div>
        <p className="mt-4 text-center text-xs text-gray-500">{tr('Payments go directly to your cable operator.')}</p>
      </main>
    </div>
  );
}
