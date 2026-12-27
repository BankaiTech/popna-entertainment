// The app owner's "View as operator" tab. Opened from Superadmin -> Organizations with a 30-minute read-only
// token in the address (#t=..., never sent to any server). The token is kept only in this tab.
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/store/useAuthStore';
import { isSupportTab } from '@/lib/authStorage';
import { tr } from '@/lib/lt';
import Logo from '@/components/Logo';

export default function SupportView() {
  const navigate = useNavigate();
  const enter = useAuthStore((s) => s.enterSupportView);
  const ended = new URLSearchParams(window.location.search).has('ended');
  const [state, setState] = useState<'opening' | 'failed' | 'ended'>(ended ? 'ended' : 'opening');

  useEffect(() => {
    if (ended) return;
    const token = window.location.hash.startsWith('#t=') ? window.location.hash.slice(3) : '';
    window.history.replaceState(null, '', window.location.pathname);   // the token leaves the address bar
    if (!token || !isSupportTab()) { setState('failed'); return; }
    enter(token).then((ok) => (ok ? navigate('/admin/dashboard', { replace: true }) : setState('failed')));
  }, [ended, enter, navigate]);

  return (
    <div className="min-h-screen flex items-center justify-center p-6 bg-gray-50 dark:bg-gray-950">
      <div className="max-w-sm w-full rounded-xl border border-border bg-white dark:bg-gray-900 p-6 text-center space-y-3">
        <div className="flex justify-center"><Logo /></div>
        {state === 'opening' && <p className="text-sm">{tr('Opening the operator account (read-only)…')}</p>}
        {state === 'failed' && (
          <p className="text-sm">{tr('This support link has expired or was already used. Open it again from Superadmin → Organizations.')}</p>
        )}
        {state === 'ended' && (
          <>
            <p className="font-semibold">{tr('Support view ended')}</p>
            <p className="text-sm text-muted-foreground">{tr('You can close this tab. Your Superadmin login in other tabs is not affected.')}</p>
          </>
        )}
      </div>
    </div>
  );
}
