// Owner only: when LCO Desk support opened this account read-only (Superadmin "View as operator").
import { useEffect, useState } from 'react';
import apiClient from '@/lib/apiClient';
import { formatDateTimeIN } from '@/lib/subscription';
import { tr } from '@/lib/lt';
import { Section } from './SettingsUI';

type Visit = { at: string; by: string; minutes: number };

export default function SupportVisits() {
  const [visits, setVisits] = useState<Visit[] | null>(null);

  useEffect(() => {
    apiClient.get('/account/support-visits')
      .then((r) => setVisits(Array.isArray(r.data) ? (r.data as Visit[]) : []))
      .catch(() => setVisits(null));   // not the owner: show nothing
  }, []);

  if (visits === null) return null;
  return (
    <Section title={tr('LCO Desk support visits')}
      hint={tr('When LCO Desk support opened your account to help you. Support can only look; nothing can be changed, and your password is never used.')}>
      {visits.length === 0 ? (
        <p className="text-sm text-muted-foreground">{tr('No visits yet.')}</p>
      ) : (
        <ul className="text-sm divide-y divide-border">
          {visits.map((v) => (
            <li key={v.at} className="py-1.5 flex justify-between gap-3">
              <span>{formatDateTimeIN(v.at)}</span>
              <span className="text-muted-foreground">{v.by} · {tr('{{n}} min', { n: v.minutes })}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
