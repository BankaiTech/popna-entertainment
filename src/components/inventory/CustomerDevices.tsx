// In the customer sheet: modems / boxes this customer has (given or sold), live line status, and
// "Give a device" by serial (scan or type). Take back opens the device's own dialog.
import { useCallback, useEffect, useState } from 'react';
import { Router, Wifi, WifiOff } from 'lucide-react';
import ScanBox from '@/components/ScanBox';
import { UNIT_STATUS_LABEL, networkApi, shortDuration, stockApi, type NetDevice, type StockUnit } from '@/api/stock';
import { tr } from '@/lib/lt';
import { showError, showSuccess } from '@/utils/toast';
import DeviceDialog, { STATUS_TONE } from './DeviceDialog';

export default function CustomerDevices({ customerId, customerName }: { customerId: number; customerName: string }) {
  const [units, setUnits] = useState<StockUnit[]>([]);
  const [lines, setLines] = useState<NetDevice[]>([]);
  const [open, setOpen] = useState<StockUnit | null>(null);
  const [giving, setGiving] = useState(false);
  const [codes, setCodes] = useState<string[]>([]);

  const load = useCallback(() => {
    stockApi.units({ customer: customerId }).then((u) => setUnits(u.filter((x) => x.status === 'issued' || x.status === 'sold'))).catch(() => setUnits([]));
    networkApi.devices({ customer: customerId }).then((r) => setLines(r.results)).catch(() => setLines([]));
  }, [customerId]);
  useEffect(() => { load(); }, [load]);

  const give = async (code: string) => {
    const found = await stockApi.units({ serial: code });
    if (!found.length) return tr('{{code}} is not in your stock', { code });
    try {
      await stockApi.moveUnit(found[0].id, 'issue', { customerId });
      showSuccess(tr('{{code}} given to {{name}}', { code, name: customerName }));
      setGiving(false); setCodes([]); load();
      return null;
    } catch (e) {
      const d = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
      const msg = d ? Object.values(d).flat().map(String)[0] : '';
      showError(msg ? tr(msg) : tr('Could not save'));
      return msg || tr('Could not save');
    }
  };

  return (
    <div className="rounded-lg border border-border p-3 space-y-2 text-sm">
      <div className="flex items-center justify-between">
        <p className="font-medium flex items-center gap-1.5"><Router className="w-4 h-4" />{tr('Devices')}</p>
        <button type="button" className="text-xs text-blue-600" onClick={() => setGiving((v) => !v)}>{giving ? tr('Cancel') : tr('Give a device')}</button>
      </div>
      {lines.map((d) => (
        <p key={d.id} className="flex items-center gap-1.5 text-xs">
          {d.online ? <Wifi className="w-4 h-4 text-green-600" /> : <WifiOff className="w-4 h-4 text-red-500" />}
          <b>{d.online ? tr('Online') : d.disabled ? tr('Switched off') : tr('Offline')}</b>
          <span className="text-muted-foreground">
            {[d.key, d.online ? tr('up {{t}}', { t: shortDuration(d.uptimeSeconds) }) : null, d.rxPower != null ? `${d.rxPower} dBm` : null]
              .filter(Boolean).join(' · ')}
          </span>
        </p>
      ))}
      {giving && <ScanBox codes={codes} onChange={setCodes} validate={give} placeholder={tr('Scan or type the serial number')} />}
      {units.map((u) => (
        <button key={u.id} type="button" onClick={() => setOpen(u)} className="w-full flex items-center justify-between gap-2 py-1 text-left">
          <span className="font-mono text-xs">{u.serial} <span className="text-muted-foreground">{u.itemName}</span></span>
          <span className={`px-2 py-0.5 rounded-full text-xs ${STATUS_TONE[u.status]}`}>{tr(UNIT_STATUS_LABEL[u.status])}</span>
        </button>
      ))}
      {units.length === 0 && lines.length === 0 && !giving && <p className="text-xs text-muted-foreground">{tr('No devices recorded.')}</p>}
      {open && <DeviceDialog unit={open} onClose={() => { setOpen(null); load(); }} />}
    </div>
  );
}
