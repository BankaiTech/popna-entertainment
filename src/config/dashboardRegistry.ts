import { lazy } from 'react';
import type { DashboardWidgetKey } from './industryTemplates';

export interface WidgetRegistryEntry {
  component: React.LazyExoticComponent<React.ComponentType>;
  layout: 'kpi' | 'chart' | 'table' | 'section';
}

const w = (path: string, layout: WidgetRegistryEntry['layout']): WidgetRegistryEntry => ({
  component: lazy(() => import(`@/components/dashboard/widgets/${path}.tsx`)),
  layout,
});

// Only the widgets the demo (mock) dashboard shows for cable/ISP. Keys with no entry are skipped by WidgetGrid.
export const WIDGET_REGISTRY: Partial<Record<DashboardWidgetKey, WidgetRegistryEntry>> = {
  // ── Common KPIs ──
  revenue: w('RevenueWidget', 'kpi'),
  todaySales: w('TodaySalesWidget', 'kpi'),
  contacts: w('ContactsWidget', 'kpi'),
  lowStock: w('LowStockWidget', 'kpi'),
  pendingInvoices: w('PendingInvoicesWidget', 'kpi'),

  // ── ISP ──
  ispMrr: w('IspMrrWidget', 'kpi'),
  ispChurnRate: w('IspChurnRateWidget', 'kpi'),
  ispConnectionRequests: w('IspConnectionRequestsWidget', 'kpi'),
  ispOpenTickets: w('IspOpenTicketsWidget', 'kpi'),
  ispOverduePayments: w('IspOverduePaymentsWidget', 'kpi'),
  ispSubscriberGrowthChart: w('IspSubscriberGrowthChartWidget', 'chart'),
  ispAreaDistributionChart: w('IspAreaDistributionChartWidget', 'chart'),

  // ── Shared Charts ──
  revenueChart: w('RevenueChartWidget', 'chart'),
  invoiceStatusPie: w('InvoiceStatusPieWidget', 'chart'),

  // ── Shared Tables ──
  recentSalesTable: w('RecentSalesWidget', 'table'),
  recentContactsTable: w('RecentContactsWidget', 'table'),

  // ── Shared Sections ──
  financialOverview: w('FinancialOverviewWidget', 'section'),
  paymentAging: w('PaymentAgingWidget', 'section'),
};
