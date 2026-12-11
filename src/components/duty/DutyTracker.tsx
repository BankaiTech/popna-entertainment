// Mounted once for field staff (AdminLayout): knows whether they are on duty and, while on duty,
// sends their location on every screen (Collect included), not only on the On duty tab.
import { useEffect } from 'react';
import { useDutyTracking } from '@/hooks/useDutyTracking';
import { useDutyStore } from '@/store/useDutyStore';

export default function DutyTracker() {
  const status = useDutyStore((s) => s.status);
  const load = useDutyStore((s) => s.load);
  const setTracking = useDutyStore((s) => s.setTracking);
  const reset = useDutyStore((s) => s.reset);
  const { lastSentAt, gpsOff } = useDutyTracking(!!status?.onDuty, status?.pingEverySeconds ?? 120);

  useEffect(() => {
    load().catch(() => undefined); // no internet: Collect still works, the server checks duty when it syncs
    return () => reset();
  }, [load, reset]);
  useEffect(() => { setTracking({ lastSentAt, gpsOff }); }, [lastSentAt, gpsOff, setTracking]);
  return null;
}
