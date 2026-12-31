// Replace with real API call later
import type { Plan, Customer, DashboardStats, Provider } from '@/models/types';
import { MOCK_ORGANIZATION_ID } from '@/models/types';
import apiClient from '@/lib/apiClient';
import { isMockMode, toCamelCase, toSnakeCase, unwrapApiData } from '@/lib/apiHelpers';
import { mockPlans, mockCustomers, mockPlansExtra, mockCustomersExtra } from './mockData';
import { complaintsApi } from './complaints';
import { connectionRequestsApi } from './connectionRequests';
import { salesInvoicesApi } from './invoices';
import { productsApi } from './products';
import { useAuthStore } from '@/store/useAuthStore';
import { endpoints } from './endpoints';

// Multi-tenant ready - backend will enforce org isolation. All data scoped by organizationId.
// In-memory storage for mock data (simulates backend) — all orgs combined
let plansData: Plan[] = [...mockPlans, ...mockPlansExtra];
let customersData: Customer[] = [...mockCustomers, ...mockCustomersExtra];

function getCurrentOrgId(): string {
  const { organizationId, customerId, role } = useAuthStore.getState();
  if (organizationId) return organizationId;
  // For customer role, infer org from customer record
  if (role === 'customer' && customerId) {
    const allCusts = [...mockCustomers, ...mockCustomersExtra];
    const found = allCusts.find((c) => c.id === customerId);
    if (found?.organizationId) return found.organizationId;
  }
  return MOCK_ORGANIZATION_ID;
}

const emptyAddress = { line1: '', line2: '', city: '', state: '', country: 'India' };

function mapContactToCustomer(raw: Record<string, unknown>): Customer {
  const c = toCamelCase<Record<string, unknown>>(raw);
  return {
    id: Number(c.id),
    organizationId: String(c.organizationId ?? getCurrentOrgId()),
    name: String(c.name ?? ''),
    email: String(c.email ?? ''),
    mobile: String(c.mobile ?? ''),
    password: c.password != null ? String(c.password) : undefined,
    connectionType: (c.connectionType ?? c.contactType ?? '') as Provider,
    package: String(c.package ?? c.planName ?? ''),
    status: (c.status === 'Inactive' || c.status === 'inactive' ? 'Inactive' : 'Active') as Customer['status'],
    // Server field names: notes, customer_code, stb_number, box_number, can_caf_id
    description: c.notes != null ? String(c.notes) : c.description != null ? String(c.description) : undefined,
    cin: c.customerCode != null ? String(c.customerCode) : undefined,
    stbNumber: c.stbNumber != null ? String(c.stbNumber) : undefined,
    boxNumber: c.boxNumber != null ? String(c.boxNumber) : undefined,
    canCafId: c.canCafId != null ? String(c.canCafId) : undefined,
    permanentDiscount: c.permanentDiscount != null ? Number(c.permanentDiscount) : undefined,
    address: (c.address as Customer['address']) ?? emptyAddress,
    additionalAddresses: c.additionalAddresses as Customer['additionalAddresses'],
    createdAt: String(c.createdAt ?? new Date().toISOString()),
    paymentStatus: c.paymentStatus as Customer['paymentStatus'],
    paymentDescription: c.paymentDescription != null ? String(c.paymentDescription) : undefined,
    paymentUpdatedAt: c.paymentUpdatedAt != null ? String(c.paymentUpdatedAt) : undefined,
    paymentMethod: c.paymentMethod as Customer['paymentMethod'],
    collectedAmount: c.collectedAmount != null ? Number(c.collectedAmount) : undefined,
    balanceAmount: c.balanceAmount != null ? Number(c.balanceAmount) : undefined,
    serviceStatus: c.serviceStatus as Customer['serviceStatus'],
    packsDue: Number(c.packsDue ?? 0),
    olderDue: Number(c.olderDue ?? 0),
    dueDate: c.dueDate != null ? String(c.dueDate) : null,
    validUntil: c.validUntil != null ? String(c.validUntil) : null,
    smsLanguage: (c.smsLanguage as Customer['smsLanguage']) ?? '',
    whatsappLanguage: (c.whatsappLanguage as Customer['whatsappLanguage']) ?? '',
    category: c.category as Customer['category'],
    area: c.area != null ? String(c.area) : undefined,
    collectorIds: Array.isArray(c.collectorIds) ? (c.collectorIds as unknown[]).map(Number) : [],
    collectorNames: Array.isArray(c.collectorNames) ? (c.collectorNames as unknown[]).map(String) : [],
    stickerNumber: c.stickerNumber != null ? Number(c.stickerNumber) : null,
  };
}

/**
 * App customer → server fields. Before this, the area typed in the form and the description / customer
 * code were silently dropped, and editing a customer blanked its STB / box / CAF numbers.
 */
function contactPayload(customer: Partial<Customer>): Record<string, unknown> {
  const {
    area, description, cin,
    // not stored on the server for cable / internet customers
    gstin: _gstin, tags: _tags, customFields: _cf, additionalAddresses: _aa, creditLimit: _cl,
    loyaltyPoints: _lp, password: _pw, smsLanguage: _sl, collectorNames: _cn, whatsappLanguage: _wl,
    packsDue: _pd, olderDue: _od,
    ...rest
  } = customer;
  const payload: Record<string, unknown> = { ...rest };
  if (area !== undefined) payload.areaName = area; // found or created by name on the server
  if (description !== undefined) payload.notes = description;
  if (cin !== undefined) payload.customerCode = cin;
  if (customer.connectionType) payload.contact_type = 'customer';
  return toSnakeCase(payload);
}

/** Price incl. GST, rounded to paise like the server (0% GST = same price). */
export function planPriceWithGst(price: number, gstRate: number): number {
  return Math.round(price * (100 + (gstRate || 0))) / 100;
}

/** ₹230 / ₹241.50 / ₹1,250 */
export const rupeesIN = (n: number): string =>
  `₹${n.toLocaleString('en-IN', { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;

/** The amount a customer pays for this plan per month. */
export const planMonthly = (p: Pick<Plan, 'price' | 'gstRate' | 'priceWithGst'>): number =>
  p.priceWithGst ?? planPriceWithGst(p.price, p.gstRate);

function mapPlan(raw: Record<string, unknown>): Plan {
  const p = toCamelCase<Record<string, unknown>>(raw);
  return {
    id: Number(p.id),
    organizationId: getCurrentOrgId(),
    provider: String(p.provider ?? '') as Provider,
    planName: String(p.planName ?? p.name ?? ''),
    imageUrl: '',
    price: Number(p.price ?? 0),
    gstRate: Number(p.gstRate ?? 0),
    priceWithGst: Number(p.priceWithGst ?? p.finalPrice ?? planPriceWithGst(Number(p.price ?? 0), Number(p.gstRate ?? 0))),
    installationAmount: Number(p.installationAmount ?? 0),
    description: String(p.description ?? ''),
    permanentDiscount: 0,
    isActive: p.isActive !== false,
    category: p.category === 'cable' || p.category === 'internet' ? p.category : undefined,
    validityDays: p.validityDays == null ? null : Number(p.validityDays),
    isAddon: p.isAddon === true,
  };
}

function planPayload(plan: Partial<Plan>): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  if (plan.provider !== undefined) payload.provider = plan.provider;
  if (plan.planName !== undefined) payload.name = plan.planName;
  if (plan.price !== undefined) payload.price = plan.price;
  if (plan.gstRate !== undefined) payload.gst_rate = plan.gstRate;
  if (plan.installationAmount !== undefined) payload.installation_amount = plan.installationAmount;
  if (plan.description !== undefined) payload.description = plan.description;
  if (plan.isActive !== undefined) payload.is_active = plan.isActive;
  if (plan.validityDays !== undefined) payload.validity_days = plan.validityDays;
  if (plan.isAddon !== undefined) payload.is_addon = plan.isAddon;
  return payload;
}

// Plans API
export const plansApi = {
  getAll: async (): Promise<Plan[]> => {
    if (!isMockMode()) {
      const response = await apiClient.get(endpoints.plans);
      const list = unwrapApiData<Record<string, unknown>[]>(response);
      return (Array.isArray(list) ? list : []).map(mapPlan);
    }
    const orgId = getCurrentOrgId();
    return Promise.resolve(plansData.filter((p) => p.organizationId === orgId));
  },
  getByProvider: async (provider: Provider): Promise<Plan[]> => {
    if (!isMockMode()) {
      const all = await plansApi.getAll();
      return all.filter((p) => p.provider.toLowerCase() === String(provider).toLowerCase());
    }
    const orgId = getCurrentOrgId();
    return Promise.resolve(plansData.filter((p) => p.organizationId === orgId && p.provider === provider));
  },
  getById: async (id: number): Promise<Plan> => {
    if (!isMockMode()) {
      const response = await apiClient.get(`${endpoints.plans}/${id}`);
      return mapPlan(unwrapApiData<Record<string, unknown>>(response));
    }
    const plan = plansData.find((p) => p.id === id);
    if (!plan) throw new Error('Plan not found');
    return Promise.resolve(plan);
  },
  create: async (plan: Omit<Plan, 'id'>): Promise<Plan> => {
    if (!isMockMode()) {
      const response = await apiClient.post(endpoints.plans, planPayload(plan));
      return mapPlan(unwrapApiData<Record<string, unknown>>(response));
    }
    const newPlan: Plan = {
      ...plan,
      organizationId: plan.organizationId ?? MOCK_ORGANIZATION_ID,
      id: Math.max(...plansData.map((p) => p.id), 0) + 1,
    };
    plansData.push(newPlan);
    return Promise.resolve(newPlan);
  },
  /** Add several plans of one provider at once. All or nothing (the server names the wrong row). */
  createMany: async (provider: string, plans: Partial<Plan>[]): Promise<Plan[]> => {
    if (!isMockMode()) {
      const response = await apiClient.post(`${endpoints.plans}/bulk`, {
        provider, plans: plans.map((p) => planPayload({ ...p, provider: provider as Provider })),
      });
      const list = unwrapApiData<Record<string, unknown>[]>(response);
      return (Array.isArray(list) ? list : []).map(mapPlan);
    }
    const made: Plan[] = [];
    for (const p of plans) made.push(await plansApi.create({ ...(p as Omit<Plan, 'id'>), provider: provider as Provider }));
    return made;
  },
  update: async (id: number, plan: Partial<Plan>): Promise<Plan> => {
    if (!isMockMode()) {
      const response = await apiClient.patch(`${endpoints.plans}/${id}`, planPayload(plan));
      return mapPlan(unwrapApiData<Record<string, unknown>>(response));
    }
    const index = plansData.findIndex((p) => p.id === id);
    if (index === -1) throw new Error('Plan not found');
    plansData[index] = { ...plansData[index], ...plan };
    return Promise.resolve(plansData[index]);
  },
  delete: async (id: number): Promise<void> => {
    if (!isMockMode()) {
      await apiClient.delete(`${endpoints.plans}/${id}`);
      return;
    }
    const index = plansData.findIndex((p) => p.id === id);
    if (index === -1) throw new Error('Plan not found');
    plansData.splice(index, 1);
    return Promise.resolve();
  },
};

// Customers API (backend: /contacts)
export const customersApi = {
  getAll: async (): Promise<Customer[]> => {
    if (isMockMode()) {
      const orgId = getCurrentOrgId();
      return Promise.resolve(customersData.filter((c) => c.organizationId === orgId));
    }
    const response = await apiClient.get(endpoints.contacts);
    const list = unwrapApiData<Record<string, unknown>[]>(response);
    return (Array.isArray(list) ? list : []).map(mapContactToCustomer);
  },
  getById: async (id: number): Promise<Customer> => {
    if (isMockMode()) {
      const customer = customersData.find((c) => c.id === id);
      if (!customer) throw new Error('Customer not found');
      return Promise.resolve(customer);
    }
    const response = await apiClient.get(`${endpoints.contacts}/${id}`);
    return mapContactToCustomer(unwrapApiData<Record<string, unknown>>(response));
  },
  create: async (customer: Omit<Customer, 'id' | 'createdAt'>): Promise<Customer> => {
    if (isMockMode()) {
      const newCustomer: Customer = {
        ...customer,
        organizationId: customer.organizationId ?? MOCK_ORGANIZATION_ID,
        id: Math.max(...customersData.map((c) => c.id), 0) + 1,
        createdAt: new Date().toISOString(),
      };
      customersData.push(newCustomer);
      return Promise.resolve(newCustomer);
    }
    const response = await apiClient.post(endpoints.contacts, contactPayload(customer));
    return mapContactToCustomer(unwrapApiData<Record<string, unknown>>(response));
  },
  update: async (id: number, customer: Partial<Customer>): Promise<Customer> => {
    if (isMockMode()) {
      const index = customersData.findIndex((c) => c.id === id);
      if (index === -1) throw new Error('Customer not found');
      customersData[index] = { ...customersData[index], ...customer };
      return Promise.resolve(customersData[index]);
    }
    const response = await apiClient.patch(`${endpoints.contacts}/${id}`, contactPayload(customer));
    return mapContactToCustomer(unwrapApiData<Record<string, unknown>>(response));
  },
  delete: async (id: number): Promise<void> => {
    if (isMockMode()) {
      const index = customersData.findIndex((c) => c.id === id);
      if (index === -1) throw new Error('Customer not found');
      customersData.splice(index, 1);
      return Promise.resolve();
    }
    await apiClient.delete(`${endpoints.contacts}/${id}`);
  },
};

// Dashboard API
// Note: DashboardStats type is kept for backward compatibility.
// The Dashboard UI component now calculates stats dynamically from products.
// Multi-tenant ready - backend will calculate stats per organization.
export const dashboardApi = {
  getStats: async (): Promise<DashboardStats> => {
    if (!isMockMode()) {
      const response = await apiClient.get(endpoints.dashboardStats);
      const s = unwrapApiData<{
        customers?: { total?: number; active?: number; inactive?: number; new_this_month?: number };
        by_provider?: { provider: string; active: number; inactive: number }[];
        this_month?: { billed?: string | number; collected?: string | number };
      }>(response);
      const activeByProvider: Record<string, number> = {};
      const inactiveByProvider: Record<string, number> = {};
      (s.by_provider ?? []).forEach((r) => {
        activeByProvider[r.provider] = r.active;
        inactiveByProvider[r.provider] = r.inactive;
      });
      const billed = Number(s.this_month?.billed ?? 0);
      const collected = Number(s.this_month?.collected ?? 0);
      return {
        totalCustomers: s.customers?.total ?? 0,
        newCustomersThisMonth: s.customers?.new_this_month ?? 0,
        activeCustomers: s.customers?.active ?? 0,
        inactiveCustomers: s.customers?.inactive ?? 0,
        activeByProvider,
        inactiveByProvider,
        totalAmountCollected: collected,
        totalPendingAmount: Math.max(billed - collected, 0),
        overdueAmount: 0,
        totalComplaints: 0,
        activeComplaints: 0,
        onHoldComplaints: 0,
        newConnectionRequests: 0,
        convertedConnections: 0,
        totalActivePlans: 0,
        totalProducts: Object.keys(activeByProvider).length,
      };
    }
    const [customers, complaints, connectionRequests, invoices, plans, products] = await Promise.all([
      customersApi.getAll(),
      complaintsApi.getAll(),
      connectionRequestsApi.getAll(),
      salesInvoicesApi.getAll(),
      plansApi.getAll(),
      productsApi.getAll(),
    ]);

    const now = new Date();
    const currentMonth = now.getMonth();
    const currentYear = now.getFullYear();

    const newCustomersThisMonth = customers.filter((c) => {
      const created = new Date(c.createdAt);
      return created.getMonth() === currentMonth && created.getFullYear() === currentYear;
    }).length;

    const activeByProvider: Record<string, number> = {};
    const inactiveByProvider: Record<string, number> = {};

    customers.forEach((customer) => {
      const key = customer.connectionType || '';
      if (customer.status === 'Active') {
        activeByProvider[key] = (activeByProvider[key] ?? 0) + 1;
      } else {
        inactiveByProvider[key] = (inactiveByProvider[key] ?? 0) + 1;
      }
    });

    // Payment Metrics - from invoices
    const totalAmountCollected = invoices
      .filter((inv) => inv.status === 'paid')
      .reduce((sum, inv) => sum + inv.totalAmount, 0);
    const totalPendingAmount = invoices
      .filter((inv) => inv.status !== 'paid')
      .reduce((sum, inv) => sum + inv.totalAmount, 0);
    const overdueAmount = invoices
      .filter((inv) => inv.status === 'overdue')
      .reduce((sum, inv) => sum + inv.totalAmount, 0);

    // Complaint Metrics
    const totalComplaints = complaints.length;
    const activeComplaints = complaints.filter((c) => c.status === 'active').length;
    const onHoldComplaints = complaints.filter((c) => c.status === 'on-hold').length;

    // Connection Metrics
    const newConnectionRequests = connectionRequests.filter((cr) => cr.status === 'New').length;
    const convertedConnections = connectionRequests.filter((cr) => cr.status === 'Converted').length;

    // Plan & Product Metrics
    const totalActivePlans = plans.length;
    const totalProducts = products.filter((p) => p.isActive).length;

    return {
      totalCustomers: customers.length,
      newCustomersThisMonth,
      activeCustomers: customers.filter((c) => c.status === 'Active').length,
      inactiveCustomers: customers.filter((c) => c.status === 'Inactive').length,
      activeByProvider,
      inactiveByProvider,
      totalAmountCollected,
      totalPendingAmount,
      overdueAmount,
      totalComplaints,
      activeComplaints,
      onHoldComplaints,
      newConnectionRequests,
      convertedConnections,
      totalActivePlans,
      totalProducts,
    };
  },
  getLastCustomers: async (limit: number = 5): Promise<Customer[]> => {
    if (!isMockMode()) {
      const response = await apiClient.get(endpoints.contacts, { params: { ordering: '-created_at' } });
      const list = unwrapApiData<Record<string, unknown>[]>(response);
      return (Array.isArray(list) ? list : []).slice(0, limit).map(mapContactToCustomer);
    }
    const customers = await customersApi.getAll();
    return customers
      .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
      .slice(0, limit);
  },
};
