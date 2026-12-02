import { useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { DocUploadResult } from '../api/types';

/**
 * Admission document upload + preview (P-6.5, QA-03 UX).
 *
 * Uploads a file to the private `ppls-docs` container via the staff-gated
 * `POST /v1/admissions/leads/documents` endpoint and lists the docs uploaded
 * for the enrolled guardian. "View" fetches a 5-minute read-only SAS URL
 * (`GET /v1/admissions/docs/{docId}/sas`) and opens the file in a new tab.
 *
 * The page embedding this component (Enrollment) is responsible for the
 * Principal/Admin role gate.
 */

export interface UploadedDoc {
  docId: string;
  docName: string;
  docType: string;
  size: number;
  uploadedAt: string;
}

/** Admission requirements tracked per the proposal (birth certificate, immunization record). */
export const DOC_TYPES = ['Birth Certificate', 'Immunization Record', 'Other'] as const;
type DocType = (typeof DOC_TYPES)[number];

interface DocUploadProps {
  /** Guardian the documents belong to (from the enrollment response). */
  guardianId: string;
}

export default function DocUpload({ guardianId }: DocUploadProps) {
  const [docs, setDocs] = useState<UploadedDoc[]>([]);
  const [docType, setDocType] = useState<DocType>(DOC_TYPES[0]);
  const [busy, setBusy] = useState(false);
  const [viewingId, setViewingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sasExpiry, setSasExpiry] = useState<Record<string, string>>({});
  const fileInputRef = useRef<HTMLInputElement>(null);

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ''; // allow re-selecting the same file
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    try {
      const result: DocUploadResult = await api.uploadDoc(form, {
        guardian_id: guardianId,
        doc_type: docType,
      });
      setDocs((current) => [
        ...current,
        {
          docId: result.document_id,
          docName: file.name,
          docType,
          size: result.file_size,
          uploadedAt: new Date().toISOString(),
        },
      ]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Document upload failed.');
    } finally {
      setBusy(false);
    }
  }

  async function viewDoc(doc: UploadedDoc) {
    setViewingId(doc.docId);
    setError(null);
    try {
      const sas = await api.getDocSasUrl(doc.docId);
      setSasExpiry((current) => ({ ...current, [doc.docId]: sas.expires_at }));
      window.open(sas.url, '_blank', 'noopener');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to fetch the document link.');
    } finally {
      setViewingId(null);
    }
  }

  return (
    <section
      aria-label="Admission documents"
      className="rounded-lg border border-slate-200 bg-white p-4"
    >
      <h3 className="text-sm font-semibold text-slate-900">Admission documents</h3>
      <p className="mt-1 text-xs text-slate-500">
        Files are stored in the private <code className="font-mono">ppls-docs</code> container;
        &ldquo;View&rdquo; opens a read-only link that expires after 5 minutes.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700"
        >
          {error}
        </div>
      )}

      <form
        className="mt-3 flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          fileInputRef.current?.click();
        }}
      >
        <label className="text-xs text-slate-600">
          <span className="sr-only">Document type</span>
          <select
            value={docType}
            disabled={busy}
            onChange={(e) => setDocType(e.target.value as DocType)}
            className="rounded border border-slate-300 bg-white p-1 text-xs"
          >
            {DOC_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          onChange={(e) => void handleFileChange(e)}
        />
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-slate-900 px-3 py-1 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {busy ? 'Uploading…' : 'Upload document'}
        </button>
      </form>

      {docs.length > 0 && (
        <ul className="mt-3 space-y-2">
          {docs.map((doc) => (
            <li
              key={doc.docId}
              className="flex items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 p-2 text-xs"
            >
              <div>
                <p className="font-medium text-slate-900">{doc.docName}</p>
                <p className="text-slate-500">
                  {doc.docType} · {doc.size} bytes
                  {sasExpiry[doc.docId] && (
                    <> · link expires {new Date(sasExpiry[doc.docId]).toLocaleTimeString()}</>
                  )}
                </p>
              </div>
              <button
                type="button"
                onClick={() => void viewDoc(doc)}
                disabled={viewingId !== null}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                {viewingId === doc.docId ? 'Opening…' : 'View'}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}