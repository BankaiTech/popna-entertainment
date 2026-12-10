// Shows where a UPI / card receipt from field staff stands with the office.
import { useLt } from '@/lib/lt';
import type { OfficeCheck } from '@/api/collections';

export default function OfficeCheckBadge({ value, cancelled = false }: { value?: OfficeCheck; cancelled?: boolean }) {
  const tr = useLt();
  if (cancelled || !value || value === 'none') return null;
  const look: Record<Exclude<OfficeCheck, 'none'>, [string, string]> = {
    pending: [tr('Office to check'), 'bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200'],
    received: [tr('Confirmed'), 'bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200'],
    not_received: [tr('Not received · counted as cash'), 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200'],
  };
  const [label, cls] = look[value];
  return <span className={`inline-block mt-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${cls}`}>{label}</span>;
}
