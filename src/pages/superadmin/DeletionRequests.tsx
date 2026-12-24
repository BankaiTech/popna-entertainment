// Platform admin: operators who asked to delete their LCO Desk account (Settings → Business Profile).
// "Delete now" clears their data, disables every login and suspends the operator. Needs the operator code typed.
import { useEffect, useState } from 'react';
import { accountDeletionApi, apiError, type DeletionRequest } from '@/api/accountDeletion';
import { useLt } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';

const when = (iso: string) => new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });

export default function DeletionRequests() {
  const tr = useLt();
  const [rows, setRows] = useState<DeletionRequest[] | null>(null);
  const [busy, setBusy] = useState(0);

  const load = () => accountDeletionApi.list().then((d) => setRows(d.results.filter((r) => r.status === 'pending')))
    .catch(() => setRows([]));
  useEffect(() => { void load(); }, []);

  if (!rows || rows.length === 0) return null;

  const complete = async (r: DeletionRequest) => {
    const typed = window.prompt(tr('This deletes all data of {{name}} and cannot be undone. Type the operator code {{code}} to confirm:', { name: r.org_name, code: r.org_code }));
    if (!typed) return;
    setBusy(r.id);
    try {
      await accountDeletionApi.complete(r.id, typed);
      showSuccess(tr('{{name}} was deleted.', { name: r.org_name }));
      await load();
    } catch (e) {
      showError(tr(apiError(e, 'Could not delete. Try again.')));
    } finally {
      setBusy(0);
    }
  };

  return (
    <section className="rounded-xl border border-red-200 dark:border-red-900 bg-red-50/50 dark:bg-red-950/30 p-4 space-y-3">
      <h3 className="font-semibold text-sm text-red-800 dark:text-red-300">{tr('Account deletion requests')} ({rows.length})</h3>
      <p className="text-xs text-muted-foreground">{tr('Complete within 30 days of the request (Play Store / App Store rule).')}</p>
      <ul className="divide-y divide-border text-sm">
        {rows.map((r) => (
          <li key={r.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="font-medium">{r.org_name} ({r.org_code})</p>
              <p className="text-xs text-muted-foreground">{when(r.created_at)} · {r.requested_by}{r.reason ? ` · ${r.reason}` : ''}</p>
            </div>
            <button type="button" disabled={busy === r.id} onClick={() => void complete(r)}
              className="h-9 px-3 rounded-lg bg-red-600 text-white text-sm font-medium disabled:opacity-50">{tr('Delete now')}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
