import type { Role } from '../types/roles';

/**
 * Static tester credentials for the PPLS-CARE dev sign-in screen.
 *
 * There is no Entra tenant / backend auth endpoint in this environment, so the
 * frontend validates these client-side and mints a dev JWT carrying the
 * account's full claim set. The `oid` of each parent account MUST equal the
 * seeded guardian's `entra_user_id` so the billing ledger owner check passes
 * (see `services/billing-svc/routers/ledgers.py::_is_guardian_of`). Parent
 * accounts also carry `guardianRefId` (Feedback) and `studentLevel`
 * (Announcements scoping) so those screens work immediately after login.
 *
 * Source of truth for the seeded guardians/students: `infra/db/006_seed.sql`.
 */
export interface TestAccount {
  /** Login ID typed on the sign-in screen. */
  username: string;
  /** Shared demo password (every tester account uses the same one). */
  password: string;
  /** The single role this account signs in with. */
  role: Role;
  /** JWT `oid` claim — the user id the backend reads. */
  oid: string;
  /** Display name (JWT `name` claim). */
  name: string;
  /** Guardian UUID claim required by POST /v1/engagement/feedback. */
  guardianRefId?: string;
  /** Level claim required for parent announcement scoping. */
  studentLevel?: string;
}

const PASSWORD = 'PPLS2026';

export const TEST_ACCOUNTS: TestAccount[] = [
  {
    username: 'principal',
    password: PASSWORD,
    role: 'principal',
    oid: 'dev-principal',
    name: 'Principal',
  },
  {
    username: 'finance',
    password: PASSWORD,
    role: 'admin_finance',
    oid: 'dev-finance',
    name: 'Finance Officer',
  },
  {
    username: 'teacher',
    password: PASSWORD,
    role: 'teacher',
    oid: 'dev-teacher',
    name: 'Teacher',
  },
  {
    username: 'parent',
    password: PASSWORD,
    role: 'enrolled_parent',
    oid: 'dev-user',
    name: 'Maria Santos (Sofia · Kinder 1)',
    guardianRefId: '00000000-0000-4000-8000-000000000001',
    studentLevel: 'Kinder 1',
  },
  {
    username: 'parent2',
    password: PASSWORD,
    role: 'enrolled_parent',
    oid: 'entra-ramon-cruz-002',
    name: 'Ramon Cruz (Miguel · Kinder 2)',
    guardianRefId: '00000000-0000-4000-8000-000000000002',
    studentLevel: 'Kinder 2',
  },
  {
    username: 'parent3',
    password: PASSWORD,
    role: 'enrolled_parent',
    oid: 'entra-liza-reyes-003',
    name: 'Liza Reyes (Alonzo · Preschool)',
    guardianRefId: '00000000-0000-4000-8000-000000000003',
    studentLevel: 'Preschool',
  },
  {
    username: 'applicant',
    password: PASSWORD,
    role: 'prospective_parent',
    oid: 'dev-applicant',
    name: 'Prospective Parent',
  },
];

/** Case-insensitive username match; password must match exactly. */
export function findAccount(username: string, password: string): TestAccount | null {
  const u = username.trim().toLowerCase();
  const account = TEST_ACCOUNTS.find((a) => a.username.toLowerCase() === u);
  if (!account || account.password !== password) return null;
  return account;
}