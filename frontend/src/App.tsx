import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate, Route, Routes } from 'react-router-dom';
import { mintAccountToken, remintWithRole, useAuth } from './auth/AuthContext';
import { findAccount, TEST_ACCOUNTS } from './auth/testAccounts';
import { Sidebar, visibleNavItems } from './components/Sidebar';
import Dashboard from './pages/Dashboard';
import InquiryForm from './pages/InquiryForm';
import Enrollment from './pages/Enrollment';
import LedgerPage from './pages/Ledger';
import LeadPipeline from './pages/LeadPipeline';
import VerifyPayments from './pages/VerifyPayments';
import CashFlow from './pages/CashFlow';
import Announcements from './pages/Announcements';
import Feedback from './pages/Feedback';
import StudentBios from './pages/StudentBios';
import Guardians from './pages/Guardians';
import { ROLES, type Role } from './types/roles';

/**
 * Routing (P-6.3/P-6.4/P-6.5/P-6.6/P-6.7/P-6.8):
 * - `/`    public inquiry intake (QA-01) — no auth.
 * - `/app` staff shell, auth-gated (credential Login when unauthenticated); the
 *          sidebar's "Dashboard" item renders the role-aware Dashboard
 *          (`pages/Dashboard.tsx`), "Leads" the P-6.4 lead pipeline,
 *          "Enrollment" the P-6.5 enrollment + docs view, "My Ledger" the
 *          P-6.6 ledger + proof-of-payment view, "Verify Payments" /
 *          "Cash Flow" the P-6.7 finance views, "Announcements" /
 *          "Feedback" the P-6.8 engagement views, and "Inquiry" (prospective
 *          parents) the public inquiry intake form.
 */
export default function App() {
  return (
    <Routes>
      <Route path="/" element={<InquiryForm />} />
      <Route path="/app" element={<StaffApp />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function StaffApp() {
  const { user, token, setToken } = useAuth();
  const [activePath, setActivePath] = useState('/');

  if (!user) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-100 text-slate-900">
        <Login onSignIn={(account) => setToken(mintAccountToken(account))} />
      </div>
    );
  }

  // Multi-role principals: the sidebar highlights the first granted role;
  // per-page gates use useRequireRole() instead.
  const role = user.roles[0] ?? 'prospective_parent';
  const items = visibleNavItems(role);
  const current = items.find((item) => item.path === activePath) ?? items[0];

  const changeRole = (next: Role) => {
    setToken(remintWithRole(token, next));
    setActivePath('/');
  };

  return (
    <div className="flex h-screen bg-slate-100 text-slate-900">
      <Sidebar role={role} activePath={current.path} onNavigate={setActivePath} />
      <div className="flex flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
          <h1 className="text-lg font-semibold">{current.label}</h1>
          <div className="flex items-center gap-4">
            <Link to="/" className="text-sm text-slate-500 underline">
              Public inquiry form
            </Link>
            <label className="flex items-center gap-2 text-sm text-slate-600">
            Role (dev preview)
            <select
              value={role}
              onChange={(e) => changeRole(e.target.value as Role)}
              className="rounded border border-slate-300 bg-white px-2 py-1 text-sm"
            >
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            </label>
          </div>
        </header>
        <main className="flex-1 overflow-auto p-6">
          {current.path === '/leads' ? (
            <LeadPipeline />
          ) : current.path === '/enrollment' ? (
            <Enrollment />
          ) : current.path === '/students' ? (
            <StudentBios />
          ) : current.path === '/guardians' ? (
            <Guardians />
          ) : current.path === '/billing/ledger' ? (
            <LedgerPage />
          ) : current.path === '/billing/verify' ? (
            <VerifyPayments />
          ) : current.path === '/billing/cashflow' ? (
            <CashFlow />
          ) : current.path === '/announcements' ? (
            <Announcements />
          ) : current.path === '/feedback' ? (
            <Feedback />
          ) : current.path === '/inquiry' ? (
            <InquiryForm />
          ) : (
            <Dashboard onNavigate={setActivePath} />
          )}
        </main>
      </div>
    </div>
  );
}

/**
 * Credential sign-in for human testers.
 *
 * Validates the entered ID/password against the static `TEST_ACCOUNTS` table
 * (no Entra tenant / backend auth endpoint exists in this environment), then
 * hands the matched account back so the caller mints a dev JWT carrying that
 * account's full claim set. A collapsible panel lists every account + password
 * so testers can sign in without external docs.
 */
function Login({ onSignIn }: { onSignIn: (account: (typeof TEST_ACCOUNTS)[number]) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [showCredentials, setShowCredentials] = useState(false);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const account = findAccount(username, password);
    if (!account) {
      setError('Invalid ID or password. Open “Demo credentials” below for the list.');
      return;
    }
    setError(null);
    onSignIn(account);
  }

  return (
    <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-lg font-semibold">PPLS-CARE sign in</h1>
      <p className="mt-1 text-sm text-slate-500">
        Enter a tester ID and password. See “Demo credentials” for the full list.
      </p>
      <form onSubmit={handleSubmit} className="mt-4">
        <label className="block text-sm text-slate-600">
          ID
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            placeholder="e.g. principal"
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
          />
        </label>
        <label className="mt-3 block text-sm text-slate-600">
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            placeholder="••••••••"
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
          />
        </label>
        {error && (
          <p className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
        <button
          type="submit"
          className="mt-4 w-full rounded bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700"
        >
          Sign in
        </button>
      </form>

      <button
        type="button"
        onClick={() => setShowCredentials((v) => !v)}
        className="mt-3 text-sm text-slate-500 underline"
      >
        {showCredentials ? 'Hide demo credentials' : 'Demo credentials'}
      </button>
      {showCredentials && (
        <div className="mt-2 max-h-56 overflow-auto rounded border border-slate-200 bg-slate-50 p-3 text-xs">
          <p className="text-slate-500">
            Password for every account: <span className="font-mono font-semibold">PPLS2026</span>
          </p>
          <table className="mt-2 w-full text-left">
            <thead>
              <tr className="text-slate-500">
                <th className="py-1 pr-2 font-medium">ID</th>
                <th className="py-1 font-medium">Role</th>
              </tr>
            </thead>
            <tbody>
              {TEST_ACCOUNTS.map((a) => (
                <tr key={a.username} className="border-t border-slate-200">
                  <td className="py-1 pr-2 font-mono">{a.username}</td>
                  <td className="py-1">{a.role}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Link to="/" className="mt-3 block text-center text-sm text-slate-500 underline">
        Back to public site
      </Link>
    </div>
  );
}
