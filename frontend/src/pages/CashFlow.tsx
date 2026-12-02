import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { CashFlow } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Cash Flow — finance dashboard (P-6.7, QA-06 UX).
 *
 * Roles (see `Sidebar.tsx`): Admin/Finance, Principal only.
 *
 * Endpoint: GET /v1/billing/cashflow?from=&to= — verified collections minus
 * expenses over the inclusive date window (all NUMERIC(10,2) on the server).
 */

const peso = new Intl.NumberFormat('en-PH', { style: 'currency', currency: 'PHP' });

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export default function CashFlowPage() {
  const canView = useRequireRole('admin_finance', 'principal');
  const [from, setFrom] = useState(() => {
    const d = new Date();
    d.setDate(1);
    return isoDate(d);
  });
  const [to, setTo] = useState(() => isoDate(new Date()));
  const [data, setData] = useState<CashFlow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load(f: string, t: string) {
    if (f > t) {
      setError('"From" date must be on or before the "to" date.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setData(await api.getCashFlow(f, t));
    } catch (err) {
      setData(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load cash flow.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (canView) void load(from, to);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canView]);

  if (!canView) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">Cash Flow</h1>
        <p className="mt-2 text-sm text-slate-600">
          The cash-flow dashboard is available to billing staff only.
        </p>
      </div>
    );
  }

  function handleLoad(e: FormEvent) {
    e.preventDefault();
    void load(from, to);
  }


  const maxBar = data ? Math.max(Number(data.collections), Number(data.expenses), 1) : 1;

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Cash Flow</h1>
      <p className="mt-1 text-sm text-slate-600">
        Verified collections minus expenses over the selected window (QA-06).
      </p>

      <form onSubmit={handleLoad} className="mt-4 flex flex-wrap items-end gap-3">
        <label className="text-sm text-slate-700">
          From
          <input
            type="date"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
            className="ml-2 rounded border border-slate-300 px-2 py-1"
          />
        </label>
        <label className="text-sm text-slate-700">
          To
          <input
            type="date"
            value={to}
            onChange={(e) => setTo(e.target.value)}
            className="ml-2 rounded border border-slate-300 px-2 py-1"
          />
        </label>
        <button
          type="submit"
          disabled={loading}
          className="rounded bg-blue-600 px-3 py-1 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {loading ? 'Loading…' : 'Load'}
        </button>
      </form>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {data && (
        <>
          <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-500">Collections</p>
              <p className="mt-1 text-2xl font-semibold text-emerald-700">
                {peso.format(Number(data.collections))}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-500">Expenses</p>
              <p className="mt-1 text-2xl font-semibold text-red-700">
                {peso.format(Number(data.expenses))}
              </p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-500">Net cash flow</p>
              <p
                className={`mt-1 text-2xl font-semibold ${
                  Number(data.cashflow) >= 0 ? 'text-emerald-700' : 'text-red-700'
                }`}
              >
                {peso.format(Number(data.cashflow))}
              </p>
            </div>
          </div>

          <div className="mt-6 rounded border border-slate-200 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-500">
              {data.from_date} → {data.to_date}
            </p>
            <div className="mt-4 space-y-4">
              <div>
                <div className="flex justify-between text-sm text-slate-700">
                  <span>Collections</span>
                  <span>{peso.format(Number(data.collections))}</span>
                </div>
                <div className="mt-1 h-4 w-full rounded bg-slate-100">
                  <div
                    className="h-4 rounded bg-emerald-500"
                    style={{
                      width: `${(Number(data.collections) / maxBar) * 100}%`,
                    }}
                  />
                </div>
              </div>
              <div>
                <div className="flex justify-between text-sm text-slate-700">
                  <span>Expenses</span>
                  <span>{peso.format(Number(data.expenses))}</span>
                </div>
                <div className="mt-1 h-4 w-full rounded bg-slate-100">
                  <div
                    className="h-4 rounded bg-red-500"
                    style={{ width: `${(Number(data.expenses) / maxBar) * 100}%` }}
                  />
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
