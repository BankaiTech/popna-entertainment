// Start Cashfree checkout for a customer's bill (sticker page and customer app), the same way the operator's
// Settings > Plan & SMS payment does it (src/api/platformBilling.ts payOnline):
// - Browser tab: the page goes to Cashfree and Cashfree sends it back with ?order_id=...
// - Installed app: Cashfree opens as a popup over our own screen, so the customer stays in the app and gets the
//   phone layout with UPI app buttons. It resolves when the popup closes; the caller then asks the server.
import { isInstalledApp } from '@/lib/installedApp';

type Mode = 'sandbox' | 'production';

/** 'left': the page is going to Cashfree. 'closed': the in-app popup closed (finished = Cashfree reported a result). */
export type CheckoutOutcome = { how: 'left' } | { how: 'closed'; finished: boolean };

export async function startCheckout(paymentSessionId: string, mode: Mode): Promise<CheckoutOutcome> {
  const { load } = await import('@cashfreepayments/cashfree-js');
  const cashfree = await load({ mode });
  if (!cashfree) throw new Error('Could not open the payment page. Check your internet and try again.');
  if (isInstalledApp()) {
    const result = await cashfree.checkout({ paymentSessionId, redirectTarget: '_modal' });
    return { how: 'closed', finished: Boolean(result?.paymentDetails) };
  }
  const result = await cashfree.checkout({ paymentSessionId, redirectTarget: '_self' });
  if (result?.error) throw new Error(result.error.message || 'Payment could not start.');
  return { how: 'left' };
}
