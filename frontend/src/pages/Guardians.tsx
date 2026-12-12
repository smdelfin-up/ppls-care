import { useCallback, useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { Guardian } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Guardians — the parent/guardian roster with contact details.
 *
 * Lists every guardian the caller may see (all guardians for staff —
 * Principal/Admin, Admin/Finance; only the caller's own guardian record
 * for an Enrolled Parent, resolved server-side from the JWT `oid`) with
 * each guardian's name, relationship, mobile number, and email, plus
 * their enrolled children. Clicking a row opens the guardian's record
 * card with their children.
 *
 * Endpoint: GET /v1/admissions/guardians (admissions-svc).
 */

/** Enrollment-status badge colors, mirroring StudentBios.tsx. */
const STATUS_CLASS: Record<string, string> = {
  Active: 'bg-emerald-100 text-emerald-800',
  Inactive: 'bg-slate-100 text-slate-700',
  Graduated: 'bg-blue-100 text-blue-800',
  Withdrawn: 'bg-red-100 text-red-800',
};

export default function Guardians() {
  const canView = useRequireRole('enrolled_parent', 'admin_finance', 'principal');
  const isParent = useRequireRole('enrolled_parent');

  const [guardians, setGuardians] = useState<Guardian[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Guardian | null>(null);

  const loadGuardians = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setGuardians(await api.listGuardians());
    } catch (err) {
      setGuardians([]);
      setError(err instanceof ApiError ? err.message : 'Failed to load guardians.');
    } finally {
      setLoading(false);
    }
  }, []);

  // Load the roster on mount for every role. (Declared before the early
  // return below so the hook order stays stable across renders.)
  useEffect(() => {
    void loadGuardians();
  }, [loadGuardians]);

  if (!canView) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">Guardians</h1>
        <p className="mt-2 text-sm text-slate-600">
          You do not have access to the guardian roster.
        </p>
      </div>
    );
  }
  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Guardians</h1>
      <p className="mt-1 text-sm text-slate-600">
        {isParent
          ? 'Your guardian record and enrolled children on file.'
          : 'Parent/guardian directory with contact details — select a guardian to view their record.'}
      </p>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {loading ? (
        <p className="mt-4 text-sm text-slate-500">Loading guardians…</p>
      ) : (
        !error &&
        guardians.length === 0 && (
          <div className="mt-4 rounded border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600">
            {isParent
              ? 'No guardian record found yet — it appears once enrollment is processed.'
              : 'No guardians found yet.'}
          </div>
        )
      )}

      {selected && (
        <section className="mt-6 rounded border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-700">
              Guardian — {selected.full_name}
            </h2>
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="rounded border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
            >
              Close
            </button>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-4 md:grid-cols-4">
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Relationship</p>
              <p className="mt-1 text-lg font-semibold">{selected.relationship}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Mobile</p>
              <p className="mt-1 text-sm font-medium">{selected.mobile_no}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Email</p>
              <p className="mt-1 break-all text-sm font-medium">{selected.email}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Home Address</p>
              <p className="mt-1 text-sm font-medium">
                {selected.home_address ?? <span className="text-slate-400">Not on file</span>}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Children</p>
              <p className="mt-1 text-lg font-semibold">{selected.children.length}</p>
              <p className="text-xs text-slate-500">
                {selected.children.length === 1 ? 'Enrolled child' : 'Enrolled children'}
              </p>
            </div>
          </div>
          {selected.children.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="py-2 pr-4">Child</th>
                    <th className="py-2 pr-4">Level</th>
                    <th className="py-2">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.children.map((child) => (
                    <tr key={child.student_id} className="border-b border-slate-100">
                      <td className="py-2 pr-4 font-medium text-slate-900">{child.full_name}</td>
                      <td className="py-2 pr-4 text-slate-700">{child.level_enrolled}</td>
                      <td className="py-2">
                        <span
                          className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_CLASS[child.enrollment_status] ?? 'bg-slate-100 text-slate-700'}`}
                        >
                          {child.enrollment_status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {!loading && guardians.length > 0 && (
        <section className="mt-6 rounded border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">
            Guardians <span className="font-normal text-slate-500">({guardians.length})</span>
          </h2>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="py-2 pr-4">Guardian</th>
                  <th className="py-2 pr-4">Relationship</th>
                  <th className="py-2 pr-4">Mobile</th>
                  <th className="py-2 pr-4">Email</th>
                  <th className="py-2 pr-4">Home Address</th>
                  <th className="py-2">Children</th>
                </tr>
              </thead>
              <tbody>
                {guardians.map((guardian) => (
                  <tr
                    key={guardian.guardian_id}
                    onClick={() => setSelected(guardian)}
                    className={`cursor-pointer border-b border-slate-100 hover:bg-blue-50 ${
                      selected?.guardian_id === guardian.guardian_id ? 'bg-blue-50' : ''
                    }`}
                  >
                    <td className="py-2 pr-4 font-medium text-slate-900">{guardian.full_name}</td>
                    <td className="py-2 pr-4 text-slate-700">{guardian.relationship}</td>
                    <td className="py-2 pr-4 text-slate-700">{guardian.mobile_no}</td>
                    <td className="py-2 pr-4 text-slate-700">{guardian.email}</td>
                    <td className="py-2 pr-4 text-slate-700">
                      {guardian.home_address ?? <span className="text-slate-400">—</span>}
                    </td>
                    <td className="py-2 text-slate-700">
                      {guardian.children.length === 0
                        ? '—'
                        : guardian.children.map((child) => child.full_name).join(', ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}