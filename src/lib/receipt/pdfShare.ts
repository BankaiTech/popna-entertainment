// Share or save a PDF receipt from the phone. WhatsApp links (wa.me) can carry text only, so a file goes
// through the phone's share screen: the agent taps WhatsApp and picks the customer's chat.
// In the Android app the share screen is opened by native code (the browser view has no Web Share).
import { isNativeApp } from '@/lib/native';
import { shareFileNative } from '@/lib/native/files';

export function canSharePdf(file: File | null): file is File {
  if (file && isNativeApp()) return true;
  try {
    return !!file && typeof navigator !== 'undefined' && typeof navigator.canShare === 'function'
      && navigator.canShare({ files: [file] });
  } catch {
    return false;
  }
}

/** true = shared (or the person closed the share screen), false = sharing not possible here. */
export async function sharePdf(file: File, text?: string): Promise<boolean> {
  if (isNativeApp()) {
    try {
      await shareFileNative(file, file.name, text);
      return true;
    } catch {
      return false;
    }
  }
  if (!canSharePdf(file)) return false;
  try {
    await navigator.share({ files: [file], ...(text ? { text } : {}) });
  } catch (e) {
    if ((e as DOMException)?.name !== 'AbortError') return false;
  }
  return true;
}

export function savePdf(blob: Blob, filename: string) {
  if (isNativeApp()) {
    shareFileNative(blob, filename).catch(() => undefined);
    return;
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export const pdfName = (receiptNo: string) => `Receipt-${receiptNo.split(' ')[0].replace(/[^\w-]/g, '')}.pdf`;
