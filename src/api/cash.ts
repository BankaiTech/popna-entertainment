/** Cash with staff, and cash handed over to the office (owner / manager records "Received"). */
import apiClient from '@/lib/apiClient';
import { toCamelCase, unwrapApiData } from '@/lib/apiHelpers';

export interface CashRow {
  userId: number;
  name: string;
  role: string;
  isActive: boolean;
  collected: string;
  received: string;
  handedOver: string;
  inHand: string;
  todayCollected: string;
  lastHandoverAt: string | null;
}

export interface CashHandover {
  id: number;
  agentId: number;
  agentName: string;
  amount: string;
  receivedBy: number;
  receivedByName: string;
  note: string;
  status: 'valid' | 'cancelled';
  cancelReason: string;
  cancelledAt: string | null;
  createdAt: string;
}

export const cashApi = {
  summary: async (): Promise<{ rows: CashRow[]; totalInHand?: string }> =>
    toCamelCase(unwrapApiData(await apiClient.get('/cash/summary'))),
  history: async (agentId?: number): Promise<CashHandover[]> => {
    const r = await apiClient.get('/cash-handovers', { params: agentId ? { agent: agentId } : {} });
    const d = unwrapApiData<unknown>(r) as { results?: unknown[] } | unknown[];
    const list = Array.isArray(d) ? d : (d?.results ?? []);
    return toCamelCase<CashHandover[]>(list);
  },
  receive: async (agentId: number, amount: number, note: string): Promise<CashHandover> =>
    toCamelCase(unwrapApiData(await apiClient.post('/cash-handovers', { agent_id: agentId, amount, note }))),
  cancel: async (id: number, reason: string): Promise<CashHandover> =>
    toCamelCase(unwrapApiData(await apiClient.post(`/cash-handovers/${id}/cancel`, { reason }))),
};
