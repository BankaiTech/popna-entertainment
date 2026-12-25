/**
 * LCO Desk's own billing of operators: SMS packs, subscription renewal, UPI payment claims.
 * Amounts are always worked out by the server from the operator's own rates.
 */
import apiClient from '@/lib/apiClient';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';

export type UpiApp = 'gpay' | 'phonepe' | 'paytm' | 'bhim';
export const UPI_APPS: { id: UpiApp; label: string }[] = [
  { id: 'gpay', label: 'Google Pay' },
  { id: 'phonepe', label: 'PhonePe' },
  { id: 'paytm', label: 'Paytm' },
  { id: 'bhim', label: 'BHIM' },
];

export type PaymentKind = 'sms' | 'renewal';
export type OnlineGateway = 'cashfree' | 'payu';

/** created = online (Cashfree) payment started but not paid yet. */
export type PaymentStatus = 'created' | 'pending' | 'approved' | 'rejected';

export interface PlatformPayment {
  id: number;
  organization: number;
  organizationName: string;
  organizationCode: string;
  kind: PaymentKind;
  quantity: number;
  /** Renewal: plan priced at checkout (customers covered); null for SMS / special fee */
  planCustomers?: number | null;
  rate: string;
  amount: string;
  upiApp: string;
  utr: string;
  status: PaymentStatus;
  adminNote: string;
  createdByName: string;
  createdAt: string;
  decidedAt: string | null;
  gateway: 'upi_qr' | OnlineGateway;
  gatewayOrderId: string;
}

export interface PricePlan {
  activeCustomers: number;
  /** special = admin's fee; customers = plan by customer count (same for every operator) */
  basis: 'special' | 'customers';
  /** Customers covered by the plan paid for; null = not on customer-count prices yet */
  planCustomers: number | null;
  planCustom: boolean;
  /** SMS included each month now (from the paid plan) */
  smsIncluded: number;
  /** Next renewal, for today's customers */
  nextPlanCustomers: number;
  nextPlanCustom: boolean;
  nextMonthly: string;
  nextSms: number;
  overPlan: boolean;
  countedNoteDays: number;
  /** Plans with prices; `allowed` = not smaller than the operator's customers. Empty for a special fee. */
  choices?: PlanChoice[];
}

export interface PlanChoice {
  planCustomers: number;
  custom: boolean;
  sms: number;
  allowed: boolean;
  current: boolean;
  options: { months: number; amount: string; save: string }[];
}

export interface MyPlan {
  organizationId: number;
  organizationName: string;
  subscription: {
    start: string | null;
    end: string | null;
    state: 'active' | 'expired' | 'not_started';
    /** Self sign-up, first plan not paid yet. */
    awaitingFirstPayment?: boolean;
    daysLeft: number | null;
    monthlyFee: string | null;
    /** True = the platform admin set a special monthly fee for this operator (no offer prices). */
    specialFee: boolean;
    /** Renewal choices worked out by the server (offer prices, or special fee x months). */
    renewalOptions: { months: number; amount: string; perMonth: string; save: string }[];
    /** Plan by active customers (SMS included). Optional so an older server still works. */
    plan?: PricePlan;
  };
  sms: {
    freeLimit: number;
    freeUsed: number;
    creditsUsed: number;
    creditsLeft: number;
    blocked: number;
    rate: string;
  };
  estimate: {
    cableCustomers: number;
    internetCustomers: number;
    internetSmsAvailable: boolean;
    internetReceiptsOn: boolean;
    internetRemindersOn: boolean;
    reminderStages: number;
    receipts: number;
    reminders: number;
    total: number;
    free: number;
    extra: number;
    extraCost: string;
  };
  pay: {
    payeeName: string;
    upiIds: Record<UpiApp, string>;
    smsNote: string;
    renewalNote: string;
    /** Some gateway's keys are set on the server: show "Pay online". */
    online: boolean;
    onlineMode: 'sandbox' | 'production';
    /** Gateways ready for this operator, in order (one "Pay online" button each). */
    gateways?: OnlineGateway[];
  };
  payments: PlatformPayment[];
}

const asList = <T,>(data: unknown): T[] =>
  (Array.isArray(data) ? data : (data as { results?: unknown[] })?.results ?? []) as T[];

export const platformBillingApi = {
  myPlan: async (): Promise<MyPlan> => {
    const raw = unwrapApiData<Record<string, unknown>>(await apiClient.get('/my-plan'));
    // upi_ids keys are app names; keep them as they are.
    const upiIds = (raw.pay as { upi_ids?: Record<UpiApp, string> })?.upi_ids;
    const plan = toCamelCase<MyPlan>(raw);
    if (upiIds) plan.pay.upiIds = upiIds;
    return plan;
  },

  /** Operator: "Paid" (UTR optional). */
  claim: async (body: { kind: PaymentKind; quantity: number; upiApp: UpiApp; utr?: string; planCustomers?: number | null }): Promise<PlatformPayment> =>
    toCamelCase<PlatformPayment>(unwrapApiData(await apiClient.post('/platform-payments', {
      kind: body.kind, quantity: body.quantity, upi_app: body.upiApp, utr: body.utr ?? '',
      ...(body.planCustomers ? { plan_customers: body.planCustomers } : {}),
    }))),

  /** Operator: own payments. App owner: all payments (optionally by status). */
  list: async (status?: PaymentStatus): Promise<PlatformPayment[]> =>
    asList<Record<string, unknown>>(unwrapApiData(await apiClient.get('/platform-payments', { params: status ? { status } : {} })))
      .map((p) => toCamelCase<PlatformPayment>(p)),

  approve: async (id: number): Promise<PlatformPayment> =>
    toCamelCase<PlatformPayment>(unwrapApiData(await apiClient.post(`/platform-payments/${id}/approve`, {}))),

  reject: async (id: number, note: string): Promise<PlatformPayment> =>
    toCamelCase<PlatformPayment>(unwrapApiData(await apiClient.post(`/platform-payments/${id}/reject`, { note }))),

  /** Operator: start an online payment. The server works out the amount (and signs the PayU form). */
  checkout: async (kind: PaymentKind, quantity: number, gateway: OnlineGateway = 'cashfree', planCustomers?: number | null): Promise<{
    orderId: string; paymentSessionId?: string; action?: string; fields?: Record<string, string>;
  }> => {
    const raw = unwrapApiData<Record<string, unknown>>(
      await apiClient.post('/platform-payments/checkout', {
        kind, quantity, gateway, ...(planCustomers ? { plan_customers: planCustomers } : {}),
      }));
    // PayU form fields go to PayU exactly as the server signed them (no camelCase).
    return { ...toCamelCase<{ orderId: string; paymentSessionId?: string; action?: string }>(raw),
      fields: raw.fields as Record<string, string> | undefined };
  },

  /** Operator: after Cashfree sends them back. The server asks Cashfree; approved only if really paid. */
  verify: async (orderId: string): Promise<PlatformPayment> =>
    toCamelCase<PlatformPayment>(unwrapApiData(await apiClient.post('/platform-payments/verify', { order_id: orderId }))),

  pendingCount: async (): Promise<number> =>
    Number(unwrapApiData<{ pending: number }>(await apiClient.get('/platform-payments/summary'))?.pending ?? 0),
};

/** Fired after the app owner approves/rejects, so the menu badge can refresh. */
export const PAYMENTS_CHANGED_EVENT = 'lcodesk:payments-changed';

export const isPhone = () => /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);

/** UPI payment string for the QR. The '@' in the UPI ID is kept as is (some apps reject %40). */
export function upiQuery(pa: string, pn: string, amount: number, note: string): string {
  const enc = (v: string) => encodeURIComponent(v).replace(/%40/g, '@');
  return `pa=${enc(pa)}&pn=${enc(pn)}&am=${amount.toFixed(2)}&cu=INR&tn=${enc(note)}`;
}

/** Running as the installed app (PWA), not in a browser tab. */
export function isInstalledApp(): boolean {
  try {
    return window.matchMedia('(display-mode: standalone)').matches
      || (navigator as Navigator & { standalone?: boolean }).standalone === true;
  } catch {
    return false;
  }
}

/**
 * Open Cashfree checkout (UPI, cards, net banking).
 * - Browser tab: the page goes to Cashfree and comes back to Settings > Plan & SMS (?order_id=...).
 * - Installed app: a popup over our own screen, so the operator stays in the app and gets the
 *   phone layout with UPI app buttons. Resolves when the popup closes; the caller then checks the order.
 */
export async function payOnline(
  kind: PaymentKind, quantity: number, mode: 'sandbox' | 'production', gateway: OnlineGateway = 'cashfree',
  planCustomers?: number | null,
): Promise<{ orderId: string; inApp: boolean; finished: boolean }> {
  if (gateway === 'payu') return payWithPayU(kind, quantity, planCustomers);
  const { orderId, paymentSessionId } = await platformBillingApi.checkout(kind, quantity, 'cashfree', planCustomers);
  if (!paymentSessionId) throw new Error('Payment could not start.');
  const { load } = await import('@cashfreepayments/cashfree-js');
  const cashfree = await load({ mode });
  if (!cashfree) throw new Error('Could not open the payment page. Check your internet and try again.');
  const inApp = isInstalledApp();
  const result = await cashfree.checkout({ paymentSessionId, redirectTarget: inApp ? '_modal' : '_self' });
  if (!inApp && result?.error) throw new Error(result.error.message || 'Payment could not start.');
  return { orderId, inApp, finished: Boolean(result?.paymentDetails) };
}

/** PayU pages we may send the operator to. Anything else from the server is refused. */
const PAYU_HOSTS = ['secure.payu.in', 'test.payu.in'];

/**
 * Open PayU checkout: post the server-signed form to PayU (this page is left).
 * PayU sends the result to our server, which checks it with PayU and brings the operator back to
 * Settings > Plan & SMS with ?order_id=..., where the app checks it once more.
 */
async function payWithPayU(kind: PaymentKind, quantity: number, planCustomers?: number | null): Promise<never> {
  const { action, fields } = await platformBillingApi.checkout(kind, quantity, 'payu', planCustomers);
  let host = '';
  try { host = new URL(action ?? '').hostname; } catch { /* bad URL */ }
  if (!fields || !PAYU_HOSTS.includes(host) || !action?.startsWith('https://')) {
    throw new Error('Payment could not start.');
  }
  const form = document.createElement('form');
  form.method = 'POST';
  form.action = action;
  form.style.display = 'none';
  for (const [name, value] of Object.entries(fields)) {
    const input = document.createElement('input');
    input.type = 'hidden';
    input.name = name;
    input.value = String(value);
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
  return new Promise<never>(() => undefined); // the page is leaving
}
