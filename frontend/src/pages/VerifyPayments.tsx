import { useEffect, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { Payment, VerificationStatus } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Verify Payments — finance view of submitted proofs of payment (P-6.7, QA-05 UX).
 *
 * Roles (see `Sidebar.tsx`): Admin/Finance, Principal only.
 *
 * Endpoints:
 *   - GET    /v1/billing/payments[?verification_sts=...]  (staff-only list)
 *   - PATCH  /v1/billing/payments/{paymentId}/verify       (Verified | Rejected)
 *   - POST   /v1/billing/payments/{paymentId}/receipt      (BIR paper receipt photo)
 *   - GET    /v1/billing/payments/{paymentId}/receipt      (read-only SAS URL)
 *
 * QA-05: only a Verified decision touches the ledger balance — the UI says so.
 * P-4.10 (revised): official receipts are BIR-issued paper receipts — staff
 * photograph the paper receipt handed to the guardian and upload the photo
 * here; "View" opens a short-lived (~1 h) read-only SAS URL.
 */

const FILTERS: Array<{ label: string; value: VerificationStatus | 'All' }> = [
  { label: 'Pending', value: 'Pending' },
  { label: 'Verified', value: 'Verified' },
  { label: 'Rejected', value: 'Rejected' },
  { label: 'All', value: 'All' },
];

const STATUS_CLASS: Record<VerificationStatus, string> = {
  Pending: 'bg-amber-100 text-amber-800',
  Verified: 'bg-emerald-100 text-emerald-800',
  Rejected: 'bg-red-100 text-red-800',
};

const peso = new Intl.NumberFormat('en-PH', { style: 'currency', currency: 'PHP' });

export default function VerifyPaymentsPage() {
  const canView = useRequireRole('admin_finance', 'principal');
  const [filter, setFilter] = useState<VerificationStatus | 'All'>('Pending');
  const [payments, setPayments] = useState<Payment[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [receiptBusyId, setReceiptBusyId] = useState<string | null>(null);
  const [receiptTarget, setReceiptTarget] = useState<Payment | null>(null);
  const receiptInputRef = useRef<HTMLInputElement>(null);

  async function load(f: VerificationStatus | 'All') {
    setLoading(true);
    setError(null);
    try {
      setPayments(await api.listPayments(f === 'All' ? {} : { verification_sts: f }));
    } catch (err) {
      setPayments(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load payments.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (canView) void load(filter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canView, filter]);

  if (!canView) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">Verify Payments</h1>
        <p className="mt-2 text-sm text-slate-600">
          Payment verification is available to billing staff only.
        </p>
      </div>
    );
  }

  async function decide(payment: Payment, decision: 'Verified' | 'Rejected') {
    setBusyId(payment.payment_id);
    setError(null);
    try {
      const updated = await api.verifyPayment(payment.payment_id, { decision });
      // Merge (not replace): the verify response omits list-only fields
      // (amount_paid, receipt_*), which must survive on the row.
      setPayments((prev) =>
        prev
          ? prev.map((p) => (p.payment_id === updated.payment_id ? { ...p, ...updated } : p))
          : prev,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to record decision.');
    } finally {
      setBusyId(null);
    }
  }

  /** Open the hidden file picker for a payment's BIR receipt photo. */
  function openReceiptPicker(payment: Payment) {
    setReceiptTarget(payment);
    receiptInputRef.current?.click();
  }

  /** Upload the chosen photo as the payment's receipt (replaces any existing one). */
  async function handleReceiptFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ''; // allow re-selecting the same file after a failure
    const target = receiptTarget;
    setReceiptTarget(null);
    if (!file || !target) return;
    setReceiptBusyId(target.payment_id);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    try {
      const result = await api.uploadReceipt(target.payment_id, form);
      setPayments((prev) =>
        prev
          ? prev.map((p) =>
              p.payment_id === target.payment_id
                ? {
                    ...p,
                    receipt_blob_path: result.receipt_blob_path,
                    receipt_uploaded_by: result.receipt_uploaded_by,
                    receipt_uploaded_at: result.receipt_uploaded_at,
                  }
                : p,
            )
          : prev,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Receipt upload failed.');
    } finally {
      setReceiptBusyId(null);
    }
  }

  /** Open the stored receipt photo via a short-lived read-only SAS URL. */
  async function viewReceipt(payment: Payment) {
    setReceiptBusyId(payment.payment_id);
    setError(null);
    try {
      const receipt = await api.getReceipt(payment.payment_id);
      window.open(receipt.url, '_blank', 'noopener');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to fetch the receipt link.');
    } finally {
      setReceiptBusyId(null);
    }
  }


  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Verify Payments</h1>
      <p className="mt-1 text-sm text-slate-600">
        Review submitted proofs of payment. Only a <strong>Verified</strong> decision
        updates the student's ledger balance (QA-05). Official receipts are BIR-issued
        paper receipts — upload a photo of the receipt handed to the guardian.
      </p>

      {/* Hidden picker for the BIR paper receipt photo (per-row Upload/Replace). */}
      <input
        ref={receiptInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        capture="environment"
        className="hidden"
        onChange={(e) => void handleReceiptFile(e)}
      />

      <div className="mt-4 flex gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            type="button"
            onClick={() => setFilter(f.value)}
            className={`rounded px-3 py-1 text-sm font-medium ${
              filter === f.value
                ? 'bg-blue-600 text-white'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {loading && <p className="mt-4 text-sm text-slate-500">Loading…</p>}

      {!loading && payments && payments.length === 0 && (
        <p className="mt-4 text-sm text-slate-600">
          No {filter === 'All' ? '' : filter.toLowerCase() + ' '}payments to show.
        </p>
      )}

      {!loading && payments && payments.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded border border-slate-200">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2">Ledger</th>
                <th className="px-3 py-2">Amount</th>
                <th className="px-3 py-2">Channel</th>
                <th className="px-3 py-2">Reference</th>
                <th className="px-3 py-2">Proof</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Receipt</th>
                <th className="px-3 py-2">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">

              {payments.map((p) => (
                <tr key={p.payment_id} className="hover:bg-slate-50">
                  <td className="px-3 py-2 whitespace-nowrap">
                    {p.paid_at ? new Date(p.paid_at).toLocaleString() : '—'}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{p.ledger_id}</td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {peso.format(p.amount_paid)}
                  </td>
                  <td className="px-3 py-2">{p.payment_channel}</td>
                  <td className="px-3 py-2">{p.reference_no || '—'}</td>
                  <td className="px-3 py-2">
                    {p.proof_blob_url ? (
                      <a
                        href={p.proof_blob_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-blue-600 underline"
                      >
                        view
                      </a>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_CLASS[p.verification_sts]}`}
                    >
                      {p.verification_sts}
                    </span>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <div className="flex gap-2">
                      {p.receipt_blob_path && (
                        <button
                          type="button"
                          disabled={receiptBusyId !== null}
                          onClick={() => void viewReceipt(p)}
                          className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                        >
                          {receiptBusyId === p.payment_id ? '…' : 'View'}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busyId !== null || receiptBusyId !== null}
                        onClick={() => openReceiptPicker(p)}
                        className="rounded bg-slate-900 px-2 py-1 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                      >
                        {p.receipt_blob_path ? 'Replace' : 'Upload'}
                      </button>
                    </div>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {p.verification_sts === 'Pending' ? (
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busyId !== null}
                          onClick={() => void decide(p, 'Verified')}
                          className="rounded bg-emerald-600 px-2 py-1 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          Verify
                        </button>
                        <button
                          type="button"
                          disabled={busyId !== null}
                          onClick={() => void decide(p, 'Rejected')}
                          className="rounded bg-red-600 px-2 py-1 text-xs font-medium text-white hover:bg-red-700 disabled:opacity-50"
                        >
                          Reject
                        </button>
                      </div>
                    ) : (
                      <span className="text-xs text-slate-400">
                        {p.verified_by ? `by ${p.verified_by}` : '—'}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
