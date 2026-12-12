import { useCallback, useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { StudentBio } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';
import StudentPhotos from '../components/StudentPhotos';

/**
 * Student Bios — the student roster with profile (bio) data.
 *
 * Lists every student the caller may see (all students for staff —
 * Principal/Admin, Admin/Finance; only the caller's own children for an
 * Enrolled Parent, resolved server-side from the JWT `oid`) with each
 * student's bio: name, age/date of birth, level, enrollment status,
 * enrollment date, and the guardian's name, relationship, and contact
 * details. Clicking a row opens the student's bio card.
 *
 * Endpoint: GET /v1/admissions/students (admissions-svc).
 */

/** Enrollment-status badge colors, mirroring Ledger.tsx's status chips. */
const STATUS_CLASS: Record<string, string> = {
  Active: 'bg-emerald-100 text-emerald-800',
  Inactive: 'bg-slate-100 text-slate-700',
  Graduated: 'bg-blue-100 text-blue-800',
  Withdrawn: 'bg-red-100 text-red-800',
};

/** Whole years between a date-of-birth string and today. */
function ageFromDob(dob: string): number {
  const birth = new Date(dob);
  const now = new Date();
  let age = now.getFullYear() - birth.getFullYear();
  const monthDelta = now.getMonth() - birth.getMonth();
  if (monthDelta < 0 || (monthDelta === 0 && now.getDate() < birth.getDate())) {
    age -= 1;
  }
  return age;
}

export default function StudentBios() {
  const canView = useRequireRole('enrolled_parent', 'admin_finance', 'principal');
  const isParent = useRequireRole('enrolled_parent');

  const [bios, setBios] = useState<StudentBio[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<StudentBio | null>(null);

  const loadBios = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setBios(await api.listStudentBios());
    } catch (err) {
      setBios([]);
      setError(err instanceof ApiError ? err.message : 'Failed to load students.');
    } finally {
      setLoading(false);
    }
  }, []);

  // Load the roster on mount for every role. (Declared before the early
  // return below so the hook order stays stable across renders.)
  useEffect(() => {
    void loadBios();
  }, [loadBios]);

  if (!canView) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">Student Bios</h1>
        <p className="mt-2 text-sm text-slate-600">
          You do not have access to student bios.
        </p>
      </div>
    );
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Student Bios</h1>
      <p className="mt-1 text-sm text-slate-600">
        {isParent
          ? 'Your children’s profiles with guardian details on file.'
          : 'Student profiles with guardian details — select a student to view their bio.'}
      </p>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {loading ? (
        <p className="mt-4 text-sm text-slate-500">Loading students…</p>
      ) : (
        !error &&
        bios.length === 0 && (
          <div className="mt-4 rounded border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600">
            {isParent
              ? 'No enrolled children found yet — they appear once enrollment is processed.'
              : 'No students found yet.'}
          </div>
        )
      )}

      {selected && (
        <section className="mt-6 rounded border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-700">
              Bio — {selected.full_name}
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
              <p className="text-xs uppercase tracking-wide text-slate-500">Age</p>
              <p className="mt-1 text-lg font-semibold">{ageFromDob(selected.dob)}</p>
              <p className="text-xs text-slate-500">
                Born {new Date(selected.dob).toLocaleDateString()}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Level</p>
              <p className="mt-1 text-lg font-semibold">{selected.level_enrolled}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Status</p>
              <span
                className={`mt-1 inline-block rounded px-2 py-0.5 text-sm font-medium ${STATUS_CLASS[selected.enrollment_status] ?? 'bg-slate-100 text-slate-700'}`}
              >
                {selected.enrollment_status}
              </span>
              <p className="mt-1 text-xs text-slate-500">
                Enrolled {new Date(selected.enrolled_at).toLocaleDateString()}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Guardian</p>
              <p className="mt-1 text-sm font-medium">
                {selected.guardian_full_name}{' '}
                <span className="text-xs text-slate-500">
                  ({selected.guardian_relationship})
                </span>
              </p>
              <p className="text-xs text-slate-500">{selected.guardian_mobile_no}</p>
              <p className="text-xs text-slate-500">{selected.guardian_email}</p>
              {selected.guardian_home_address && (
                <p className="mt-1 text-xs text-slate-500">
                  <span className="uppercase tracking-wide">Home:</span>{' '}
                  {selected.guardian_home_address}
                </p>
              )}
            </div>
          </div>
          <StudentPhotos studentId={selected.student_id} canUpload={!isParent} />
        </section>
      )}

      {!loading && bios.length > 0 && (
        <section className="mt-6 rounded border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">
            Students <span className="font-normal text-slate-500">({bios.length})</span>
          </h2>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="py-2 pr-4">Student</th>
                  <th className="py-2 pr-4">Age</th>
                  <th className="py-2 pr-4">Level</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Enrolled</th>
                  <th className="py-2 pr-4">Guardian</th>
                  <th className="py-2">Photos</th>
                </tr>
              </thead>
              <tbody>
                {bios.map((bio) => (
                  <tr
                    key={bio.student_id}
                    onClick={() => setSelected(bio)}
                    className={`cursor-pointer border-b border-slate-100 hover:bg-blue-50 ${
                      selected?.student_id === bio.student_id ? 'bg-blue-50' : ''
                    }`}
                  >
                    <td className="py-2 pr-4 font-medium text-slate-900">{bio.full_name}</td>
                    <td className="py-2 pr-4 text-slate-700">{ageFromDob(bio.dob)}</td>
                    <td className="py-2 pr-4 text-slate-700">{bio.level_enrolled}</td>
                    <td className="py-2 pr-4">
                      <span
                        className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_CLASS[bio.enrollment_status] ?? 'bg-slate-100 text-slate-700'}`}
                      >
                        {bio.enrollment_status}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-slate-700">
                      {new Date(bio.enrolled_at).toLocaleDateString()}
                    </td>
                    <td className="py-2 pr-4 text-slate-700">
                      {bio.guardian_full_name}{' '}
                      <span className="text-xs text-slate-500">
                        ({bio.guardian_relationship})
                      </span>
                    </td>
                    <td className="py-2 text-xs">
                      {bio.has_headshot || bio.has_fullbody ? (
                        <span className="flex flex-wrap gap-1">
                          {bio.has_headshot && (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-800">
                              Headshot
                            </span>
                          )}
                          {bio.has_fullbody && (
                            <span className="rounded bg-blue-100 px-1.5 py-0.5 text-blue-800">
                              Full body
                            </span>
                          )}
                        </span>
                      ) : (
                        <span className="text-slate-400">None</span>
                      )}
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