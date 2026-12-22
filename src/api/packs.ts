// Broadband packs: main plan + OTT / IPTV add-ons, each with its own end date (backend: billing/packs.py,
// customers/views.py packs / addons actions), and the owner's follow-up lists (billing/followups.py).
import apiClient from '@/lib/apiClient';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';
import type { PackItem } from '@/api/onlinePay';
import type { PaymentReceipt } from '@/api/collections';

export interface CustomerAddon {
  id: number;
  plan: number;
  name: string;
  price: string;
  validityDays: number;
  validUntil: string | null;
}

export interface FollowUpRow {
  id: number;
  name: string;
  mobile: string;
  area: string;
  box: string;
  payLink: string;
  total: string;
  months?: number;
  items: { name: string; validUntil?: string; amount?: string; period?: string }[];
}
export type FollowUpList = 'expiring' | 'expired' | 'unpaid';

const base = (id: number) => `/contacts/${id}`;

export const packsApi = {
  list: async (customerId: number): Promise<PackItem[]> =>
    toCamelCase<{ packs: PackItem[] }>(unwrapApiData(await apiClient.get(`${base(customerId)}/packs`, { fresh: true } as object))).packs,
  /** Collect the ticked packs together (full amounts): one receipt per pack, one message to the customer. */
  collect: async (customerId: number, body: {
    packs: string[]; method: 'cash' | 'upi' | 'card' | 'other'; note?: string;
    latitude?: number | null; longitude?: number | null; locationAccuracyM?: number | null;
  }): Promise<{ total: string; groupRef: string; payments: PaymentReceipt[] }> =>
    toCamelCase(unwrapApiData(await apiClient.post(`${base(customerId)}/packs`, {
      packs: body.packs, method: body.method, note: body.note ?? '',
      latitude: body.latitude ?? null, longitude: body.longitude ?? null, location_accuracy_m: body.locationAccuracyM ?? null,
    }))),

  addons: async (customerId: number): Promise<CustomerAddon[]> =>
    toCamelCase(unwrapApiData(await apiClient.get(`${base(customerId)}/addons`, { fresh: true } as object))),
  addAddon: async (customerId: number, plan: number, validUntil: string | null): Promise<CustomerAddon[]> =>
    toCamelCase(unwrapApiData(await apiClient.post(`${base(customerId)}/addons`, { plan, valid_until: validUntil ?? '' }))),
  setAddonDate: async (customerId: number, addonId: number, validUntil: string | null): Promise<CustomerAddon[]> =>
    toCamelCase(unwrapApiData(await apiClient.patch(`${base(customerId)}/addons/${addonId}`, { valid_until: validUntil ?? '' }))),
  removeAddon: async (customerId: number, addonId: number): Promise<CustomerAddon[]> =>
    toCamelCase(unwrapApiData(await apiClient.delete(`${base(customerId)}/addons/${addonId}`))),

  followUps: async (list: FollowUpList): Promise<{ count: number; total: string; results: FollowUpRow[] }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/follow-ups', { params: { list }, fresh: true } as object))),
};
