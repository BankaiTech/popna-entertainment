import { apiClient } from '@/lib/apiClient';

export interface Bucket { count: number; failed?: number; [k: string]: string | number | null | undefined }
export interface IssueRow {
  id: number; occurred_at: string; kind: 'failed' | 'slow'; method: string; path: string; page: string;
  status: number | null; error: string; duration_ms: number; network: string; rtt_ms: number | null;
  online: boolean; background: boolean; app_version: string; device: string; role: string;
  organization_id: number | null; organization__name: string | null;
}
export interface AppHealth {
  days: number; total: number; failed: number; slow: number; offline: number; background: number;
  slow_median_ms: number | null;
  by_page: Bucket[]; by_path: Bucket[]; by_network: Bucket[]; by_error: Bucket[]; by_device: Bucket[];
  by_role: Bucket[]; by_version: Bucket[]; by_operator: Bucket[]; by_hour: number[]; latest: IssueRow[];
}

export const appHealthApi = {
  get: async (p: { days: number; organization?: string; kind?: string }): Promise<AppHealth> => {
    const params: Record<string, string | number> = { days: p.days };
    if (p.organization) params.organization = p.organization;
    if (p.kind) params.kind = p.kind;
    const r = await apiClient.get('/client-issues', { params });
    return r.data as AppHealth;
  },
};
