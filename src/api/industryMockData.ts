/**
 * Extra demo-mode (VITE_USE_MOCK_API=true) data for other industries used to live here.
 * LCO Desk is cable TV and broadband only, so these return no extra rows; the cable demo data is in mockData.ts.
 * Kept as functions so the API files that call them need no change.
 */
import type { Appointment, Complaint, Expense, Lead, PurchaseInvoice, PurchaseOrder, Quotation, SalesInvoice, ServiceRequest, Subscription, Vendor } from '@/models/types';

export function getIndustryInvoices(): SalesInvoice[] {
  return [];
}

export function getIndustryComplaints(): Complaint[] {
  return [];
}

export function getIndustryExpenses(): Expense[] {
  return [];
}

export function getIndustryQuotations(): Quotation[] {
  return [];
}

export function getIndustryVendors(): Vendor[] {
  return [];
}

export function getIndustryPurchaseInvoices(): PurchaseInvoice[] {
  return [];
}

export function getIndustryPurchaseOrders(): PurchaseOrder[] {
  return [];
}

export function getIndustryAppointments(): Appointment[] {
  return [];
}

export function getIndustryServiceRequests(): ServiceRequest[] {
  return [];
}

export function getIndustryLeads(): Lead[] {
  return [];
}

export function getIndustrySubscriptions(): Subscription[] {
  return [];
}
