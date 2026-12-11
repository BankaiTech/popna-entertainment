// Field staff tapped "collect" while off duty (and the operator requires duty): start duty right here,
// then carry on to the same customer. The On duty tab is unchanged.
import { useState } from 'react';
import { Loader2, MapPin, Play } from 'lucide-react';
import { Sheet, SheetButton } from '@/components/complaints/Sheet';
import { getPosition, GPS_HELP } from '@/lib/geo';
import { useDutyStore } from '@/store/useDutyStore';
import { showError, showSuccess } from '@/utils/toast';
import { useLt } from '@/lib/lt';

export default function StartDutySheet({ customerName, onClose, onStarted }: {
  customerName: string; onClose: () => void; onStarted: () => void;
}) {
  const tr = useLt();
  const checkIn = useDutyStore((s) => s.checkIn);
  const [busy, setBusy] = useState(false);

  const start = async () => {
    setBusy(true);
    try {
      const gps = await getPosition();
      if (!gps) { showError(tr(GPS_HELP)); return; }
      await checkIn(gps);
      showSuccess(tr('Duty started.'));
      onStarted();
    } catch (err) {
      showError(err instanceof Error ? tr(err.message) : tr('Could not update duty'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet title={tr('Start duty to collect')} subtitle={tr('Next: collect from {{name}}', { name: customerName })}
      onClose={onClose} dismissable={!busy}
      footer={<>
        <SheetButton kind="secondary" onClick={onClose} disabled={busy}>{tr('Cancel')}</SheetButton>
        <SheetButton kind="success" onClick={() => void start()} disabled={busy}>
          {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
          {busy ? tr('Please wait…') : tr('Start duty')}
        </SheetButton>
      </>}>
      <div className="space-y-3 text-sm text-gray-700 dark:text-gray-200">
        <p>{tr('You are off duty. Your owner asks staff to start duty before collecting payments.')}</p>
        <p className="flex items-start gap-2 text-gray-600 dark:text-gray-300">
          <MapPin className="w-4 h-4 mt-0.5 shrink-0 text-green-600" />
          {tr('Your location is shared with the owner only while you are on duty.')}
        </p>
      </div>
    </Sheet>
  );
}
