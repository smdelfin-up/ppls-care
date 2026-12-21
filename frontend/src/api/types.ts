/**
 * Gateway API types (P-6.2) — mirror `openapi/gateway.yaml`
 * `components/schemas` 1:1. Keep in sync when the spec changes.
 */

export type LeadStatus =
  | 'New Inquiry'
  | 'School Tour'
  | 'Pending Docs'
  | 'Enrolled'
  | 'Withdrawn';

export interface InquiryCreate {
  name: string;
  contact: string;
  source: string;
  level_of_interest: string;
}

export interface Lead {
  lead_id: string;
  child_name: string;
  child_dob?: string;
  target_level?: string;
  parent_name?: string;
  contact_no?: string;
  email?: string | null;
  lead_status: LeadStatus;
  created_at: string;
  updated_at?: string;
}

export interface GuardianInput {
  full_name: string;
  mobile_no: string;
  email: string;
  relationship?: string;
  /** Optional home address captured at enrollment (nullable, max 250 chars). */
  home_address?: string | null;
}

export interface StudentInput {
  full_name: string;
  dob: string;
}

export interface LeadEnroll {
  guardian: GuardianInput;
  student: StudentInput;
  level_enrolled: string;
  school_year: string;
}

export type EnrollmentStatus = 'Active' | 'Inactive' | 'Graduated' | 'Withdrawn';

export interface Student {
  student_id: string;
  lead_id?: string;
  guardian_id?: string;
  full_name: string;
  dob?: string;
  level_enrolled: string;
  enrollment_status: EnrollmentStatus;
  enrolled_at?: string;
}

/**
 * One row of the Student Bios roster (`GET /v1/admissions/students`).
 * Staff (Principal/Admin, Admin/Finance) see every student; an Enrolled
 * Parent sees only their own children. Bio fields describe the student;
 * the guardian fields come from the joined `admissions.guardians` row.
 */
export interface StudentBio {
  student_id: string;
  full_name: string;
  dob: string;
  level_enrolled: string;
  enrollment_status: EnrollmentStatus;
  enrolled_at: string;
  guardian_full_name: string;
  guardian_relationship: string;
  guardian_mobile_no: string;
  guardian_email: string;
  /** Guardian's home address; null until captured (007 migration). */
  guardian_home_address?: string | null;
  /** True when a headshot photo is on file (008 migration). */
  has_headshot?: boolean;
  /** True when a full-body photo is on file (008 migration). */
  has_fullbody?: boolean;
}

/** Photo slot keys for the student photos endpoints (008 migration). */
export type StudentPhotoType = 'headshot' | 'fullbody';

/**
 * `GET /v1/admissions/students/{studentId}/photos` response — read-only
 * SAS URLs (~1 hour validity) for the student's photos; null when that
 * photo is not on file.
 */
export interface StudentPhotos {
  headshot_url?: string | null;
  fullbody_url?: string | null;
  expires_at: string;
}

/** `POST /v1/admissions/students/{studentId}/photos` response. */
export interface StudentPhotoUploadResult {
  student_id: string;
  photo_type: StudentPhotoType;
  file_path: string;
  file_size: number;
}

/**
 * One enrolled child of a guardian (`GET /v1/admissions/guardians`).
 */
export interface GuardianChild {
  student_id: string;
  full_name: string;
  level_enrolled: string;
  enrollment_status: EnrollmentStatus;
}

/**
 * One row of the Guardians roster (`GET /v1/admissions/guardians`).
 * Staff (Principal/Admin, Admin/Finance) see every guardian; an Enrolled
 * Parent sees only their own guardian record. `children` lists the
 * guardian's enrolled students (empty when none).
 */
export interface Guardian {
  guardian_id: string;
  full_name: string;
  mobile_no: string;
  email: string;
  relationship: string;
  /** Guardian's home address; null until captured (007 migration). */
  home_address?: string | null;
  created_at: string;
  children: GuardianChild[];
}

export interface SasUrl {
  url: string;
  expires_at: string;
}

/** POST /v1/admissions/leads/documents response (admissions-svc `routers/leads.py`). */
export interface DocUploadResult {
  document_id: string;
  doc_type: string;
  file_path: string;
  file_size: number;
}

export type LedgerStatus = 'Open' | 'Partially Paid' | 'Paid' | 'Overdue';

export type InstallmentStatus = 'Unpaid' | 'Paid' | 'Overdue';

export interface Installment {
  due_date: string;
  amount: number;
  status: InstallmentStatus;
}

export interface Ledger {
  ledger_id: string;
  student_ref_id: string;
  school_year?: string;
  level_name?: string;
  sibling_disc_pct?: number;
  total_due: number;
  balance: number;
  ledger_status: LedgerStatus;
  installments: Installment[];
  created_at?: string;
}

/**
 * One row of the My Ledger roster (`GET /v1/billing/ledgers/students`).
 * Staff see every student; an Enrolled Parent sees only their own children.
 * `enrollment_status === 'Active'` renders in the Current Students table,
 * the rest in Previous Students. Ledger fields are null when billing has
 * not created the ledger yet (`has_ledger === false`).
 */
export interface LedgerStudent {
  student_id: string;
  full_name: string;
  level_enrolled: string;
  enrollment_status: EnrollmentStatus;
  enrolled_at: string;
  has_ledger: boolean;
  ledger_status?: LedgerStatus | null;
  balance?: number | null;
  school_year?: string | null;
}

export type PaymentChannel = 'Cash' | 'GCash' | 'Maya' | 'Bank Transfer';

export type VerificationStatus = 'Pending' | 'Verified' | 'Rejected';

export interface ProofSubmit {
  ledger_id: string;
  amount_paid: number;
  payment_channel: PaymentChannel;
  proof_url: string;
  reference_no?: string;
}

export interface Payment {
  payment_id: string;
  ledger_id: string;
  amount_paid: number;
  payment_channel: PaymentChannel;
  reference_no?: string | null;
  proof_blob_url?: string | null;
  verification_sts: VerificationStatus;
  verified_by?: string | null;
  paid_at?: string;
  /** `blob://` URI of the staff-uploaded BIR paper receipt photo; null until uploaded. */
  receipt_blob_path?: string | null;
  /** Entra user id of the staff member who uploaded the receipt photo. */
  receipt_uploaded_by?: string | null;
  /** When the receipt photo was uploaded. */
  receipt_uploaded_at?: string | null;
}

/**
 * POST /v1/billing/payments/{paymentId}/receipt response (billing-svc
 * `routers/receipts.py`). PPLS official receipts are BIR-issued paper
 * receipts — staff photograph the paper receipt and upload the photo; this
 * is the persisted result.
 */
export interface ReceiptUploadResult {
  payment_id: string;
  receipt_blob_path: string;
  receipt_uploaded_by: string;
  receipt_uploaded_at: string;
}

/**
 * GET /v1/billing/payments/{paymentId}/receipt response (billing-svc
 * `routers/receipts.py`) — read-only SAS URL (~1 h) for the receipt photo.
 */
export interface ReceiptView {
  payment_id: string;
  receipt_blob_path: string;
  receipt_uploaded_by?: string | null;
  receipt_uploaded_at?: string | null;
  url: string;
  expires_at: string;
}

export type PaymentDecision = 'Verified' | 'Rejected';

/** GET /v1/billing/cashflow response (billing-svc `CashFlowOut`, QA-06). */
export interface CashFlow {
  from_date: string;
  to_date: string;
  collections: number;
  expenses: number;
  cashflow: number;
}

export interface AnnouncementCreate {
  title: string;
  body: string;
  target_audience?: string;
}

export interface AnnouncementOut {
  announcement_id: string;
  title: string;
  body: string;
  target_audience: string;
  posted_by_role: string;
  published_at: string;
}

export type FeedbackStatus = 'Open' | 'Answered' | 'Closed';

export interface FeedbackCreate {
  category?: string;
  message: string;
}

export interface FeedbackOut {
  feedback_id: string;
  guardian_ref_id?: string;
  category?: string;
  message: string;
  status: FeedbackStatus;
  admin_reply?: string | null;
  submitted_at?: string;
}

export interface FeedbackReply {
  admin_reply: string;
}