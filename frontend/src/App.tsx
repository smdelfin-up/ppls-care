import { useState } from 'react';
import { Link, Navigate, Route, Routes } from 'react-router-dom';
import { mintDevToken, useAuth } from './auth/AuthContext';
import { Sidebar, visibleNavItems } from './components/Sidebar';
import { API_BASE_URL } from './config';
import InquiryForm from './pages/InquiryForm';
import Enrollment from './pages/Enrollment';
import LedgerPage from './pages/Ledger';
import LeadPipeline from './pages/LeadPipeline';
import VerifyPayments from './pages/VerifyPayments';
import CashFlow from './pages/CashFlow';
import Announcements from './pages/Announcements';
import Feedback from './pages/Feedback';
import { ROLES, type Role } from './types/roles';

/**
 * Routing (P-6.3/P-6.4/P-6.5/P-6.6/P-6.7/P-6.8):
 * - `/`    public inquiry intake (QA-01) — no auth.
 * - `/app` staff shell, auth-gated (DevSignIn when unauthenticated); the
 *          sidebar's "Leads" item renders the P-6.4 lead pipeline,
 *          "Enrollment" the P-6.5 enrollment + docs view, "My Ledger" the
 *          P-6.6 ledger + proof-of-payment view, "Verify Payments" /
 *          "Cash Flow" the P-6.7 finance views, and "Announcements" /
 *          "Feedback" the P-6.8 engagement views.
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
  const { user, setToken } = useAuth();
  const [activePath, setActivePath] = useState('/');

  if (!user) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-100 text-slate-900">
        <DevSignIn onSignIn={(role) => setToken(mintDevToken(role))} />
      </div>
    );
  }

  // Multi-role principals: the sidebar highlights the first granted role;
  // per-page gates use useRequireRole() instead.
  const role = user.roles[0] ?? 'prospective_parent';
  const items = visibleNavItems(role);
  const current = items.find((item) => item.path === activePath) ?? items[0];

  const changeRole = (next: Role) => {
    setToken(mintDevToken(next));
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
          ) : (
          <div className="rounded-lg border border-slate-200 bg-white p-6">
            <p>
              Placeholder page for <code className="font-mono">{current.path}</code> — routes
              land in later Phase 6 prompts.
            </p>
            <p className="mt-2 text-sm text-slate-500">
              Signed in as {user.userId} ({user.roles.join(', ') || 'no roles'}) · API base URL:{' '}
              {API_BASE_URL}
            </p>
          </div>
          )}
        </main>
      </div>
    </div>
  );
}

/**
 * Dev sign-in: mints a local unsigned JWT for the selected role so the real
 * AuthContext decode pipeline runs without a live Entra tenant.
 */
function DevSignIn({ onSignIn }: { onSignIn: (role: Role) => void }) {
  const [role, setRole] = useState<Role>('principal');
  return (
    <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-lg font-semibold">PPLS-CARE sign in</h1>
      <p className="mt-1 text-sm text-slate-500">
        Dev environment — pick a role to mint a local JWT. Entra sign-in lands in a later prompt.
      </p>
      <label className="mt-4 block text-sm text-slate-600">
        Role
        <select
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
          className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm"
        >
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        onClick={() => onSignIn(role)}
        className="mt-4 w-full rounded bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700"
      >
        Continue as {role}
      </button>
      <Link to="/" className="mt-3 block text-center text-sm text-slate-500 underline">
        Back to public site
      </Link>
    </div>
  );
}
