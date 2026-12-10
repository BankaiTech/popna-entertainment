// The result of the last renewal / SMS payment, shown as a banner on Settings > Plan & SMS.
// Kept in sessionStorage so it survives the gateway's redirect back and the page reload after renewing.
import { PAYMENTS_CHANGED_EVENT } from '@/api/platformBilling';

export type PayResultStatus = 'paid' | 'failed' | 'pending' | 'checking';
export interface PayResult {
  status: PayResultStatus;
  kind: 'renewal' | 'sms';
  quantity?: number;
  planCustomers?: number | null;
  at: number;
}

const KEY = 'lcodesk_pay_result';
const MAX_AGE_MS = 30 * 60 * 1000;

export function savePayResult(r: Omit<PayResult, 'at'>) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ ...r, at: Date.now() }));
  } catch { /* private mode: the toast still shows */ }
  window.dispatchEvent(new Event(PAYMENTS_CHANGED_EVENT));
}

export function readPayResult(): PayResult | null {
  try {
    const r = JSON.parse(sessionStorage.getItem(KEY) || 'null') as PayResult | null;
    if (!r || typeof r.at !== 'number' || Date.now() - r.at > MAX_AGE_MS) return null;
    if (!['paid', 'failed', 'pending', 'checking'].includes(r.status)) return null;
    return r;
  } catch {
    return null;
  }
}

export function clearPayResult() {
  try { sessionStorage.removeItem(KEY); } catch { /* ignore */ }
}
