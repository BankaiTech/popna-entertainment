/** Payments (collections) and field-staff duty tracking — Django API only. */
import apiClient from '@/lib/apiClient';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';
import type { GeoPoint } from '@/lib/geo';
import { endpoints } from './endpoints';

export interface PaymentReceipt {
  id: number;
  receiptNo: string;
  customerId: number;
  customerName: string;
  period: string;
  /** Several cable months paid together: every month, oldest first (made by the Collect screen). */
  periods?: string[];
  amount: string;
  discount: string;
  method: 'cash' | 'upi' | 'card' | 'other' | 'online';
  collectedByName: string;
  collectedAt: string;
  status: 'valid' | 'cancelled';
  cancelReason?: string;
  /** Printed receipt details */
  verifyCode?: string | null;
  balanceAfter?: string | null;
  customerStb?: string;
  customerMobile?: string;
  customerLang?: string;
  planName?: string;
  operatorName?: string;
  operatorPhone?: string;
  clientRef?: string | null;
  /** Collected with no internet: when the money was actually taken */
  offlineCollectedAt?: string | null;
  /** UPI / card from field staff: the office confirms it reached the account. "not_received" counts as cash they owe. */
  officeCheck?: OfficeCheck;
  /** Operator GSTIN, empty when they have none (then it is not shown at all). */
  operatorGstin?: string;
  officeCheckedAt?: string | null;
  note?: string;
}

export type OfficeCheck = 'none' | 'pending' | 'received' | 'not_received';

export interface ToCheck { count: number; total: string; results?: PaymentReceipt[] }

export interface CollectInput {
  customerId: number;
  amount: number;
  method: 'cash' | 'upi';
  discount?: number;
  note?: string;
  gps?: GeoPoint | null;
  /** One id per tap on Save: a retry or the offline queue can never save it twice. */
  clientRef?: string;
  /** Set only when it was collected offline (ISO time from the phone). */
  offlineCollectedAt?: string;
}

/** A fresh id for one "Save payment" tap. */
export const newClientRef = () =>
  (typeof crypto !== 'undefined' && 'randomUUID' in crypto)
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

export interface DutyStatus {
  onDuty: boolean;
  session: { id: number; startedAt: string } | null;
  pingEverySeconds: number;
  trackingEnabled?: boolean;
  /** The operator requires field staff to start duty before collecting. */
  required?: boolean;
}

const gpsBody = (gps?: GeoPoint | null) =>
  gps ? { latitude: gps.latitude, longitude: gps.longitude, accuracy: gps.accuracy } : {};

export const paymentsApi = {
  collect: async (input: CollectInput): Promise<PaymentReceipt> => {
    const res = await apiClient.post(endpoints.payments, {
      customer_id: input.customerId,
      amount: input.amount,
      method: input.method,
      discount: input.discount ?? 0,
      note: input.note ?? '',
      ...gpsBody(input.gps),
      ...(input.clientRef ? { client_ref: input.clientRef } : {}),
      ...(input.offlineCollectedAt ? { offline_collected_at: input.offlineCollectedAt } : {}),
    });
    return toCamelCase<PaymentReceipt>(unwrapApiData(res));
  },
  /** The PDF receipt (every pack paid together on one page), in the customer's language. */
  receiptPdf: async (paymentId: number): Promise<Blob> =>
    (await apiClient.get(`${endpoints.payments}/${paymentId}/receipt-pdf`, { responseType: 'blob', fresh: true } as object)).data as Blob,
  forCustomer: async (customerId: number): Promise<PaymentReceipt[]> => {
    const res = await apiClient.get(endpoints.payments, { params: { customer: customerId } });
    const list = unwrapApiData<unknown[]>(res);
    return (Array.isArray(list) ? list : []).map((p) => toCamelCase<PaymentReceipt>(p));
  },
  /** Receipts tab: payments between two dates (YYYY-MM-DD, India time), newest first. */
  between: async (from: string, to: string): Promise<{ rows: PaymentReceipt[]; capped: boolean }> => {
    const res = await apiClient.get(endpoints.payments, { params: { collected_at__date__gte: from, collected_at__date__lte: to } });
    const list = unwrapApiData<unknown[]>(res);
    return {
      rows: (Array.isArray(list) ? list : []).map((p) => toCamelCase<PaymentReceipt>(p)),
      capped: !!res.headers?.['x-result-limit'],
    };
  },
  today: async (): Promise<PaymentReceipt[]> => {
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
    const res = await apiClient.get(endpoints.payments, { params: { collected_at__date: today } });
    const list = unwrapApiData<unknown[]>(res);
    return (Array.isArray(list) ? list : []).map((p) => toCamelCase<PaymentReceipt>(p));
  },
  cancel: async (id: number, reason: string): Promise<PaymentReceipt> => {
    const res = await apiClient.post(`${endpoints.payments}/${id}/cancel`, { reason });
    return toCamelCase<PaymentReceipt>(unwrapApiData(res));
  },
  /** Owner / manager: UPI / card receipts from field staff not confirmed yet. summary=true: count and total only. */
  toCheck: async (summary = false): Promise<ToCheck> => {
    const res = await apiClient.get(`${endpoints.payments}/to-check`, { params: summary ? { summary: 1 } : {} });
    const d = toCamelCase<ToCheck>(unwrapApiData(res));
    return { count: d.count ?? 0, total: String(d.total ?? '0'), results: d.results };
  },
  officeCheck: async (ids: number[], result: 'received' | 'not_received'): Promise<{ updated: number; skipped: number }> =>
    toCamelCase(unwrapApiData(await apiClient.post(`${endpoints.payments}/office-check`, { ids, result }))),
};

export const dutyApi = {
  status: async (): Promise<DutyStatus> => toCamelCase<DutyStatus>(unwrapApiData(await apiClient.get('/tracking/status'))),
  checkIn: async (gps: GeoPoint) => apiClient.post('/tracking/check-in', gpsBody(gps)),
  checkOut: async (gps: GeoPoint) => apiClient.post('/tracking/check-out', gpsBody(gps)),
  ping: async (gps: GeoPoint) => apiClient.post('/tracking/ping', gpsBody(gps)),
};

export interface LiveAgent {
  userId: number;
  name: string;
  role: string;
  onDutySince: string;
  latitude: number | null;
  longitude: number | null;
  accuracyM: number | null;
  lastSeen: string | null;
  minutesSinceLastSeen: number | null;
}

export interface RoutePoint { lat: number; lng: number; at: string; source: string; accuracyM: number | null }
export interface RouteCollection {
  receiptNo: string; customer: string; amount: string; method: string; at: string; status: string;
  lat: number | null; lng: number | null;
}
export interface AgentRoute { user: { id: number; name: string }; date: string; points: RoutePoint[]; collections: RouteCollection[] }

export interface CutoffRow {
  customerId: number; name: string; mobile: string; provider: string; category: 'cable' | 'internet';
  area: string | null; boxNumber: string; since: string; balance: string | null;
}

export const trackingApi = {
  live: async (): Promise<LiveAgent[]> =>
    toCamelCase<{ agents: LiveAgent[] }>(unwrapApiData(await apiClient.get('/tracking/live'))).agents ?? [],
  route: async (userId: number, date: string): Promise<AgentRoute> =>
    toCamelCase<AgentRoute>(unwrapApiData(await apiClient.get('/tracking/route', { params: { user_id: userId, date } }))),
};

export const connectionsApi = {
  cutoff: async (): Promise<{ date: string; count: number; customers: CutoffRow[] }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/connections/cutoff'))),
};
