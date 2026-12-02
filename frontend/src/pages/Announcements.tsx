import { useState } from 'react';
import { api, ApiError } from '../api/client';
import type { AnnouncementOut } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Announcements — staff composer for school notices (P-6.8, QA-07 UX).
 *
 * Roles (see `Sidebar.tsx`): Principal, Admin/Finance, Teacher — all three
 * hold the `engagement` broadcast permission in the RBAC matrix
 * (`full_broadcast` / `posts_logs`).
 *
 * Endpoints:
 *   - POST /v1/engagement/announcements  (publish + notification dispatch)
 *
 * The backend (P-5.4) only implements the publish endpoint — there is no
 * GET list endpoint yet — so the "published" list below is session-local.
 *
 * QA-07: publishing dispatches a push notification to the target audience
 * (e.g. a Kinder 1 notice reaches only Kinder 1 parents).
 */

const AUDIENCES = ['All Parents', 'Kinder 1', 'Kinder 2', 'Kinder 3'];

export default function AnnouncementsPage() {
  const canPost = useRequireRole('principal', 'admin_finance', 'teacher');
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [audience, setAudience] = useState(AUDIENCES[0]);
  const [published, setPublished] = useState<AnnouncementOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!canPost) {
    return (
      <div className="p-6">
        <h1 className="text-xl font-semibold">Announcements</h1>
        <p className="mt-2 text-sm text-slate-600">
          Posting announcements is available to school staff only.
        </p>
      </div>
    );
  }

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
      setPublished((prev) => [created, ...prev]);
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

      <h2 className="mt-6 text-sm font-semibold text-slate-700">Published this session</h2>
      {published.length === 0 ? (
        <p className="mt-2 text-sm text-slate-600">
          No announcements published yet in this session.
        </p>
      ) : (
        <ul className="mt-2 space-y-2">
          {published.map((a) => (
            <li key={a.announcement_id} className="rounded border border-slate-200 bg-white p-3">
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold">{a.title}</span>
                <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800">
                  {a.target_audience}
                </span>
              </div>
              <p className="mt-1 whitespace-pre-wrap text-sm text-slate-600">{a.body}</p>
              <p className="mt-1 text-xs text-slate-400">
                {a.posted_by_role} · {new Date(a.published_at).toLocaleString()}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
