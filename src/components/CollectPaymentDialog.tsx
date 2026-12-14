// Collect a payment: amount, cash/UPI, GPS, then the receipt (print / WhatsApp).
// No internet: the payment is kept on the phone and sent automatically when the signal is back.
import { useMemo, useState } from 'react';
import { CheckCircle2, CloudOff, MapPin } from 'lucide-react';
import { Dialog, DialogHeader, DialogBody, DialogFooter } from '@/components/ui/Dialog';
import Button from './ui/Button';
import Input from './ui/Input';
import ReceiptPanel from './receipt/ReceiptPanel';
import StickerLink from './StickerLink';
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

  const amountNum = Number(amount || 0);
  const discountNum = Number(discount || 0);
  const remaining = Math.max(balance - amountNum - discountNum, 0);
  // Paid already: nothing to do. Free connection (₹0 bill, not yet marked): "Mark paid" for this month.
  const nothingDue = customer.paymentStatus === 'paid';
  const freeConnection = !nothingDue && balance <= 0;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (nothingDue) return setError(tr('Nothing is due for this customer.'));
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
              <div className="flex justify-between mt-2">
                <span>{tr('Balance')}</span><span className="font-bold">₹{balance.toLocaleString('en-IN')}</span>
              </div>
              {customer.dueDate && (
                <div className="flex justify-between text-xs text-muted-foreground">
                  <span>{customer.category === 'internet' ? tr('Expires on') : tr('Cut-off date')}</span>
                  <span>{formatDateIN(customer.dueDate)} · {tr(STATUS_TEXT[customer.serviceStatus ?? 'active'])}</span>
                </div>
              )}
            </div>
            {onlinePay && <StickerLink customerId={customer.id} stickerNumber={stickerNo} onChange={setStickerNo} />}

            {nothingDue && (
              <p role="status" className="rounded-lg border border-green-200 bg-green-50 dark:bg-green-950/40 dark:border-green-900 p-3 text-sm text-green-800 dark:text-green-300">
                {tr('Nothing is due for this customer.')}
              </p>
            )}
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
            {!nothingDue && !freeConnection && (<>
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

            {isOffice && (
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
          {!nothingDue && (
            <Button type="submit" disabled={saving}>
              {saving ? tr('Saving…') : freeConnection ? tr('Mark paid') : tr('Save payment')}
            </Button>
          )}
        </DialogFooter>
      </form>
    </Dialog>
  );
};

export default CollectPaymentDialog;
