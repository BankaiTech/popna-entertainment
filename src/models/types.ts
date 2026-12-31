// SaaS Ready - Fully Dynamic Product
/** Connection type = product name from Admin → Settings → Products. Products fully dynamic - no hardcoded service names. */
export type Provider = string;

/** Service separation: Cable vs Internet. Do NOT mix cable with internet providers. */
export type ServiceCategory = 'cable' | 'internet';

export type CustomerStatus = 'Active' | 'Inactive';

// SaaS Ready - Payment applies to ALL product types (cable, internet, future products)
export type PaymentStatus = 'paid' | 'not_paid';

/** How the payment was collected - e.g. UPI, Cash, Card. For reporting and reconciliation. */
export type PaymentMethod = 'cash' | 'upi' | 'card' | 'other';

export type ComplaintStatus = 'active' | 'on-hold' | 'completed';

export type ConnectionRequestStatus = 'New' | 'Converted';

// Multi-tenant SaaS Isolation - backend will enforce org isolation
export const MOCK_ORGANIZATION_ID = 'org_001';

// SaaS Master Controller created
export type OrganizationStatus = 'active' | 'disabled' | 'suspended';
export type SubscriptionState = 'active' | 'expired' | 'not_started';

/** All available modules that can be assigned to an organization */
export const ALL_MODULES = [
  'dashboard', 'contacts', 'complaints', 'payments',
  // LCO Desk collection modules
  'collect', 'duty', 'live-map', 'cutoff', 'sms-log',
  'invoices', 'purchase-invoices', 'users', 'settings', 'connection-requests',
  'inventory-products', 'products', 'branches', 'pos',
  // Universal business modules
  'service-requests', 'expenses', 'quotations', 'purchase-orders',
  'crm-leads', 'subscriptions', 'appointments', 'reports', 'audit-trail'
] as const;

/** All available settings tabs that can be assigned to an organization */
export const ALL_SETTINGS_TABS = [
  'company', 'products', 'billing', 'pos', 'custom-fields', 'industry', 'sms-templates'
] as const;

export type ModuleKey = typeof ALL_MODULES[number];
export type SettingsTabKey = typeof ALL_SETTINGS_TABS[number];

// ── Super Admin Permission System ──
export const ALL_SA_PERMISSIONS = [
  'sa_dashboard',
  'sa_organizations_view',
  'sa_organizations_add',
  'sa_organizations_edit',
  'sa_organizations_inactive',
  'sa_signup_requests',
  'sa_payments',
  'sa_users',
] as const;

export type SAPermissionKey = typeof ALL_SA_PERMISSIONS[number];
export type SuperAdminRole = 'super_admin' | 'manager';

export interface SuperAdminUser {
  id: number;
  name: string;
  username: string;
  password: string;
  role: SuperAdminRole;
  status: 'active' | 'inactive';
  allowedPermissions?: SAPermissionKey[];
  createdAt: string;
}

/** Industry types for the universal business management platform */
export type IndustryType =
  | 'isp-cable' | 'retail' | 'wholesale' | 'restaurant-cafe'
  | 'salon-spa' | 'grocery' | 'electronics' | 'clothing-fashion'
  | 'healthcare-pharmacy' | 'gym-fitness' | 'real-estate'
  | 'education' | 'automotive' | 'professional-services' | 'general';

export interface Organization {
  id: string;
  name: string;
  status: OrganizationStatus;
  allowedModules: ModuleKey[];
  allowedSettingsTabs: SettingsTabKey[];
  subscriptionStart: string;
  subscriptionEnd: string;
  /** Short code used in receipt numbers (set by the app owner) */
  code?: string;
  /** Limits set by the app owner. null/undefined = unlimited */
  maxProviders?: number | null;
  maxPlans?: number | null;
  providersUsed?: number;
  plansUsed?: number;
  /** Computed by the server using the Indian date */
  subscriptionState?: SubscriptionState;
  /** Signed up on lcodesk.in by themselves, first plan not paid yet. */
  awaitingFirstPayment?: boolean;
  daysLeft?: number | null;
  /** Owner's login username (app owner only) */
  ownerLogin?: string | null;
  /** LCO Desk billing, set per operator by the app owner */
  monthlyFee?: number | null;
  /** Customers covered by the plan last paid (sets SMS included); null = not on customer-count prices yet */
  planCustomers?: number | null;
  smsFreePerMonth?: number;
  smsRate?: number;
  smsCredits?: number;
  /** Free SMS sent this month (app owner only) */
  smsFreeUsed?: number;
  /** Free SMS this month incl. the plan by customer count (app owner only) */
  smsFreeLimit?: number;
  /** App language for the operator's staff ('' = English) */
  appLanguage?: string;
  /** Customers pay this operator online by QR sticker (set by the app owner after Cashfree onboarding) */
  onlinePayEnabled?: boolean;
  /** Cashfree partner dashboard: this operator's merchant ID */
  cashfreeMerchantId?: string;
  /** Public business page lcodesk.in/o/<code> (for payment gateway KYC) */
  publicPageEnabled?: boolean;
  /** 8 PM day summary to the owner's mobile on WhatsApp (superadmin only; Meta charges per message) */
  whatsappSummaryEnabled?: boolean;
  /** Superadmin's switch: false = no SMS sent or charged for this operator */
  smsEnabled?: boolean;
  /** Superadmin ALLOWS WhatsApp to broadband customers (renewal reminder with pay link, receipt link) */
  whatsappCustomersEnabled?: boolean;
  /** The operator switched it on (only counts when allowed) */
  customerWhatsappEnabled?: boolean;
  /** Reminder this many days before a plan / pack ends (1-4) */
  whatsappReminderDays?: number;
  /** Owner / legal name as on PAN or GST */
  legalName?: string;
  /** Owner's mobile (also the business phone unless the operator changes it) */
  ownerMobile?: string;
  /** Industry type selected during signup */
  industryType?: IndustryType;
  /** Terminology overrides for industry-specific labels */
  terminology?: Record<string, string>;
}

export interface Plan {
  id: number;
  organizationId: string;
  provider: Provider;
  planName: string;
  imageUrl: string;
  /** Monthly price before GST */
  price: number;
  gstRate: number;
  /** What the customer pays per month (price + GST, stored by the server). Show this everywhere. */
  priceWithGst?: number;
  installationAmount: number;
  description: string;
  /** Permanent discount percentage (0–100) for this plan */
  permanentDiscount?: number;
  /** Real backend: inactive plans stay on existing customers but are not offered for new ones */
  isActive?: boolean;
  /** 'cable' | 'internet' (from the provider) */
  category?: 'cable' | 'internet';
  /** Broadband: how many days one payment gives (30, 90 for 3 months, 180...). Empty = the provider's / 30. */
  validityDays?: number | null;
  /** OTT / IPTV add-on pack: added on a broadband customer next to the main plan, never the main plan itself */
  isAddon?: boolean;
}

export interface Address {
  line1: string;
  line2: string;
  city: string;
  state: string;
  country: string;
  pincode?: string;
  gstin?: string;
}

export interface Customer {
  id: number;
  organizationId: string;
  name: string;
  email: string;
  mobile: string;
  /** Plain text for mock only. Replace with secure auth & hashing later. */
  password?: string;
  connectionType: Provider;
  package: string;
  status: CustomerStatus;
  description?: string;
  address: Address;
  additionalAddresses?: Address[];
  createdAt: string;
  // Payment Collection System - SaaS Ready (applies to ALL product types)
  paymentStatus?: PaymentStatus;
  paymentDescription?: string;
  paymentUpdatedAt?: string;
  /** How payment was collected: UPI, Cash, Card, etc. */
  paymentMethod?: PaymentMethod;
  /** Amount collected (supports partial payment) */
  collectedAmount?: number;
  /** Remaining balance after partial payment */
  balanceAmount?: number;
  /** From the server. Cable: active | due | cut_off. Internet: active | expiring | expired | not_started */
  serviceStatus?: 'active' | 'due' | 'cut_off' | 'expiring' | 'expired' | 'not_started';
  /** Cable: this month's cut-off date. Internet: plan expiry date. (YYYY-MM-DD) */
  dueDate?: string | null;
  /** Internet plan expiry (YYYY-MM-DD) */
  validUntil?: string | null;
  /** Broadband: OTT / IPTV add-on packs that can be paid now (even when the main plan is paid) */
  packsDue?: number;
  /** Cable: unpaid amount from months before this one (Collect lets the agent take both together) */
  olderDue?: number;
  /** 'cable' | 'internet' (from the plan's provider) */
  category?: 'cable' | 'internet';
  /** Optional GSTIN field for GST invoice support */
  gstin?: string | null;
  /** Box number - only for cable product customers */
  boxNumber?: string;
  /** STB No/User ID - Set-Top Box number or User ID */
  stbNumber?: string;
  /** Number of the QR pay sticker on the box (customer scans it to pay online); null = none */
  stickerNumber?: number | null;
  /** CAN/CAF ID - Customer Account Number or Customer Application Form ID */
  canCafId?: string;
  /** CIN - Customer Identification Number */
  cin?: string;
  /** SMS language: 'en' | 'ta'; empty = operator default */
  smsLanguage?: '' | 'en' | 'ta';
  /** Broadband WhatsApp messages only (owner / manager picks). Empty = SMS / operator language */
  whatsappLanguage?: '' | 'ta' | 'en' | 'hi' | 'te' | 'kn' | 'ml';
  /** Area - Customer's service area */
  area?: string;
  /** Permanent discount percentage (0–100) applied to plan amount */
  permanentDiscount?: number;
  /** Username of the user who last collected payment (for employee collection stats) */
  collectedByUsername?: string;
  /** Field staff (user IDs) who collect from this customer. Empty = all field staff see the customer. */
  collectorIds?: number[];
  /** Their names (read only, from the server) */
  collectorNames?: string[];
  // Universal business fields
  /** Credit limit for B2B/wholesale customers */
  creditLimit?: number;
  /** Current outstanding balance */
  currentBalance?: number;
  /** Loyalty points earned */
  loyaltyPoints?: number;
  /** Loyalty tier based on points */
  loyaltyTier?: 'bronze' | 'silver' | 'gold' | 'platinum';
  /** Tags for categorization */
  tags?: string[];
  /** Custom fields defined per organization */
  customFields?: Record<string, unknown>;
}

// SaaS Dashboard KPI cards implemented
export interface DashboardStats {
  totalCustomers: number;
  newCustomersThisMonth: number;
  activeCustomers: number;
  inactiveCustomers: number;
  /** Built from customer connectionType; keys = product names from Products API. */
  activeByProvider: Record<string, number>;
  /** Built from customer connectionType; keys = product names from Products API. */
  inactiveByProvider: Record<string, number>;
  // Payment Metrics
  totalAmountCollected: number;
  totalPendingAmount: number;
  overdueAmount: number;
  // Complaint Metrics
  totalComplaints: number;
  activeComplaints: number;
  onHoldComplaints: number;
  // Connection Metrics
  newConnectionRequests: number;
  convertedConnections: number;
  // Plan & Product Metrics
  totalActivePlans: number;
  totalProducts: number;
}

export interface Complaint {
  id: number;
  organizationId: string;
  customerId: number;
  customerName: string;
  mobile: string;
  connectionType: Provider;
  customerDescription: string;
  internalDescription?: string;
  status: ComplaintStatus;
  createdAt: string;
  /** Closure photo: base64 or object URL (mock only). Replace with backend image upload later. */
  closureImage?: string;
  /** Date/time when complaint was closed (ISO string). */
  closedAt?: string;
  // SLA & escalation fields
  /** SLA hours to resolve */
  slaHours?: number;
  /** SLA deadline (ISO string) */
  slaDeadline?: string;
  /** Whether SLA has been breached */
  slaBreached?: boolean;
  /** User this complaint is escalated to */
  escalatedTo?: string;
  /** Priority level */
  priority?: 'low' | 'medium' | 'high' | 'critical';
}

/** Admin/Employee user. password is plain text for mock only. */
export interface User {
  id: number;
  organizationId: string;
  name: string;
  username: string;
  password: string;
  role: 'admin' | 'employee';
  status: 'active' | 'inactive';
  /** Module-based access - which sidebar modules this user can access (employees only) */
  allowedModules?: ModuleKey[];
  /** Branch assignment */
  branchId?: number;
  createdAt: string;
  /** App language after login ('' = the business's language) */
  language?: string;
  /** Exact server role (owner / manager / agent / technician), kept when editing */
  lcoRole?: string;
}

/** Sales invoice (mock structure - PDF ready). GST-compliant fields supported. */
export type InvoiceStatus = 'draft' | 'sent' | 'paid' | 'overdue';

/** Invoice type as per GST: Tax Invoice (with GST) or Bill of Supply (exempt/compounding). */
export type InvoiceType = 'tax_invoice' | 'bill_of_supply';

export interface SalesInvoice {
  id: number;
  organizationId: string;
  invoiceNumber: string;
  branchId?: number;
  customerId: number;
  customerName: string;
  serviceProvider: Provider;
  planName: string;
  amount: number;
  gstRate: number;
  gstAmount: number;
  totalAmount: number;
  status: InvoiceStatus;
  issueDate: string;
  dueDate: string;
  createdAt: string;
  /** GST: Tax Invoice or Bill of Supply */
  invoiceType?: InvoiceType;
  /** GST: Place of supply (state name or code) */
  placeOfSupply?: string;
  /** GST: HSN/SAC code (e.g. 998314 for telecom/broadband services) */
  hsnSac?: string;
  // Multi-item invoice support
  /** Line items for multi-item invoices */
  items?: InvoiceLineItem[];
  /** Recurring invoice configuration */
  recurringConfig?: { frequency: 'monthly' | 'quarterly' | 'yearly'; nextDate: string };
  /** Approval status for workflows */
  approvalStatus?: 'pending' | 'approved' | 'rejected';
}

/** Purchase invoice (vendor, GST breakup, reference). */
export interface PurchaseInvoice {
  id: number;
  organizationId: string;
  invoiceNumber: string;
  vendorId: number;
  vendorName: string;
  reference?: string;
  amount: number;
  gstBreakup: { cgst?: number; sgst?: number; igst?: number };
  totalAmount: number;
  issueDate: string;
  createdAt: string;
}

// Vendor address fields added for purchase invoice display
export interface Vendor {
  id: number;
  organizationId: string;
  name: string;
  contact?: string;
  gstin?: string;
  addressLine1?: string;
  addressLine2?: string;
  city?: string;
  state?: string;
  country?: string;
  pincode?: string;
  createdAt: string;
}

/**
 * Product/Category type — covers both ISP-specific and generic industry categories.
 *  ISP:      'cable' | 'internet'
 *  Generic:  'service' | 'physical' | 'food' | 'digital' | 'general'
 */
export type ProductType = 'cable' | 'internet' | 'service' | 'physical' | 'food' | 'digital' | 'general';

/** Dynamic Product - Multi-tenant ready - backend will isolate by organization */
export interface Product {
  id: number;
  organizationId: string;
  name: string;
  /** For ISP: 'cable' | 'internet'. For other industries: 'service' | 'physical' | etc. */
  productType: ProductType;
  isActive: boolean;
  createdAt: string;
  /** Optional description / notes for non-ISP categories */
  description?: string;
  /** Cut-off date (day of month, 1-28) — ISP cable only */
  cutoffDate?: number;
  /** Cut-off days (days after due date) — ISP internet only */
  cutoffDays?: number;
}

/** Company Profile - Multi-tenant ready - backend will isolate by organization */
export interface CompanyProfile {
  id: number;
  organizationId: string;
  companyName: string;
  gstin: string;
  addressLine1: string;
  addressLine2?: string;
  city: string;
  state: string;
  country: string;
  pincode: string;
  contactNumber: string;
  email: string;
  updatedAt: string;
}

/** Connection Request - Frontend plan request from customers */
export interface ConnectionRequest {
  id: number;
  organizationId: string;
  name: string;
  mobile: string;
  email?: string;
  packageId: number; // Plan ID
  productId: number; // Product ID
  planName: string; // Denormalized for display
  productName: string; // Denormalized for display
  status: ConnectionRequestStatus;
  createdAt: string;
}

// SaaS Ready - Client/Partner dashboard access configuration
/** Defines which sidebar tabs a client/partner company can access */
export interface ClientConfig {
  id: number;
  organizationId: string;
  clientName: string;
  username: string;
  password: string;
  /** Allowed sidebar tab keys - admin controls this per client */
  allowedTabs: string[];
  status: 'active' | 'inactive';
  createdAt: string;
}

// ===== Business Management Types =====

/** Supplier for contacts module */
export interface Supplier {
  id: number;
  organizationId: string;
  name: string;
  contactPerson?: string;
  mobile: string;
  email?: string;
  taxNumber?: string;
  openingBalance?: number;
  address?: {
    line1?: string;
    line2?: string;
    city?: string;
    state?: string;
    country?: string;
    pincode?: string;
  };
  additionalAddresses?: Address[];
  createdAt: string;
}

/** Unit of measurement for products */
export interface Unit {
  id: number;
  organizationId: string;
  name: string;
  shortName: string;
  createdAt: string;
}

/** Product category */
export interface Category {
  id: number;
  organizationId: string;
  name: string;
  code: string;
  description?: string;
  createdAt: string;
}

/** Product sub-category */
export interface SubCategory {
  id: number;
  organizationId: string;
  categoryId: number;
  name: string;
  createdAt: string;
}

/** Business branch/location */
export interface Branch {
  id: number;
  organizationId: string;
  name: string;
  location?: string;
  /** @deprecated Use structured address fields instead */
  address?: string;
  phone?: string;
  gstin?: string;
  addressLine1?: string;
  addressLine2?: string;
  city?: string;
  state?: string;
  country?: string;
  pincode?: string;
  isActive: boolean;
  createdAt: string;
}

/** Tax rate configuration */
export interface TaxRate {
  id: number;
  organizationId: string;
  name: string;
  rate: number;
  type: 'inclusive' | 'exclusive';
  createdAt: string;
}

/** Warranty configuration */
export interface Warranty {
  id: number;
  organizationId: string;
  name: string;
  duration: number;
  durationUnit: 'days' | 'months' | 'years';
  createdAt: string;
}

/** Product variant */
export interface ProductVariant {
  id: number;
  variantName: string;
  price: number;
  taxType: 'inclusive' | 'exclusive' | 'none';
  skuId: string;
  warrantyId?: number;
  mrp?: number;           // Maximum Retail Price per variant
  purchasePrice?: number; // Cost/purchase price per variant
  barcode?: string;       // EAN/UPC barcode per variant
  currentStock?: number;  // Stock on hand per variant
}

/** Inventory product - full business product (multi-business: supermarket, ISP, textile, pharma, electronics) */
export interface InventoryProduct {
  id: number;
  organizationId: string;
  name: string;
  sku: string;
  categoryId?: number;
  categoryCode?: string;
  subCategoryId?: number;
  branchId?: number;
  unitId?: number;
  stockAlert?: number;
  taxType: 'inclusive' | 'exclusive' | 'none';
  taxRateId?: number;
  warrantyId?: number;
  description?: string;
  price: number;
  image?: string;
  variants: ProductVariant[];
  isActive: boolean;
  createdAt: string;
  // Multi-business fields
  productType?: 'physical' | 'service' | 'digital' | 'bundle';
  brand?: string;
  /** HSN code (goods) or SAC code (services) - mandatory for Indian GST compliance */
  hsnSacCode?: string;
  /** Maximum Retail Price - printed on labels; required for FMCG/retail */
  mrp?: number;
  /** Cost/purchase price - for margin and profit calculation */
  purchasePrice?: number;
  /** Current stock quantity on hand */
  currentStock?: number;
  /** Reorder point - triggers alert when stock falls to or below this */
  reorderLevel?: number;
  /** none = no tracking | serial = per-unit serial number (electronics, ISP equipment) | batch = batch/lot (pharma, FMCG) */
  trackingType?: 'none' | 'serial' | 'batch';
  /** EAN-13, UPC-A, or custom barcode for scanning */
  barcode?: string;
  weight?: number;
  weightUnit?: 'g' | 'kg' | 'lb';
  /** Enable expiry date tracking - for pharma and FMCG */
  expiryTracking?: boolean;
  // Extended inventory fields
  /** Batch number for batch-tracked products */
  batchNumber?: string;
  /** Expiry date (ISO string) for perishable products */
  expiryDate?: string;
  /** Serial numbers for serial-tracked products */
  serialNumbers?: string[];
  /** Warehouse/location ID for multi-warehouse */
  warehouseId?: number;
  /** Quantity to reorder when stock is low */
  reorderQuantity?: number;
}

// ===== Universal Business Module Types =====

/** Line item for multi-item invoices, quotations, and purchase orders */
export interface InvoiceLineItem {
  productId: number;
  productName: string;
  quantity: number;
  unitPrice: number;
  taxRate: number;
  discount: number;
  lineTotal: number;
}

/** Expense tracking */
export type ExpenseStatus = 'pending' | 'approved' | 'rejected';

export interface Expense {
  id: number;
  organizationId: string;
  expenseNumber: string;
  category: string;
  description: string;
  amount: number;
  taxAmount: number;
  totalAmount: number;
  paymentMethod: PaymentMethod;
  paymentDate: string;
  vendorId?: number;
  vendorName?: string;
  receiptImage?: string;
  status: ExpenseStatus;
  approvedBy?: string;
  notes?: string;
  createdAt: string;
}

/** Quotation / Estimate */
export type QuotationStatus = 'draft' | 'sent' | 'accepted' | 'rejected' | 'expired';

export interface QuotationItem {
  productId: number;
  productName: string;
  quantity: number;
  unitPrice: number;
  taxRate: number;
  discount: number;
  lineTotal: number;
}

export interface Quotation {
  id: number;
  organizationId: string;
  quotationNumber: string;
  customerId: number;
  customerName: string;
  items: QuotationItem[];
  subtotal: number;
  taxTotal: number;
  discountAmount: number;
  grandTotal: number;
  status: QuotationStatus;
  validUntil: string;
  notes?: string;
  createdAt: string;
}

/** Purchase Order */
export type PurchaseOrderStatus = 'draft' | 'sent' | 'partial' | 'received' | 'cancelled';

export interface PurchaseOrderItem {
  productId: number;
  productName: string;
  quantity: number;
  unitPrice: number;
  taxRate: number;
  lineTotal: number;
  receivedQuantity?: number;
}

export interface PurchaseOrder {
  id: number;
  organizationId: string;
  poNumber: string;
  vendorId: number;
  vendorName: string;
  items: PurchaseOrderItem[];
  subtotal: number;
  taxTotal: number;
  grandTotal: number;
  status: PurchaseOrderStatus;
  expectedDate?: string;
  notes?: string;
  createdAt: string;
}

/** Appointment / Booking */
export type AppointmentStatus = 'scheduled' | 'confirmed' | 'in-progress' | 'completed' | 'cancelled' | 'no-show';

export interface Appointment {
  id: number;
  organizationId: string;
  customerId: number;
  customerName: string;
  customerMobile: string;
  serviceType: string;
  staffAssigned?: string;
  scheduledAt: string;
  duration: number; // minutes
  status: AppointmentStatus;
  notes?: string;
  createdAt: string;
}

/** Service Request / Job Card */
export type ServiceRequestStatus = 'new' | 'assigned' | 'in-progress' | 'resolved' | 'closed';
export type PriorityLevel = 'low' | 'medium' | 'high' | 'critical';

export interface ServiceRequest {
  id: number;
  organizationId: string;
  customerId: number;
  customerName: string;
  customerMobile: string;
  requestType: string;
  description: string;
  priority: PriorityLevel;
  assignedTo?: string;
  status: ServiceRequestStatus;
  resolution?: string;
  slaHours?: number;
  slaDeadline?: string;
  slaBreached?: boolean;
  createdAt: string;
}

/** CRM Lead */
export type LeadSource = 'walk-in' | 'website' | 'referral' | 'social' | 'other';
export type LeadStage = 'new' | 'contacted' | 'qualified' | 'proposal' | 'negotiation' | 'won' | 'lost';

export interface FollowUp {
  id: number;
  date: string;
  type: 'call' | 'email' | 'meeting' | 'other';
  notes: string;
  outcome?: string;
}

export interface Lead {
  id: number;
  organizationId: string;
  name: string;
  email?: string;
  mobile: string;
  source: LeadSource;
  stage: LeadStage;
  value?: number;
  assignedTo?: string;
  followUps: FollowUp[];
  notes?: string;
  tags?: string[];
  createdAt: string;
}

/** Subscription / Recurring billing */
export type SubscriptionStatus = 'active' | 'paused' | 'cancelled' | 'expired';
export type BillingCycle = 'monthly' | 'quarterly' | 'yearly';

export interface Subscription {
  id: number;
  organizationId: string;
  customerId: number;
  customerName: string;
  planName: string;
  amount: number;
  billingCycle: BillingCycle;
  startDate: string;
  nextBillingDate: string;
  status: SubscriptionStatus;
  autoRenew: boolean;
  createdAt: string;
}

/** Audit Trail */
export type AuditAction = 'create' | 'update' | 'delete' | 'login' | 'logout' | 'export';

export interface AuditEntry {
  id: number;
  organizationId: string;
  userId: number;
  username: string;
  action: AuditAction;
  entity: string;
  entityId?: string;
  details?: string;
  timestamp: string;
}

/** SMS Templates */
export type SmsLanguage = 'en' | 'hi' | 'ta' | 'te' | 'kn' | 'ml';

export interface SmsTemplate {
  id: string;
  organizationId: string;
  name: string;
  language: SmsLanguage;
  content: string;
  variableHints: string;
  isDefault: boolean;
  updatedAt: string;
}

export interface SmsApiConfig {
  organizationId: string;
  apiUrl: string;
  apiKey: string;
  senderId: string;
  isEnabled: boolean;
}

/** Label print configuration */
export interface LabelConfig {
  showProductName: boolean;
  showProductVariation: boolean;
  showProductPrice: boolean;
  showBusinessName: boolean;
  showCurrency: boolean;
  showPackingDate: boolean;
}

