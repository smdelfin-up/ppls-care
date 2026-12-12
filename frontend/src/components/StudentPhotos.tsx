import { useCallback, useEffect, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { StudentPhotoType, StudentPhotos as StudentPhotosData } from '../api/types';

/**
 * Student photos — headshot + full-body (008 migration).
 *
 * Shows the two photo slots for one student. Thumbnails are loaded via
 * short-lived (~1 h) read-only SAS URLs from
 * `GET /v1/admissions/students/{studentId}/photos`; a slot with no photo
 * on file shows a placeholder. When `canUpload` is true (staff —
 * Principal/Admin, Admin/Finance), each slot gets an Upload/Replace button
 * posting to `POST /v1/admissions/students/{studentId}/photos` (multipart,
 * jpeg/png/webp, max 5 MB — validated client-side before the request).
 * Enrolled Parents see their own children's photos read-only.
 */

/** Photo slots rendered side by side, in display order. */
const PHOTO_SLOTS: { type: StudentPhotoType; label: string }[] = [
  { type: 'headshot', label: 'Headshot' },
  { type: 'fullbody', label: 'Full body' },
];

/** Accepted image types + size cap, mirroring the backend validation. */
const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const MAX_PHOTO_BYTES = 5 * 1024 * 1024; // 5 MB

interface StudentPhotosProps {
  /** Student whose photos to show (from the selected bio card). */
  studentId: string;
  /** Staff may upload/replace; parents are read-only. */
  canUpload: boolean;
}

export default function StudentPhotos({ studentId, canUpload }: StudentPhotosProps) {
  const [photos, setPhotos] = useState<StudentPhotosData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyType, setBusyType] = useState<StudentPhotoType | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pendingTypeRef = useRef<StudentPhotoType | null>(null);

  const loadPhotos = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setPhotos(await api.getStudentPhotos(studentId));
    } catch (err) {
      setPhotos(null);
      setError(err instanceof ApiError ? err.message : 'Failed to load photos.');
    } finally {
      setLoading(false);
    }
  }, [studentId]);

  // (Re)load whenever the selected student changes.
  useEffect(() => {
    void loadPhotos();
  }, [loadPhotos]);

  function openFilePicker(type: StudentPhotoType) {
    pendingTypeRef.current = type;
    fileInputRef.current?.click();
  }

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    const type = pendingTypeRef.current;
    e.target.value = ''; // allow re-selecting the same file
    pendingTypeRef.current = null;
    if (!file || !type) return;
    if (!ACCEPTED_TYPES.includes(file.type)) {
      setError('Photo must be a JPEG, PNG, or WebP image.');
      return;
    }
    if (file.size > MAX_PHOTO_BYTES) {
      setError('Photo exceeds the 5 MB size limit.');
      return;
    }
    setBusyType(type);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    try {
      await api.uploadStudentPhoto(form, { studentId, photoType: type });
      await loadPhotos();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Photo upload failed.');
    } finally {
      setBusyType(null);
    }
  }

  const urlFor = (type: StudentPhotoType): string | null => {
    if (!photos) return null;
    return type === 'headshot' ? (photos.headshot_url ?? null) : (photos.fullbody_url ?? null);
  };

  return (
    <section aria-label="Student photos" className="mt-4 border-t border-slate-200 pt-3">
      <h3 className="text-sm font-semibold text-slate-700">Photos</h3>
      <p className="mt-1 text-xs text-slate-500">
        Stored in the private <code className="font-mono">ppls-docs</code> container; thumbnails
        load through read-only links that expire after ~1 hour.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700"
        >
          {error}
        </div>
      )}

      {loading ? (
        <p className="mt-2 text-xs text-slate-500">Loading photos…</p>
      ) : (
        <div className="mt-2 grid grid-cols-2 gap-3">
          {PHOTO_SLOTS.map(({ type, label }) => {
            const url = urlFor(type);
            return (
              <div
                key={type}
                className="rounded border border-slate-200 bg-slate-50 p-2"
              >
                <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
                {url ? (
                  <img
                    src={url}
                    alt={`${label} photo`}
                    className="mt-1 h-32 w-full rounded object-cover"
                  />
                ) : (
                  <div className="mt-1 flex h-32 w-full items-center justify-center rounded bg-slate-100 text-xs text-slate-400">
                    No photo on file
                  </div>
                )}
                {canUpload && (
                  <button
                    type="button"
                    onClick={() => openFilePicker(type)}
                    disabled={busyType !== null}
                    className="mt-2 rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                  >
                    {busyType === type ? 'Uploading…' : url ? 'Replace' : 'Upload'}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      <input
        ref={fileInputRef}
        type="file"
        accept={ACCEPTED_TYPES.join(',')}
        className="hidden"
        onChange={(e) => void handleFileChange(e)}
      />
    </section>
  );
}