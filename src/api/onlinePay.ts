// Customers pay their operator by the QR sticker on the box (backend: billing/online.py, billing/pay_views.py).
import axios from 'axios';
import apiClient from '@/lib/apiClient';
import { env } from '@/lib/env';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';

// ── Public pay page (no login: plain axios, not the app's client) ──
export type PayState = 'unlinked' | 'unavailable' | 'nothing_due' | 'due';
export interface PayInfo {
  state: PayState;
  number: number;
  operator?: string;
  operatorPhone?: string;
  customer?: string;
  boxLast4?: string;
  service?: 'cable' | 'internet';
  amount?: string;
  period?: string;
  dueDate?: string;
  mode?: 'sandbox' | 'production';
}
export type OrderStatus = 'created' | 'paid' | 'refund_pending' | 'refunded' | 'expired';
export interface OrderView {
  orderId: string;
  status: OrderStatus;
  amount: string;
  receiptNo?: string;
  verifyCode?: string;
  paidAt?: string;
  balanceAfter?: string;
}

const pub = (path: string) => `${env.API_BASE_URL}/pay/${path}`;

export const payApi = {
  info: async (code: string): Promise<PayInfo> =>
    toCamelCase((await axios.get(pub(encodeURIComponent(code)), { timeout: 15_000 })).data),
  start: async (code: string): Promise<{ orderId: string; paymentSessionId: string; amount: string; mode: 'sandbox' | 'production' }> =>
    toCamelCase((await axios.post(pub(`${encodeURIComponent(code)}/order`), {}, { timeout: 30_000 })).data),
  order: async (code: string, orderId: string): Promise<OrderView> =>
    toCamelCase((await axios.get(pub(`${encodeURIComponent(code)}/orders/${encodeURIComponent(orderId)}`), { timeout: 30_000 })).data),
};

/** Opens Cashfree's checkout. The page leaves for Cashfree and comes back to /p/<code>?order_id=... */
export async function openCheckout(paymentSessionId: string, mode: 'sandbox' | 'production') {
  const { load } = await import('@cashfreepayments/cashfree-js');
  const cashfree = await load({ mode });
  if (!cashfree) throw new Error('Could not open the payment page. Check your internet and try again.');
  const result = await cashfree.checkout({ paymentSessionId, redirectTarget: '_self' });
  if (result?.error) throw new Error(result.error.message || 'Payment could not start.');
}

// ── Staff: sticker on a connection ──
export const stickerApi = {
  link: async (customerId: number, code: string): Promise<number> =>
    Number(unwrapApiData<{ sticker_number: number }>(await apiClient.post(`/contacts/${customerId}/sticker`, { code })).sticker_number),
  remove: async (customerId: number, lost = false): Promise<void> => {
    await apiClient.delete(`/contacts/${customerId}/sticker`, { params: lost ? { void: 1 } : {} });
  },
};

// ── Platform admin: blank sticker rolls ──
export interface StickerRow { number: number; code: string; batch: string; isVoid: boolean; operator: string | null; linked: boolean }
export const stickerAdminApi = {
  list: async (start: number, end: number): Promise<{ lastNumber: number; results: StickerRow[] }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/stickers', { params: { start, end } }))),
  batch: async (count: number, label: string): Promise<{ first: number; last: number }> =>
    toCamelCase(unwrapApiData(await apiClient.post('/stickers/batch', { count, label }))),
};

// ── Owner / manager: their own sticker rolls ──
export interface MyStickerBatch { first: number; last: number; note: string; madeHere: boolean; madeAt: string; count: number; onBox: number; void: number }
export interface MyStickerRow { number: number; code: string; batch: string; isVoid: boolean; linked: boolean; customerName: string | null }
export const myStickersApi = {
  batches: async (): Promise<{ batches: MyStickerBatch[]; unused: number; batchMax: number; unusedMax: number }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/my-stickers/batches'))),
  list: async (start: number, end: number): Promise<{ operator: string; results: MyStickerRow[] }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/my-stickers', { params: { start, end } }))),
  make: async (count: number, note: string): Promise<{ first: number; last: number }> =>
    toCamelCase(unwrapApiData(await apiClient.post('/my-stickers/batch', { count, note }))),
};

// ── Owner: online payments refunded because the bill was already paid ──
export interface RefundedOrder { orderId: string; customerId: number; customerName: string; amount: string; status: 'refund_pending' | 'refunded'; paidAt: string | null; note: string }
export const onlineOrdersApi = {
  refunded: async (): Promise<RefundedOrder[]> => toCamelCase(unwrapApiData(await apiClient.get('/online-orders'))),
};

export const stickerLabel = (n: number | null | undefined) => (n == null ? '' : String(n).padStart(5, '0'));
