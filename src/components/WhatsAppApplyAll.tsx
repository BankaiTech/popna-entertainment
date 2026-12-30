// One WhatsApp language for all of an operator's customers, and WhatsApp switched on, in one go.
// Used by the app owner (Superadmin -> Organizations) and by the operator (Settings -> Billing & Reminders).
// Server: POST /api/organizations/<id>/whatsapp-customers (orgs/views.py, notifications/customer_whatsapp.py).
import { useEffect, useState } from 'react';
import apiClient from '@/lib/apiClient';
import { Dialog } from '@/components/ui/Dialog';
import { WHATSAPP_LANGUAGES } from '@/components/WhatsAppLanguage';
import { tr } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';

type Summary = { language: string; languages: string[]; allowed: boolean; on: boolean; customers: number;
  ownLanguage: number; optedOut: number };

export default function WhatsAppApplyAll({ orgId, orgName, platform, open, onClose, onDone }: {
  orgId: string | number; orgName?: string; platform: boolean; open: boolean; onClose: () => void; onDone?: () => void;
}) {
  const [info, setInfo] = useState<Summary | null>(null);
  const [lang, setLang] = useState('');
  const [switchOn, setSwitchOn] = useState(true);
  const [optIn, setOptIn] = useState(true);
  const [busy, setBusy] = useState(false);
  const url = `/organizations/${orgId}/whatsapp-customers`;

  useEffect(() => {
    if (!open) return;
    setInfo(null);
    apiClient.get(url).then((r) => {
      const d = r.data as Record<string, unknown>;
      const s: Summary = { language: String(d.language ?? ''), languages: (d.languages as string[]) ?? [],
        allowed: Boolean(d.allowed), on: Boolean(d.on), customers: Number(d.customers ?? 0),
        ownLanguage: Number(d.ownLanguage ?? d.own_language ?? 0), optedOut: Number(d.optedOut ?? d.opted_out ?? 0) };
      setInfo(s);
      setLang(s.language || s.languages[0] || 'ta');
    }).catch((e) => showError(e instanceof Error ? e.message : tr('Something went wrong')));
  }, [open, url]);

  const canSwitch = platform || info?.allowed;
  const apply = async () => {
    setBusy(true);
    try {
      await apiClient.post(url, { language: lang, switch_on: canSwitch && switchOn, include_opted_out: canSwitch && switchOn && optIn });
      showSuccess(tr('Done: {{n}} customers get WhatsApp in {{lang}}.', {
        n: info?.customers ?? 0, lang: WHATSAPP_LANGUAGES.find((l) => l.code === lang)?.label ?? lang }));
      onDone?.();
      onClose();
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Something went wrong'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={() => !busy && onClose()} closeOnOverlayClick={!busy}>
      <div className="p-5 space-y-4">
        <div>
          <h3 className="text-lg font-semibold">{tr('WhatsApp for all customers')}</h3>
          {orgName && <p className="text-sm text-muted-foreground">{orgName}</p>}
        </div>
        {!info ? <p className="text-sm text-muted-foreground">{tr('Loading…')}</p> : (
          <>
            <label className="block text-sm font-medium">{tr('Language of WhatsApp messages')}
              <select className="mt-1 w-full h-10 rounded-lg border border-border bg-background px-3" value={lang}
                onChange={(e) => setLang(e.target.value)}>
                {WHATSAPP_LANGUAGES.filter((l) => info.languages.includes(l.code)).map((l) => (
                  <option key={l.code} value={l.code}>{l.label}</option>))}
              </select>
            </label>
            <ul className="text-sm list-disc pl-5 space-y-1 text-muted-foreground">
              <li>{tr('All {{n}} customers get their WhatsApp receipts and reminders in this language. New customers too.', { n: info.customers })}</li>
              {info.ownLanguage > 0 && <li>{tr('{{n}} customers who had their own language set will use this one.', { n: info.ownLanguage })}</li>}
              <li>{tr('You can still change one customer later in Customers → Edit.')}</li>
            </ul>
            {canSwitch ? (
              <label className="flex items-start gap-2 text-sm cursor-pointer">
                <input type="checkbox" className="h-4 w-4 mt-0.5" checked={switchOn} onChange={(e) => setSwitchOn(e.target.checked)} />
                <span><span className="font-medium">{tr('Switch WhatsApp messages on')}</span>
                  {info.on && <span className="block text-xs text-muted-foreground">{tr('Already on.')}</span>}
                  {platform && !info.allowed && <span className="block text-xs text-muted-foreground">{tr('Also allows WhatsApp to customers for this operator.')}</span>}
                </span>
              </label>
            ) : (
              <p className="text-sm text-amber-700 dark:text-amber-400">{tr('WhatsApp to customers is not allowed for your account yet. Contact LCO Desk.')}</p>
            )}
            {canSwitch && switchOn && info.optedOut > 0 && (
              <label className="flex items-start gap-2 text-sm cursor-pointer">
                <input type="checkbox" className="h-4 w-4 mt-0.5" checked={optIn} onChange={(e) => setOptIn(e.target.checked)} />
                <span>{tr('Also switch messages on for {{n}} broadband customers who had them off', { n: info.optedOut })}</span>
              </label>
            )}
            <p className="text-xs text-muted-foreground">{tr('The WhatsApp templates must be approved in this language in Meta, or the messages fail.')}</p>
          </>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" disabled={busy} onClick={onClose} className="h-10 px-4 rounded-lg border border-border">{tr('Cancel')}</button>
          <button type="button" disabled={busy || !info || !lang} onClick={() => void apply()}
            className="h-10 px-4 rounded-lg bg-primary text-primary-foreground font-medium disabled:opacity-50">
            {tr('Apply to all {{n}} customers', { n: info?.customers ?? 0 })}</button>
        </div>
      </div>
    </Dialog>
  );
}
