// Shown on every screen of the app owner's read-only "View as operator" tab, with the time left.
import { useEffect, useState } from 'react';
import { Eye } from 'lucide-react';
import { useAuthStore } from '@/store/useAuthStore';
import { endSupportView } from '@/lib/authStorage';
import { useOrganizationStore } from '@/store/useOrganizationStore';
import { tr } from '@/lib/lt';

export default function SupportViewBanner() {
  const sv = useAuthStore((s) => s.supportView);
  const orgName = useOrganizationStore((s) => s.currentOrganization?.name);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!sv) return;
    const id = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(id);
  }, [sv]);

  if (!sv) return null;
  const minutesLeft = Math.max(0, Math.ceil((sv.expiresAt * 1000 - now) / 60_000));
  if (minutesLeft === 0) { endSupportView(); return null; }

  return (
    <div role="status" className="sticky top-0 z-50 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 bg-amber-500 text-black text-xs sm:text-sm px-3 py-1.5">
      <Eye className="w-4 h-4 shrink-0" />
      <span>
        <strong>{tr('LCO Desk support view')}</strong>
        {orgName ? ` · ${orgName}` : ''} · {tr('Read-only')} · {tr('{{n}} min left', { n: minutesLeft })}
      </span>
      <button type="button" onClick={endSupportView}
        className="rounded border border-black/40 px-2 py-0.5 font-medium hover:bg-black/10">
        {tr('Exit')}
      </button>
    </div>
  );
}
