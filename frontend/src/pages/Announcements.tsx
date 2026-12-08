import { useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { AnnouncementOut } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Announcements — staff composer + persistent list, read-only parent view
 * (P-6.8, QA-07 UX).
 *
 * Roles (see `Sidebar.tsx`): Principal, Admin/Finance, Teacher — all three
 * hold the `engagement` broadcast permission in the RBAC matrix
 * (`full_broadcast` / `posts_logs`). Enrolled Parents get a read-only view;
 * the backend scopes it to 'All Parents' + the parent's `student_level`
 * claim (401 when the claim is missing — see `docs/claims.md`).
 *
 * Endpoints:
 *   - GET  /v1/engagement/announcements  (persistent list, newest first)
 *   - POST /v1/engagement/announcements  (publish + notification dispatch)
 *
 * QA-07: publishing dispatches a push notification to the target audience
 * (e.g. a Kinder 1 notice reaches only Kinder 1 parents).
 */

const AUDIENCES = ['All Parents', 'Kinder 1', 'Kinder 2', 'Kinder 3'];

export default function AnnouncementsPage() {
  const isStaff = useRequireRole('principal', 'admin_finance', 'teacher');
  const isParent = useRequireRole('enrolled_parent');

  if (isStaff) return <StaffAnnouncements />;
  if (isParent) return <ParentAnnouncements />;

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Announcements</h1>
      <p className="mt-2 text-sm text-slate-600">
        Announcements are available to school staff and enrolled parents only.
      </p>
    </div>
  );
}

/** Shared read-only card list (newest first). */
function AnnouncementCards({ items }: { items: AnnouncementOut[] }) {
  if (items.length === 0) {
    return <p className="mt-4 text-sm text-slate-600">No announcements yet.</p>;
  }
  return (
    <ul className="mt-4 space-y-3">
      {items.map((a) => (
        <li key={a.announcement_id} className="rounded border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold">{a.title}</span>
            <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800">
              {a.target_audience}
            </span>
          </div>
          <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{a.body}</p>
          <p className="mt-1 text-xs text-slate-400">
            {a.posted_by_role} · {new Date(a.published_at).toLocaleString()}
          </p>
        </li>
      ))}
    </ul>
  );
}

/** Staff view: composer + persistent list (QA-07). */
function StaffAnnouncements() {
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [audience, setAudience] = useState(AUDIENCES[0]);
  const [items, setItems] = useState<AnnouncementOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    setError(null);
    try {
      setItems(await api.listAnnouncements());
    } catch (err) {
      setItems(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load announcements.');
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function publish() {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const created = await api.publishAnnouncement({
        title: title.trim(),
        body: body.trim(),
        target_audience: audience,
      });
      setItems((prev) => (prev ? [created, ...prev] : [created]));
      setTitle('');
      setBody('');
      setSuccess(
        `Published to ${created.target_audience} — notification dispatched to the audience (QA-07).`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to publish announcement.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Announcements</h1>
      <p className="mt-1 text-sm text-slate-600">
        Publish a notice. Publishing dispatches a push notification to the selected audience
        (QA-07).
      </p>

      <form
        className="mt-4 max-w-2xl space-y-4 rounded border border-slate-200 bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          void publish();
        }}
      >
        <label className="block text-sm text-slate-600">
          Title
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            maxLength={200}
            placeholder="e.g. Parent-teacher conference on Friday"
            className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm"
          />
        </label>
        <label className="block text-sm text-slate-600">
          Body
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            required
            rows={4}
            placeholder="Announcement details…"
            className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm"
          />
        </label>
        <label className="block text-sm text-slate-600">
          Target audience
          <select
            value={audience}
            onChange={(e) => setAudience(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {AUDIENCES.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {busy ? 'Publishing…' : 'Publish announcement'}
        </button>
      </form>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}
      {success && (
        <div className="mt-4 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
          {success}
        </div>
      )}

      <div className="mt-6 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-700">Published announcements</h2>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded border border-slate-300 bg-white px-3 py-1 text-sm text-slate-600 hover:bg-slate-50"
        >
          Refresh
        </button>
      </div>

      {items === null && !error && <p className="mt-4 text-sm text-slate-500">Loading…</p>}
      {items !== null && <AnnouncementCards items={items} />}
    </div>
  );
}

/** Parent view: read-only list scoped server-side (All Parents + student_level). */
function ParentAnnouncements() {
  const [items, setItems] = useState<AnnouncementOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const data = await api.listAnnouncements();
        if (!cancelled) setItems(data);
      } catch (err) {
        if (!cancelled) {
          setItems(null);
          setError(err instanceof ApiError ? err.message : 'Failed to load announcements.');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Announcements</h1>
      <p className="mt-1 text-sm text-slate-600">
        School notices for you and your child's level.
      </p>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}
      {items === null && !error && <p className="mt-4 text-sm text-slate-500">Loading…</p>}
      {items !== null && <AnnouncementCards items={items} />}
    </div>
  );
}
