// QR sticker on the customer's box: the customer scans it to pay online (billing/online.py).
// Agents link a blank sticker on site by scanning it; the owner / manager can take it off or mark it lost.
import { useState } from 'react';
import { QrCode, ScanLine, Trash2, Ban } from 'lucide-react';
import BarcodeScanner from '@/components/BarcodeScanner';
import Button from '@/components/ui/Button';
import { stickerApi, stickerLabel } from '@/api/onlinePay';
import { useAuthStore } from '@/store/useAuthStore';
import { useLt } from '@/lib/lt';
import { useStore } from '@/store/useStore';
import { showError, showSuccess } from '@/utils/toast';

interface Props {
  customerId: number;
  stickerNumber: number | null | undefined;
  onChange?: (stickerNumber: number | null) => void;
}

export default function StickerLink({ customerId, stickerNumber, onChange }: Props) {
  const tr = useLt();
  const { role } = useAuthStore();
  const isOffice = role === 'admin';
  const [scanning, setScanning] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<null | 'remove' | 'lost'>(null);
  // Keep the loaded customer list in step, so the sticker shows when this customer is opened again.
  const remember = (n: number | null) => useStore.setState((st) => ({
    customers: st.customers.map((c) => (c.id === customerId ? { ...c, stickerNumber: n } : c)),
  }));

  const link = async (scanned: string) => {
    setScanning(false);
    setBusy(true);
    try {
      const n = await stickerApi.link(customerId, scanned);
      remember(n);
      onChange?.(n);
      showSuccess(tr('Sticker {{n}} linked. The customer can scan it to pay.', { n: stickerLabel(n) }));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not link the sticker.'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (lost: boolean) => {
    setConfirm(null);
    setBusy(true);
    try {
      await stickerApi.remove(customerId, lost);
      remember(null);
      onChange?.(null);
      showSuccess(lost ? tr('Sticker marked lost. Its QR no longer works.') : tr('Sticker removed from this connection.'));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not remove the sticker.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-border p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-2 min-w-0">
          <QrCode className="w-4 h-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          {stickerNumber != null ? (
            <span>{tr('Pay sticker')} <span className="font-mono font-semibold">{stickerLabel(stickerNumber)}</span></span>
          ) : (
            <span className="text-muted-foreground">{tr('No pay sticker yet')}</span>
          )}
        </span>
        {stickerNumber == null ? (
          <Button type="button" size="xs" variant="outline" disabled={busy} onClick={() => setScanning(true)}>
            <ScanLine className="w-4 h-4 mr-1" aria-hidden="true" />{tr('Link sticker')}
          </Button>
        ) : isOffice && (
          <span className="flex gap-1">
            <Button type="button" size="xs" variant="ghost" disabled={busy} onClick={() => setConfirm('remove')} title={tr('Remove')}>
              <Trash2 className="w-4 h-4" aria-hidden="true" /><span className="sr-only">{tr('Remove')}</span>
            </Button>
            <Button type="button" size="xs" variant="ghost" disabled={busy} onClick={() => setConfirm('lost')} title={tr('Lost or damaged')}>
              <Ban className="w-4 h-4" aria-hidden="true" /><span className="sr-only">{tr('Lost or damaged')}</span>
            </Button>
          </span>
        )}
      </div>
      {confirm && (
        <div role="alert" className="mt-2 rounded-md bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900 p-2 text-amber-900 dark:text-amber-200">
          <p>{confirm === 'lost'
            ? tr('Mark sticker {{n}} lost? Its QR stops working for good.', { n: stickerLabel(stickerNumber) })
            : tr('Remove sticker {{n}} from this connection? You can put it on another one.', { n: stickerLabel(stickerNumber) })}</p>
          <div className="mt-2 flex gap-2 justify-end">
            <Button type="button" size="xs" variant="ghost" onClick={() => setConfirm(null)}>{tr('Cancel')}</Button>
            <Button type="button" size="xs" variant="destructive" onClick={() => remove(confirm === 'lost')}>
              {confirm === 'lost' ? tr('Mark lost') : tr('Remove')}
            </Button>
          </div>
        </div>
      )}
      {scanning && (
        <BarcodeScanner
          onScan={link}
          onClose={() => setScanning(false)}
          labels={{
            title: tr('Scan the pay sticker'),
            point: tr('Point the camera at the QR on the sticker'),
            manualHint: tr('Type the code printed under the QR'),
            placeholder: tr('e.g. k7qd2mxa9p'),
            submit: tr('Link sticker'),
          }}
        />
      )}
    </div>
  );
}
