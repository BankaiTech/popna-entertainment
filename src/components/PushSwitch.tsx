// "Notify me on this phone" switch (Web Push). Used by the owner's 8 PM day summary and the superadmin's
// sign-up list. One phone subscription serves every notification the user gets. Backend: core/push.py.
import { useEffect, useState } from 'react';
import { Bell, BellOff, Loader2 } from 'lucide-react';
import { disablePush, enablePush, pushState, type PushState } from '@/lib/push';
import { useLt } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';
import { isNativeApp } from '@/lib/native';

interface Props {
  /** Shown while off, e.g. "Get this summary on this phone at 8 PM" */
  offLabel: string;
  /** Shown while on */
  onLabel: string;
  /** Toast after turning on */
  doneMessage: string;
  className?: string;
}

export default function PushSwitch({ offLabel, onLabel, doneMessage, className = 'mt-4' }: Props) {
  const tr = useLt();
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { pushState().then(setState).catch(() => setState('unsupported')); }, []);
  if (state === null || state === 'off-server') return null; // not set up on the server yet: say nothing

  const toggle = async () => {
    setBusy(true);
    try {
      const next = state === 'on' ? await disablePush() : await enablePush();
      setState(next);
      if (next === 'on') showSuccess(doneMessage);
      if (next === 'blocked') showError(isNativeApp()
        ? tr('Notifications are off for LCO Desk. Turn them on in phone Settings > Apps > LCO Desk > Notifications.')
        : tr('Notifications are blocked for this site. Allow them in the browser settings.'));
    } catch (e) {
      showError(e instanceof Error && e.message ? tr(e.message) : tr('Could not turn on notifications.'));
    } finally {
      setBusy(false);
    }
  };

  const hint: Partial<Record<PushState, string>> = {
    'ios-install': tr('On iPhone: tap Share, then "Add to Home Screen", and open LCO Desk from there to get notifications.'),
    unsupported: tr('This browser cannot show notifications. Use Chrome on Android, or the installed app.'),
    blocked: isNativeApp()
      ? tr('Notifications are off for LCO Desk. Turn them on in phone Settings > Apps > LCO Desk > Notifications.')
      : tr('Notifications are blocked for this site. Allow them in the browser settings.'),
  };
  return (
    <div className={`${className} flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/50 p-3 text-sm`}>
      <span className="inline-flex items-center gap-2 min-w-0">
        {state === 'on' ? <Bell className="w-4 h-4 text-green-600 shrink-0" aria-hidden="true" />
          : <BellOff className="w-4 h-4 text-muted-foreground shrink-0" aria-hidden="true" />}
        <span>{hint[state] ?? (state === 'on' ? onLabel : offLabel)}</span>
      </span>
      {(state === 'on' || state === 'off') && (
        <button type="button" onClick={toggle} disabled={busy}
          className={`min-h-[36px] px-3 rounded-lg text-sm font-semibold ${state === 'on'
            ? 'border border-border hover:bg-muted' : 'bg-blue-600 hover:bg-blue-700 text-white'}`}>
          {busy ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : state === 'on' ? tr('Turn off') : tr('Turn on')}
        </button>
      )}
    </div>
  );
}
