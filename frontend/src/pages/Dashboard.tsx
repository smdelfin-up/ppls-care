import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api/client';
import type { AnnouncementOut, Lead, LeadStatus } from '../api/types';
import { decodeJwt, useAuth } from '../auth/AuthContext';
import { NAV_ITEMS } from '../components/Sidebar';
import type { Role } from '../types/roles';

/**
 * Role-aware Dashboard — the post-login landing page of the staff shell.
 *
 * Each role sees the metrics and quick actions it is entitled to (mirrors the
 * `Sidebar.tsx` nav gating and the backend RBAC in `shared/ppls_core/rbac.py`):
 *   - Principal / Admin-Finance: admissions pipeline counts, payments awaiting
 *     verification, month-to-date cash flow, latest announcements.
 *   - Teacher: read-only admissions pipeline counts + announcements.
 *   - Enrolled Parent: announcements scoped server-side to their child's
 *     level, plus ledger / payment / feedback quick actions.
 *   - Prospective Parent: enrollment guide + link to the public inquiry form.
 *
 * Endpoints (all pre-existing in `openapi/gateway.yaml`):
 *   - GET /v1/admissions/leads            (Principal/Admin/Teacher)
 *   - GET /v1/billing/payments?verification_sts=Pending (Principal/Admin)
 *   - GET /v1/billing/cashflow?from=&to=  (Principal/Admin)
 *   - GET /v1/engagement/announcements    (staff + enrolled parents)
 */

const peso = new Intl.NumberFormat('en-PH', { style: 'currency', currency: 'PHP' });

/** Pipeline column order — the gateway's `LeadStatus` enum. */
const LEAD_STATUSES: LeadStatus[] = [
  'New Inquiry',
  'School Tour',
  'Pending Docs',
  'Enrolled',
  'Withdrawn',
];

const LEAD_STATUS_CLASS: Record<LeadStatus, string> = {
  'New Inquiry': 'bg-blue-100 text-blue-800',
  'School Tour': 'bg-violet-100 text-violet-800',
  'Pending Docs': 'bg-amber-100 text-amber-800',
  Enrolled: 'bg-emerald-100 text-emerald-800',
  Withdrawn: 'bg-slate-200 text-slate-600',
};

const ROLE_LABEL: Record<Role, string> = {
  principal: 'Principal',
  admin_finance: 'Finance Officer',
  teacher: 'Teacher',
  enrolled_parent: 'Enrolled Parent',
  prospective_parent: 'Prospective Parent',
};

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/** First day of the current month — the cash-flow window start (QA-06). */
function monthStart(): string {
  const d = new Date();
  d.setDate(1);
  return isoDate(d);
}

interface DashboardProps {
  /** Shell navigation (same callback the sidebar uses). */
  onNavigate: (path: string) => void;
}

/** Small hook: load once on mount, expose data/error/loading per section. */
function useApiData<T>(loader: () => Promise<T>, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(enabled);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    loader()
      .then((d) => {
        if (!cancelled) {
          setData(d);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : 'Failed to load.');
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  return { data, error, loading };
}

function Welcome({ role, name }: { role: Role; name?: string }) {
  return (
    <header>
      <h1 className="text-xl font-semibold text-slate-900">
        Welcome{name ? `, ${name}` : ''}
      </h1>
      <p className="mt-1 text-sm text-slate-500">
        Signed in as <span className="font-medium text-slate-700">{ROLE_LABEL[role]}</span> —
        here is what is happening at PPLS-CARE today.
      </p>
    </header>
  );
}

function StatCard({
  label,
  value,
  tone = 'default',
}: {
  label: string;
  value: string;
  tone?: 'default' | 'good' | 'bad' | 'warn';
}) {
  const toneClass = {
    default: 'text-slate-900',
    good: 'text-emerald-700',
    bad: 'text-red-700',
    warn: 'text-amber-700',
  }[tone];
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${toneClass}`}>{value}</p>
    </div>
  );
}

function SectionError({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
    >
      {message}
    </div>
  );
}

export default function Dashboard({ onNavigate }: DashboardProps) {
  const { user } = useAuth();
  if (!user) return null;

  // Multi-role principals: the shell highlights the first granted role.
  const role = user.roles[0] ?? 'prospective_parent';
  if (role === 'principal' || role === 'admin_finance') {
    return <FinanceDashboard role={role} onNavigate={onNavigate} />;
  }
  if (role === 'teacher') return <TeacherDashboard onNavigate={onNavigate} />;
  if (role === 'enrolled_parent') return <ParentDashboard onNavigate={onNavigate} />;
  return <ProspectiveDashboard />;
/** Lead pipeline counts by status (read-only summary of the Leads page). */
function LeadSummary({
  leads,
  loading,
  error,
}: {
  leads: Lead[] | null;
  loading: boolean;
  error: string | null;
}) {
  if (error) return <SectionError message={error} />;
  if (loading || leads === null) {
    return <p className="text-sm text-slate-500">Loading leads…</p>;
  }
  const counts = new Map<LeadStatus, number>(LEAD_STATUSES.map((s) => [s, 0]));
  for (const lead of leads) counts.set(lead.lead_status, (counts.get(lead.lead_status) ?? 0) + 1);
  return (
    <ul className="mt-3 space-y-2">
      {LEAD_STATUSES.map((status) => (
        <li key={status} className="flex items-center justify-between text-sm">
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${LEAD_STATUS_CLASS[status]}`}>
            {status}
          </span>
          <span className="font-semibold text-slate-900">{counts.get(status) ?? 0}</span>
        </li>
      ))}
    </ul>
  );
}

/** Latest announcements (newest first), capped for the dashboard. */
function AnnouncementList({
  items,
  loading,
  error,
  limit = 3,
}: {
  items: AnnouncementOut[] | null;
  loading: boolean;
  error: string | null;
  limit?: number;
}) {
  if (error) return <SectionError message={error} />;
  if (loading || items === null) {
    return <p className="text-sm text-slate-500">Loading announcements…</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-slate-500">No announcements yet.</p>;
  }
  return (
    <ul className="mt-3 space-y-2">
      {items.slice(0, limit).map((a) => (
        <li key={a.announcement_id} className="rounded border border-slate-200 p-3">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium text-slate-900">{a.title}</span>
            <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800">
              {a.target_audience}
            </span>
          </div>
          <p className="mt-1 line-clamp-2 text-xs text-slate-500">{a.body}</p>
          <p className="mt-1 text-xs text-slate-400">
            {a.posted_by_role} · {new Date(a.published_at).toLocaleDateString()}
          </p>
        </li>
      ))}
    </ul>
  );
}

/** Quick actions derived from the sidebar nav (everything except Dashboard). */
function QuickLinks({ role, onNavigate }: { role: Role; onNavigate: (path: string) => void }) {
  const links = NAV_ITEMS.filter((item) => item.path !== '/' && item.roles.includes(role));
  if (links.length === 0) return null;
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-700">Quick actions</h2>
      <div className="mt-3 flex flex-wrap gap-2">
        {links.map((item) => (
          <button
            key={item.path}
            type="button"
            onClick={() => onNavigate(item.path)}
            className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
          >
            {item.label}
          </button>
        ))}
      </div>
    </section>
  );
}

/** Principal + Admin/Finance: admissions + billing overview. */
function FinanceDashboard({ role, onNavigate }: { role: Role; onNavigate: (path: string) => void }) {
  const { user } = useAuth();
  const leads = useApiData(() => api.listLeads());
  const pending = useApiData(() => api.listPayments({ verification_sts: 'Pending' }));
  const cashFlow = useApiData(() => api.getCashFlow(monthStart(), isoDate(new Date())));
  const announcements = useApiData(() => api.listAnnouncements());

  return (
    <div className="space-y-6 p-6">
      <Welcome role={role} name={user?.name} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Total leads" value={leads.data ? String(leads.data.length) : '—'} />
        <StatCard
          label="New inquiries"
          value={
            leads.data
              ? String(leads.data.filter((l) => l.lead_status === 'New Inquiry').length)
              : '—'
          }
          tone="warn"
        />
        <StatCard
          label="Pending docs"
          value={
            leads.data ? String(leads.data.filter((l) => l.lead_status === 'Pending Docs').length) : '—'
          }
        />
        <StatCard
          label="Payments awaiting verification"
          value={pending.data ? String(pending.data.length) : '—'}
          tone={pending.data && pending.data.length > 0 ? 'warn' : 'default'}
        />
        <StatCard
          label="Collections (MTD)"
          value={cashFlow.data ? peso.format(Number(cashFlow.data.collections)) : '—'}
          tone="good"
        />
        <StatCard
          label="Net cash flow (MTD)"
          value={cashFlow.data ? peso.format(Number(cashFlow.data.cashflow)) : '—'}
          tone={cashFlow.data && Number(cashFlow.data.cashflow) < 0 ? 'bad' : 'good'}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">Admissions pipeline</h2>
          <LeadSummary leads={leads.data} loading={leads.loading} error={leads.error} />
        </section>
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">Latest announcements</h2>
          <AnnouncementList
            items={announcements.data}
            loading={announcements.loading}
            error={announcements.error}
          />
        </section>
      </div>

      {pending.error && <SectionError message={pending.error} />}
      {cashFlow.error && <SectionError message={cashFlow.error} />}

      <QuickLinks role={role} onNavigate={onNavigate} />
    </div>
  );
}

/** Teacher: read-only admissions overview + announcements. */
function TeacherDashboard({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { user } = useAuth();
  const leads = useApiData(() => api.listLeads());
  const announcements = useApiData(() => api.listAnnouncements());

  return (
    <div className="space-y-6 p-6">
      <Welcome role="teacher" name={user?.name} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatCard label="Total leads" value={leads.data ? String(leads.data.length) : '—'} />
        <StatCard
          label="New inquiries"
          value={
            leads.data
              ? String(leads.data.filter((l) => l.lead_status === 'New Inquiry').length)
              : '—'
          }
          tone="warn"
        />
        <StatCard
          label="Pending docs"
          value={
            leads.data ? String(leads.data.filter((l) => l.lead_status === 'Pending Docs').length) : '—'
          }
        />
        <StatCard
          label="Enrolled"
          value={leads.data ? String(leads.data.filter((l) => l.lead_status === 'Enrolled').length) : '—'}
          tone="good"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">Admissions pipeline</h2>
          <LeadSummary leads={leads.data} loading={leads.loading} error={leads.error} />
        </section>
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">Latest announcements</h2>
          <AnnouncementList
            items={announcements.data}
            loading={announcements.loading}
            error={announcements.error}
          />
        </section>
      </div>

      <QuickLinks role="teacher" onNavigate={onNavigate} />
    </div>
  );
}

/** Enrolled parent: announcements + billing/feedback quick actions. */
function ParentDashboard({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { user, token } = useAuth();
  const announcements = useApiData(() => api.listAnnouncements());

  // The child's level rides in the JWT `student_level` claim (see docs/claims.md).
  const claims = token ? decodeJwt(token) : null;
  const level = typeof claims?.student_level === 'string' ? claims.student_level : null;

  return (
    <div className="space-y-6 p-6">
      <Welcome role="enrolled_parent" name={user?.name} />

      {level && (
        <p className="text-sm text-slate-600">
          Child's level:{' '}
          <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800">
            {level}
          </span>
        </p>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">School announcements</h2>
          <p className="mt-1 text-xs text-slate-500">
            Notices for all parents and your child's level.
          </p>
          <AnnouncementList
            items={announcements.data}
            loading={announcements.loading}
            error={announcements.error}
            limit={5}
          />
        </section>
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-700">Tuition & payments</h2>
          <ul className="mt-3 space-y-2 text-sm text-slate-600">
            <li>• View your child's tuition ledger, installment schedule, and balance.</li>
            <li>• Pay a bill via GCash, Maya, bank transfer, or cash.</li>
            <li>• Submit proof of payment — the balance updates after billing verifies it.</li>
            <li>• Send feedback to the school and read their reply.</li>
          </ul>
        </section>
      </div>

      <QuickLinks role="enrolled_parent" onNavigate={onNavigate} />
    </div>
  );
}

/** Prospective parent: enrollment guide + public inquiry form CTA. */
function ProspectiveDashboard() {
  const { user } = useAuth();

  const steps = [
    {
      title: 'Submit an inquiry',
      body: 'Tell us about your child and the level you are interested in.',
    },
    { title: 'School tour', body: 'Visit the campus and meet the teachers.' },
    {
      title: 'Submit documents',
      body: 'Provide the enrollment requirements listed by the staff.',
    },
    {
      title: 'Enroll',
      body: 'Complete enrollment and receive your child’s tuition ledger.',
    },
  ];

  return (
    <div className="space-y-6 p-6">
      <Welcome role="prospective_parent" name={user?.name} />

      <section className="rounded-lg border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-700">How enrollment works</h2>
        <ol className="mt-3 space-y-3">
          {steps.map((step, i) => (
            <li key={step.title} className="flex gap-3 text-sm">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-xs font-semibold text-white">
                {i + 1}
              </span>
              <span>
                <span className="font-medium text-slate-900">{step.title}</span>
                <span className="block text-slate-500">{step.body}</span>
              </span>
            </li>
          ))}
        </ol>
        <div className="mt-4">
          <Link
            to="/"
            className="rounded bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
          >
            Open the inquiry form
          </Link>
        </div>
        <p className="mt-3 text-xs text-slate-500">
          Already submitted an inquiry? Keep the tracking ID you received — the admissions staff
          will contact you using it.
        </p>
      </section>
    </div>
  );
}
}