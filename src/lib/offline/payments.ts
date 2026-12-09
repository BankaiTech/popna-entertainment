/**
 * Collect with no internet.
 *  - The Collect list is kept on the phone, so it opens without signal.
 *  - A payment saved offline waits here (IndexedDB) with its own client_ref, then syncs when the phone is
 *    back online. The server treats the same client_ref as the same payment, so a sync that runs twice
 *    (or a request that did reach the server before the signal dropped) never saves it twice.
 *  - Each waiting payment belongs to the person who collected it: it only syncs under their login.
 */
import axios from 'axios';
import { paymentsApi, type PaymentReceipt } from '@/api/collections';
import type { GeoPoint } from '@/lib/geo';
import type { Customer } from '@/models/types';

export interface QueuedPayment {
  clientRef: string;
  owner: string; // username of the collector
  customerId: number;
  customerName: string;
  customerMobile?: string;
  customerStb?: string;
  planName?: string;
  customerLang?: string;
  amount: number;
  method: 'cash' | 'upi';
  discount: number;
  note: string;
  gps: GeoPoint | null;
  offlineCollectedAt: string;
  state: 'waiting' | 'failed';
  error?: string;
}

const DB = 'lcodesk-offline';
const VERSION = 1;

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') { reject(new Error('no indexedDB')); return; }
    const req = indexedDB.open(DB, VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('queue')) db.createObjectStore('queue', { keyPath: 'clientRef' });
      if (!db.objectStoreNames.contains('cache')) db.createObjectStore('cache');
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function run<T>(store: 'queue' | 'cache', mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDb();
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction(store, mode);
    const req = fn(tx.objectStore(store));
    tx.oncomplete = () => { resolve(req.result); db.close(); };
    tx.onerror = () => { reject(tx.error); db.close(); };
    tx.onabort = () => { reject(tx.error); db.close(); };
  });
}

/* ---------- change notifications (banner, Collect list) ---------- */

const EVENT = 'lcodesk:offline-queue';
const changed = () => window.dispatchEvent(new Event(EVENT));
export const onQueueChange = (cb: () => void) => {
  window.addEventListener(EVENT, cb);
  return () => window.removeEventListener(EVENT, cb);
};

/* ---------- queue ---------- */

export async function queuedPayments(): Promise<QueuedPayment[]> {
  try {
    const all = await run('queue', 'readonly', (s) => s.getAll() as IDBRequest<QueuedPayment[]>);
    return all.sort((a, b) => a.offlineCollectedAt.localeCompare(b.offlineCollectedAt));
  } catch {
    return [];
  }
}

export async function queuePayment(p: Omit<QueuedPayment, 'state'>) {
  await run('queue', 'readwrite', (s) => s.put({ ...p, state: 'waiting' }));
  changed();
}

export async function removeQueued(clientRef: string) {
  await run('queue', 'readwrite', (s) => s.delete(clientRef));
  changed();
}

/** No answer from the server at all (no signal, timeout): safe to keep and retry with the same client_ref. */
export const isNetworkError = (e: unknown) =>
  axios.isAxiosError(e) && !e.response && e.code !== 'ERR_CANCELED';

let syncing: Promise<SyncResult> | null = null;
export interface SyncResult { saved: PaymentReceipt[]; failed: number; waiting: number }

/** Send waiting payments that belong to `owner`. Stops at the first network error (still offline). */
export function syncQueue(owner: string | null): Promise<SyncResult> {
  if (syncing) return syncing;
  syncing = (async () => {
    const result: SyncResult = { saved: [], failed: 0, waiting: 0 };
    if (!owner) return result;
    for (const item of await queuedPayments()) {
      if (item.owner !== owner || item.state !== 'waiting') continue;
      try {
        const r = await paymentsApi.collect({
          customerId: item.customerId, amount: item.amount, method: item.method, discount: item.discount,
          note: item.note, gps: item.gps, clientRef: item.clientRef, offlineCollectedAt: item.offlineCollectedAt,
        });
        await removeQueued(item.clientRef);
        result.saved.push(r);
      } catch (e) {
        if (isNetworkError(e)) break; // still offline: try again later
        if (axios.isAxiosError(e) && e.response?.status === 401) break; // logged out: sync after login
        // The server said no (e.g. already paid at the office): keep it, with the reason, for a person to sort out.
        await run('queue', 'readwrite', (s) => s.put({ ...item, state: 'failed', error: (e as Error).message }));
        result.failed += 1;
        changed();
      }
    }
    result.waiting = (await queuedPayments()).filter((q) => q.owner === owner && q.state === 'waiting').length;
    return result;
  })().finally(() => { syncing = null; });
  return syncing;
}

/** Retry a failed one (after the office fixed the bill), or remove it once the money is sorted out. */
export async function retryQueued(clientRef: string) {
  const item = (await queuedPayments()).find((q) => q.clientRef === clientRef);
  if (!item) return;
  await run('queue', 'readwrite', (s) => s.put({ ...item, state: 'waiting', error: undefined }));
  changed();
}

/* ---------- customer list cache (Collect page) ---------- */

interface CachedList { owner: string; savedAt: string; customers: Customer[] }

export async function cacheCustomers(owner: string, customers: Customer[]) {
  try {
    await run('cache', 'readwrite', (s) => s.put({ owner, savedAt: new Date().toISOString(), customers }, 'customers'));
  } catch { /* storage full / blocked: the list just won't work offline */ }
}

export async function cachedCustomers(owner: string): Promise<CachedList | null> {
  try {
    const v = await run('cache', 'readonly', (s) => s.get('customers') as IDBRequest<CachedList | undefined>);
    return v && v.owner === owner ? v : null;
  } catch {
    return null;
  }
}

/** Show an offline payment on the cached list straight away (so nobody collects it twice). */
export async function applyToCache(owner: string, customerId: number, paid: number) {
  const list = await cachedCustomers(owner);
  if (!list) return;
  const customers = list.customers.map((c) => {
    if (c.id !== customerId) return c;
    const left = Math.max((c.balanceAmount ?? 0) - paid, 0);
    return { ...c, balanceAmount: left, paymentStatus: left <= 0 ? 'paid' : c.paymentStatus } as Customer;
  });
  await cacheCustomers(owner, customers);
}

/** Clear everything on this phone for another login (waiting payments stay: they belong to their collector). */
export async function clearCustomerCache() {
  try { await run('cache', 'readwrite', (s) => s.delete('customers')); } catch { /* ignore */ }
}
