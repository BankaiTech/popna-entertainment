// Field staff duty state, shared by the On duty tab, the Collect screen and the location tracker.
import { create } from 'zustand';
import { dutyApi, type DutyStatus } from '@/api/collections';
import type { GeoPoint } from '@/lib/geo';

interface DutyState {
  status: DutyStatus | null;
  lastSentAt: Date | null;
  gpsOff: boolean;
  load: () => Promise<DutyStatus | null>;
  checkIn: (gps: GeoPoint) => Promise<void>;
  checkOut: (gps: GeoPoint) => Promise<void>;
  setTracking: (p: { lastSentAt?: Date | null; gpsOff?: boolean }) => void;
  reset: () => void;
}

export const useDutyStore = create<DutyState>((set, get) => ({
  status: null,
  lastSentAt: null,
  gpsOff: false,
  load: async () => {
    const s = await dutyApi.status();
    set({ status: s });
    return s;
  },
  checkIn: async (gps) => { await dutyApi.checkIn(gps); await get().load(); },
  checkOut: async (gps) => { await dutyApi.checkOut(gps); await get().load(); },
  setTracking: (p) => set(p),
  reset: () => set({ status: null, lastSentAt: null, gpsOff: false }),
}));
