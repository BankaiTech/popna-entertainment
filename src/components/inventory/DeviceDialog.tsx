// One serial-numbered modem / ONU / router / STB: where it is, what can be done with it now, and its history.
// The server checks every move (inventory/units.py); this only shows the buttons that make sense.
import { useEffect, useState } from 'react';
import { Dialog, DialogBody, DialogHeader } from '@/components/ui/Dialog';
import Button from '@/components/ui/Button';
import {
  EVENT_LABEL, UNIT_STATUS_LABEL, stockApi, type StockUnit, type UnitAction, type UnitEvent,
} from '@/api/stock';
import { usersApi } from '@/api/users';
import type { User } from '@/models/types';
import { useAuthStore } from '@/store/useAuthStore';
import { tr } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';
import CustomerSearch from './CustomerSearch';

export const STATUS_TONE: Record<string, string> = {
  in_stock: 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300',
  with_staff: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300',
  issued: 'bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-300',
  sold: 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300',
  faulty: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300',
  returned: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
};

const when = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: '2-digit', hour: '2-digit', minute: '2-digit' });

export default function DeviceDialog({ unit: start, onClose, onChanged }: {
  unit: StockUnit; onClose: () => void; onChanged?: (u: StockUnit) => void;
}) {
  const role = useAuthStore((s) => s.role);
  const me = useAuthStore((s) => s.username);
  const office = role === 'admin';
  const [unit, setUnit] = useState(start);
  const [events, setEvents] = useState<UnitEvent[]>([]);
  const [mode, setMode] = useState<'' | 'issue' | 'staff' | 'take_back'>('');
  const [staff, setStaff] = useState<User[]>([]);
  const [mac, setMac] = useState(start.mac);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => { stockApi.unitHistory(unit.id).then(setEvents).catch(() => setEvents([])); }, [unit.id, unit.status]);
  useEffect(() => {
    if (mode === 'staff' && staff.length === 0) {
      usersApi.getAll().then((u) => setStaff(u.filter((x) => x.role === 'employee' && x.status === 'active'))).catch(() => undefined);
    }
  }, [mode, staff.length]);

  const holder = !!me && unit.heldByUsername === me;
  const can = {
    issue: (unit.status === 'in_stock' && office) || (unit.status === 'with_staff' && (office || holder)),
    toStaff: office && (unit.status === 'in_stock' || unit.status === 'with_staff'),
    back: (unit.status === 'with_staff' && (office || holder)) || (unit.status === 'faulty' && office),
    takeBack: unit.status === 'issued',
    faulty: office && (unit.status === 'in_stock' || unit.status === 'with_staff'),
    supplier: office && (unit.status === 'in_stock' || unit.status === 'faulty'),
  };

  const go = async (action: UnitAction, extra: Parameters<typeof stockApi.moveUnit>[2] = {}) => {
    setBusy(true);
    try {
      const u = await stockApi.moveUnit(unit.id, action, { ...extra, note });
      setUnit(u);
      setMode('');
      setNote('');
      onChanged?.(u);
      showSuccess(tr(UNIT_STATUS_LABEL[u.status]));
    } catch (e) {
      const d = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
      const msg = d ? Object.values(d).flat().map(String)[0] : '';
      showError(msg ? tr(msg) : tr('Could not save'));
    } finally {
      setBusy(false);
    }
  };

  const saveMac = async () => {
    try {
      const u = await stockApi.updateUnit(unit.id, { mac });
      setUnit(u); setMac(u.mac); onChanged?.(u); showSuccess(tr('Saved'));
    } catch (e) {
      const d = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
      showError(d?.mac ? tr(String((d.mac as string[])[0])) : tr('Could not save'));
    }
  };

  return (
    <Dialog open onClose={onClose}>
      <DialogHeader title={unit.serial} onClose={onClose} />
      <DialogBody>
        <div className="p-4 sm:p-5 space-y-4 text-sm">
          <div className="space-y-1">
            <p className="text-muted-foreground">{unit.itemName}</p>
            <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_TONE[unit.status]}`}>
              {tr(UNIT_STATUS_LABEL[unit.status])}
            </span>
            {unit.customerName && <p>{tr('Customer')}: <b>{unit.customerName}</b>
              {unit.customerStatus && unit.customerStatus !== 'active' && <span className="text-red-600"> · {tr('Inactive: collect it back')}</span>}</p>}
            {unit.heldByName && <p>{tr('With')}: <b>{unit.heldByName}</b></p>}
          </div>

          {office ? (
            <div className="flex gap-2 items-end">
              <label className="flex-1"><span className="block text-xs font-medium mb-1">{tr('MAC address')}</span>
                <input value={mac} onChange={(e) => setMac(e.target.value)} placeholder="AA:BB:CC:11:22:33"
                  className="w-full h-10 rounded-lg border border-border bg-background px-3 font-mono text-sm" /></label>
              <Button variant="outline" onClick={saveMac} disabled={mac === unit.mac}>{tr('Save')}</Button>
            </div>
          ) : unit.mac && <p>{tr('MAC address')}: <span className="font-mono">{unit.mac}</span></p>}

          {mode === '' && (
            <div className="flex flex-wrap gap-2">
              {can.issue && <Button onClick={() => setMode('issue')} disabled={busy}>{tr('Give to customer (free / rent)')}</Button>}
              {can.takeBack && <Button onClick={() => setMode('take_back')} disabled={busy}>{tr('Take back from customer')}</Button>}
              {can.toStaff && <Button variant="outline" onClick={() => setMode('staff')} disabled={busy}>{tr('Give to staff')}</Button>}
              {can.back && <Button variant="outline" onClick={() => void go('back_to_stock')} disabled={busy}>{tr('Back in stock')}</Button>}
              {can.faulty && <Button variant="outline" onClick={() => void go('faulty')} disabled={busy}>{tr('Mark faulty')}</Button>}
              {can.supplier && <Button variant="outline" onClick={() => void go('return_supplier')} disabled={busy}>{tr('Return to supplier')}</Button>}
            </div>
          )}

          {mode !== '' && (
            <div className="rounded-lg border border-border p-3 space-y-2">
              {mode === 'issue' && <>
                <p className="font-medium">{tr('Give to which customer?')}</p>
                <CustomerSearch onPick={(c) => void go('issue', { customerId: c.id })} />
              </>}
              {mode === 'staff' && <>
                <p className="font-medium">{tr('Give to which staff member?')}</p>
                {staff.map((s) => (
                  <button key={s.id} type="button" onClick={() => void go('to_staff', { staffId: s.id })}
                    className="block w-full text-left px-3 py-2 rounded-lg hover:bg-muted">{s.name || s.username}</button>
                ))}
              </>}
              {mode === 'take_back' && <>
                <p className="font-medium">{tr('Is it working?')}</p>
                <div className="flex gap-2">
                  <Button onClick={() => void go('take_back', { condition: 'good' })} disabled={busy}>{tr('Good')}</Button>
                  <Button variant="outline" onClick={() => void go('take_back', { condition: 'faulty' })} disabled={busy}>{tr('Faulty')}</Button>
                </div>
              </>}
              <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder={tr('Note (optional)')}
                className="w-full h-9 rounded-lg border border-border bg-background px-3 text-sm" />
              <button type="button" className="text-xs text-muted-foreground underline" onClick={() => setMode('')}>{tr('Cancel')}</button>
            </div>
          )}

          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">{tr('History')}</p>
            <ul className="divide-y divide-border max-h-64 overflow-y-auto">
              {events.map((e) => (
                <li key={e.id} className="py-1.5">
                  <p><b>{tr(EVENT_LABEL[e.kind] ?? e.kind)}</b>{e.customerName ? ` · ${e.customerName}` : ''}{e.staffName ? ` · ${e.staffName}` : ''}</p>
                  <p className="text-xs text-muted-foreground">{when(e.createdAt)}{e.byName ? ` · ${e.byName}` : ''}{e.note ? ` · ${e.note}` : ''}</p>
                </li>
              ))}
              {events.length === 0 && <li className="py-2 text-muted-foreground">{tr('No history yet.')}</li>}
            </ul>
          </div>
        </div>
      </DialogBody>
    </Dialog>
  );
}
