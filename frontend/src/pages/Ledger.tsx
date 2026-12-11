import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { Ledger, LedgerStudent, Payment, PaymentChannel } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * My Ledger — student roster tables + ledger detail + proof-of-payment
 * submission (P-6.6, QA-04 UX).
 *
 * The old UUID lookup (staff) and child dropdown (parent) are replaced by two
 * roster tables fed by `GET /v1/billing/ledgers/students`:
 *
 *   - Current Students  — `enrollment_status === 'Active'`
 *   - Previous Students — Inactive / Graduated / Withdrawn
 *
 * Staff (Principal/Admin, Admin/Finance) see every student; an Enrolled
 * Parent sees only their own children (resolved server-side from the JWT
 * `oid`). Clicking a row loads that student's ledger below
 * (`GET /v1/billing/ledgers/{studentId}`); students whose ledger does not
 * exist yet show a notice instead.
 *
 * Endpoints:
 *   - GET  /v1/billing/ledgers/students     (roster for both tables)
 *   - GET  /v1/billing/ledgers/{studentId}  (selected student's ledger)
 *   - POST /v1/billing/payments/proof   (QA-04: proof URL + reference
 *     number; balance only moves after admin verification — QA-05)
 */

const CHANNELS: PaymentChannel[] = ['Cash', 'GCash', 'Maya', 'Bank Transfer'];

const peso = new Intl.NumberFormat('en-PH', { style: 'currency', currency: 'PHP' });

const LEDGER_STATUS_CLASS: Record<Ledger['ledger_status'], string> = {
  Open: 'bg-blue-100 text-blue-800',
  'Partially Paid': 'bg-amber-100 text-amber-800',
  Paid: 'bg-emerald-100 text-emerald-800',
  Overdue: 'bg-red-100 text-red-800',
};

const INSTALLMENT_STATUS_CLASS: Record<string, string> = {
  Paid: 'bg-emerald-100 text-emerald-800',
  Unpaid: 'bg-slate-100 text-slate-700',
  Overdue: 'bg-red-100 text-red-800',
};

interface StudentTableProps {
  title: string;
  students: LedgerStudent[];
  emptyMessage: string;
  selectedId: string | null;
  onSelect: (student: LedgerStudent) => void;
}

/** One roster table (Current or Previous students); rows are click-to-select. */
function StudentTable({ title, students, emptyMessage, selectedId, onSelect }: StudentTableProps) {
  return (
    <section className="rounded border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-700">
        {title} <span className="font-normal text-slate-500">({students.length})</span>
      </h2>
      {students.length === 0 ? (
        <p className="mt-2 text-sm text-slate-500">{emptyMessage}</p>
      ) : (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="py-2 pr-4">Student</th>
                <th className="py-2 pr-4">Level</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Enrolled</th>
                <th className="py-2 pr-4">School Year</th>
                <th className="py-2 pr-4">Balance</th>
                <th className="py-2">Ledger</th>
              </tr>
            </thead>
            <tbody>
              {students.map((s) => (
                <tr
                  key={s.student_id}
                  onClick={() => onSelect(s)}
                  className={`cursor-pointer border-b border-slate-100 hover:bg-blue-50 ${
                    selectedId === s.student_id ? 'bg-blue-50' : ''
                  }`}
                >
                  <td className="py-2 pr-4 font-medium text-slate-900">{s.full_name}</td>
                  <td className="py-2 pr-4 text-slate-700">{s.level_enrolled}</td>
                  <td className="py-2 pr-4 text-slate-700">{s.enrollment_status}</td>
                  <td className="py-2 pr-4 text-slate-700">
                    {new Date(s.enrolled_at).toLocaleDateString()}
                  </td>
                  <td className="py-2 pr-4 text-slate-700">{s.school_year ?? '—'}</td>
                  <td className="py-2 pr-4 text-slate-700">
                    {s.has_ledger ? peso.format(Number(s.balance ?? 0)) : '—'}
                  </td>
                  <td className="py-2">
                    {s.has_ledger && s.ledger_status ? (
                      <span
                        className={`rounded px-2 py-0.5 text-xs font-medium ${LEDGER_STATUS_CLASS[s.ledger_status] ?? 'bg-slate-100 text-slate-700'}`}
                      >
                        {s.ledger_status}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">No ledger yet</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function LedgerPage() {
  const canView = useRequireRole('enrolled_parent', 'admin_finance', 'principal');
  const isParent = useRequireRole('enrolled_parent');

  // Roster for the two tables — every student for staff, own children for
  // parents (resolved server-side from the JWT; no UUID input anywhere).
  const [students, setStudents] = useState<LedgerStudent[]>([]);
  const [rosterLoading, setRosterLoading] = useState(true);
  const [rosterError, setRosterError] = useState<string | null>(null);

  // Selected student + their ledger detail (loaded on row click).
  const [selected, setSelected] = useState<LedgerStudent | null>(null);
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);
  const [noLedger, setNoLedger] = useState(false);

  // proof-of-payment form
  const [amountPaid, setAmountPaid] = useState('');
  const [channel, setChannel] = useState<PaymentChannel>('GCash');
  const [proofUrl, setProofUrl] = useState('');
  const [referenceNo, setReferenceNo] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<Payment | null>(null);

  const loadRoster = useCallback(async () => {
    setRosterLoading(true);
    setRosterError(null);
    try {
      setStudents(await api.listLedgerStudents());
    } catch (err) {
      setStudents([]);
      setRosterError(err instanceof ApiError ? err.message : 'Failed to load students.');
    } finally {
      setRosterLoading(false);
    }
  }, []);

  const loadLedger = useCallback(async (studentId: string) => {
    setLedgerLoading(true);
    setLedgerError(null);
    setLedger(null);
    try {
      setLedger(await api.getLedger(studentId));
    } catch (err) {
      setLedgerError(err instanceof ApiError ? err.message : 'Failed to load ledger.');
    } finally {
      setLedgerLoading(false);
    }
  }, []);

  // Load the roster on mount for every role. (Declared before the early
  // return below so the hook order stays stable across renders.)
  useEffect(() => {
    void loadRoster();
  }, [loadRoster]);

  if (!canView) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">My Ledger</h1>
        <p className="mt-2 text-sm text-slate-600">
          You do not have access to the billing ledger.
        </p>
      </div>
    );
  }

  function handleSelect(student: LedgerStudent) {
    setSelected(student);
    setSubmitted(null);
    setAmountPaid('');
    setProofUrl('');
    setReferenceNo('');
    setNoLedger(!student.has_ledger);
    if (student.has_ledger) {
      void loadLedger(student.student_id);
    } else {
      setLedger(null);
      setLedgerError(null);
    }
  }

  const currentStudents = students.filter((s) => s.enrollment_status === 'Active');
  const previousStudents = students.filter((s) => s.enrollment_status !== 'Active');

  async function handleSubmitProof(e: FormEvent) {
    e.preventDefault();
    if (!ledger) return;
    const amount = Number(amountPaid);
    if (!Number.isFinite(amount) || amount <= 0) {
      setLedgerError('Enter a valid amount greater than zero.');
      return;
    }
    if (!proofUrl.trim()) {
      setLedgerError('Enter the proof-of-payment URL.');
      return;
    }
    setSubmitting(true);
    setLedgerError(null);
    setSubmitted(null);
    try {
      const payment = await api.submitProof({
        ledger_id: ledger.ledger_id,
        amount_paid: Math.round(amount * 100) / 100,
        payment_channel: channel,
        proof_url: proofUrl.trim(),
        reference_no: referenceNo.trim() || undefined,
      });
      setSubmitted(payment);
      setAmountPaid('');
      setProofUrl('');
      setReferenceNo('');
      // Refresh the roster tables (ledger summary columns) and the ledger
      // detail (balance is unchanged until verification — QA-05).
      await loadRoster();
      await loadLedger(ledger.student_ref_id);
    } catch (err) {
      setLedgerError(err instanceof ApiError ? err.message : 'Failed to submit proof.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">My Ledger</h1>
      <p className="mt-1 text-sm text-slate-600">
        {isParent
          ? 'Select your child to view their tuition ledger and submit proof of payment.'
          : 'Select a student to view their tuition ledger.'}
      </p>

      {rosterError && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {rosterError}
        </div>
      )}

      {rosterLoading ? (
        <p className="mt-4 text-sm text-slate-500">Loading students…</p>
      ) : (
        !rosterError &&
        students.length === 0 && (
          <div className="mt-4 rounded border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600">
            {isParent
              ? 'No enrolled children found yet — they appear once enrollment is processed.'
              : 'No students found yet.'}
          </div>
        )
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <StudentTable
          title="Current Students"
          students={currentStudents}
          emptyMessage="No current (Active) students."
          selectedId={selected?.student_id ?? null}
          onSelect={handleSelect}
        />
        <StudentTable
          title="Previous Students"
          students={previousStudents}
          emptyMessage="No previous (Inactive / Graduated / Withdrawn) students."
          selectedId={selected?.student_id ?? null}
          onSelect={handleSelect}
        />
      </div>

      {noLedger && selected && (
        <div className="mt-6 rounded border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600">
          {selected.full_name} has no ledger yet — it appears once the enrollment is processed by
          billing.
        </div>
      )}

      {ledgerError && (
        <div className="mt-6 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {ledgerError}
        </div>
      )}

      {ledgerLoading && <p className="mt-6 text-sm text-slate-500">Loading ledger…</p>}

      {ledger && selected && (
        <>
          <h2 className="mt-8 text-sm font-semibold text-slate-700">
            Ledger for {selected.full_name}
            {selected.level_enrolled ? ` · ${selected.level_enrolled}` : ''}
          </h2>
          <div className="mt-3 grid grid-cols-2 gap-4 md:grid-cols-4">
            <div className="rounded border border-slate-200 bg-white p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Total due</p>
              <p className="mt-1 text-lg font-semibold">{peso.format(ledger.total_due)}</p>
            </div>
            <div className="rounded border border-slate-200 bg-white p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Balance</p>
              <p className="mt-1 text-lg font-semibold text-red-700">
                {peso.format(ledger.balance)}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-white p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Status</p>
              <span
                className={`mt-1 inline-block rounded px-2 py-0.5 text-sm font-medium ${LEDGER_STATUS_CLASS[ledger.ledger_status]}`}
              >
                {ledger.ledger_status}
              </span>
            </div>
            <div className="rounded border border-slate-200 bg-white p-3">
              <p className="text-xs uppercase tracking-wide text-slate-500">Level / Year</p>
              <p className="mt-1 text-sm">
                {ledger.level_name ?? '—'}
                {ledger.school_year ? ` · ${ledger.school_year}` : ''}
              </p>
              {ledger.sibling_disc_pct !== undefined && ledger.sibling_disc_pct > 0 && (
                <p className="text-xs text-slate-500">
                  Sibling discount: {ledger.sibling_disc_pct}%
                </p>
              )}
            </div>
          </div>

          <table className="mt-6 w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="py-2 pr-4">Due date</th>
                <th className="py-2 pr-4">Amount</th>
                <th className="py-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {ledger.installments.map((inst, i) => (
                <tr key={i} className="border-b border-slate-100">
                  <td className="py-2 pr-4">{inst.due_date}</td>
                  <td className="py-2 pr-4">{peso.format(inst.amount)}</td>
                  <td className="py-2">
                    <span
                      className={`rounded px-2 py-0.5 text-xs font-medium ${INSTALLMENT_STATUS_CLASS[inst.status] ?? 'bg-slate-100 text-slate-700'}`}
                    >
                      {inst.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {ledger.balance > 0 && (
            <form
              onSubmit={handleSubmitProof}
              className="mt-6 max-w-2xl rounded border border-slate-200 bg-white p-4"
            >
              <h2 className="text-sm font-semibold">Submit proof of payment</h2>
              <p className="mt-1 text-xs text-slate-500">
                Upload the proof screenshot URL and reference number from your payment app or
                bank. The balance is updated after admin verification.
              </p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Amount paid (PHP)</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={amountPaid}
                    onChange={(e) => setAmountPaid(e.target.value)}
                    placeholder="0.00"
                    className="w-full rounded border border-slate-300 px-3 py-2"
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Payment channel</span>
                  <select
                    value={channel}
                    onChange={(e) => setChannel(e.target.value as PaymentChannel)}
                    className="w-full rounded border border-slate-300 px-3 py-2"
                  >
                    {CHANNELS.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm sm:col-span-2">
                  <span className="mb-1 block font-medium">Proof of payment URL</span>
                  <input
                    type="url"
                    value={proofUrl}
                    onChange={(e) => setProofUrl(e.target.value)}
                    placeholder="https://…"
                    className="w-full rounded border border-slate-300 px-3 py-2"
                  />
                </label>
                <label className="block text-sm sm:col-span-2">
                  <span className="mb-1 block font-medium">Reference number (optional)</span>
                  <input
                    type="text"
                    value={referenceNo}
                    onChange={(e) => setReferenceNo(e.target.value)}
                    placeholder="e.g. GCash ref 20261201…"
                    className="w-full rounded border border-slate-300 px-3 py-2"
                  />
                </label>
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="mt-4 rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {submitting ? 'Submitting…' : 'Submit proof'}
              </button>
            </form>
          )}

          {submitted && (
            <div className="mt-4 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
              Payment <span className="font-mono">{submitted.payment_id}</span> submitted (
              {peso.format(submitted.amount_paid)} via {submitted.payment_channel}) — status:{' '}
              <strong>{submitted.verification_sts}</strong>. Balance updates once verified by
              billing.
            </div>
          )}
        </>
      )}
    </div>
  );
}

