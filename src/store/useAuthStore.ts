// Client folder removed - SaaS multi-tenant architecture used
import { authGet, authSet, authRemove, isSupportTab, endSupportView } from '@/lib/authStorage';
import { dropPushOnLogout } from '@/lib/pushLogout';
import { setLanguage } from '@/i18n';
import { create } from 'zustand';
import { authApi } from '@/api/auth';
import { customerPortalApi } from '@/api/customerPortal';
import { usersApi } from '@/api/users';
import { superadminUsersApi } from '@/api/superadminUsers';
import { env } from '@/lib/env';
import type { ModuleKey, SAPermissionKey, SuperAdminRole } from '@/models/types';
import { ALL_SA_PERMISSIONS } from '@/models/types';

export type UserRole = 'superadmin' | 'admin' | 'employee' | 'customer';

/** HTTP status of the last failed staff login (429 = too many tries / login locked). */
let loginFailStatus = 0;
export const lastLoginFailStatus = () => loginFailStatus;

interface AuthState {
  isAuthenticated: boolean;
  role: UserRole | null;
  username: string | null;
  token: string | null;
  refreshToken: string | null;
  customerId: number | null;
  customerMobile: string | null;
  organizationId: string | null;
  allowedModules: ModuleKey[] | null;
  superAdminRole: SuperAdminRole | null;
  saPermissions: SAPermissionKey[] | null;
  login: (username: string, password: string) => Promise<boolean>;
  /** Customer app: mobile + box / STB number. */
  customerLogin: (mobile: string, boxNumber: string) => Promise<{ success: boolean; message?: string }>;
  logout: () => void;
  initialize: () => void;
  /** App owner's "View as operator" tab: log in with the read-only support token. */
  enterSupportView: (access: string) => Promise<boolean>;
  /** Shown as a banner; null in normal logins. */
  supportView: { by: string; expiresAt: number } | null;
  hasSAPermission: (key: SAPermissionKey) => boolean;
}

const loadAuthFromStorage = () => {
  try {
    const customerAuth = localStorage.getItem('customer_auth');
    const customerId = localStorage.getItem('customer_id');
    const customerMobile = localStorage.getItem('customer_mobile');

    // Old demo-only customer session keys (before the real customer app). Mock mode only.
    if (env.USE_MOCK_API && customerAuth === 'true' && customerId && customerMobile && !authGet('auth-storage')) {
      return {
        isAuthenticated: true,
        role: 'customer' as UserRole,
        username: customerMobile,
        token: null,
        refreshToken: null,
        customerId: parseInt(customerId, 10),
        customerMobile,
        organizationId: null,
        allowedModules: null,
        superAdminRole: null,
        saPermissions: null,
      };
    }

    const stored = authGet('auth-storage');
    if (stored) {
      const parsed = JSON.parse(stored);
      if (parsed.role === 'customer' && parsed.customerId && !parsed.customerMobile) {
        const mobile = localStorage.getItem('customer_mobile');
        if (mobile) {
          parsed.customerMobile = mobile;
        }
      }
      return parsed;
    }
  } catch {
    // Ignore errors
  }
  return {
    isAuthenticated: false, role: null, username: null, token: null, refreshToken: null,
    customerId: null, customerMobile: null, organizationId: null, allowedModules: null,
    superAdminRole: null, saPermissions: null,
  };
};

const saveAuthToStorage = (state: {
  isAuthenticated: boolean; role: UserRole | null; username: string | null;
  token?: string | null; refreshToken?: string | null;
  customerId: number | null; customerMobile: string | null;
  organizationId?: string | null; allowedModules?: ModuleKey[] | null;
  superAdminRole?: SuperAdminRole | null; saPermissions?: SAPermissionKey[] | null;
}) => {
  try {
    if (state.role === 'customer') {
      localStorage.setItem('customer_auth', state.isAuthenticated.toString());
      if (state.customerId) {
        localStorage.setItem('customer_id', state.customerId.toString());
      }
      if (state.customerMobile) {
        localStorage.setItem('customer_mobile', state.customerMobile);
      }
      authSet('auth-storage', JSON.stringify(state));
    } else {
      authSet('auth-storage', JSON.stringify(state));
      localStorage.removeItem('customer_auth');
      localStorage.removeItem('customer_id');
      localStorage.removeItem('customer_mobile');
    }
  } catch {
    // Ignore errors
  }
};

export const useAuthStore = create<AuthState>((set, get) => ({
  ...loadAuthFromStorage(),
  organizationId: loadAuthFromStorage().organizationId || null,
  allowedModules: loadAuthFromStorage().allowedModules || null,
  superAdminRole: loadAuthFromStorage().superAdminRole || null,
  saPermissions: loadAuthFromStorage().saPermissions || null,

  hasSAPermission: (key: SAPermissionKey) => {
    const { role, superAdminRole, saPermissions } = get();
    if (role !== 'superadmin') return false;
    if (superAdminRole === 'super_admin' || superAdminRole === null) return true;
    return saPermissions?.includes(key) ?? false;
  },

  login: async (username: string, password: string) => {
    if (!env.USE_MOCK_API) {
      try {
        const tokens = await authApi.login({ username, password });
        authSet('auth-storage', JSON.stringify({ token: tokens.access }));

        const me = await authApi.me();
        // Open the app in this person's language (set by the owner / app owner, or picked by them).
        if (me.language) setLanguage(me.language);
        const role: UserRole = me.role === 'superadmin' || me.role === 'super_admin'
          ? 'superadmin'
          : me.role === 'admin' ? 'admin' : 'employee';

        const newState = {
          isAuthenticated: true,
          role,
          username: me.username,
          token: tokens.access,
          refreshToken: tokens.refresh,
          customerId: null,
          customerMobile: null,
          organizationId: me.organizationId ?? null,
          allowedModules: me.allowedModules ?? null,
          superAdminRole: me.superAdminRole ?? (role === 'superadmin' ? 'super_admin' : null),
          saPermissions: me.saPermissions ?? (role === 'superadmin' ? [...ALL_SA_PERMISSIONS] : null),
        };
        set(newState);
        saveAuthToStorage(newState);
        if (newState.organizationId) {
          authSet('current_org_id', newState.organizationId);
        }
        loginFailStatus = 0;
        return true;
      } catch (err) {
        loginFailStatus = (err as { response?: { status?: number } })?.response?.status ?? 0;
        return false;
      }
    }

    let role: UserRole = 'employee';
    let organizationId: string | null = null;
    let allowedModules: ModuleKey[] | null = null;
    let superAdminRole: SuperAdminRole | null = null;
    let saPermissions: SAPermissionKey[] | null = null;

    const saUsers = await superadminUsersApi.getAll();
    const matchedSA = saUsers.find(
      (u) => u.username.toLowerCase() === username.toLowerCase() && u.password === password && u.status === 'active'
    );

    if (matchedSA) {
      role = 'superadmin';
      superAdminRole = matchedSA.role;
      saPermissions = matchedSA.role === 'super_admin'
        ? [...ALL_SA_PERMISSIONS]
        : (matchedSA.allowedPermissions || []);
    } else {
      const allUsers = await usersApi.getAll();
      const matchedUser = allUsers.find(
        (u) => u.username.toLowerCase() === username.toLowerCase() && u.password === password && u.status === 'active'
      );
      if (!matchedUser) return false;
      role = matchedUser.role;
      organizationId = matchedUser.organizationId;
      allowedModules = matchedUser.allowedModules || null;
    }

    const newState = {
      isAuthenticated: true,
      role,
      username,
      token: null,
      refreshToken: null,
      customerId: null,
      customerMobile: null,
      organizationId,
      allowedModules,
      superAdminRole,
      saPermissions,
    };
    set(newState);
    saveAuthToStorage(newState);
    return true;
  },

  customerLogin: async (mobile: string, boxNumber: string) => {
    try {
      // Drop any old staff session first so its token is never sent with the customer one.
      authRemove('auth-storage');
      authRemove('current_org_id');
      const res = await customerPortalApi.login(mobile, boxNumber);
      const lang = res.customer.operator.appLanguage;
      if (lang && !localStorage.getItem('language')) setLanguage(lang); // keep a language they picked
      const newState = {
        isAuthenticated: true,
        role: 'customer' as UserRole,
        username: res.customer.name,
        token: res.access,
        refreshToken: res.refresh,
        customerId: res.customer.id,
        customerMobile: res.customer.mobile,
        organizationId: null,
        allowedModules: null,
        superAdminRole: null,
        saPermissions: null,
      };
      set(newState);
      saveAuthToStorage(newState);
      return { success: true };
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      return { success: false, message: status === 429 ? 'too_many' : (err as Error)?.message };
    }
  },

  supportView: (loadAuthFromStorage() as { supportView?: AuthState['supportView'] }).supportView ?? null,

  enterSupportView: async (access: string) => {
    try {
      authSet('auth-storage', JSON.stringify({ token: access }));
      const me = await authApi.me();
      if (!me.supportView) return false;
      if (me.language) setLanguage(me.language);
      const newState = {
        isAuthenticated: true,
        role: (me.role === 'admin' ? 'admin' : 'employee') as UserRole,
        username: me.username,
        token: access,
        refreshToken: null,
        customerId: null,
        customerMobile: null,
        organizationId: me.organizationId ?? null,
        allowedModules: me.allowedModules ?? null,
        superAdminRole: null,
        saPermissions: null,
        supportView: me.supportView,
      };
      set(newState);
      saveAuthToStorage(newState);
      if (newState.organizationId) authSet('current_org_id', newState.organizationId);
      return true;
    } catch {
      return false;
    }
  },

  logout: () => {
    if (isSupportTab()) { endSupportView(); return; }  // never touch the app owner's own login or push
    dropPushOnLogout(); // this phone stops getting this user's notifications
    if (get().role === 'customer') {
      customerPortalApi.logout(get().refreshToken).catch(() => {});
    } else if (!env.USE_MOCK_API) {
      authApi.logout(get().refreshToken).catch(() => {});
      authRemove('current_org_id');
    }
    const newState = {
      isAuthenticated: false,
      role: null,
      username: null,
      token: null,
      refreshToken: null,
      customerId: null,
      customerMobile: null,
      organizationId: null,
      allowedModules: null,
      superAdminRole: null,
      saPermissions: null,
    };
    set(newState);
    saveAuthToStorage(newState);
    authRemove('auth-storage');
    localStorage.removeItem('customer_auth');
    localStorage.removeItem('customer_id');
    localStorage.removeItem('customer_mobile');
    authRemove('current_org_id');
  },

  initialize: () => {
    const stored = loadAuthFromStorage();
    set(stored);
  },
}));
