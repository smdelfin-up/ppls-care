import { useState } from 'react';
import type { FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { Ledger, Payment, PaymentChannel } from '../api/types';
import { useAuth, useRequireRole } from '../auth/AuthContext';

/**
 * My Ledger — billing ledger + proof-of-payment submission (P-6.6, QA-04 UX).
 *
 * Roles (see `Sidebar.tsx`):
 *   - Enrolled Parent: reads their own child's ledger (backend enforces
 *     `oid` == `student_ref_id`), submits proof-of-payment.
 *   - Admin/Finance, Principal: may read any student's ledger.
 *
 * Endpoints:
 *   - GET  /v1/billing/ledgers/{studentId}
 *   - POST /v1/billing/payments/proof   (QA-04: parent submits proof URL +
 *     reference number; balance only moves after admin verification — QA-05)
 */

const CHANNELS: PaymentChannel[] = ['Cash', 'GCash', 'Maya', 'Bank Transfer'];
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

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

export default function LedgerPage() {
  const canView = useRequireRole('enrolled_parent', 'admin_finance', 'principal');
  const { user } = useAuth();
  const isParent = useRequireRole('enrolled_parent');

  const [studentId, setStudentId] = useState(() =>
    isParent && user && UUID_RE.test(user.userId) ? user.userId : '',
  );
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // proof-of-payment form
  const [amountPaid, setAmountPaid] = useState('');
  const [channel, setChannel] = useState<PaymentChannel>('GCash');
  const [proofUrl, setProofUrl] = useState('');
  const [referenceNo, setReferenceNo] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<Payment | null>(null);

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

  async function loadLedger(id: string) {
    setLoading(true);
    setError(null);
    setSubmitted(null);
    try {
      setLedger(await api.getLedger(id));
    } catch (err) {
      setLedger(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load ledger.');
    } finally {
      setLoading(false);
    }
  }

  function handleLoad(e: FormEvent) {
    e.preventDefault();
    const id = studentId.trim();
    if (!UUID_RE.test(id)) {
      setLedger(null);
      setError('Enter a valid student ID (UUID).');
      return;
    }
    void loadLedger(id);
  }

  async function handleSubmitProof(e: FormEvent) {
    e.preventDefault();
    if (!ledger) return;
    const amount = Number(amountPaid);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError('Enter a valid amount greater than zero.');
      return;
    }
    if (!proofUrl.trim()) {
      setError('Enter the proof-of-payment URL.');
      return;
    }
    setSubmitting(true);
    setError(null);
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
      // Refresh the ledger view (balance is unchanged until verification — QA-05).
      await loadLedger(ledger.student_ref_id);
      setSubmitted(payment);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to submit proof.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">My Ledger</h1>
      <p className="mt-1 text-sm text-slate-600">
        {isParent
          ? 'Your child’s tuition ledger and proof-of-payment submission.'
          : 'Look up any student’s tuition ledger.'}
      </p>

      <form onSubmit={handleLoad} className="mt-4 flex flex-wrap items-end gap-3">
        <label className="block text-sm">
          <span className="mb-1 block font-medium">Student ID</span>
          <input
            type="text"
            value={studentId}
            onChange={(e) => setStudentId(e.target.value)}
            placeholder="e.g. 5f8a2c1e-9b3d-4e6a-8c2f-1a2b3c4d5e6f"
            className="w-96 rounded border border-slate-300 px-3 py-2"
          />
        </label>
        <button
          type="submit"
          disabled={loading}
          className="rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {loading ? 'Loading…' : 'Load ledger'}
        </button>
      </form>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {ledger && (
        <>
          <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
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

