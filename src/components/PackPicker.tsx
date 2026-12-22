// Broadband: tick the packs to pay now — the main internet plan and OTT / IPTV add-ons, each with its own end
// date (billing/packs.py). Used on the public pay page, in the customer app and by the agent collecting cash.
// A pack can be ticked when it is due, ends within 15 days, or has ended; others show their end date only.
import { Check } from 'lucide-react';
import type { PackItem } from '@/api/onlinePay';
import { useLt } from '@/lib/lt';
import { cn } from '@/lib/utils';
import i18n from '@/i18n';

interface Props {
  packs: PackItem[];
  picked: string[];
  onChange: (keys: string[]) => void;
  disabled?: boolean;
}

export const packsTotal = (packs: PackItem[], picked: string[]) =>
  packs.filter((p) => picked.includes(p.key)).reduce((sum, p) => sum + Number(p.amount || 0), 0);

export const defaultPicks = (packs: PackItem[] | undefined) => (packs ?? []).filter((p) => p.selected).map((p) => p.key);

export default function PackPicker({ packs, picked, onChange, disabled }: Props) {
  const tr = useLt();
  const locale = `${(i18n.language || 'en').slice(0, 2)}-IN`;
  const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' });
  const rupees = (v: string | number) => `₹${Number(v || 0).toLocaleString('en-IN')}`;
  const toggle = (key: string) =>
    onChange(picked.includes(key) ? picked.filter((k) => k !== key) : [...picked, key]);

  return (
    <ul className="space-y-2 text-left" aria-label={tr('Packs')}>
      {packs.map((p) => {
        const on = picked.includes(p.key);
        const status = p.expired
          ? <span className="text-red-700 dark:text-red-400 font-medium">{tr('Ended {{date}}', { date: day(p.validUntil!) })}</span>
          : p.validUntil
            ? tr('Ends {{date}}', { date: day(p.validUntil) })
            : tr('Not started');
        return (
          <li key={p.key}>
            <button
              type="button"
              role="checkbox"
              aria-checked={on}
              disabled={disabled || !p.payable}
              onClick={() => toggle(p.key)}
              className={cn(
                'w-full flex items-start gap-3 rounded-xl border px-3 py-2.5 text-left transition-colors',
                on ? 'border-primary bg-primary/5 dark:bg-primary/10' : 'border-border bg-background',
                !p.payable && 'opacity-70 cursor-default',
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  'mt-0.5 w-5 h-5 shrink-0 rounded-md border flex items-center justify-center',
                  on ? 'bg-primary border-primary text-primary-foreground' : 'border-gray-400 dark:border-slate-500',
                  !p.payable && 'invisible',
                )}
              >
                {on && <Check className="w-3.5 h-3.5" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold text-foreground">{p.name}</span>
                <span className="block text-xs text-muted-foreground">{status}</span>
                {on && (
                  <span className="block text-xs font-medium text-green-700 dark:text-green-400">
                    {tr('After paying: valid till {{date}}', { date: day(p.renewsTo) })}
                  </span>
                )}
                {!p.payable && (
                  <span className="block text-xs text-muted-foreground">{tr('Can be renewed 15 days before it ends.')}</span>
                )}
              </span>
              {p.payable && <span className="text-sm font-bold text-foreground shrink-0">{rupees(p.amount)}</span>}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
