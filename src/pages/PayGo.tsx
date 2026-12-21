// lcodesk.in/pay/go#s=<payment session>&m=<mode>: opened in Chrome by the installed app (src/lib/payHandoff.ts),
// only starts the Cashfree checkout. Cashfree then sends the customer back to the page that started the payment.
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { openCheckout } from '@/api/onlinePay';
import { useLt } from '@/lib/lt';

export default function PayGo() {
  const tr = useLt();
  const [error, setError] = useState('');

  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const session = params.get('s') || '';
    const mode = params.get('m') === 'production' ? 'production' : 'sandbox';
    // Forget the session id in the address bar / history straight away.
    window.history.replaceState(null, '', '/pay/go');
    if (!session) { setError(tr('This payment link is not valid. Go back and tap Pay again.')); return; }
    openCheckout(session, mode).catch((e) => setError(tr((e as Error).message)));
  }, [tr]);

  return (
    <main className="min-h-[100dvh] grid place-items-center p-6 text-center">
      {error ? (
        <p className="text-red-600 max-w-xs">{error}</p>
      ) : (
        <p className="inline-flex items-center gap-2 text-gray-600 dark:text-gray-300" role="status">
          <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />{tr('Opening the payment page…')}
        </p>
      )}
    </main>
  );
}
