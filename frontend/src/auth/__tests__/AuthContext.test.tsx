import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { AuthProvider, TOKEN_STORAGE_KEY, useRequireRole } from '../AuthContext';

function base64UrlEncode(input: string): string {
  const bytes = new TextEncoder().encode(input);
  let bin = '';
  bytes.forEach((b) => {
    bin += String.fromCharCode(b);
  });
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** Build an unsigned JWT carrying the given `roles` claim. */
function makeJwt(roles: string[]): string {
  const header = base64UrlEncode(JSON.stringify({ alg: 'none', typ: 'JWT' }));
  const payload = base64UrlEncode(
    JSON.stringify({
      oid: 'test-user',
      roles,
      name: 'Test User',
      exp: Math.floor(Date.now() / 1000) + 3600,
    }),
  );
  return `${header}.${payload}.sig`;
}

function GateButton() {
  const allowed = useRequireRole('principal');
  if (!allowed) return null;
  return <button type="button">Principal action</button>;
}

function renderWithToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_STORAGE_KEY, token);
  else localStorage.removeItem(TOKEN_STORAGE_KEY);
  return render(
    <AuthProvider>
      <GateButton />
    </AuthProvider>,
  );
}

describe('useRequireRole', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  // RTL auto-cleanup needs vitest globals; we run without them, so clean up
  // explicitly between tests.
  afterEach(() => {
    cleanup();
  });

  it('renders the role-gated button when the JWT roles claim includes the role', () => {
    renderWithToken(makeJwt(['principal']));
    expect(screen.getByRole('button', { name: 'Principal action' })).toBeDefined();
  });

  it('hides the role-gated button when the JWT lacks the role', () => {
    renderWithToken(makeJwt(['teacher']));
    expect(screen.queryByRole('button', { name: 'Principal action' })).toBeNull();
  });

  it('hides the role-gated button when unauthenticated', () => {
    renderWithToken(null);
    expect(screen.queryByRole('button')).toBeNull();
  });
});
