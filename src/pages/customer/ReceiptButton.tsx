// Customer app: Download receipt (PDF) for one of their payments. On a phone that can share files, the PDF
// can also go straight to WhatsApp / Drive through the share screen.
import { useState } from 'react';
import { FileDown, Loader2 } from 'lucide-react';
import { customerPortalApi } from '@/api/customerPortal';
import { pdfName, savePdf } from '@/lib/receipt/pdfShare';
import { useLt } from '@/lib/lt';

export default function ReceiptButton({ paymentId, receiptNo, className = '' }: { paymentId: number; receiptNo: string; className?: string }) {
  const tr = useLt();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const download = async () => {
    setBusy(true);
    setFailed(false);
    try {
      const blob = await customerPortalApi.receiptPdf(paymentId);
      savePdf(blob, pdfName(receiptNo));
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className={`inline-flex flex-col items-end ${className}`}>
      <button type="button" onClick={download} disabled={busy}
        className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700 dark:text-blue-300 disabled:opacity-60">
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> : <FileDown className="w-3.5 h-3.5" aria-hidden="true" />}
        {tr('Download receipt')}
      </button>
      {failed && <span role="alert" className="text-[11px] text-red-600">{tr('Could not download. Please try again.')}</span>}
    </span>
  );
}
