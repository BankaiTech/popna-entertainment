// Owner only (the API answers 403 to everyone else, then this shows nothing): ask LCO Desk to delete this
// operator account and all its data. Needs the password and the operator code. Can be cancelled while waiting.
import { useEffect, useState } from 'react';
import { accountDeletionApi, apiError, type DeletionRequest } from '@/api/accountDeletion';
import { Dialog } from '@/components/ui/Dialog';
import { formatDateIN } from '@/lib/subscription';
import { tr } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';
import { inputClass, Section } from './SettingsUI';

export default function DeleteAccount() {
  const [state, setState] = useState<{ request: DeletionRequest | null; code: string } | null>(null);
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    accountDeletionApi.get().then(setState).catch(() => setState(null));
  }, []);

  if (!state) return null;
  const pending = state.request?.status === 'pending' ? state.request : null;

  const ask = async () => {
    setBusy(true);
    try {
      const r = await accountDeletionApi.ask(password, confirm, reason);
      setState({ ...state, request: r });
      setOpen(false);
      setPassword('');
      showSuccess(tr('Deletion requested. We will delete your account within 30 days.'));
    } catch (e) {
      showError(tr(apiError(e, 'Could not send the request. Try again.')));
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    setBusy(true);
    try {
      await accountDeletionApi.cancel();
      setState({ ...state, request: null });
      showSuccess(tr('Deletion request cancelled. Your account stays.'));
    } catch (e) {
      showError(tr(apiError(e, 'Could not cancel. Try again.')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title={tr('Delete account')}
      hint={tr('Deletes your LCO Desk account, all staff logins and all customer, bill and payment records. This cannot be undone.')}>
      {pending ? (
        <div className="rounded-lg bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200 p-3 text-sm space-y-2">
          <p>{tr('Deletion requested on {{date}}. We will delete your account within 30 days.', { date: formatDateIN(pending.created_at) })}</p>
          <button type="button" disabled={busy} onClick={() => void cancel()}
            className="h-9 px-4 rounded-lg border border-amber-400 font-medium hover:bg-amber-100 dark:hover:bg-amber-900 disabled:opacity-50">
            {tr('Cancel deletion')}
          </button>
        </div>
      ) : (
        <div className="space-y-2 text-sm">
          <p className="text-muted-foreground">{tr('Before deleting, download your customer list and payment reports if you need them.')}</p>
          <button type="button" onClick={() => setOpen(true)}
            className="h-10 px-4 rounded-lg border border-red-300 text-red-700 dark:text-red-400 font-medium hover:bg-red-50 dark:hover:bg-red-950">
            {tr('Delete my LCO Desk account')}
          </button>
        </div>
      )}

      <Dialog open={open} onClose={() => !busy && setOpen(false)} closeOnOverlayClick={!busy}>
        <div className="p-5 space-y-4">
          <h3 className="text-lg font-semibold text-red-700 dark:text-red-400">{tr('Delete account?')}</h3>
          <ul className="text-sm list-disc pl-5 space-y-1">
            <li>{tr('All customers, bills, payments, complaints and messages of your business are deleted.')}</li>
            <li>{tr('You and all your staff are signed out and cannot log in again.')}</li>
            <li>{tr("LCO Desk's invoices to you are kept, as the tax law requires.")}</li>
          </ul>
          <label className="block text-sm font-medium">{tr('Your password')}
            <input type="password" autoComplete="current-password" className={`${inputClass} mt-1`} value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </label>
          <label className="block text-sm font-medium">{tr('Type your operator code {{code}} to confirm', { code: state.code })}
            <input className={`${inputClass} mt-1 uppercase`} value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </label>
          <label className="block text-sm font-medium">{tr('Why are you leaving? (optional)')}
            <textarea rows={2} maxLength={500} className={`${inputClass} mt-1 h-auto py-2`} value={reason}
              onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" disabled={busy} onClick={() => setOpen(false)} className="h-10 px-4 rounded-lg border border-border">{tr('Cancel')}</button>
            <button type="button" disabled={busy || !password || confirm.trim().toUpperCase() !== state.code.toUpperCase()}
              onClick={() => void ask()}
              className="h-10 px-4 rounded-lg bg-red-600 text-white font-medium disabled:opacity-50">{tr('Delete account')}</button>
          </div>
        </div>
      </Dialog>
    </Section>
  );
}
