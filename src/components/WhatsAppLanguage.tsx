// Cable or broadband customer: the language of their WhatsApp messages (receipt, reminders). Owner / manager only;
// saved straight away. Empty = the operator's WhatsApp language (Settings), else their SMS / the app language.
// Server: customers whatsapp_language.
import { useState } from 'react';
import { MessageCircle } from 'lucide-react';
import apiClient from '@/lib/apiClient';
import type { Customer } from '@/models/types';
import { useLt } from '@/lib/lt';
import { useStore } from '@/store/useStore';
import { showError, showSuccess } from '@/utils/toast';

export const WHATSAPP_LANGUAGES: { code: NonNullable<Customer['whatsappLanguage']>; label: string }[] = [
  { code: 'ta', label: 'தமிழ் (Tamil)' }, { code: 'en', label: 'English' }, { code: 'hi', label: 'हिन्दी (Hindi)' },
  { code: 'te', label: 'తెలుగు (Telugu)' }, { code: 'kn', label: 'ಕನ್ನಡ (Kannada)' }, { code: 'ml', label: 'മലയാളം (Malayalam)' },
];

export default function WhatsAppLanguage({ customerId, value, onChange }: {
  customerId: number; value: Customer['whatsappLanguage']; onChange?: (v: Customer['whatsappLanguage']) => void;
}) {
  const tr = useLt();
  const [lang, setLang] = useState(value ?? '');
  const [busy, setBusy] = useState(false);

  const save = async (next: string) => {
    const before = lang;
    setLang(next as Customer['whatsappLanguage'] & string);
    setBusy(true);
    try {
      await apiClient.patch(`/contacts/${customerId}`, { whatsapp_language: next });
      // Keep the loaded customer list in step, so the form shows it when opened again.
      useStore.setState((st) => ({
        customers: st.customers.map((c) => (c.id === customerId ? { ...c, whatsappLanguage: next as Customer['whatsappLanguage'] } : c)),
      }));
      onChange?.(next as Customer['whatsappLanguage']);
      showSuccess(tr('WhatsApp language saved'));
    } catch (e) {
      setLang(before);
      showError(e instanceof Error ? e.message : tr('Could not save'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <label className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3 text-sm">
      <span className="inline-flex items-center gap-2 font-medium">
        <MessageCircle className="w-4 h-4 text-green-600" aria-hidden="true" />{tr('WhatsApp language')}
      </span>
      <select className="h-9 rounded-lg border border-border bg-background px-2 text-sm" value={lang} disabled={busy}
        onChange={(e) => save(e.target.value)}>
        <option value="">{tr('Same as SMS / operator')}</option>
        {WHATSAPP_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
      </select>
    </label>
  );
}
