// Collect a payment: amount, cash/UPI, GPS, then the receipt (print / WhatsApp).
// No internet: the payment is kept on the phone and sent automatically when the signal is back.
import { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, CloudOff, MapPin } from 'lucide-react';
import { Dialog, DialogHeader, DialogBody, DialogFooter } from '@/components/ui/Dialog';
import Button from './ui/Button';
import Input from './ui/Input';
import ReceiptPanel from './receipt/ReceiptPanel';
import StickerLink from './StickerLink';
import PackPicker, { defaultPicks, packsTotal } from './PackPicker';
import { packsApi } from '@/api/packs';
import { allocate, monthsApi, type DueMonth } from '@/api/months';
import i18n from '@/i18n';
import type { PackItem } from '@/api/onlinePay';
import { newClientRef, paymentsApi, type PaymentReceipt } from '@/api/collections';
import { applyToCache, isNetworkError, queuePayment } from '@/lib/offline/payments';
import { fromPayment, receiptLanguage, rememberHeader, rememberedHeader, type ReceiptData } from '@/lib/receipt/receipt';
import { useOrganizationStore } from '@/store/useOrganizationStore';
import { getPosition, GPS_HELP } from '@/lib/geo';
import { formatDateIN } from '@/lib/subscription';
import { useAuthStore } from '@/store/useAuthStore';
import type { Customer } from '@/models/types';
import { useToastSetter } from '@/lib/useToastMessage';
import { tr } from '@/lib/lt';

interface Props {
  customer: Customer;
  onClose: () => void;
  onCollected?: () => void;
  /** The server says this person must start duty first: the Collect screen offers to start it right there. */
  onNeedDuty?: () => void;
}

/** 400 { duty: [...] } from the server: field staff must start duty before collecting. */
const needsDuty = (err: unknown) => {
  const data = (err as { response?: { status?: number; data?: Record<string, unknown> } })?.response;
  return data?.status === 400 && !!data.data && typeof data.data === 'object' && 'duty' in data.data;
};

const STATUS_TEXT: Record<string, string> = {
  due: 'Due', cut_off: 'Cut-off passed', expiring: 'Expiring soon', expired: 'Expired',
  not_started: 'Not activated', active: 'Active',
};

const CollectPaymentDialog = ({ customer, onClose, onCollected, onNeedDuty }: Props) => {
  const isOffice = useAuthStore((s) => s.role === 'admin');
  const balance = customer.balanceAmount ?? 0;
  const [amount, setAmount] = useState<string>(balance > 0 ? String(balance) : '');
  const [discount, setDiscount] = useState<string>('');
  const [method, setMethod] = useState<'cash' | 'upi'>('cash');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const setError = useToastSetter('error');
  const [receipt, setReceipt] = useState<PaymentReceipt | null>(null);
  const [pending, setPending] = useState<ReceiptData | null>(null);
  const username = useAuthStore((s) => s.username);
  const orgName = useOrganizationStore((s) => s.currentOrganization?.name ?? '');
  // One id for this payment: a retry, or the offline queue syncing it, can never save it twice.
  const [clientRef] = useState(newClientRef);
  const [stickerNo, setStickerNo] = useState<number | null>(customer.stickerNumber ?? null);
  const onlinePay = Boolean(useOrganizationStore.getState().currentOrganization?.onlinePayEnabled);
  const currentOrg = useOrganizationStore.getState().currentOrganization;
  const currentOrgWhatsApp = Boolean(currentOrg?.whatsappCustomersEnabled && currentOrg?.customerWhatsappEnabled);

  // Broadband with OTT / IPTV add-on packs: tick the packs to collect (each has its own end date).
  const [packs, setPacks] = useState<PackItem[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => {
    if (customer.category !== 'internet' || (typeof navigator !== 'undefined' && navigator.onLine === false)) return;
    let live = true;
    packsApi.list(customer.id)
      .then((p) => { if (live) { setPacks(p); setPicked(defaultPicks(p)); } })
      .catch(() => { /* no packs screen: the normal collect screen still works */ });
    return () => { live = false; };
  }, [customer.id, customer.category]);
  const showPacks = !!packs && packs.length > 1;

  // Cable with an older month still unpaid (e.g. last month + this month): tick the months to collect.
  const [months, setMonths] = useState<DueMonth[] | null>(null);
  const [firstMonth, setFirstMonth] = useState<string | null>(null);
  const [planAmount, setPlanAmount] = useState(0);
  const [ticked, setTicked] = useState<number[]>([]);
  useEffect(() => {
    if (customer.category === 'internet' || (typeof navigator !== 'undefined' && navigator.onLine === false)) return;
    let live = true;
    monthsApi.list(customer.id)
      .then(({ months: m, firstMonth: fm, monthlyAmount }) => {
        if (!live) return;
        setMonths(m);
        setFirstMonth(fm);
        setPlanAmount(monthlyAmount);
        setTicked(m.map((x) => x.billId));
        if (m.length > 1 || (m.length === 1 && !m[0].current)) setAmount(String(m.reduce((t, x) => t + Number(x.balance), 0)));
      })
      .catch(() => { /* no months list: the normal (this month) screen still works */ });
    return () => { live = false; };
  }, [customer.id, customer.category]);
  // Month mode when an OLDER month is due (with or without this month); only this month due: the normal screen.
  const olderDue = (m: DueMonth[]) => m.length > 1 || (m.length === 1 && !m[0].current);
  const monthMode = !showPacks && !!months && olderDue(months);
  const tickedMonths = monthMode ? months!.filter((m) => ticked.includes(m.billId)) : [];
  const monthTotal = tickedMonths.reduce((t, m) => t + Number(m.balance), 0);
  const allDue = monthMode ? months!.reduce((t, m) => t + Number(m.balance), 0) : 0;
  const monthLabel = (period: string) => {
    const d = new Date(`${period.slice(0, 7)}-01T00:00:00`);
    return Number.isNaN(d.getTime()) ? period : d.toLocaleDateString(`${i18n.language || 'en'}-IN`, { month: 'long', year: 'numeric' });
  };
  const toggleMonth = (id: number) => {
    const next = ticked.includes(id) ? ticked.filter((x) => x !== id) : [...ticked, id];
    setTicked(next);
    setAmount(String(months!.filter((m) => next.includes(m.billId)).reduce((t, m) => t + Number(m.balance), 0) + oldTotal));
  };
  // Only the main plan with a bill already due: the normal screen (part payment, discount, offline). Anything
  // with an add-on: full pack amounts, one receipt per pack, one message to the customer.
  const packMode = showPacks && !(picked.length === 1 && picked[0] === 'main' && balance > 0);
  const packTotal = packs ? packsTotal(packs, picked) : 0;

  // Old dues: months BEFORE this customer was in LCO Desk (e.g. the operator started this month), typed while
  // collecting. Cable only, needs internet. The server makes a bill per month, pays it with the rest (oldest first),
  // and writes each one to the audit log.
  const [oldDues, setOldDues] = useState<{ period: string; amount: string }[]>([]);
  const allowedOld = useMemo(() => {
    if (!firstMonth) return [] as string[];
    const out: string[] = [];
    const first = new Date(`${firstMonth.slice(0, 7)}-01T00:00:00`);
    const now = new Date();
    const oldest = new Date(now.getFullYear() - 2, now.getMonth(), 1);
    for (let d = new Date(first.getFullYear(), first.getMonth() - 1, 1); d >= oldest; d = new Date(d.getFullYear(), d.getMonth() - 1, 1)) {
      out.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`);
    }
    return out; // newest first
  }, [firstMonth]);
  const canOldDue = customer.category !== 'internet' && !showPacks && months !== null && allowedOld.length > 0;
  const shortMonth = (ym: string) => new Date(`${ym}-01T00:00:00`).toLocaleDateString(`${i18n.language || 'en'}-IN`, { month: 'short' });
  const oldTotal = oldDues.reduce((t, d) => t + Number(d.amount || 0), 0);
  const thisMonthDue = months?.find((m) => m.current);
  const typicalAmount = planAmount || Number(thisMonthDue?.amountDue ?? 0) || (customer.balanceAmount ?? 0);
  const addOldDue = () => {
    const free = allowedOld.find((p) => !oldDues.some((d) => d.period === p));
    if (free) setOldDues([...oldDues, { period: free, amount: typicalAmount > 0 ? String(typicalAmount) : '' }]);
  };
  const setOldPeriod = (i: number, year: string, month: string) => {
    let period = `${year}-${month}`;
    if (!allowedOld.includes(period)) period = allowedOld.find((p) => p.startsWith(`${year}-`)) ?? oldDues[i].period;
    setOldDues(oldDues.map((x, j) => (j === i ? { ...x, period } : x)));
  };
  const amountNum = Number(amount || 0);
  const discountNum = Number(discount || 0);
  const remaining = Math.max(balance + oldTotal - amountNum - discountNum, 0);
  // Paid already: nothing to do. Free connection (₹0 bill, not yet marked): "Mark paid" for this month.
  const nothingDue = showPacks ? packs!.every((p) => !p.payable) : !monthMode && customer.paymentStatus === 'paid';
  const freeConnection = !packMode && !monthMode && !nothingDue && balance <= 0;

  // Old dues change the total: keep "Amount collected" in step (the agent can still type a smaller amount).
  const oldTouched = useRef(false);
  useEffect(() => {
    if (!oldTouched.current) return;
    const base = monthMode ? monthTotal : nothingDue ? 0 : balance;
    setAmount(String(base + oldTotal));
  }, [oldTotal, oldDues.length]); // eslint-disable-line react-hooks/exhaustive-deps

  // Bills collected together: the ticked months (month mode), else this month if it is due.
  const groupBillIds = monthMode ? tickedMonths.map((m) => m.billId)
    : (!nothingDue && thisMonthDue && Number(thisMonthDue.balance) > 0 ? [thisMonthDue.billId] : []);
  const groupDue = (monthMode ? monthTotal : groupBillIds.length ? Number(thisMonthDue?.balance ?? 0) : 0) + oldTotal;

  const collectMonths = async () => {
    if (groupBillIds.length === 0 && oldDues.length === 0) return setError(tr('Choose at least one month'));
    if (oldDues.some((d) => !(Number(d.amount) > 0))) return setError(tr('Enter the old due amount for each month.'));
    if (amountNum <= 0) return setError(tr('Enter the amount collected.'));
    if (amountNum > groupDue) return setError(tr('Amount is more than the balance (₹{{balance}}).', { balance: groupDue }));
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      return setError(tr('Several months need internet. Try again when the signal is back, or collect only this month.'));
    }
    setSaving(true);
    try {
      const gps = await getPosition();
      if (!gps && !isOffice) { setError(tr(GPS_HELP)); return; }
      const r = await monthsApi.collect(customer.id, {
        billIds: groupBillIds, amount: amountNum, method, note,
        oldDues: oldDues.map((d) => ({ period: d.period, amount: Number(d.amount) })),
        latitude: gps?.latitude ?? null, longitude: gps?.longitude ?? null, locationAccuracyM: gps?.accuracy ?? null,
      });
      const pays = [...r.payments].sort((a, b) => a.period.localeCompare(b.period));
      const first = pays[0];
      setReceipt({
        ...first,
        amount: r.total,
        discount: '0',
        balanceAfter: String(Math.max((monthMode ? allDue : nothingDue ? 0 : balance) + oldTotal - Number(r.total), 0)),
        periods: pays.map((p) => p.period),
        receiptNo: pays.length > 1 ? `${first.receiptNo} +${pays.length - 1}` : first.receiptNo,
      });
      rememberHeader(username, first);
      onCollected?.();
    } catch (err) {
      if (onNeedDuty && needsDuty(err)) { onNeedDuty(); return; }
      setError(err instanceof Error ? err.message : tr('Could not save the payment.'));
    } finally {
      setSaving(false);
    }
  };

  const collectPacks = async () => {
    if (picked.length === 0) return setError(tr('Choose at least one pack'));
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      return setError(tr('Add-on packs need internet. Try again when the signal is back.'));
    }
    setSaving(true);
    try {
      const gps = await getPosition();
      if (!gps && !isOffice) { setError(tr(GPS_HELP)); return; }
      const r = await packsApi.collect(customer.id, {
        packs: picked, method, note,
        latitude: gps?.latitude ?? null, longitude: gps?.longitude ?? null, locationAccuracyM: gps?.accuracy ?? null,
      });
      const first = r.payments[0];
      setReceipt({
        ...first,
        amount: r.total,
        discount: '0',
        balanceAfter: '0',
        planName: r.payments.map((p) => p.planName).filter(Boolean).join(' + '),
        receiptNo: r.payments.length > 1 ? `${first.receiptNo} +${r.payments.length - 1}` : first.receiptNo,
      });
      rememberHeader(username, first);
      onCollected?.();
    } catch (err) {
      if (onNeedDuty && needsDuty(err)) { onNeedDuty(); return; }
      setError(err instanceof Error ? err.message : tr('Could not save the payment.'));
    } finally {
      setSaving(false);
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (nothingDue && oldDues.length === 0) return setError(tr('Nothing is due for this customer.'));
    if (packMode) return collectPacks();
    if (monthMode || oldDues.length > 0) return collectMonths();
    if (!freeConnection && amountNum + discountNum <= 0) return setError(tr('Enter the amount collected.'));
    if (amountNum + discountNum > balance) return setError(tr('Amount is more than the balance (₹{{balance}}).', { balance }));
    setSaving(true);
    const paid = freeConnection ? 0 : amountNum;
    const disc = freeConnection ? 0 : discountNum;
    let gps: Awaited<ReturnType<typeof getPosition>> = null;
    const keepOffline = async () => {
      const at = new Date();
      await queuePayment({
        clientRef, owner: username ?? '', customerId: customer.id, customerName: customer.name,
        customerMobile: customer.mobile, customerStb: customer.boxNumber, planName: customer.package,
        customerLang: customer.smsLanguage || '', amount: paid, method, discount: disc, note, gps,
        offlineCollectedAt: at.toISOString(),
      });
      if (username) await applyToCache(username, customer.id, paid + disc);
      const head = rememberedHeader(username);
      setPending({
        operatorName: head?.operatorName || orgName, operatorPhone: head?.operatorPhone, operatorGstin: head?.operatorGstin || '', receiptNo: `OFF-${clientRef.replace(/-/g, '').slice(0, 6).toUpperCase()}`, pending: true,
        amount: paid, discount: disc, method, customerName: customer.name, customerMobile: customer.mobile,
        stb: customer.boxNumber, plan: customer.package, balanceAfter: Math.max(balance - paid - disc, 0),
        collectedBy: head?.collectedBy || username || '', at, lang: receiptLanguage(customer.smsLanguage),
      });
      onCollected?.();
    };
    try {
      gps = await getPosition(); // works without internet too
      if (!gps && !isOffice) {
        setError(tr(GPS_HELP));
        return;
      }
      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        await keepOffline();
        return;
      }
      const r = await paymentsApi.collect({
        customerId: customer.id, amount: paid, method, discount: disc, note, gps, clientRef,
      });
      setReceipt(r);
      rememberHeader(username, r);
      onCollected?.();
    } catch (err) {
      if (isNetworkError(err)) {
        // No answer: maybe it reached the server, maybe not. Keep it with the same id; the sync sorts it out.
        await keepOffline();
        return;
      }
      if (onNeedDuty && needsDuty(err)) { onNeedDuty(); return; }
      setError(err instanceof Error ? err.message : tr('Could not save the payment.'));
    } finally {
      setSaving(false);
    }
  };

  const receiptData = useMemo(
    () => (receipt ? fromPayment(receipt, { mobile: customer.mobile, lang: customer.smsLanguage }) : pending),
    [receipt, pending, customer.mobile, customer.smsLanguage],
  );

  const methodButtons = (
    <div className="grid grid-cols-2 gap-2">
      {(['cash', 'upi'] as const).map((m) => (
        <button key={m} type="button" onClick={() => setMethod(m)}
          className={`py-2.5 rounded-lg border text-sm font-medium ${method === m ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300' : 'border-border'}`}>
          {m === 'cash' ? tr('Cash') : tr('UPI')}
        </button>
      ))}
    </div>
  );
  const oldYears = [...new Set(allowedOld.map((p) => p.slice(0, 4)))];
  const oldDueBox = canOldDue ? (
    <div className="rounded-lg border border-dashed border-amber-400 bg-amber-50/50 dark:bg-amber-950/20 p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-medium">{tr('Old due (before LCO Desk)')}</p>
        {oldDues.length > 0 && <span className="text-sm font-semibold">₹{oldTotal.toLocaleString('en-IN')}</span>}
      </div>
      {oldDues.map((d, i) => {
        const [y, m] = d.period.split('-');
        const monthsOfYear = allowedOld.filter((p) => p.startsWith(`${y}-`)).map((p) => p.slice(5)).sort();
        return (
          <div key={i} className="grid grid-cols-[minmax(0,1fr)_4.75rem_5.25rem_1.75rem] gap-1.5 items-center">
            <select aria-label={tr('Month')} value={m} disabled={saving} className="h-10 rounded-lg border border-border bg-background px-2 text-sm"
              onChange={(e) => { oldTouched.current = true; setOldPeriod(i, y, e.target.value); }}>
              {monthsOfYear.map((mm) => (
                <option key={mm} value={mm} disabled={oldDues.some((x, j) => j !== i && x.period === `${y}-${mm}`)}>{shortMonth(`${y}-${mm}`)}</option>
              ))}
            </select>
            <select aria-label={tr('Year')} value={y} disabled={saving} className="h-10 rounded-lg border border-border bg-background px-2 text-sm"
              onChange={(e) => { oldTouched.current = true; setOldPeriod(i, e.target.value, m); }}>
              {oldYears.map((yy) => <option key={yy} value={yy}>{yy}</option>)}
            </select>
            <Input type="number" inputMode="decimal" min={0} aria-label={tr('Amount (₹)')} placeholder="₹" value={d.amount} disabled={saving}
              onChange={(e) => { oldTouched.current = true; setOldDues(oldDues.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x))); }} />
            <button type="button" aria-label={tr('Remove')} disabled={saving}
              onClick={() => { oldTouched.current = true; setOldDues(oldDues.filter((_, j) => j !== i)); }}
              className="w-7 h-10 text-muted-foreground hover:text-red-600 text-lg">×</button>
          </div>
        );
      })}
      {oldDues.length < allowedOld.length && (
        <button type="button" disabled={saving} onClick={() => { oldTouched.current = true; addOldDue(); }}
          className="w-full h-9 rounded-lg border border-amber-400 text-amber-800 dark:text-amber-300 text-sm font-medium bg-background">
          + {oldDues.length ? tr('Add another month') : tr('Add old due')}
        </button>
      )}
      <p className="text-xs text-muted-foreground">
        {tr('Only for months before {{month}}, when this customer was added to LCO Desk. Each month gets its own receipt line.', {
          month: firstMonth ? new Date(`${firstMonth.slice(0, 7)}-01T00:00:00`).toLocaleDateString(`${i18n.language || 'en'}-IN`, { month: 'short', year: 'numeric' }) : '' })}
      </p>
    </div>
  ) : null;

  if (receiptData) {
    const offline = !!pending && !receipt;
    return (
      <Dialog open onClose={onClose}>
        <DialogHeader title={offline ? tr('Saved on this phone') : tr('Payment saved')} onClose={onClose} />
        <DialogBody>
          <div className="p-4 sm:p-5 space-y-4">
            <div className="text-center space-y-1">
              {offline
                ? <CloudOff className="w-10 h-10 mx-auto text-amber-600" />
                : <CheckCircle2 className="w-10 h-10 mx-auto text-green-600" />}
              <p className="text-3xl font-bold">₹{receiptData.amount.toLocaleString('en-IN')}</p>
              <p className="text-sm text-muted-foreground">{receiptData.customerName} · {receiptData.receiptNo}</p>
            </div>
            {offline ? (
              <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/40 dark:border-amber-900 p-3 text-sm text-amber-900 dark:text-amber-200">
                {tr('No internet. This payment is kept on your phone and will be sent automatically when the signal is back. Do not collect it again.')}
              </p>
            ) : currentOrgWhatsApp && receiptData.amount > 0 ? (
              <p className="text-xs text-center text-muted-foreground">{tr('WhatsApp receipt (PDF) sent to the customer.')}</p>
            ) : customer.category !== 'internet' && receiptData.amount > 0 && (
              <p className="text-xs text-center text-muted-foreground">{tr('SMS receipt sent to the customer.')}</p>
            )}
            <ReceiptPanel receipt={receiptData} />
          </div>
        </DialogBody>
        <DialogFooter>
          <Button onClick={onClose} className="w-full">{tr('Done')}</Button>
        </DialogFooter>
      </Dialog>
    );
  }

  return (
    <Dialog open onClose={onClose}>
      <DialogHeader title={tr('Collect payment')} onClose={onClose} />
      <form onSubmit={submit} className="flex flex-col flex-1 min-h-0">
        <DialogBody>
          <div className="p-4 sm:p-5 space-y-4">
            <div className="rounded-lg border border-border bg-muted/30 p-3 text-sm">
              <p className="font-semibold">{customer.name}</p>
              <p className="text-xs text-muted-foreground">
                {customer.mobile} · {customer.connectionType} · {customer.package}
              </p>
              {!showPacks && (
              <div className="flex justify-between mt-2">
                <span>{monthMode ? tr('Total due ({{n}} months)', { n: months!.length }) : tr('Balance')}</span>
                <span className="font-bold">₹{(monthMode ? allDue : balance).toLocaleString('en-IN')}</span>
              </div>
              )}
              {customer.dueDate && !showPacks && (
                <div className="flex justify-between text-xs text-muted-foreground">
                  <span>{customer.category === 'internet' ? tr('Expires on') : tr('Cut-off date')}</span>
                  <span>{formatDateIN(customer.dueDate)} · {tr(STATUS_TEXT[customer.serviceStatus ?? 'active'])}</span>
                </div>
              )}
            </div>
            {onlinePay && <StickerLink customerId={customer.id} stickerNumber={stickerNo} onChange={setStickerNo} />}

            {showPacks && !nothingDue && (
              <div className="space-y-2">
                <p className="text-sm font-medium">{tr('Choose what to collect')}</p>
                <PackPicker packs={packs!} picked={picked} onChange={setPicked} disabled={saving} />
              </div>
            )}
            {showPacks && nothingDue && (
              <PackPicker packs={packs!} picked={[]} onChange={() => undefined} disabled />
            )}
            {packMode && !nothingDue && (<>
              <div className="flex justify-between items-baseline rounded-lg bg-primary/5 border border-primary/20 px-3 py-2">
                <span className="text-sm text-muted-foreground">{tr('Total to collect')}</span>
                <span className="text-xl font-bold">₹{packTotal.toLocaleString('en-IN')}</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {(['cash', 'upi'] as const).map((m) => (
                  <button key={m} type="button" onClick={() => setMethod(m)}
                    className={`py-2.5 rounded-lg border text-sm font-medium ${method === m ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300' : 'border-border'}`}>
                    {m === 'cash' ? tr('Cash') : tr('UPI')}
                  </button>
                ))}
              </div>
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
                <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
              </label>
              <p className="text-xs text-muted-foreground">
                {tr('Full pack amounts. For a part payment or discount, tick only the main plan.')}
              </p>
              <p className="flex items-center gap-1 text-xs text-muted-foreground">
                <MapPin className="w-3 h-3" /> {tr('Your location is saved with this collection.')}
              </p>
            </>)}
            {monthMode && (<>
              <div className="space-y-2">
                <p className="text-sm font-medium">{tr('Months to collect')}</p>
                <ul className="space-y-1.5">
                  {months!.map((m) => {
                    const on = ticked.includes(m.billId);
                    const part = Number(m.paid) > 0;
                    const gets = on ? (allocate(tickedMonths, amountNum).get(m.billId) ?? 0) : 0;
                    return (
                      <li key={m.billId}>
                        <label className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 cursor-pointer ${on ? 'border-blue-600 bg-blue-50/60 dark:bg-blue-950/40' : 'border-border'}`}>
                          <input type="checkbox" className="w-4 h-4" checked={on} disabled={saving} onChange={() => toggleMonth(m.billId)} />
                          <span className="flex-1 min-w-0">
                            <span className="block text-sm font-medium">
                              {monthLabel(m.period)}
                              {m.current && <span className="ml-2 text-[11px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground">{tr('This month')}</span>}
                            </span>
                            {part && <span className="block text-xs text-muted-foreground">{tr('Part paid: ₹{{paid}}', { paid: Number(m.paid).toLocaleString('en-IN') })}</span>}
                          </span>
                          <span className="text-right">
                            <span className="block text-sm font-semibold">₹{Number(m.balance).toLocaleString('en-IN')}</span>
                            {on && gets < Number(m.balance) && (
                              <span className="block text-[11px] text-amber-700 dark:text-amber-400">{tr('Gets ₹{{amount}}', { amount: gets.toLocaleString('en-IN') })}</span>
                            )}
                          </span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
                <p className="text-xs text-muted-foreground">{tr('The amount is applied to the oldest month first.')}</p>
              </div>
              {oldDueBox}
              {oldDues.length > 0 && (
                <div className="flex justify-between rounded-lg bg-primary/5 border border-primary/20 px-3 py-2 text-sm font-bold">
                  <span>{tr('Total to collect')}</span><span>₹{(monthTotal + oldTotal).toLocaleString('en-IN')}</span>
                </div>
              )}
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Amount collected (₹)')}</span>
                <Input type="number" inputMode="decimal" min={0} step="0.01" value={amount}
                  onChange={(e) => setAmount(e.target.value)} />
              </label>
              <div className="grid grid-cols-2 gap-2">
                {(['cash', 'upi'] as const).map((m) => (
                  <button key={m} type="button" onClick={() => setMethod(m)}
                    className={`py-2.5 rounded-lg border text-sm font-medium ${method === m ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300' : 'border-border'}`}>
                    {m === 'cash' ? tr('Cash') : tr('UPI')}
                  </button>
                ))}
              </div>
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
                <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
              </label>
              <div className="flex justify-between text-sm">
                <span className="text-muted-foreground">{tr('Remaining after this')}</span>
                <span className="font-semibold">₹{Math.max(allDue + oldTotal - amountNum, 0).toLocaleString('en-IN')}</span>
              </div>
              <p className="flex items-center gap-1 text-xs text-muted-foreground">
                <MapPin className="w-3 h-3" /> {tr('Your location is saved with this collection.')}
              </p>
            </>)}
            {nothingDue && (
              <p role="status" className="rounded-lg border border-green-200 bg-green-50 dark:bg-green-950/40 dark:border-green-900 p-3 text-sm text-green-800 dark:text-green-300">
                {tr('Nothing is due for this customer.')}
              </p>
            )}
            {nothingDue && oldDueBox}
            {nothingDue && oldDues.length > 0 && (<>
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Amount collected (₹)')}</span>
                <Input type="number" inputMode="decimal" min={0} step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
              </label>
              {methodButtons}
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
                <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
              </label>
            </>)}
            {freeConnection && (
              <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/40 dark:border-amber-900 p-3 text-sm text-amber-800 dark:text-amber-300">
                {tr('Free connection. Mark it paid for this month after renewing it in the provider portal.')}
              </p>
            )}
            {freeConnection && (
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
                <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
              </label>
            )}
            {!nothingDue && !freeConnection && !packMode && !monthMode && (<>
            {oldDueBox}
            {oldDues.length > 0 && (
              <div className="rounded-lg bg-primary/5 border border-primary/20 px-3 py-2 text-sm space-y-0.5">
                <div className="flex justify-between"><span className="text-muted-foreground">{tr('This month')}</span><span>₹{balance.toLocaleString('en-IN')}</span></div>
                <div className="flex justify-between"><span className="text-muted-foreground">{tr('Old due')}</span><span>₹{oldTotal.toLocaleString('en-IN')}</span></div>
                <div className="flex justify-between font-bold text-base"><span>{tr('Total to collect')}</span><span>₹{(balance + oldTotal).toLocaleString('en-IN')}</span></div>
              </div>
            )}
            <label className="block text-sm">
              <span className="block font-medium mb-1">{tr('Amount collected (₹)')}</span>
              <Input type="number" inputMode="decimal" min={0} step="0.01" value={amount}
                onChange={(e) => setAmount(e.target.value)} />
            </label>

            <div className="grid grid-cols-2 gap-2">
              {(['cash', 'upi'] as const).map((m) => (
                <button key={m} type="button" onClick={() => setMethod(m)}
                  className={`py-2.5 rounded-lg border text-sm font-medium ${method === m ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300' : 'border-border'}`}>
                  {m === 'cash' ? tr('Cash') : tr('UPI')}
                </button>
              ))}
            </div>

            {isOffice && oldDues.length === 0 && (
              <label className="block text-sm">
                <span className="block font-medium mb-1">{tr('Discount (₹) — owner / manager only')}</span>
                <Input type="number" min={0} step="0.01" value={discount} onChange={(e) => setDiscount(e.target.value)} placeholder="0" />
              </label>
            )}

            <label className="block text-sm">
              <span className="block font-medium mb-1">{tr('Note (optional)')}</span>
              <Input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
            </label>

            <div className="flex justify-between text-sm">
              <span className="text-muted-foreground">{tr('Remaining after this')}</span>
              <span className="font-semibold">₹{remaining.toLocaleString('en-IN')}</span>
            </div>
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <MapPin className="w-3 h-3" /> {tr('Your location is saved with this collection.')}
            </p>
            </>)}
          </div>
        </DialogBody>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{tr('Cancel')}</Button>
          {(!nothingDue || oldDues.length > 0) && (
            <Button type="submit" disabled={saving || (packMode && picked.length === 0) || (monthMode && tickedMonths.length === 0)}>
              {saving ? tr('Saving…') : freeConnection ? tr('Mark paid')
                : packMode ? tr('Collect {{amount}}', { amount: `₹${packTotal.toLocaleString('en-IN')}` })
                : monthMode || oldDues.length > 0 ? tr('Collect {{amount}}', { amount: `₹${amountNum.toLocaleString('en-IN')}` }) : tr('Save payment')}
            </Button>
          )}
        </DialogFooter>
      </form>
    </Dialog>
  );
};

export default CollectPaymentDialog;
