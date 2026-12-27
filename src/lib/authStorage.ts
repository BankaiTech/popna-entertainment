/**
 * Where the staff login is kept.
 * Normal tabs: localStorage (shared by all tabs, survives a restart).
 * "View as operator" tab (opened by the app owner from Superadmin): sessionStorage, so that tab has its own
 * read-only login and the app owner's Superadmin login in the other tabs is never replaced.
 */
const SUPPORT_FLAG = 'lcodesk-support-view';
export const SUPPORT_PATH = '/support-view';

/** Must run before the auth store reads the login, so it happens when this module loads. */
(function markSupportTab() {
  try {
    if (window.location.pathname.replace(/\/+$/, '') === SUPPORT_PATH && window.location.hash.startsWith('#t=')) {
      sessionStorage.setItem(SUPPORT_FLAG, '1');
      sessionStorage.removeItem('auth-storage');
    }
  } catch {
    // storage blocked: the page shows an error
  }
})();

export function isSupportTab(): boolean {
  try {
    return sessionStorage.getItem(SUPPORT_FLAG) === '1';
  } catch {
    return false;
  }
}

const box = (): Storage => (isSupportTab() ? sessionStorage : localStorage);

export function authGet(key: string): string | null {
  try { return box().getItem(key); } catch { return null; }
}
export function authSet(key: string, value: string): void {
  try { box().setItem(key, value); } catch { /* ignore */ }
}
export function authRemove(key: string): void {
  try { box().removeItem(key); } catch { /* ignore */ }
}

/** Close the support view in this tab (time up, or "Exit"). The app owner's other tabs stay logged in. */
export function endSupportView(): void {
  try {
    sessionStorage.removeItem('auth-storage');
    sessionStorage.removeItem('current_org_id');
    sessionStorage.removeItem(SUPPORT_FLAG);
  } catch { /* ignore */ }
  window.location.replace(`${SUPPORT_PATH}/?ended=1`);
}
