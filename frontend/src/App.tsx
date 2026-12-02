import { useState } from 'react';
import { Sidebar, visibleNavItems } from './components/Sidebar';
import { API_BASE_URL } from './config';
import { ROLES, type Role } from './types/roles';

export default function App() {
  // Dev-only role preview: P-6.2 replaces this with the AuthContext decoded
  // from the Entra JWT role claim.
  const [role, setRole] = useState<Role>('principal');
  const [activePath, setActivePath] = useState('/');

  const items = visibleNavItems(role);
  const current = items.find((item) => item.path === activePath) ?? items[0];

  const changeRole = (next: Role) => {
    setRole(next);
    setActivePath('/');
  };

  return (
    <div className="flex h-screen bg-slate-100 text-slate-900">
      <Sidebar role={role} activePath={current.path} onNavigate={setActivePath} />
      <div className="flex flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
          <h1 className="text-lg font-semibold">{current.label}</h1>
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
        </header>
        <main className="flex-1 overflow-auto p-6">
          <div className="rounded-lg border border-slate-200 bg-white p-6">
            <p>
              Placeholder page for <code className="font-mono">{current.path}</code> — routes
              land in later Phase 6 prompts.
            </p>
            <p className="mt-2 text-sm text-slate-500">API base URL: {API_BASE_URL}</p>
          </div>
        </main>
      </div>
    </div>
  );
}
