import type { InventoryProduct, Category, SubCategory, Unit, Branch, TaxRate, Warranty } from '@/models/types';
import { MOCK_ORGANIZATION_ID } from '@/models/types';
import apiClient from '@/lib/apiClient';
import { isMockMode, toCamelCase, toSnakeCase, unwrapApiData } from '@/lib/apiHelpers';
import { endpoints } from './endpoints';

const now = () => new Date().toISOString();

// ===== Seed Data =====
let unitsData: Unit[] = [
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: 'Pieces', shortName: 'Pc', createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: 'Kilogram', shortName: 'Kg', createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, name: 'Litre', shortName: 'L', createdAt: now() },
    { id: 4, organizationId: MOCK_ORGANIZATION_ID, name: 'Meter', shortName: 'm', createdAt: now() },
    { id: 5, organizationId: MOCK_ORGANIZATION_ID, name: 'Box', shortName: 'Box', createdAt: now() },
    { id: 6, organizationId: MOCK_ORGANIZATION_ID, name: 'Serving', shortName: 'Srv', createdAt: now() },
    { id: 7, organizationId: MOCK_ORGANIZATION_ID, name: 'Session', shortName: 'Sess', createdAt: now() },
    { id: 8, organizationId: MOCK_ORGANIZATION_ID, name: 'Strip', shortName: 'Strp', createdAt: now() },
];

let categoriesData: Category[] = [
    // ISP (org_001)
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: 'Electronics', code: 'ELEC', description: 'Electronic items', createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: 'Groceries', code: 'GROC', description: 'Grocery items', createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, name: 'Clothing', code: 'CLTH', description: 'Clothing & apparel', createdAt: now() },
];

let subCategoriesData: SubCategory[] = [
    // ISP
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, categoryId: 1, name: 'Mobile Phones', createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, categoryId: 1, name: 'Laptops', createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, categoryId: 2, name: 'Beverages', createdAt: now() },
    { id: 4, organizationId: MOCK_ORGANIZATION_ID, categoryId: 3, name: 'Men', createdAt: now() },
    { id: 5, organizationId: MOCK_ORGANIZATION_ID, categoryId: 3, name: 'Women', createdAt: now() },
    // Retail
    // Salon
    // Restaurant
    // Healthcare
    // Gym
];

let branchesData: Branch[] = [
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: 'Main Branch', location: 'Chennai', createdAt: now(), isActive: true },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: 'Branch 2', location: 'Coimbatore', createdAt: now(), isActive: false },
];

let taxRatesData: TaxRate[] = [
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: 'GST 5%', rate: 5, type: 'exclusive', createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: 'GST 12%', rate: 12, type: 'exclusive', createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, name: 'GST 18%', rate: 18, type: 'exclusive', createdAt: now() },
    { id: 4, organizationId: MOCK_ORGANIZATION_ID, name: 'GST 28%', rate: 28, type: 'exclusive', createdAt: now() },
    { id: 5, organizationId: MOCK_ORGANIZATION_ID, name: 'No Tax', rate: 0, type: 'exclusive', createdAt: now() },
];

let warrantiesData: Warranty[] = [
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: '6 Months', duration: 6, durationUnit: 'months', createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: '1 Year', duration: 1, durationUnit: 'years', createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, name: '2 Years', duration: 2, durationUnit: 'years', createdAt: now() },
];

let inventoryProductsData: InventoryProduct[] = [
    // ── ISP (org_001) ──
    { id: 1, organizationId: MOCK_ORGANIZATION_ID, name: 'Samsung Galaxy S24', sku: 'SAM-S24-001', categoryId: 1, categoryCode: 'ELEC', subCategoryId: 1, branchId: 1, unitId: 1, stockAlert: 10, taxType: 'exclusive', taxRateId: 3, warrantyId: 2, description: 'Samsung Galaxy S24 Ultra', price: 79999, currentStock: 25, variants: [{ id: 1, variantName: '128GB Black', price: 79999, taxType: 'exclusive', skuId: 'SAM-S24-128B', warrantyId: 2, currentStock: 15 }, { id: 2, variantName: '256GB Silver', price: 89999, taxType: 'exclusive', skuId: 'SAM-S24-256S', warrantyId: 2, currentStock: 10 }], isActive: true, createdAt: now() },
    { id: 2, organizationId: MOCK_ORGANIZATION_ID, name: 'Organic Green Tea', sku: 'TEA-GRN-001', categoryId: 2, categoryCode: 'GROC', subCategoryId: 3, branchId: 1, unitId: 5, stockAlert: 50, taxType: 'inclusive', taxRateId: 1, description: 'Premium organic green tea - 100 bags', price: 299, currentStock: 120, variants: [], isActive: true, createdAt: now() },
    { id: 3, organizationId: MOCK_ORGANIZATION_ID, name: 'TP-Link Archer AX73', sku: 'TPL-AX73-001', categoryId: 1, categoryCode: 'ELEC', subCategoryId: 2, branchId: 1, unitId: 1, stockAlert: 5, taxType: 'exclusive', taxRateId: 3, warrantyId: 3, description: 'AX5400 Dual-Band Wi-Fi 6 Router', price: 8999, currentStock: 18, variants: [], isActive: true, createdAt: now() },
    { id: 4, organizationId: MOCK_ORGANIZATION_ID, name: 'Internet Basic 50 Mbps', sku: 'PLN-INT-050', categoryId: 1, categoryCode: 'ELEC', branchId: 1, unitId: 1, stockAlert: 0, taxType: 'exclusive', taxRateId: 3, productType: 'service', description: 'Basic internet plan - 50 Mbps unlimited', price: 499, variants: [], isActive: true, createdAt: now() },
    { id: 5, organizationId: MOCK_ORGANIZATION_ID, name: 'Internet Pro 100 Mbps', sku: 'PLN-INT-100', categoryId: 1, categoryCode: 'ELEC', branchId: 1, unitId: 1, stockAlert: 0, taxType: 'exclusive', taxRateId: 3, productType: 'service', description: 'Pro internet plan - 100 Mbps unlimited', price: 799, variants: [], isActive: true, createdAt: now() },
    { id: 6, organizationId: MOCK_ORGANIZATION_ID, name: 'Cable TV Basic', sku: 'PLN-CBL-BAS', categoryId: 1, categoryCode: 'ELEC', branchId: 1, unitId: 1, stockAlert: 0, taxType: 'inclusive', taxRateId: 2, productType: 'service', description: 'Basic cable TV - 200+ channels', price: 250, variants: [], isActive: true, createdAt: now() },





];

// ===== Helper for ID generation =====
const nextId = <T extends { id: number }>(arr: T[]) => Math.max(...arr.map((x) => x.id), 0) + 1;

// ===== Units API =====
export const unitsApi = {
    getAll: async (): Promise<Unit[]> => Promise.resolve([...unitsData]),
    create: async (unit: Omit<Unit, 'id' | 'createdAt'>): Promise<Unit> => {
        const newUnit: Unit = { ...unit, organizationId: unit.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(unitsData), createdAt: new Date().toISOString() };
        unitsData.push(newUnit);
        return Promise.resolve(newUnit);
    },
    update: async (id: number, unit: Partial<Unit>): Promise<Unit> => {
        const i = unitsData.findIndex((u) => u.id === id);
        if (i === -1) throw new Error('Unit not found');
        unitsData[i] = { ...unitsData[i], ...unit };
        return Promise.resolve(unitsData[i]);
    },
    delete: async (id: number): Promise<void> => {
        unitsData = unitsData.filter((u) => u.id !== id);
    },
};

// ===== Categories API =====
export const categoriesApi = {
    getAll: async (): Promise<Category[]> => Promise.resolve([...categoriesData]),
    create: async (cat: Omit<Category, 'id' | 'createdAt'>): Promise<Category> => {
        const newCat: Category = { ...cat, organizationId: cat.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(categoriesData), createdAt: new Date().toISOString() };
        categoriesData.push(newCat);
        return Promise.resolve(newCat);
    },
    update: async (id: number, cat: Partial<Category>): Promise<Category> => {
        const i = categoriesData.findIndex((c) => c.id === id);
        if (i === -1) throw new Error('Category not found');
        categoriesData[i] = { ...categoriesData[i], ...cat };
        return Promise.resolve(categoriesData[i]);
    },
    delete: async (id: number): Promise<void> => {
        categoriesData = categoriesData.filter((c) => c.id !== id);
    },
};

// ===== SubCategories API =====
export const subCategoriesApi = {
    getAll: async (): Promise<SubCategory[]> => Promise.resolve([...subCategoriesData]),
    getByCategoryId: async (categoryId: number): Promise<SubCategory[]> => Promise.resolve(subCategoriesData.filter((s) => s.categoryId === categoryId)),
    create: async (sub: Omit<SubCategory, 'id' | 'createdAt'>): Promise<SubCategory> => {
        const newSub: SubCategory = { ...sub, organizationId: sub.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(subCategoriesData), createdAt: new Date().toISOString() };
        subCategoriesData.push(newSub);
        return Promise.resolve(newSub);
    },
    delete: async (id: number): Promise<void> => {
        subCategoriesData = subCategoriesData.filter((s) => s.id !== id);
    },
};

// ===== Branches API =====
export const branchesApi = {
    getAll: async (): Promise<Branch[]> => Promise.resolve([...branchesData]),
    create: async (branch: Omit<Branch, 'id' | 'createdAt'>): Promise<Branch> => {
        const newBranch: Branch = { ...branch, organizationId: branch.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(branchesData), createdAt: new Date().toISOString() };
        branchesData.push(newBranch);
        return Promise.resolve(newBranch);
    },
    update: async (id: number, branch: Partial<Branch>): Promise<Branch> => {
        const i = branchesData.findIndex((b) => b.id === id);
        if (i === -1) throw new Error('Branch not found');
        branchesData[i] = { ...branchesData[i], ...branch };
        return Promise.resolve(branchesData[i]);
    },
    delete: async (id: number): Promise<void> => {
        branchesData = branchesData.filter((b) => b.id !== id);
    },
};

// ===== Tax Rates API =====
export const taxRatesApi = {
    getAll: async (): Promise<TaxRate[]> => Promise.resolve([...taxRatesData]),
    create: async (tax: Omit<TaxRate, 'id' | 'createdAt'>): Promise<TaxRate> => {
        const newTax: TaxRate = { ...tax, organizationId: tax.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(taxRatesData), createdAt: new Date().toISOString() };
        taxRatesData.push(newTax);
        return Promise.resolve(newTax);
    },
    update: async (id: number, tax: Partial<TaxRate>): Promise<TaxRate> => {
        const i = taxRatesData.findIndex((t) => t.id === id);
        if (i === -1) throw new Error('Tax Rate not found');
        taxRatesData[i] = { ...taxRatesData[i], ...tax };
        return Promise.resolve(taxRatesData[i]);
    },
    delete: async (id: number): Promise<void> => {
        taxRatesData = taxRatesData.filter((t) => t.id !== id);
    },
};

// ===== Warranties API =====
export const warrantiesApi = {
    getAll: async (): Promise<Warranty[]> => Promise.resolve([...warrantiesData]),
    create: async (w: Omit<Warranty, 'id' | 'createdAt'>): Promise<Warranty> => {
        const newW: Warranty = { ...w, organizationId: w.organizationId ?? MOCK_ORGANIZATION_ID, id: nextId(warrantiesData), createdAt: new Date().toISOString() };
        warrantiesData.push(newW);
        return Promise.resolve(newW);
    },
    delete: async (id: number): Promise<void> => {
        warrantiesData = warrantiesData.filter((w) => w.id !== id);
    },
};

// ===== Inventory Products API (backend: /inventory) =====
export const inventoryProductsApi = {
    getAll: async (): Promise<InventoryProduct[]> => {
        if (isMockMode()) return Promise.resolve([...inventoryProductsData]);
        const response = await apiClient.get(endpoints.inventory);
        const list = unwrapApiData<Record<string, unknown>[]>(response);
        return (Array.isArray(list) ? list : []).map((item) => toCamelCase<InventoryProduct>(item));
    },

    getById: async (id: number): Promise<InventoryProduct> => {
        if (isMockMode()) {
            const product = inventoryProductsData.find((p) => p.id === id);
            if (!product) throw new Error('Product not found');
            return Promise.resolve(product);
        }
        const response = await apiClient.get(`${endpoints.inventory}/${id}`);
        return toCamelCase<InventoryProduct>(unwrapApiData<Record<string, unknown>>(response));
    },

    create: async (product: Omit<InventoryProduct, 'id' | 'createdAt'>): Promise<InventoryProduct> => {
        if (isMockMode()) {
            const newProduct: InventoryProduct = {
                ...product,
                organizationId: product.organizationId ?? MOCK_ORGANIZATION_ID,
                id: nextId(inventoryProductsData),
                createdAt: new Date().toISOString(),
            };
            inventoryProductsData.push(newProduct);
            return Promise.resolve(newProduct);
        }
        const response = await apiClient.post(endpoints.inventory, toSnakeCase({
            catalogType: 'product',
            ...product,
        } as Record<string, unknown>));
        return toCamelCase<InventoryProduct>(unwrapApiData<Record<string, unknown>>(response));
    },

    update: async (id: number, product: Partial<InventoryProduct>): Promise<InventoryProduct> => {
        if (isMockMode()) {
            const i = inventoryProductsData.findIndex((p) => p.id === id);
            if (i === -1) throw new Error('Product not found');
            inventoryProductsData[i] = { ...inventoryProductsData[i], ...product };
            return Promise.resolve(inventoryProductsData[i]);
        }
        const response = await apiClient.patch(`${endpoints.inventory}/${id}`, toSnakeCase(product as Record<string, unknown>));
        return toCamelCase<InventoryProduct>(unwrapApiData<Record<string, unknown>>(response));
    },

    delete: async (id: number): Promise<void> => {
        if (isMockMode()) {
            inventoryProductsData = inventoryProductsData.filter((p) => p.id !== id);
            return;
        }
        await apiClient.delete(`${endpoints.inventory}/${id}`);
    },

    getLowStock: async (): Promise<InventoryProduct[]> => {
        if (isMockMode()) {
            return inventoryProductsData.filter((p) => p.currentStock != null && p.reorderLevel != null && p.currentStock <= p.reorderLevel);
        }
        const response = await apiClient.get(endpoints.inventoryLowStock);
        const list = unwrapApiData<Record<string, unknown>[]>(response);
        return (Array.isArray(list) ? list : []).map((item) => toCamelCase<InventoryProduct>(item));
    },

    importBulk: async (products: Omit<InventoryProduct, 'id' | 'createdAt'>[]): Promise<InventoryProduct[]> => {
        const created = products.map((p, i) => ({
            ...p,
            organizationId: p.organizationId ?? MOCK_ORGANIZATION_ID,
            id: nextId(inventoryProductsData) + i,
            createdAt: new Date().toISOString(),
        }));
        inventoryProductsData.push(...created);
        return Promise.resolve(created);
    },
};
