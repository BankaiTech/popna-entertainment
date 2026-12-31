// Cable: several unpaid months collected together (backend: billing/months.py, customers/views.py months).
import apiClient from '@/lib/apiClient';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';
import type { PaymentReceipt } from '@/api/collections';

export interface DueMonth {
  billId: number;
  period: string;        // YYYY-MM-01
  amountDue: string;
  paid: string;
  balance: string;
  dueDate: string | null;
  current: boolean;      // this month
}

const base = (id: number) => `/contacts/${id}`;

export const monthsApi = {
  /** firstMonth: the first month LCO Desk knows for this customer (old dues are only for months before it). */
  list: async (customerId: number): Promise<{ months: DueMonth[]; firstMonth: string | null; monthlyAmount: number }> => {
    const r = toCamelCase<{ months: DueMonth[]; firstMonth?: string | null; monthlyAmount?: string }>(
      unwrapApiData(await apiClient.get(`${base(customerId)}/months`, { fresh: true } as object)));
    return { months: r.months ?? [], firstMonth: r.firstMonth ?? null, monthlyAmount: Number(r.monthlyAmount ?? 0) };
  },
  /** One collection for the ticked months, oldest month paid first. One receipt per month, one message. */
  collect: async (customerId: number, body: {
    billIds: number[]; amount: number; method: 'cash' | 'upi' | 'card' | 'other'; note?: string;
    /** Months before the customer was in LCO Desk: period 'YYYY-MM' + amount (made and paid in this collection). */
    oldDues?: { period: string; amount: number }[];
    latitude?: number | null; longitude?: number | null; locationAccuracyM?: number | null;
  }): Promise<{ total: string; groupRef: string; payments: PaymentReceipt[] }> =>
    toCamelCase(unwrapApiData(await apiClient.post(`${base(customerId)}/months`, {
      bill_ids: body.billIds, amount: body.amount, method: body.method, note: body.note ?? '',
      old_dues: (body.oldDues ?? []).map((d) => ({ period: d.period, amount: d.amount })),
      latitude: body.latitude ?? null, longitude: body.longitude ?? null, location_accuracy_m: body.locationAccuracyM ?? null,
    }))),
};

/** Oldest first: how much of `amount` goes to each ticked month (the same rule as the server). */
export function allocate(months: DueMonth[], amount: number): Map<number, number> {
  const out = new Map<number, number>();
  let left = amount;
  for (const m of [...months].sort((a, b) => a.period.localeCompare(b.period))) {
    const part = Math.min(left, Number(m.balance));
    out.set(m.billId, Math.max(part, 0));
    left -= Math.max(part, 0);
  }
  return out;
}
