// Drop-in for `const [error, setError] = useState('')` when the message must reach the user as a toast.
import { useCallback, useState } from 'react';
import { showError, showSuccess, showWarning } from '@/utils/toast';

type Kind = 'error' | 'success' | 'warning';
type Msg = string | null | undefined | false;
const SHOW: Record<Kind, (m: string) => unknown> = { error: showError, success: showSuccess, warning: showWarning };

/** A setter that shows a non-empty message as a toast. Empty values (reset) do nothing. */
export function useToastSetter(kind: Kind = 'error', translate?: (s: string) => string) {
  return useCallback((m: Msg) => {
    if (m) SHOW[kind](translate ? translate(m) : m);
  }, [kind, translate]);
}

/** Like useState<string>, but every non-empty message is also shown as a toast.
 *  For page-level states that still need the value (e.g. "could not load" placeholder). */
export function useToastMessage(kind: Kind = 'error', translate?: (s: string) => string): [string, (m: Msg) => void] {
  const [value, setValue] = useState('');
  const toastIt = useToastSetter(kind, translate);
  const set = useCallback((m: Msg) => { setValue(m || ''); toastIt(m); }, [toastIt]);
  return [value, set];
}
