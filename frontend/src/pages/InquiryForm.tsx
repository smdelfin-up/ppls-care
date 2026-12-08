import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api/client';
import type { InquiryCreate } from '../api/types';

/**
 * P-6.3 — public inquiry intake (QA-01).
 *
 * No auth: `POST /v1/admissions/inquiries` is the gateway's public,
 * rate-limited operation (`security: []`, 10 req/min per client).
 * Client-side validation mirrors the `InquiryCreate` schema in
 * `openapi/gateway.yaml` (required + min/max length); the backend
 * re-validates and returns 422 on violation.
 *
 * On 201 the tracking UUID (`lead_id`) is shown (QA-01 UX) so the parent
 * can reference it in follow-up.
 */

type Field = keyof InquiryCreate;

interface FieldSpec {
  field: Field;
  label: string;
  type: 'text' | 'tel';
  placeholder: string;
  min: number;
  max: number;
}

const FIELDS: FieldSpec[] = [
  { field: 'name', label: 'Parent / guardian name', type: 'text', placeholder: 'Juan Dela Cruz', min: 1, max: 150 },
  { field: 'contact', label: 'Contact number', type: 'tel', placeholder: '0917 123 4567', min: 3, max: 20 },
  { field: 'source', label: 'How did you hear about us?', type: 'text', placeholder: 'Facebook, Referral, Walk-in', min: 1, max: 60 },
  { field: 'level_of_interest', label: 'Target level', type: 'text', placeholder: 'Nursery, Preschool, Kinder 1', min: 1, max: 50 },
];

const EMPTY: InquiryCreate = { name: '', contact: '', source: '', level_of_interest: '' };

const plural = (n: number) => (n === 1 ? 'character' : 'characters');

function validate(values: InquiryCreate): Partial<Record<Field, string>> {
  const errors: Partial<Record<Field, string>> = {};
  for (const spec of FIELDS) {
    const value = values[spec.field].trim();
    if (value.length === 0) {
      errors[spec.field] = `${spec.label} is required.`;
    } else if (value.length < spec.min) {
      errors[spec.field] = `${spec.label} must be at least ${spec.min} ${plural(spec.min)}.`;
    } else if (value.length > spec.max) {
      errors[spec.field] = `${spec.label} must be at most ${spec.max} ${plural(spec.max)}.`;
    }
  }
  return errors;
}

export default function InquiryForm() {
  const [values, setValues] = useState<InquiryCreate>(EMPTY);
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [trackingId, setTrackingId] = useState<string | null>(null);

  const setField = (field: Field, value: string) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    setErrors((prev) => ({ ...prev, [field]: undefined }));
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const fieldErrors = validate(values);
    setErrors(fieldErrors);
    if (Object.values(fieldErrors).some(Boolean)) return;

    setSubmitting(true);
    setServerError(null);
    try {
      const res = await api.createInquiry({
        name: values.name.trim(),
        contact: values.contact.trim(),
        source: values.source.trim(),
        level_of_interest: values.level_of_interest.trim(),
      });
      setTrackingId(res.lead_id);
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Something went wrong. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const reset = () => {
    setValues(EMPTY);
    setErrors({});
    setServerError(null);
    setTrackingId(null);
  };

  if (trackingId) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-100 px-4 text-slate-900">
        <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100">
            <svg
              className="h-6 w-6 text-emerald-600"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={2}
              stroke="currentColor"
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
            </svg>
          </div>
          <h1 className="mt-4 text-xl font-semibold">Inquiry received!</h1>
          <p className="mt-2 text-sm text-slate-600">
            Thank you — our admissions team will contact you shortly.
          </p>
          <p className="mt-4 text-sm text-slate-600">Save this tracking ID for reference:</p>
          <p className="mt-2 rounded bg-slate-100 px-3 py-2 font-mono text-sm">{trackingId}</p>
          <button
            type="button"
            onClick={reset}
            className="mt-6 w-full rounded bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700"
          >
            Submit another inquiry
          </button>
          <Link to="/app" className="mt-3 block text-sm text-slate-500 underline">
            Staff sign in
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
        <div>
          <h1 className="text-lg font-semibold">PPLS-CARE</h1>
          <p className="text-xs text-slate-500">Admissions inquiry</p>
        </div>
        <Link to="/app" className="text-sm text-slate-600 underline">
          Staff sign in
        </Link>
      </header>
      <main className="flex justify-center px-4 py-10">
        <form
          noValidate
          onSubmit={onSubmit}
          className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
        >
          <h2 className="text-lg font-semibold">Inquire about enrollment</h2>
          <p className="mt-1 text-sm text-slate-500">
            Fill out the form and our admissions team will reach out to you.
          </p>

          {serverError && (
            <div
              role="alert"
              className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
            >
              {serverError}
            </div>
          )}

          {FIELDS.map((spec) => (
            <div key={spec.field} className="mt-4">
              <label htmlFor={spec.field} className="block text-sm text-slate-600">
                {spec.label} <span aria-hidden="true" className="text-red-600">*</span>
              </label>
              <input
                id={spec.field}
                name={spec.field}
                type={spec.type}
                value={values[spec.field]}
                onChange={(e) => setField(spec.field, e.target.value)}
                placeholder={spec.placeholder}
                aria-invalid={errors[spec.field] ? true : undefined}
                aria-describedby={errors[spec.field] ? `${spec.field}-error` : undefined}
                className={`mt-1 w-full rounded border px-2 py-1 text-sm ${
                  errors[spec.field] ? 'border-red-400' : 'border-slate-300'
                }`}
              />
              {errors[spec.field] && (
                <p id={`${spec.field}-error`} className="mt-1 text-xs text-red-600">
                  {errors[spec.field]}
                </p>
              )}
            </div>
          ))}

          <button
            type="submit"
            disabled={submitting}
            className="mt-6 w-full rounded bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-60"
          >
            {submitting ? 'Submitting…' : 'Submit inquiry'}
          </button>
        </form>
      </main>
    </div>
  );
}