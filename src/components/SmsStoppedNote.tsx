// Owner / manager: shown when the superadmin switched this operator's SMS off (orgs Organization.sms_enabled).
import { MessageSquareOff } from 'lucide-react';
import { useOrganizationStore } from '@/store/useOrganizationStore';
import { useLt } from '@/lib/lt';

export default function SmsStoppedNote() {
  const tr = useLt();
  const org = useOrganizationStore((s) => s.currentOrganization);
  if (!org || org.smsEnabled !== false) return null;
  return (
    <div role="alert" className="flex gap-2 rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-3 text-sm text-amber-900 dark:text-amber-100">
      <MessageSquareOff className="w-5 h-5 shrink-0" aria-hidden="true" />
      <p>
        {org.whatsappCustomersEnabled && org.customerWhatsappEnabled
          ? tr('SMS sending is stopped for this account by LCO Desk. Customers still get receipts and reminders on WhatsApp.')
          : tr('SMS sending is stopped for this account by LCO Desk. Contact LCO Desk.')}
      </p>
    </div>
  );
}
