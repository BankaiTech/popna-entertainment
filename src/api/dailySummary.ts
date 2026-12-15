// Owner's end-of-day summary (backend: core/daily_summary.py).
import apiClient from '@/lib/apiClient';
import { unwrapApiData } from '@/lib/apiHelpers';

export interface DaySummary {
  date: string;
  collected: { total: string; count: number; cash: string; upi: string; online: string; other: string };
  by_staff: { name: string | null; online: boolean; total: string; count: number }[];
  cancelled: { count: number; total: string };
  cash_with_staff: { total: string; rows: { name: string; in_hand: string }[] };
  month: { period: string; bills: number; pending_count: number; pending_amount: string; collected: string };
  complaints_open: number;
  generated_at: string;
}
export interface DaySummaryResponse {
  summary: DaySummary;
  live: boolean;
  recent: { date: string; total: string; count: number }[];
}

export const dailySummaryApi = {
  get: async (date?: string): Promise<DaySummaryResponse> =>
    unwrapApiData<DaySummaryResponse>(await apiClient.get('/daily-summary', { params: date ? { date } : {} })),
};
