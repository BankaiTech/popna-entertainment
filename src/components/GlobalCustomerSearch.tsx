// Top-bar search (owner / manager): type a name, mobile or device number, see up to 5 customers
// (active and inactive), pick one to open its edit form on the Customers page.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, X } from 'lucide-react';
import { useStore } from '@/store/useStore';
import { useLt } from '@/lib/lt';
import type { Customer } from '@/models/types';

const SHOW = 5;
const digitsOf = (v: string) => v.replace(/\D/g, '');

/** Lower score = better. null = no match. */
function score(c: Customer, needle: string, digits: string): number | null {
  const name = (c.name ?? '').toLowerCase();
  const ids = [c.stbNumber, c.boxNumber, c.cin, c.canCafId].map((v) => String(v ?? '').toLowerCase()).filter(Boolean);
  const mobile = digitsOf(c.mobile ?? '');
  if (ids.some((v) => v === needle) || (digits.length >= 10 && mobile.endsWith(digits))) return 0;
  if (name.startsWith(needle) || ids.some((v) => v.startsWith(needle)) || (digits.length >= 3 && mobile.startsWith(digits))) return 1;
  if (name.split(/\s+/).some((w) => w.startsWith(needle))) return 2;
  if (name.includes(needle) || ids.some((v) => v.includes(needle)) || (digits.length >= 3 && mobile.includes(digits))) return 3;
  return null;
}

export default function GlobalCustomerSearch() {
  const tr = useLt();
  const navigate = useNavigate();
  const customers = useStore((s) => s.customers);
  const initialize = useStore((s) => s.initialize);
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(false);
  const [phoneOpen, setPhoneOpen] = useState(false);
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const phoneInput = useRef<HTMLInputElement>(null);

  const needle = q.trim().toLowerCase();
  const digits = digitsOf(needle).replace(/^91(?=\d{10}$)/, '');
  const { shown, total } = useMemo(() => {
    if (needle.length < 2) return { shown: [] as Customer[], total: 0 };
    const hits: { c: Customer; s: number }[] = [];
    for (const c of customers) {
      const s = score(c, needle, digits);
      if (s !== null) hits.push({ c, s });
    }
    hits.sort((a, b) => a.s - b.s || Number(a.c.status !== 'Active') - Number(b.c.status !== 'Active') || a.c.name.localeCompare(b.c.name));
    return { shown: hits.slice(0, SHOW).map((h) => h.c), total: hits.length };
  }, [customers, needle, digits]);

  useEffect(() => { setActive(0); }, [needle]);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) { setOpen(false); setPhoneOpen(false); } };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);
  // The person tapped the search icon on a phone: put the cursor in the box.
  useEffect(() => { if (phoneOpen) phoneInput.current?.focus(); }, [phoneOpen]);

  const load = () => { void initialize().catch(() => undefined); };
  const pick = (c: Customer) => {
    setQ(''); setOpen(false); setPhoneOpen(false);
    navigate(`/admin/contacts?edit=${encodeURIComponent(c.id)}`);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(i + 1, shown.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    else if (e.key === 'Enter' && shown[active]) { e.preventDefault(); pick(shown[active]); }
    else if (e.key === 'Escape') { setOpen(false); setPhoneOpen(false); }
  };

  const input = (cls: string, ref?: React.Ref<HTMLInputElement>) => (
    <div className={`relative ${cls}`}>
      <Search className="w-4 h-4 absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
      <input ref={ref} type="search" value={q} role="combobox" aria-expanded={open && needle.length >= 2}
        aria-controls="global-customer-results" aria-label={tr('Search customers')} autoComplete="off" enterKeyHint="search"
        placeholder={tr('Name, mobile or device no.')}
        onFocus={() => { load(); setOpen(true); }} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onKeyDown={onKey}
        className="w-full h-9 rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900 pl-8 pr-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
    </div>
  );

  const results = open && needle.length >= 2 && (
    <div id="global-customer-results" role="listbox"
      className="absolute left-0 right-0 top-full mt-1 z-[60] rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 shadow-xl overflow-hidden">
      {shown.length === 0 ? (
        <p className="px-3 py-3 text-sm text-gray-600 dark:text-gray-400">{customers.length ? tr('No customer found.') : tr('Loading…')}</p>
      ) : shown.map((c, i) => {
        const device = c.stbNumber || c.boxNumber;
        return (
          <button key={c.id} type="button" role="option" aria-selected={i === active}
            onMouseEnter={() => setActive(i)} onClick={() => pick(c)}
            className={`w-full text-left px-3 py-2.5 flex items-start gap-2 border-b last:border-b-0 border-gray-100 dark:border-gray-800 ${i === active ? 'bg-blue-50 dark:bg-blue-900/30' : ''}`}>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-gray-900 dark:text-white truncate">{c.name}</span>
              <span className="block text-xs text-gray-600 dark:text-gray-400 truncate">
                {[c.mobile, device ? `${tr('Device')} ${device}` : '', c.area].filter(Boolean).join(' · ')}
              </span>
            </span>
            <span className={`shrink-0 mt-0.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ${c.status === 'Active'
              ? 'bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200'
              : 'bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-200'}`}>
              {c.status === 'Active' ? tr('Active') : tr('Inactive')}
            </span>
          </button>
        );
      })}
      {total > SHOW && (
        <p className="px-3 py-2 text-[11px] text-gray-600 dark:text-gray-400 bg-gray-50 dark:bg-gray-800/60">
          {tr('Showing {{shown}} of {{total}}. Type more to narrow it down.', { shown: SHOW, total })}
        </p>
      )}
    </div>
  );

  return (
    <div ref={box} className="relative">
      {/* Desktop / tablet: always visible */}
      <div className="hidden sm:block relative w-56 md:w-72 lg:w-80">
        {input('w-full')}
        {!phoneOpen && results}
      </div>
      {/* Phone: an icon that opens a full-width box over the top bar */}
      <button type="button" className="sm:hidden p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800"
        aria-label={tr('Search customers')} onClick={() => { load(); setPhoneOpen(true); setOpen(true); }}>
        <Search className="w-5 h-5 text-gray-600 dark:text-gray-300" />
      </button>
      {phoneOpen && (
        <div className="sm:hidden fixed left-0 right-0 top-0 h-14 z-[60] flex items-center gap-2 px-3 bg-white dark:bg-gray-950 border-b border-gray-200 dark:border-gray-800">
          <div className="relative flex-1">
            {input('w-full', phoneInput)}
            {results}
          </div>
          <button type="button" onClick={() => { setPhoneOpen(false); setOpen(false); setQ(''); }}
            className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800" aria-label={tr('Close search')}>
            <X className="w-5 h-5 text-gray-600 dark:text-gray-300" />
          </button>
        </div>
      )}
    </div>
  );
}
