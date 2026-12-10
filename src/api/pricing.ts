// Public price list (GET /api/pricing, no login) and the same maths the server uses (orgs/pricing.py).
import axios from 'axios';
import { env } from '@/lib/env';

export type Months = 1 | 3 | 6 | 12;
export const MONTH_CHOICES: Months[] = [1, 3, 6, 12];

export interface PriceTier { customers: number; sms: number; prices: Record<Months, number> }
export interface PriceList {
  tiers: PriceTier[];
  per100AboveTop: number;
  multipliers: Record<Months, number>;
  extraSmsRate: number;
  countedNoteDays: number;
}

/** Shown until the server answers (and if it can't be reached). Same numbers as the server's defaults. */
export const DEFAULT_PRICES: PriceList = {
  tiers: [
    { customers: 500, sms: 500, prices: { 1: 499, 3: 1449, 6: 2699, 12: 4990 } },
    { customers: 1500, sms: 1500, prices: { 1: 799, 3: 2319, 6: 4299, 12: 7990 } },
    { customers: 3000, sms: 3000, prices: { 1: 1299, 3: 3769, 6: 6999, 12: 12990 } },
  ],
  per100AboveTop: 40,
  multipliers: { 1: 1, 3: 2.9, 6: 5.4, 12: 10 },
  extraSmsRate: 0.35,
  countedNoteDays: 45,
};

const toMonths = (o: Record<string, string | number>) =>
  Object.fromEntries(MONTH_CHOICES.map((m) => [m, Number(o[String(m)])])) as Record<Months, number>;

export async function fetchPrices(): Promise<PriceList> {
  // Plain request (not the app's API client): works logged out.
  const { data: d } = await axios.get(`${env.API_BASE_URL}/pricing`, { timeout: 10_000 });
  const list: PriceList = {
    tiers: (d.tiers as { customers: number; sms: number; prices: Record<string, string> }[]).map((t) => ({
      customers: Number(t.customers), sms: Number(t.sms), prices: toMonths(t.prices),
    })),
    per100AboveTop: Number(d.per_100_above_top),
    multipliers: toMonths(d.month_multipliers),
    extraSmsRate: Number(d.extra_sms_rate),
    countedNoteDays: Number(d.counted_note_days),
  };
  const ok = list.tiers.length > 0 && list.tiers.every((t) => t.customers > 0 && MONTH_CHOICES.every((m) => t.prices[m] > 0));
  if (!ok) throw new Error('bad price list');
  return list;
}

export interface Quote { covers: number; sms: number; custom: boolean; total: number; perMonth: number; save: number; tier?: PriceTier }

/** The plan and price for this many customers (same rules as the server). */
export function quote(list: PriceList, customers: number, months: Months): Quote {
  const n = Math.max(0, Math.floor(customers || 0));
  const tier = list.tiers.find((t) => n <= t.customers);
  if (tier) {
    const total = tier.prices[months];
    return { covers: tier.customers, sms: tier.sms, custom: false, total, perMonth: total / months,
      save: tier.prices[1] * months - total, tier };
  }
  const top = list.tiers[list.tiers.length - 1];
  const extra = Math.ceil((n - top.customers) / 100);
  const monthly = top.prices[1] + list.per100AboveTop * extra;
  const total = Math.round(monthly * list.multipliers[months]);
  const covers = top.customers + extra * 100;
  return { covers, sms: covers, custom: true, total, perMonth: total / months, save: monthly * months - total };
}

/** The sign-up form's size choice for this many customers. */
export function signupSize(customers: number): 'under_500' | '500_2000' | '2000_5000' | 'over_5000' {
  if (customers <= 500) return 'under_500';
  if (customers <= 2000) return '500_2000';
  if (customers <= 5000) return '2000_5000';
  return 'over_5000';
}
