import { describe, expect, it } from 'vitest';
import { decodeJwt, mintAccountToken, mintDevToken, remintWithRole } from '../AuthContext';
import { findAccount, TEST_ACCOUNTS } from '../testAccounts';

describe('findAccount', () => {
  it('resolves every role to an account with the shared password', () => {
    const expected: Record<string, string> = {
      principal: 'principal',
      finance: 'admin_finance',
      teacher: 'teacher',
      parent: 'enrolled_parent',
      applicant: 'prospective_parent',
    };
    for (const [username, role] of Object.entries(expected)) {
      const account = findAccount(username, 'PPLS2026');
      expect(account?.role).toBe(role);
    }
  });

  it('rejects a wrong password', () => {
    expect(findAccount('principal', 'wrong')).toBeNull();
  });

  it('rejects an unknown username', () => {
    expect(findAccount('nobody', 'PPLS2026')).toBeNull();
  });

  it('matches the username case-insensitively', () => {
    expect(findAccount('  Principal ', 'PPLS2026')?.role).toBe('principal');
  });

  it('covers all five roles across the account table', () => {
    const roles = new Set(TEST_ACCOUNTS.map((a) => a.role));
    expect(roles).toEqual(
      new Set(['principal', 'admin_finance', 'teacher', 'enrolled_parent', 'prospective_parent']),
    );
  });
});

describe('mintAccountToken', () => {
  it('carries oid, role, aud and exp for a staff account', () => {
    const account = findAccount('principal', 'PPLS2026');
    const claims = decodeJwt(mintAccountToken(account!));
    expect(claims?.oid).toBe('dev-principal');
    expect(claims?.roles).toEqual(['principal']);
    expect(claims?.aud).toBe('ppls-care');
    expect(typeof claims?.exp).toBe('number');
  });

  it('adds guardian_ref_id + student_level claims for a parent account', () => {
    const account = findAccount('parent', 'PPLS2026');
    const claims = decodeJwt(mintAccountToken(account!));
    expect(claims?.oid).toBe('dev-user');
    expect(claims?.guardian_ref_id).toBe('00000000-0000-4000-8000-000000000001');
    expect(claims?.student_level).toBe('Kinder 1');
  });

  it('omits parent claims for staff accounts', () => {
    const account = findAccount('teacher', 'PPLS2026');
    const claims = decodeJwt(mintAccountToken(account!));
    expect(claims?.guardian_ref_id).toBeUndefined();
    expect(claims?.student_level).toBeUndefined();
  });
});

describe('remintWithRole', () => {
  it('swaps the role while preserving oid and parent claims', () => {
    const account = findAccount('parent', 'PPLS2026');
    const token = mintAccountToken(account!);
    const claims = decodeJwt(remintWithRole(token, 'admin_finance'));
    expect(claims?.roles).toEqual(['admin_finance']);
    expect(claims?.oid).toBe('dev-user');
    expect(claims?.guardian_ref_id).toBe('00000000-0000-4000-8000-000000000001');
    expect(claims?.student_level).toBe('Kinder 1');
  });
});
describe('dev token signature segment', () => {
  // Regression: PyJWT >= 2.15 (as deployed) rejects a malformed signature
  // segment even with verify_signature=False — "Invalid crypto padding" ->
  // 401 -> AuthContext clears the session right after sign-in. The segment
  // must be well-formed base64url of the HS256 digest size: 32 bytes = 43
  // characters.
  it('emits a well-formed 32-byte base64url signature segment', () => {
    const account = findAccount('principal', 'PPLS2026');
    const tokens = [
      mintDevToken('principal'),
      mintAccountToken(account!),
      remintWithRole(mintAccountToken(account!), 'teacher'),
    ];
    for (const token of tokens) {
      const sig = token.split('.')[2];
      expect(sig).toMatch(/^[A-Za-z0-9_-]{43}$/);
      const padded = sig.replace(/-/g, '+').replace(/_/g, '/').padEnd(44, '=');
      expect(atob(padded)).toHaveLength(32);
    }
  });
});