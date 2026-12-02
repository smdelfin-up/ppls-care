import { useEffect, useMemo, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { Lead, LeadStatus } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Lead pipeline (P-6.4, staff): kanban of leads grouped by `lead_status`
 * (New Inquiry → School Tour → Pending Docs → Enrolled/Withdrawn).
 *
 * Read access: Principal/Admin/Teacher. The status-change action is
 * Principal/Admin only and calls `PATCH /v1/admissions/leads/{leadId}/status`.
 */

/** Pipeline column order — the gateway's `LeadStatus` enum. */
const PIPELINE_ORDER: LeadStatus[] = [
  'New Inquiry',
  'School Tour',
  'Pending Docs',
  'Enrolled',
  'Withdrawn',
];

export default function LeadPipeline() {
  const canRead = useRequireRole('principal', 'admin_finance', 'teacher');
  const canChangeStatus = useRequireRole('principal', 'admin_finance');

  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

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

  if (!canRead) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-700">
        The lead pipeline is available to Principal, Admin, and Teacher accounts.
      </div>
    );
  }

  const columns = useMemo(() => {
    const grouped = new Map<LeadStatus, Lead[]>();
    for (const status of PIPELINE_ORDER) grouped.set(status, []);
    for (const lead of leads ?? []) grouped.get(lead.lead_status)?.push(lead);
    return grouped;
  }, [leads]);

  async function moveLead(lead: Lead, next: LeadStatus) {
    setBusyId(lead.lead_id);
    setError(null);
    try {
      const updated = await api.transitionLeadStatus(lead.lead_id, { lead_status: next });
      // Use the server's lead so the card moves without a refetch.
      setLeads((current) =>
        (current ?? []).map((l) => (l.lead_id === lead.lead_id ? updated : l)),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to update lead status.');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-lg font-semibold text-slate-900">Lead pipeline</h1>
        <p className="text-sm text-slate-500">
          {canChangeStatus
            ? 'Change a lead’s status with the dropdown on its card.'
            : 'Read-only view — status changes require Principal or Admin.'}
        </p>
      </header>

      {error && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {leads === null ? (
        <p className="text-sm text-slate-500">Loading leads…</p>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {PIPELINE_ORDER.map((status) => {
            const column = columns.get(status) ?? [];
            return (
              <section
                key={status}
                aria-label={`${status} leads`}
                className="rounded-lg border border-slate-200 bg-slate-50 p-3"
              >
                <h2 className="mb-2 flex items-center justify-between text-sm font-semibold text-slate-700">
                  {status}
                  <span className="text-xs font-normal text-slate-400">{column.length}</span>
                </h2>
                <ul className="space-y-2">
                  {column.map((lead) => (
                    <li
                      key={lead.lead_id}
                      className="rounded border border-slate-200 bg-white p-3 text-sm"
                    >
                      <p className="font-medium text-slate-900">{lead.child_name}</p>
                      {lead.parent_name && (
                        <p className="text-xs text-slate-500">{lead.parent_name}</p>
                      )}
                      <p className="text-xs text-slate-500">
                        {lead.contact_no ?? lead.email ?? 'No contact on file'}
                      </p>
                      {lead.target_level && (
                        <p className="mt-1 text-xs text-slate-500">{lead.target_level}</p>
                      )}
                      {canChangeStatus && (
                        <label className="mt-2 block">
                          <span className="sr-only">Change status for {lead.child_name}</span>
                          <select
                            aria-label={`Change status for ${lead.child_name}`}
                            value={lead.lead_status}
                            disabled={busyId === lead.lead_id}
                            onChange={(e) => void moveLead(lead, e.target.value as LeadStatus)}
                            className="w-full rounded border border-slate-300 bg-white p-1 text-xs"
                          >
                            {PIPELINE_ORDER.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
