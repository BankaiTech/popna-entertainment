// Used instead of mockData.ts in live builds (see vite.config.ts noDemoData): no demo customers, users or passwords ship.
import type { Plan, Customer, Complaint, User } from '@/models/types';

export const mockPlans: Plan[] = [];
export const mockCustomers: Customer[] = [];
export const mockPlansExtra: Plan[] = [];
export const mockCustomersExtra: Customer[] = [];
export const mockUsers: User[] = [];
export const mockComplaints: Complaint[] = [];
