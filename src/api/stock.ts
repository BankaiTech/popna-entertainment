/** Stock, suppliers, purchases and sales — Django API only. */
import apiClient from '@/lib/apiClient';
import { toCamelCase, toSnakeCase, unwrapApiData } from '@/lib/apiHelpers';

export type StockCategory = 'stb' | 'onu' | 'router' | 'cable' | 'accessory' | 'other';
export const CATEGORY_LABEL: Record<StockCategory, string> = {
  stb: 'Set-top box', onu: 'ONU / modem', router: 'Router', cable: 'Cable / wire', accessory: 'Accessory', other: 'Other',
};

export interface StockItem {
  id: number; name: string; category: StockCategory; brand: string; barcode: string; hsnCode: string;
  unit: 'pcs' | 'm' | 'roll'; trackSerials: boolean; purchasePrice: string; salePrice: string; gstRate: string;
  lowStockLevel: number; isActive: boolean; onHand: string; lowStock: boolean;
}
export type UnitStatus = 'in_stock' | 'with_staff' | 'issued' | 'sold' | 'faulty' | 'returned';
export const UNIT_STATUS_LABEL: Record<UnitStatus, string> = {
  in_stock: 'In stock', with_staff: 'With staff', issued: 'With customer (free / rent)', sold: 'Sold',
  faulty: 'Faulty', returned: 'Returned to supplier',
};
export interface StockUnit {
  id: number; serial: string; mac: string; note: string; status: UnitStatus; item: number; itemName: string;
  category: StockCategory; salePrice: string; gstRate: string; customer: number | null; customerName: string | null;
  customerStatus: string | null; heldBy: number | null; heldByName: string | null; heldByUsername: string | null;
  updatedAt: string;
}
export type UnitAction = 'to_staff' | 'back_to_stock' | 'issue' | 'take_back' | 'faulty' | 'return_supplier';
export interface UnitEvent {
  id: number; kind: string; customerName: string | null; staffName: string | null; byName: string | null;
  note: string; createdAt: string;
}
export const EVENT_LABEL: Record<string, string> = {
  purchased: 'Bought', sold: 'Sold', issued: 'Given to customer', taken_back: 'Taken back (good)',
  taken_back_faulty: 'Taken back (faulty)', to_staff: 'Given to staff', back_to_stock: 'Back in stock',
  faulty: 'Marked faulty', returned: 'Returned to supplier', edited: 'Details changed',
};
export interface NetDevice {
  id: number; key: string; source: string; online: boolean; mac: string; ip: string; uptimeSeconds: number | null;
  rxPower: string | null; disabled: boolean; customer: number | null; customerName: string | null;
  customerArea: string | null; customerMobile: string | null; linkedByHand: boolean; lastOnlineAt: string | null;
  changedAt: string | null; connectorName: string;
}
export interface NetConnector {
  id: number; name: string; tokenHint: string; isActive: boolean; source: string; lastReportAt: string | null;
  devices: number; reporting: boolean; token?: string;
}
export interface NetSummary {
  total: number; online: number; offline: number; disabled: number; notMatched: number; connectors: NetConnector[];
}
export interface Supplier { id: number; name: string; mobile: string; gstin: string; address: string }
export interface DocLine {
  id: number; item: number; itemName: string; hsnCode: string; quantity: string; unitPrice: string; gstRate: string;
  taxable: string; gstAmount: string; total: string; serials: string[];
}
export interface Purchase {
  id: number; supplier: number; supplierName: string; billNo: string; billDate: string; taxableTotal: string;
  gstTotal: string; grandTotal: string; note: string; lines: DocLine[];
}
export interface Sale {
  id: number; invoiceNo: string; saleDate: string; customer: number | null; customerName: string; customerMobile: string;
  paymentMethod: 'cash' | 'upi' | 'credit'; taxableTotal: string; gstTotal: string; cgst: string; sgst: string;
  grandTotal: string; note: string; lines: DocLine[];
}
export interface LineInput { itemId: number; quantity?: number; unitPrice: number; gstRate?: number; serials?: string[] }

const list = async <T,>(url: string, params?: Record<string, unknown>): Promise<T[]> => {
  const data = unwrapApiData<unknown[]>(await apiClient.get(url, { params }));
  return (Array.isArray(data) ? data : []).map((x) => toCamelCase<T>(x));
};
const one = async <T,>(p: Promise<unknown>): Promise<T> => toCamelCase<T>(unwrapApiData((await p) as never));
const lines = (ls: LineInput[]) => ls.map((l) => toSnakeCase(l as unknown as Record<string, unknown>));

export const stockApi = {
  items: (params?: Record<string, unknown>) => list<StockItem>('/stock-items', params),
  saveItem: (item: Partial<StockItem>) =>
    one<StockItem>(item.id
      ? apiClient.patch(`/stock-items/${item.id}`, toSnakeCase(item as Record<string, unknown>))
      : apiClient.post('/stock-items', toSnakeCase(item as Record<string, unknown>))),
  units: (params: Record<string, unknown>) => list<StockUnit>('/stock-units', params),
  moveUnit: (id: number, action: UnitAction, extra: { customerId?: number; staffId?: number; condition?: 'good' | 'faulty'; note?: string } = {}) =>
    one<StockUnit>(apiClient.post(`/stock-units/${id}/move`, { action, customer_id: extra.customerId, staff_id: extra.staffId,
      condition: extra.condition, note: extra.note ?? '' })),
  updateUnit: (id: number, data: { mac?: string; note?: string }) => one<StockUnit>(apiClient.patch(`/stock-units/${id}`, data)),
  unitHistory: (id: number) => list<UnitEvent>(`/stock-units/${id}/history`),
  suppliers: () => list<Supplier>('/suppliers'),
  addSupplier: (s: Partial<Supplier>) => one<Supplier>(apiClient.post('/suppliers', toSnakeCase(s as Record<string, unknown>))),
  purchases: () => list<Purchase>('/purchases'),
  createPurchase: (p: { supplierId: number; billNo?: string; billDate?: string; note?: string; lines: LineInput[] }) =>
    one<Purchase>(apiClient.post('/purchases', { supplier_id: p.supplierId, bill_no: p.billNo ?? '', bill_date: p.billDate,
      note: p.note ?? '', lines: lines(p.lines) })),
  sales: () => list<Sale>('/sales'),
  createSale: (s: { customerId?: number | null; customerName?: string; customerMobile?: string;
    paymentMethod: Sale['paymentMethod']; note?: string; lines: LineInput[] }) =>
    one<Sale>(apiClient.post('/sales', { customer_id: s.customerId ?? null, customer_name: s.customerName ?? '',
      customer_mobile: s.customerMobile ?? '', payment_method: s.paymentMethod, note: s.note ?? '', lines: lines(s.lines) })),
};

export const rupees = (v: string | number) => `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

export const networkApi = {
  summary: () => one<NetSummary>(apiClient.get('/network/summary')),
  devices: async (params: Record<string, unknown>): Promise<{ count: number; results: NetDevice[] }> => {
    const d = (await apiClient.get('/network/devices', { params })).data as { count: number; results: unknown[] };
    return { count: d.count ?? 0, results: (d.results ?? []).map((x) => toCamelCase<NetDevice>(x)) };
  },
  link: (id: number, customer: number | null) => one<NetDevice>(apiClient.patch(`/network/devices/${id}`, { customer })),
  addConnector: (name: string) => one<NetConnector>(apiClient.post('/network/connectors', { name })),
  deleteConnector: async (id: number) => { await apiClient.delete(`/network/connectors/${id}`); },
};

/** "3h 20m" from seconds. */
export function shortDuration(sec: number | null): string {
  if (sec == null) return '';
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}
