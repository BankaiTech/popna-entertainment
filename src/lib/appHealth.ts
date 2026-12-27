/**
 * App health: the app notes its own slow (> 5 s) and failed API calls and sends them to the server later,
 * so the platform admin can see where and when requests time out (page, network type, device, version).
 * Privacy: only the address (server strips the query and numbers again), a fixed error label
 * ("timeout", "network", "HTTP 502"), timings and connection quality. Never request or response bodies.
 */
import { authGet } from '@/lib/authStorage';
import { env } from './env';

const KEY = 'lcodesk_issue_queue';
const MAX_QUEUE = 100;
export const SLOW_MS = 5_000;

export interface Issue {
  kind: 'failed' | 'slow';
  at: string;
  method: string;
  path: string;
  page: string;
  status: number | null;
  error: string;
  ms: number;
  net: string;
  rtt: number | null;
  down: number | null;
  online: boolean;
  bg: boolean;
  v: string;
}

type Conn = { effectiveType?: string; type?: string; rtt?: number; downlink?: number };
const conn = (): Conn => ((navigator as Navigator & { connection?: Conn }).connection ?? {});

// The app went to the background (screen off, other app): phones pause network calls then.
let lastHiddenAt = 0;
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') lastHiddenAt = Date.now();
  });
}

const read = (): Issue[] => {
  try { return JSON.parse(localStorage.getItem(KEY) || '[]') as Issue[]; } catch { return []; }
};
const write = (items: Issue[]) => {
  try { localStorage.setItem(KEY, JSON.stringify(items.slice(-MAX_QUEUE))); } catch { /* storage full / private mode */ }
};

// The same problem repeating (e.g. a retry every minute while offline) is noted once a minute.
const lastSeen = new Map<string, number>();

export function noteApiCall(p: { method?: string; url?: string; startedAt: number; status?: number; failure?: string }) {
  if (env.USE_MOCK_API || !p.startedAt) return;
  const ms = Date.now() - p.startedAt;
  const failed = !!p.failure;
  if (!failed && ms < SLOW_MS) return;
  const path = (p.url ?? '').split('?')[0];
  if (path.includes('client-issues')) return;
  const kind: Issue['kind'] = failed ? 'failed' : 'slow';
  const sig = `${kind}|${path}|${p.failure ?? ''}`;
  const now = Date.now();
  if (now - (lastSeen.get(sig) ?? 0) < 60_000) return;
  lastSeen.set(sig, now);
  const c = conn();
  const item: Issue = {
    kind,
    at: new Date().toISOString(),
    method: (p.method ?? 'get').toUpperCase(),
    path,
    page: window.location.pathname,
    status: p.status ?? null,
    error: p.failure ?? '',
    ms,
    net: c.type === 'wifi' ? 'wifi' : (c.effectiveType ?? 'unknown'),
    rtt: typeof c.rtt === 'number' ? c.rtt : null,
    down: typeof c.downlink === 'number' ? c.downlink : null,
    online: navigator.onLine,
    bg: document.visibilityState === 'hidden' || lastHiddenAt >= p.startedAt,
    v: typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : '',
  };
  write([...read(), item]);
  scheduleFlush(3_000);
}

/** Fixed label for a failed call. Never the server's text. */
export function failureLabel(e: { code?: string; message?: string; response?: { status?: number } }): string | undefined {
  const status = e.response?.status;
  if (e.code === 'ERR_CANCELED' || e.code === 'ERR_CUSTOMER_SCOPE') return undefined;
  if (e.code === 'ECONNABORTED' || e.code === 'ETIMEDOUT' || /timeout/i.test(e.message ?? '')) return 'timeout';
  if (!e.response) return 'network';
  if (status && (status >= 500 || status === 429 || status === 408)) return `HTTP ${status}`;
  return undefined; // 4xx = a normal answer (wrong input, no permission), not an app health problem
}

function token(): string | undefined {
  try {
    const a = JSON.parse(authGet('auth-storage') || 'null') as { state?: { token?: string }; token?: string } | null;
    return a?.state?.token ?? a?.token;
  } catch { return undefined; }
}

let timer: number | undefined;
let sending = false;
function scheduleFlush(ms: number) {
  if (timer) window.clearTimeout(timer);
  timer = window.setTimeout(() => { timer = undefined; void flush(); }, ms);
}

export async function flush() {
  if (sending || !navigator.onLine) return;
  const items = read();
  if (!items.length) return;
  const batch = items.slice(0, 50);
  sending = true;
  try {
    const t = token();
    const r = await fetch(`${env.API_BASE_URL}/client-issues`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: `Bearer ${t}` } : {}) },
      body: JSON.stringify({ issues: batch }),
      keepalive: true,
    });
    if (r.status === 201 || r.status === 400) {
      write(read().slice(batch.length)); // sent (or not usable): drop them
      if (read().length) scheduleFlush(2_000);
    }
  } catch { /* still offline: try later */ } finally {
    sending = false;
  }
}

/** Start sending: when back online, when the app comes back to the screen, and every minute. */
export function startAppHealth() {
  if (env.USE_MOCK_API) return;
  window.addEventListener('online', () => scheduleFlush(1_000));
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') scheduleFlush(1_000); });
  window.setInterval(() => { if (read().length) void flush(); }, 60_000);
  scheduleFlush(5_000);
}
