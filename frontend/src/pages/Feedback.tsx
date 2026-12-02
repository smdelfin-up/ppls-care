import { useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { FeedbackOut, FeedbackStatus } from '../api/types';
import { useRequireRole } from '../auth/AuthContext';

/**
 * Feedback — parent feedback log + staff replies (P-6.8, QA-08 UX).
 *
 * Role-gated (mirrors the backend gates in `routers/feedback.py`):
 *   - Principal / Admin-Finance: list feedback (GET) + reply
 *     (PATCH → status `Answered`; 409 when already `Closed`).
 *   - Enrolled Parent: submit feedback (POST; `guardian_ref_id` is taken
 *     from the JWT, never the request body).
 */

const CATEGORIES = ['Inquiry', 'Billing', 'Academics', 'Other'];

const STATUS_CLASS: Record<FeedbackStatus, string> = {
  Open: 'bg-amber-100 text-amber-800',
  Answered: 'bg-emerald-100 text-emerald-800',
  Closed: 'bg-slate-200 text-slate-600',
};

export default function FeedbackPage() {
  const isStaff = useRequireRole('principal', 'admin_finance');
  const isParent = useRequireRole('enrolled_parent');

  if (isStaff) return <StaffFeedback />;
  if (isParent) return <ParentFeedback />;

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Feedback</h1>
      <p className="mt-2 text-sm text-slate-600">
        Feedback is available to enrolled parents and school staff only.
      </p>
    </div>
  );
}

/** Staff view: list all feedback items and reply (QA-08). */
function StaffFeedback() {
  const [items, setItems] = useState<FeedbackOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [replies, setReplies] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      setItems(await api.listFeedback());
    } catch (err) {
      setItems(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load feedback.');
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function reply(item: FeedbackOut) {
    const text = (replies[item.feedback_id] ?? '').trim();
    if (!text) return;
    setBusyId(item.feedback_id);
    setError(null);
    try {
      const updated = await api.replyFeedback(item.feedback_id, { admin_reply: text });
      setItems((prev) =>
        prev ? prev.map((f) => (f.feedback_id === updated.feedback_id ? updated : f)) : prev,
      );
      setReplies((prev) => ({ ...prev, [item.feedback_id]: '' }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to send reply.');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Feedback</h1>
      <p className="mt-1 text-sm text-slate-600">
        Parent feedback log. Replying moves the item to <strong>Answered</strong> (QA-08).
      </p>

      <div className="mt-4 flex justify-end">
        <button
          type="button"
          onClick={() => void load()}
          className="rounded border border-slate-300 bg-white px-3 py-1 text-sm text-slate-600 hover:bg-slate-50"
        >
          Refresh
        </button>
      </div>

      {error && (
        <div className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {items === null && !error && <p className="mt-4 text-sm text-slate-500">Loading…</p>}

      {items !== null && items.length === 0 && (
        <p className="mt-4 text-sm text-slate-600">No feedback items yet.</p>
      )}

      {items !== null && items.length > 0 && (
        <ul className="mt-4 space-y-3">
          {items.map((f) => (
            <li key={f.feedback_id} className="rounded border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_CLASS[f.status]}`}
                >
                  {f.status}
                </span>
                <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                  {f.category}
                </span>
                <span className="text-xs text-slate-400">
                  {f.submitted_at ? new Date(f.submitted_at).toLocaleString() : '—'}
                </span>
              </div>
              <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{f.message}</p>

              {f.admin_reply && (
                <div className="mt-2 rounded bg-slate-50 p-2 text-sm text-slate-600">
                  <span className="font-medium">Reply:</span> {f.admin_reply}
                </div>
              )}

              {f.status !== 'Closed' ? (
                <div className="mt-3 flex gap-2">
                  <input
                    value={replies[f.feedback_id] ?? ''}
                    onChange={(e) =>
                      setReplies((prev) => ({ ...prev, [f.feedback_id]: e.target.value }))
                    }
                    placeholder="Write a reply…"
                    className="flex-1 rounded border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <button
                    type="button"
                    disabled={busyId !== null || !(replies[f.feedback_id] ?? '').trim()}
                    onClick={() => void reply(f)}
                    className="rounded bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    Reply
                  </button>
                </div>
              ) : (
                <p className="mt-2 text-xs text-slate-400">Closed — no further replies.</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
/** Parent view: submit feedback (guardian identity comes from the JWT). */
function ParentFeedback() {
  const [category, setCategory] = useState(CATEGORIES[0]);
  const [message, setMessage] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api.submitFeedback({ category, message: message.trim() });
      setMessage('');
      setSuccess('Feedback submitted — the school will reply here.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to submit feedback.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Feedback</h1>
      <p className="mt-1 text-sm text-slate-600">
        Send a message to the school. Your guardian identity is taken from your sign-in.
      </p>

      <form
        className="mt-4 max-w-2xl space-y-4 rounded border border-slate-200 bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <label className="block text-sm text-slate-600">
          Category
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm text-slate-600">
          Message
          <textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            required
            rows={4}
            placeholder="How can we help?"
            className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm"
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {busy ? 'Submitting…' : 'Submit feedback'}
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
    </div>
  );
}

