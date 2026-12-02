import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { onAuthEvent, setAuthToken } from './tokenStore';
import { ROLES, type Role } from '../types/roles';

/**
 * Auth context (P-6.2).
 *
 * Holds the Entra External ID JWT and the principal decoded from it,
 * mirroring `shared/ppls_core/dependencies.py::get_current_user`:
 *   - user id <- `oid` claim (fallback `sub`)
 *   - roles   <- `roles` claim (string array, values from `rbac.py::Role`)
 *
 * Signature verification happens upstream (API gateway / Entra); the client
 * only decodes. In dev, `mintDevToken` issues a local unsigned JWT so the
 * full decode -> role-gate pipeline runs without a live Entra tenant.
 */

export const TOKEN_STORAGE_KEY = 'ppls.auth.token';

export interface JwtClaims {
  [claim: string]: unknown;
}

export interface AuthUser {
  userId: string;
  roles: Role[];
  name?: string;
  exp?: number;
}

function base64UrlEncode(input: string): string {
  const bytes = new TextEncoder().encode(input);
  let bin = '';
  bytes.forEach((b) => {
    bin += String.fromCharCode(b);
  });
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function base64UrlDecode(input: string): string {
  const base64 = input.replace(/-/g, '+').replace(/_/g, '/');
  const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
  const bin = atob(padded);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

/** Decode the payload of a (possibly unsigned) JWT. Returns null when malformed. */
export function decodeJwt(token: string): JwtClaims | null {
  const parts = token.split('.');
  if (parts.length !== 3 || !parts[1]) return null;
  try {
    return JSON.parse(base64UrlDecode(parts[1])) as JwtClaims;
  } catch {
    return null;
  }
}

/** Extract the principal from a JWT, mirroring the backend `get_current_user`. */
export function userFromToken(token: string | null): AuthUser | null {
  if (!token) return null;
  const claims = decodeJwt(token);
  if (!claims) return null;
  const userId = claims.oid ?? claims.sub;
  if (typeof userId !== 'string' || !userId) return null;
  const known = new Set<string>(ROLES);
  const roles = Array.isArray(claims.roles)
    ? claims.roles.filter((r): r is Role => typeof r === 'string' && known.has(r))
    : [];
  const name = typeof claims.name === 'string' ? claims.name : undefined;
  const exp = typeof claims.exp === 'number' ? claims.exp : undefined;
  return { userId, roles, name, exp };
}

/** Mint an unsigned dev JWT carrying a single role (dev sign-in only). */
export function mintDevToken(role: Role, userId = 'dev-user'): string {
  const header = base64UrlEncode(JSON.stringify({ alg: 'none', typ: 'JWT' }));
  const payload = base64UrlEncode(
    JSON.stringify({
      oid: userId,
      roles: [role],
      name: `Dev ${role}`,
      aud: 'ppls-care-dev',
      exp: Math.floor(Date.now() / 1000) + 3600,
    }),
  );
  return `${header}.${payload}.dev`;
}

interface AuthContextValue {
  token: string | null;
  user: AuthUser | null;
  isAuthenticated: boolean;
  /** True when the current user holds any of the given roles. */
  hasRole: (roles: Role | Role[]) => boolean;
  /** Store (or clear) the JWT. Persisted to localStorage for the dev flow. */
  setToken: (token: string | null) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readInitialToken(): string | null {
  const devToken = import.meta.env.VITE_DEV_AUTH_TOKEN;
  if (typeof devToken === 'string' && devToken) return devToken;
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(readInitialToken);

  // 401 handling: the API client emits `unauthorized` -> clear the session.
  useEffect(() => {
    return onAuthEvent((event) => {
      if (event === 'unauthorized') {
        setTokenState(null);
        setAuthToken(null);
        try {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
        } catch {
          /* storage unavailable */
        }
      }
    });
  }, []);

  const setToken = useCallback((next: string | null) => {
    setTokenState(next);
    setAuthToken(next);
    try {
      if (next) localStorage.setItem(TOKEN_STORAGE_KEY, next);
      else localStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const user = useMemo(() => userFromToken(token), [token]);

  const hasRole = useCallback(
    (roles: Role | Role[]) => {
      if (!user) return false;
      const list = Array.isArray(roles) ? roles : [roles];
      return list.some((r) => user.roles.includes(r));
    },
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ token, user, isAuthenticated: user !== null, hasRole, setToken }),
    [token, user, hasRole, setToken],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within <AuthProvider>');
  return ctx;
}

/** Role gate: true when the authenticated user holds any of `roles`. */
export function useRequireRole(...roles: Role[]): boolean {
  const { hasRole } = useAuth();
  return hasRole(roles);
}
