// Pick a customer by name, mobile or box number (used to give a modem or link a network device).
import { useEffect, useState } from 'react';
import apiClient from '@/lib/apiClient';
import { tr } from '@/lib/lt';

export interface PickedCustomer { id: number; name: string; mobile: string; stbNumber: string; area: string }

export default function CustomerSearch({ onPick }: { onPick: (c: PickedCustomer) => void }) {
  const [q, setQ] = useState('');
  const [rows, setRows] = useState<PickedCustomer[]>([]);
  useEffect(() => {
    const text = q.trim();
    if (text.length < 2) { setRows([]); return; }
    const id = window.setTimeout(async () => {
      try {
        const r = await apiClient.get('/contacts', { params: { search: text, page_size: 8 } });
        const data = r.data as unknown;
        const list = (Array.isArray(data) ? data : (data as { results?: unknown[] })?.results ?? []) as Record<string, unknown>[];
        setRows(list.slice(0, 8).map((c) => ({
          id: Number(c.id), name: String(c.name ?? ''), mobile: String(c.mobile ?? ''),
          stbNumber: String(c.stb_number ?? ''), area: String((c.area_name as string) ?? ''),
        })));
      } catch { setRows([]); }
    }, 300);
    return () => window.clearTimeout(id);
  }, [q]);
  return (
    <div className="space-y-1">
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)}
        placeholder={tr('Search customer by name, mobile or box number')}
        className="w-full h-10 rounded-lg border border-border bg-background px-3 text-sm" />
      {rows.map((c) => (
        <button key={c.id} type="button" onClick={() => onPick(c)}
          className="block w-full text-left px-3 py-2 rounded-lg hover:bg-muted text-sm">
          <span className="font-medium">{c.name}</span>
          <span className="text-muted-foreground"> · {[c.mobile, c.stbNumber, c.area].filter(Boolean).join(' · ')}</span>
        </button>
      ))}
    </div>
  );
}
