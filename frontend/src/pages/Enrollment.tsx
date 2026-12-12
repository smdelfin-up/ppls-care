import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { Lead, LeadStatus, Student } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';
import DocUpload from '../components/DocUpload';

/**
 * Enrollment + admission docs (P-6.5, QA-02/QA-03 UX).
 *
 * Read access: Principal/Admin/Teacher. The enroll action is Principal/Admin
 * only and calls `POST /v1/admissions/leads/{leadId}/enroll`; after a
 * successful enrollment the admission-docs upload/preview panel (DocUpload)
 * is shown for the created guardian.
 */

/** Lead statuses from which enrollment is allowed (Enrolled/Withdrawn are terminal). */
const ENROLLABLE_STATUSES: LeadStatus[] = ['New Inquiry', 'School Tour', 'Pending Docs'];

const CURRENT_SCHOOL_YEAR = '2026-2027';

export default function Enrollment() {
  const canRead = useRequireRole('principal', 'admin_finance', 'teacher');
  const canEnroll = useRequireRole('principal', 'admin_finance');

  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [selectedLeadId, setSelectedLeadId] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [enrolled, setEnrolled] = useState<Student | null>(null);

  const [guardianName, setGuardianName] = useState('');
  const [mobileNo, setMobileNo] = useState('');
  const [email, setEmail] = useState('');
  const [relationship, setRelationship] = useState('Parent');
  const [homeAddress, setHomeAddress] = useState('');
  const [studentName, setStudentName] = useState('');
  const [dob, setDob] = useState('');
  const [levelEnrolled, setLevelEnrolled] = useState('');
  const [schoolYear, setSchoolYear] = useState(CURRENT_SCHOOL_YEAR);

  useEffect(() => {
    if (!canRead) return;
    let cancelled = false;
    api
      .listLeads()
      .then((data) => {
        if (!cancelled) setLeads(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Failed to load leads.');
      });
    return () => {
      cancelled = true;
    };
  }, [canRead]);

  const enrollable = useMemo(
    () => (leads ?? []).filter((lead) => ENROLLABLE_STATUSES.includes(lead.lead_status)),
    [leads],
  );

  const selectedLead = enrollable.find((lead) => lead.lead_id === selectedLeadId) ?? null;

  function selectLead(leadId: string) {
    setSelectedLeadId(leadId);
    setEnrolled(null);
    const lead = (leads ?? []).find((l) => l.lead_id === leadId);
    if (!lead) return;
    // Prefill whatever the inquiry already captured.
    setGuardianName((current) => current || lead.parent_name || '');
    setMobileNo((current) => current || lead.contact_no || '');
    setEmail((current) => current || lead.email || '');
    setStudentName((current) => current || lead.child_name);
    setLevelEnrolled((current) => current || lead.target_level || '');
  }

  async function submitEnroll(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!selectedLead) return;
    setBusy(true);
    setError(null);
    try {
      const student = await api.enrollLead(selectedLead.lead_id, {
        guardian: {
          full_name: guardianName,
          mobile_no: mobileNo,
          email,
          relationship,
          home_address: homeAddress.trim() ? homeAddress.trim() : null,
        },
        student: { full_name: studentName, dob },
        level_enrolled: levelEnrolled,
        school_year: schoolYear,
      });
      setEnrolled(student);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Enrollment failed.');
    } finally {
      setBusy(false);
    }
  }

  if (!canRead) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-700">
        Enrollment is available to Principal, Admin, and Teacher accounts.
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-lg font-semibold text-slate-900">Enrollment</h1>
        <p className="text-sm text-slate-500">
          {canEnroll
            ? 'Select a lead, complete the guardian and student details, then enroll.'
            : 'Read-only view — enrollment requires Principal or Admin.'}
        </p>
      </header>

      {error && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {canEnroll && (
        <form
          onSubmit={submitEnroll}
          className="max-w-2xl space-y-4 rounded-lg border border-slate-200 bg-white p-4"
        >
          <label className="block text-sm text-slate-700">
            Lead
            <select
              required
              value={selectedLeadId}
              onChange={(e) => selectLead(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
            >
              <option value="" disabled>
                {leads === null ? 'Loading leads…' : 'Select a lead'}
              </option>
              {enrollable.map((lead) => (
                <option key={lead.lead_id} value={lead.lead_id}>
                  {lead.child_name} ({lead.lead_status})
                </option>
              ))}
            </select>
          </label>

          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-900">Guardian</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block text-sm text-slate-700">
                Full name
                <input
                  type="text"
                  required
                  value={guardianName}
                  onChange={(e) => setGuardianName(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700">
                Mobile no.
                <input
                  type="tel"
                  required
                  value={mobileNo}
                  onChange={(e) => setMobileNo(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700">
                Email
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700">
                Relationship
                <input
                  type="text"
                  value={relationship}
                  onChange={(e) => setRelationship(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700 sm:col-span-2">
                Home address <span className="text-slate-400">(optional)</span>
                <textarea
                  value={homeAddress}
                  onChange={(e) => setHomeAddress(e.target.value)}
                  maxLength={250}
                  rows={2}
                  placeholder="House no., street, barangay, city/municipality"
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
            </div>
          </fieldset>


          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-900">Student</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block text-sm text-slate-700">
                Full name
                <input
                  type="text"
                  required
                  value={studentName}
                  onChange={(e) => setStudentName(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700">
                Date of birth
                <input
                  type="date"
                  required
                  value={dob}
                  onChange={(e) => setDob(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
            </div>
          </fieldset>

          <fieldset className="space-y-3">
            <legend className="text-sm font-semibold text-slate-900">Enrollment</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block text-sm text-slate-700">
                Level enrolled
                <input
                  type="text"
                  required
                  value={levelEnrolled}
                  onChange={(e) => setLevelEnrolled(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
              <label className="block text-sm text-slate-700">
                School year
                <input
                  type="text"
                  required
                  value={schoolYear}
                  onChange={(e) => setSchoolYear(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm"
                />
              </label>
            </div>
          </fieldset>

          <button
            type="submit"
            disabled={busy || !selectedLead}
            className="rounded bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
          >
            {busy ? 'Enrolling…' : 'Enroll'}
          </button>
        </form>
      )}

      {enrolled && (
        <div className="max-w-2xl rounded border border-green-300 bg-green-50 p-3 text-sm text-green-800">
          Enrolled {enrolled.full_name} into {enrolled.level_enrolled} (student ID{' '}
          <code className="font-mono">{enrolled.student_id}</code>).
        </div>
      )}

      {enrolled?.guardian_id && <DocUpload guardianId={enrolled.guardian_id} />}
    </div>
  );
}
