// Delete an operator account (Play Store / App Store rule). Owner asks; LCO Desk completes it.
import { apiClient } from '@/lib/apiClient';

export interface DeletionRequest {
  id: number; status: 'pending' | 'cancelled' | 'done'; reason: string; created_at: string; closed_at: string | null;
  org_code: string; org_name: string; requested_by: string;
}

export const accountDeletionApi = {
  get: async (): Promise<{ request: DeletionRequest | null; code: string }> => (await apiClient.get('/account/deletion')).data,
  ask: async (password: string, confirm: string, reason: string): Promise<DeletionRequest> =>
    (await apiClient.post('/account/deletion', { password, confirm, reason })).data.request,
  cancel: async (): Promise<void> => { await apiClient.delete('/account/deletion'); },
  // platform admin
  list: async (): Promise<{ results: DeletionRequest[]; pending: number }> =>
    (await apiClient.get('/platform/deletion-requests')).data,
  complete: async (id: number, confirm: string): Promise<DeletionRequest> =>
    (await apiClient.post(`/platform/deletion-requests/${id}/complete`, { confirm })).data.request,
};

/** DRF error → one line ("password": [...] / "confirm": [...] / "detail"). */
export function apiError(e: unknown, fallback: string): string {
  const d = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
  if (d && typeof d === 'object') {
    for (const k of ['password', 'confirm', 'detail']) {
      const v = d[k];
      if (typeof v === 'string') return v;
      if (Array.isArray(v) && typeof v[0] === 'string') return v[0];
    }
  }
  return fallback;
}
