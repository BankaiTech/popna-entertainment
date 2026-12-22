import { create } from 'zustand';
import type { Plan, Customer, DashboardStats, Complaint, Product, CompanyProfile } from '@/models/types';
import { MOCK_ORGANIZATION_ID } from '@/models/types';
import { plansApi, customersApi, dashboardApi } from '@/api/api';
import { complaintsApi } from '@/api/complaints';
import { productsApi } from '@/api/products';
import { companyProfileApi } from '@/api/companyProfile';
import { mockPlans, mockCustomers, mockComplaints, mockPlansExtra, mockCustomersExtra } from '@/api/mockData';
import { useAuthStore } from '@/store/useAuthStore';
import { isMockMode } from '@/lib/apiHelpers';
import { showError } from '@/utils/toast';

/** Live server: no demo data, no bulk start-up load; each list loads when a screen asks for it. */
const LIVE = !isMockMode();

/** One request per list at a time: callers that ask while it is loading get the same answer. */
const running: Record<string, Promise<void> | undefined> = {};
function single(key: string, run: () => Promise<void>): Promise<void> {
  if (!running[key]) running[key] = run().finally(() => { running[key] = undefined; });
  return running[key]!;
}

function resolveOrgId(): string {
  const { organizationId, customerId, role } = useAuthStore.getState();
  if (organizationId) return organizationId;
  // For customer role, look up their org from all mock customers
  if (role === 'customer' && customerId) {
    const allCusts = [...mockCustomers, ...mockCustomersExtra];
    const found = allCusts.find((c) => c.id === customerId);
    if (found?.organizationId) return found.organizationId;
  }
  return MOCK_ORGANIZATION_ID;
}

function getOrgMockProducts(): Product[] {
  const orgId = resolveOrgId();
  const ts = new Date().toISOString();
  const allProducts: Product[] = [
    { id: 1, organizationId: 'org_001', name: 'Cable', productType: 'cable', isActive: true, createdAt: ts, cutoffDate: 10 },
    { id: 2, organizationId: 'org_001', name: 'Internet 1', productType: 'internet', isActive: true, createdAt: ts, cutoffDays: 30 },
    { id: 3, organizationId: 'org_001', name: 'Internet 2', productType: 'internet', isActive: true, createdAt: ts, cutoffDays: 30 },
    { id: 4, organizationId: 'org_001', name: 'Internet 3', productType: 'internet', isActive: true, createdAt: ts, cutoffDays: 30 },
    { id: 5, organizationId: 'org_002', name: 'Clothing', productType: 'physical', isActive: true, createdAt: ts },
    { id: 6, organizationId: 'org_002', name: 'Electronics', productType: 'physical', isActive: true, createdAt: ts },
    { id: 7, organizationId: 'org_002', name: 'Accessories', productType: 'general', isActive: true, createdAt: ts },
    { id: 8, organizationId: 'org_003', name: 'Hair Services', productType: 'service', isActive: true, createdAt: ts },
    { id: 9, organizationId: 'org_003', name: 'Spa Treatments', productType: 'service', isActive: true, createdAt: ts },
    { id: 10, organizationId: 'org_003', name: 'Retail Products', productType: 'physical', isActive: true, createdAt: ts },
    { id: 11, organizationId: 'org_004', name: 'Food', productType: 'food', isActive: true, createdAt: ts },
    { id: 12, organizationId: 'org_004', name: 'Beverages', productType: 'food', isActive: true, createdAt: ts },
    { id: 13, organizationId: 'org_005', name: 'Medicines', productType: 'physical', isActive: true, createdAt: ts },
    { id: 14, organizationId: 'org_005', name: 'Medical Services', productType: 'service', isActive: true, createdAt: ts },
    { id: 15, organizationId: 'org_006', name: 'Memberships', productType: 'service', isActive: true, createdAt: ts },
    { id: 16, organizationId: 'org_006', name: 'Personal Training', productType: 'service', isActive: true, createdAt: ts },
  ];
  return allProducts.filter((p) => p.organizationId === orgId);
}

function getOrgMockData() {
  const orgId = resolveOrgId();
  const allCustomers = [...mockCustomers, ...mockCustomersExtra];
  const allPlans = [...mockPlans, ...mockPlansExtra];
  return {
    customers: allCustomers.filter((c) => c.organizationId === orgId),
    plans: allPlans.filter((p) => p.organizationId === orgId),
    complaints: mockComplaints.filter((c) => c.organizationId === orgId),
    products: getOrgMockProducts(),
  };
}

// SaaS Ready - Admin Full Control: company profile loaded from API, no static defaults in production
const mockCompanyProfile: CompanyProfile = {
  id: 1,
  organizationId: MOCK_ORGANIZATION_ID,
  companyName: '',
  gstin: '',
  addressLine1: '',
  addressLine2: '',
  city: '',
  state: '',
  country: '',
  pincode: '',
  contactNumber: '',
  email: '',
  updatedAt: new Date().toISOString(),
};

interface AppState {
  plans: Plan[];
  customers: Customer[];
  complaints: Complaint[];
  dashboardStats: DashboardStats | null;
  // Multi-tenant ready - backend will isolate by organization
  products: Product[];
  companyProfile: CompanyProfile | null;
  loading: boolean;
  error: string | null;
  initialized: boolean;

  // Actions
  resetStore: () => void;
  initialize: () => Promise<void>;
  fetchPlans: () => Promise<void>;
  fetchPlansByProvider: (provider: string) => Promise<void>;
  addPlan: (plan: Omit<Plan, 'id'>) => Promise<void>;
  updatePlan: (id: number, plan: Partial<Plan>) => Promise<void>;
  deletePlan: (id: number) => Promise<void>;

  fetchCustomers: () => Promise<void>;
  /** Returns the saved customer, or null after showing the server's error. */
  addCustomer: (customer: Omit<Customer, 'id' | 'createdAt' | 'organizationId'> & { organizationId?: string }) => Promise<Customer | null>;
  /** Returns the saved customer, or undefined after showing the server's error. */
  updateCustomer: (id: number, customer: Partial<Customer>) => Promise<Customer | void>;
  deleteCustomer: (id: number) => Promise<void>;

  fetchComplaints: () => Promise<void>;
  addComplaint: (complaint: Omit<Complaint, 'id' | 'createdAt' | 'organizationId'> & { organizationId?: string }) => Promise<void>;
  updateComplaint: (id: number, complaint: Partial<Complaint>) => Promise<void>;

  fetchDashboardStats: () => Promise<void>;

  // Product Management - Multi-tenant ready
  fetchProducts: () => Promise<void>;
  fetchActiveProducts: () => Promise<void>;
  addProduct: (product: Omit<Product, 'id' | 'createdAt'>) => Promise<void>;
  updateProduct: (id: number, product: Partial<Product>) => Promise<void>;
  deleteProduct: (id: number) => Promise<void>;

  // Company Profile - Multi-tenant ready
  fetchCompanyProfile: () => Promise<void>;
  updateCompanyProfile: (profile: Partial<CompanyProfile>) => Promise<void>;

  // Website Settings - Multi-tenant ready
}

export const useStore = create<AppState>((set, get) => ({
  plans: [],
  customers: [],
  complaints: [],
  dashboardStats: null,
  products: LIVE ? [] : getOrgMockProducts(), // demo: show sample data immediately
  companyProfile: mockCompanyProfile,
  loading: false,
  error: null,
  initialized: false,

  resetStore: () => {
    set({ initialized: false, customers: [], plans: [], complaints: [], products: LIVE ? [] : getOrgMockProducts() });
  },

  initialize: async () => {
    if (LIVE) {
      // Live: load the three lists screens share (customers, plans, providers) once, in parallel.
      if (get().initialized) return;
      return single('initialize', async () => {
        await Promise.all([get().fetchCustomers(), get().fetchPlans(), get().fetchProducts()]);
        set({ initialized: true });
      });
    }
    const targetOrgId = resolveOrgId();
    const state = get();
    // Return early only if already initialized AND data is for the correct org
    if (state.initialized && (state.customers.length === 0 || state.customers[0]?.organizationId === targetOrgId)) return;
    set({ loading: true });
    try {
      const orgData = getOrgMockData();
      // Initialize with org-specific mock data immediately (no loading screen)
      set({
        plans: orgData.plans,
        customers: orgData.customers,
        complaints: orgData.complaints,
        products: orgData.products,
        companyProfile: { ...mockCompanyProfile }, // Initialize with mock company profile
        initialized: true,
        loading: false
      });
      // Sync org customers to localStorage for customer login
      try {
        if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(orgData.customers));
      } catch (e) {
        // Ignore localStorage errors
      }
      // Sync with API (which has the same mock data initially, but will have updates)
      // Multi-tenant ready - backend will isolate by organization
      try {
        const [allPlans, apiCustomers, apiComplaints, apiProducts, apiCompanyProfile] = await Promise.all([
          plansApi.getAll(),
          customersApi.getAll(),
          complaintsApi.getAll(),
          productsApi.getAll().catch(() => getOrgMockProducts()),
          companyProfileApi.get().catch(() => mockCompanyProfile),
        ]);
        // Add-on packs (OTT / IPTV) are not main plans: never offered in the customer's plan picker.
        const apiPlans = allPlans.filter((p) => !p.isAddon);
        set({
          plans: apiPlans,
          customers: apiCustomers,
          complaints: apiComplaints,
          products: apiProducts || getOrgMockProducts(),
          companyProfile: apiCompanyProfile || mockCompanyProfile,
        });
      } catch (error) {
        console.error('Error loading data:', error);
        // Keep mock data if API fails
        set({
          products: getOrgMockProducts(),
          companyProfile: mockCompanyProfile,
        });
      }
      // Sync updated customers to localStorage
      try {
        const currentCustomers = get().customers;
        if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(currentCustomers));
      } catch (e) {
        // Ignore localStorage errors
      }
      // Calculate and set dashboard stats
      if (!LIVE) await get().fetchDashboardStats();
    } catch (error) {
      set({ error: 'Failed to initialize', loading: false });
    }
  },

  fetchPlans: async () => {
    if (LIVE) {
      return single('fetchPlans', async () => {
        set({ loading: true });
        try {
          const plans = (await plansApi.getAll()).filter((p) => !p.isAddon);
          set({ plans, error: null, loading: false });
        } catch {
          set({ error: 'Failed to fetch plans', loading: false });
        }
      });
    }
    if (!get().initialized) {
      await get().initialize();
      return;
    }
    set({ loading: true, error: null });
    try {
      const plans = (await plansApi.getAll()).filter((p) => !p.isAddon);
      set({ plans, loading: false });
    } catch (error) {
      set({ error: 'Failed to fetch plans', loading: false });
    }
  },

  fetchPlansByProvider: async (provider: string) => {
    set({ loading: true, error: null });
    try {
      const plans = (await plansApi.getByProvider(provider as any)).filter((p) => !p.isAddon);
      set({ plans, loading: false });
    } catch (error) {
      set({ error: 'Failed to fetch plans', loading: false });
    }
  },

  addPlan: async (plan) => {
    set({ loading: true, error: null });
    try {
      const newPlan = await plansApi.create(plan);
      set((state) => ({ plans: [...state.plans, newPlan], loading: false }));
    } catch (error) {
      set({ error: error instanceof Error ? error.message : 'Failed to add plan', loading: false });
      throw error;
    }
  },

  updatePlan: async (id, plan) => {
    set({ loading: true, error: null });
    try {
      const updatedPlan = await plansApi.update(id, plan);
      set((state) => ({
        plans: state.plans.map((p) => (p.id === id ? updatedPlan : p)),
        loading: false,
      }));
    } catch (error) {
      set({ error: error instanceof Error ? error.message : 'Failed to update plan', loading: false });
      throw error;
    }
  },

  deletePlan: async (id) => {
    set({ loading: true, error: null });
    try {
      await plansApi.delete(id);
      set((state) => ({
        plans: state.plans.filter((p) => p.id !== id),
        loading: false,
      }));
    } catch (error) {
      set({ error: 'Failed to delete plan', loading: false });
    }
  },

  fetchCustomers: async () => {
    if (LIVE) {
      return single('fetchCustomers', async () => {
        set({ loading: true });
        try {
          const customers = await customersApi.getAll();
          set({ customers, error: null, loading: false });
        } catch {
          set({ error: 'Failed to fetch customers', loading: false });
        }
      });
    }
    if (!get().initialized) {
      await get().initialize();
      return;
    }
    set({ loading: true, error: null });
    try {
      const customers = await customersApi.getAll();
      set({ customers, loading: false });
      // Sync to localStorage for customer login lookup
      // TODO: In real implementation, this would be handled by backend
      try {
        if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(customers));
      } catch (e) {
        // Ignore localStorage errors
      }
    } catch (error) {
      set({ error: 'Failed to fetch customers', loading: false });
    }
  },

  addCustomer: async (customer) => {
    // Multi-tenant ready - backend will enforce org isolation
    set({ loading: true, error: null });
    try {
      const newCustomer = await customersApi.create({
        ...customer,
        organizationId: customer.organizationId ?? MOCK_ORGANIZATION_ID,
      });
      set((state) => {
        const updatedCustomers = [...state.customers, newCustomer];
        // Sync to localStorage for customer login
        try {
          if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(updatedCustomers));
        } catch (e) {
          // Ignore localStorage errors
        }
        return { customers: updatedCustomers, loading: false };
      });
      if (!LIVE) await get().fetchDashboardStats();
      return newCustomer;
    } catch (error) {
      // Show why (e.g. "Area is required") instead of failing silently.
      set({ error: 'Failed to add customer', loading: false });
      showError(error instanceof Error && error.message ? error.message : 'Could not save the customer.');
      return null;
    }
  },

  updateCustomer: async (id, customer) => {
    // SaaS Ready - Payment Collection System: both admin and employee may update payment fields (paymentStatus, paymentDescription, paymentUpdatedAt, collectedAmount, balanceAmount) for ALL product types.
    // TODO: In real implementation, validate role and allowed fields in API
    set({ loading: true, error: null });
    try {
      const updatedCustomer = await customersApi.update(id, customer);
      set((state) => {
        const updatedCustomers = state.customers.map((c) => (c.id === id ? updatedCustomer : c));
        // Sync to localStorage for customer login
        try {
          if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(updatedCustomers));
        } catch (e) {
          // Ignore localStorage errors
        }
        return {
          customers: updatedCustomers,
          loading: false,
        };
      });
      if (!LIVE) await get().fetchDashboardStats();
      return updatedCustomer;
    } catch (error) {
      set({ error: 'Failed to update customer', loading: false });
      showError(error instanceof Error && error.message ? error.message : 'Could not save the customer.');
    }
  },

  deleteCustomer: async (id) => {
    // Security check: Only admins can delete customers
    // TODO: In real implementation, check user role from auth store
    // For now, this is handled at UI level, but adding comment for API integration
    set({ loading: true, error: null });
    try {
      await customersApi.delete(id);
      set((state) => {
        const updatedCustomers = state.customers.filter((c) => c.id !== id);
        // Sync to localStorage for customer login
        try {
          if (!LIVE) localStorage.setItem('customers-data', JSON.stringify(updatedCustomers));
        } catch (e) {
          // Ignore localStorage errors
        }
        return {
          customers: updatedCustomers,
          loading: false,
        };
      });
      if (!LIVE) await get().fetchDashboardStats();
    } catch (error) {
      set({ error: 'Failed to delete customer', loading: false });
    }
  },

  fetchComplaints: async () => {
    if (!get().initialized) {
      await get().initialize();
      return;
    }
    set({ loading: true, error: null });
    try {
      const complaints = await complaintsApi.getAll();
      set({ complaints, loading: false });
    } catch (error) {
      set({ error: 'Failed to fetch complaints', loading: false });
    }
  },

  addComplaint: async (complaint) => {
    set({ loading: true, error: null });
    try {
      const newComplaint = await complaintsApi.create({
        ...complaint,
        organizationId: complaint.organizationId ?? MOCK_ORGANIZATION_ID,
      });
      set((state) => ({ complaints: [...state.complaints, newComplaint], loading: false }));
    } catch (error) {
      set({ error: 'Failed to add complaint', loading: false });
    }
  },

  updateComplaint: async (id, complaint) => {
    set({ loading: true, error: null });
    try {
      const updatedComplaint = await complaintsApi.update(id, complaint);
      set((state) => ({
        complaints: state.complaints.map((c) => (c.id === id ? updatedComplaint : c)),
        loading: false,
      }));
    } catch (error) {
      set({ error: 'Failed to update complaint', loading: false });
    }
  },

  fetchDashboardStats: async () => {
    if (!get().initialized) {
      await get().initialize();
      return;
    }
    set({ loading: true, error: null });
    try {
      const stats = await dashboardApi.getStats();
      set({ dashboardStats: stats, loading: false });
    } catch (error) {
      set({ error: 'Failed to fetch dashboard stats', loading: false });
    }
  },

  // Product Management - Multi-tenant ready - backend will isolate by organization
  fetchProducts: async () => {
    if (LIVE) {
      return single('fetchProducts', async () => {
        set({ loading: true });
        try {
          const products = await productsApi.getAll();
          set({ products, error: null, loading: false });
        } catch {
          set({ error: 'Failed to fetch products', loading: false });
        }
      });
    }
    set({ loading: true, error: null });
    try {
      const apiProducts = await productsApi.getAll();
      set({ products: apiProducts || getOrgMockProducts(), loading: false });
    } catch (error) {
      console.error('Failed to fetch products:', error);
      set({ error: 'Failed to fetch products', loading: false, products: getOrgMockProducts() });
    }
  },

  fetchActiveProducts: async () => {
    set({ loading: true, error: null });
    try {
      const apiProducts = await productsApi.getActive();
      set({ products: apiProducts || getOrgMockProducts().filter(p => p.isActive), loading: false });
    } catch (error) {
      console.error('Failed to fetch active products:', error);
      set({ error: 'Failed to fetch active products', loading: false, products: getOrgMockProducts().filter(p => p.isActive) });
    }
  },

  addProduct: async (product) => {
    set({ loading: true, error: null });
    try {
      const newProduct = await productsApi.create({
        ...product,
        organizationId: product.organizationId ?? MOCK_ORGANIZATION_ID,
      });
      set((state) => ({ products: [...state.products, newProduct], loading: false }));
    } catch (error) {
      set({ error: 'Failed to add product', loading: false });
    }
  },

  updateProduct: async (id, product) => {
    set({ loading: true, error: null });
    try {
      const updatedProduct = await productsApi.update(id, product);
      set((state) => ({
        products: state.products.map((p) => (p.id === id ? updatedProduct : p)),
        loading: false,
      }));
    } catch (error) {
      set({ error: 'Failed to update product', loading: false });
    }
  },

  deleteProduct: async (id) => {
    set({ loading: true, error: null });
    try {
      await productsApi.delete(id);
      set((state) => ({
        products: state.products.filter((p) => p.id !== id),
        loading: false,
      }));
    } catch (error) {
      set({ error: 'Failed to delete product', loading: false });
    }
  },

  // Company Profile - Multi-tenant ready - backend will isolate by organization
  fetchCompanyProfile: async () => {
    set({ loading: true, error: null });
    try {
      const profile = await companyProfileApi.get();
      set({ companyProfile: profile || mockCompanyProfile, loading: false });
    } catch (error) {
      console.error('Failed to fetch company profile:', error);
      set({ error: 'Failed to fetch company profile', loading: false, companyProfile: mockCompanyProfile });
    }
  },

  updateCompanyProfile: async (profile) => {
    set({ loading: true, error: null });
    try {
      const updatedProfile = await companyProfileApi.update(profile);
      set({ companyProfile: updatedProfile, loading: false });
    } catch (error) {
      set({ error: 'Failed to update company profile', loading: false });
    }
  },
}));
