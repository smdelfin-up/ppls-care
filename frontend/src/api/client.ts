/**
 * Typed fetch client (P-6.2) against `openapi/gateway.yaml`.
 *
 * - Base URL: `VITE_API_BASE_URL` (see `src/config.ts`).
 * - Auth: bearer token from the token store (populated by AuthContext).
 * - 401 -> emits `unauthorized` (AuthContext clears the session) + ApiError.
 * - 403 -> emits `forbidden` + ApiError (backend audit-logs the denial).
 * - Other non-2xx -> ApiError with the FastAPI `detail` when present.
 */
import { getAuthToken, emitAuthEvent } from '../auth/tokenStore';
import { API_BASE_URL } from '../config';
import type {
  AnnouncementCreate,
  AnnouncementOut,
  CashFlow,
  DocUploadResult,
  FeedbackCreate,
  FeedbackOut,
  FeedbackReply,
  Guardian,
  InquiryCreate,
  Lead,
  LeadEnroll,
  LeadStatus,
  Ledger,
  LedgerStudent,
  Payment,
  PaymentDecision,
  ProofSubmit,
  ReceiptUploadResult,
  ReceiptView,
  SasUrl,
  Student,
  StudentBio,
  StudentPhotoType,
  StudentPhotoUploadResult,
  StudentPhotos,
  VerificationStatus,
} from './types';

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(status === 0 ? `network error: ${detail}` : `API ${status}: ${detail}`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

interface ApiFetchOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  query?: Record<string, string | undefined>;
}

/**
 * admissions-svc wraps every 2xx JSON response in the PPLS-CARE envelope
 * (`{success, data, request_id}` — see services/admissions-svc/middleware.py);
 * billing-svc and engagement-svc return raw payloads. Unwrap only when the
 * body carries the full envelope signature, so raw responses (arrays, plain
 * objects without `request_id`) pass through untouched.
 */
function unwrapEnvelope<T>(body: unknown): T {
  if (
    body !== null &&
    typeof body === 'object' &&
    !Array.isArray(body) &&
    'success' in body &&
    'data' in body &&
    'request_id' in body
  ) {
    return (body as { data: T }).data;
  }
  return body as T;
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const { method = 'GET', body, query } = options;

  let url = `${API_BASE_URL}${path}`;
  if (query) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined) params.set(key, value);
    }
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }

  const headers: Record<string, string> = {};
  const token = getAuthToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';

  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(0, err instanceof Error ? err.message : String(err));
  }

  if (res.status === 401) {
    emitAuthEvent('unauthorized');
    throw new ApiError(401, 'unauthenticated');
  }
  if (res.status === 403) {
    emitAuthEvent('forbidden');
    throw new ApiError(403, 'forbidden');
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = (await res.json()) as {
        detail?: unknown;
        error?: { message?: unknown };
      };
      if (typeof data.detail === 'string') {
        detail = data.detail;
      } else if (data.error && typeof data.error.message === 'string') {
        // admissions-svc error envelope: {success: false, error: {code, message}, request_id}
        detail = data.error.message;
      } else {
        detail = JSON.stringify(data);
      }
    } catch {
      /* non-JSON error body: keep statusText */
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) return undefined as T;
  return unwrapEnvelope<T>(await res.json());
}

/** Typed endpoints — one per `openapi/gateway.yaml` operation. */
export const api = {
  // admissions
  createInquiry: (body: InquiryCreate) =>
    apiFetch<{ lead_id: string }>('/v1/admissions/inquiries', { method: 'POST', body }),
  listLeads: (params: { lead_status?: LeadStatus } = {}) =>
    apiFetch<Lead[]>('/v1/admissions/leads', { query: { lead_status: params.lead_status } }),
  transitionLeadStatus: (leadId: string, body: { lead_status: LeadStatus }) =>
    apiFetch<Lead>(`/v1/admissions/leads/${leadId}/status`, { method: 'PATCH', body }),
  enrollLead: (leadId: string, body: LeadEnroll) =>
    apiFetch<Student>(`/v1/admissions/leads/${leadId}/enroll`, { method: 'POST', body }),
  getDocSasUrl: (docId: string) => apiFetch<SasUrl>(`/v1/admissions/docs/${docId}/sas`),
  uploadDoc: (form: FormData, params: { guardian_id: string; doc_type: string }) =>
    apiFetch<DocUploadResult>('/v1/admissions/leads/documents', {
      method: 'POST',
      body: form,
      query: { guardian_id: params.guardian_id, doc_type: params.doc_type },
    }),
  /** Student Bios roster — bio + guardian details; every student for staff, own children for parents. */
  listStudentBios: () => apiFetch<StudentBio[]>('/v1/admissions/students'),
  /** Student photos — read-only SAS URLs (~1 h) for headshot + full body; nulls when not on file. */
  getStudentPhotos: (studentId: string) =>
    apiFetch<StudentPhotos>(`/v1/admissions/students/${studentId}/photos`),
  /** Upload/replace a student photo (staff only; jpeg/png/webp, max 5 MB). */
  uploadStudentPhoto: (form: FormData, params: { studentId: string; photoType: StudentPhotoType }) =>
    apiFetch<StudentPhotoUploadResult>(`/v1/admissions/students/${params.studentId}/photos`, {
      method: 'POST',
      body: form,
      query: { photo_type: params.photoType },
    }),
  /** Guardians roster — contact details + enrolled children; all guardians for staff, own record for parents. */
  listGuardians: () => apiFetch<Guardian[]>('/v1/admissions/guardians'),

  // billing
  getLedger: (studentId: string) => apiFetch<Ledger>(`/v1/billing/ledgers/${studentId}`),
  /** My Ledger roster — every student for staff, own children for parents (no UUID input). */
  listLedgerStudents: () => apiFetch<LedgerStudent[]>('/v1/billing/ledgers/students'),
  /** Parent's own child ledger(s) — resolved server-side from the JWT (no UUID input). */
  getMyLedgers: () => apiFetch<Ledger[]>('/v1/billing/ledgers/me'),
  submitProof: (body: ProofSubmit) =>
    apiFetch<Payment>('/v1/billing/payments/proof', { method: 'POST', body }),
  verifyPayment: (paymentId: string, body: { decision: PaymentDecision }) =>
    apiFetch<Payment>(`/v1/billing/payments/${paymentId}/verify`, { method: 'PATCH', body }),
  listPayments: (params: { verification_sts?: VerificationStatus } = {}) =>
    apiFetch<Payment[]>('/v1/billing/payments', {
      query: { verification_sts: params.verification_sts },
    }),
  /**
   * Upload/replace the photo of the BIR-issued paper receipt (staff only;
   * jpeg/png/webp, max 5 MB). Form field: `file`.
   */
  uploadReceipt: (paymentId: string, form: FormData) =>
    apiFetch<ReceiptUploadResult>(`/v1/billing/payments/${paymentId}/receipt`, {
      method: 'POST',
      body: form,
    }),
  /** Read-only SAS URL (~1 h) for the payment's receipt photo (staff only). */
  getReceipt: (paymentId: string) =>
    apiFetch<ReceiptView>(`/v1/billing/payments/${paymentId}/receipt`),
  getCashFlow: (from: string, to: string) =>
    apiFetch<CashFlow>('/v1/billing/cashflow', { query: { from, to } }),

  // engagement
  publishAnnouncement: (body: AnnouncementCreate) =>
    apiFetch<AnnouncementOut>('/v1/engagement/announcements', { method: 'POST', body }),
  listAnnouncements: () => apiFetch<AnnouncementOut[]>('/v1/engagement/announcements'),
  submitFeedback: (body: FeedbackCreate) =>
    apiFetch<FeedbackOut>('/v1/engagement/feedback', { method: 'POST', body }),
  listFeedback: () => apiFetch<FeedbackOut[]>('/v1/engagement/feedback'),
  replyFeedback: (feedbackId: string, body: FeedbackReply) =>
    apiFetch<FeedbackOut>(`/v1/engagement/feedback/${feedbackId}`, { method: 'PATCH', body }),
};
