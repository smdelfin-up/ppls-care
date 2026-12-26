# API and Data Models

The routes below are registered in the three FastAPI applications. The OpenAPI descriptions are in [`openapi/`](../openapi/); some implementation details can differ from those specs, so check both when changing an operation.

## API conventions

- Service routes use the `/v1/{domain}/...` prefixes.
- Protected routes expect `Authorization: Bearer <token>` and enforce roles in route dependencies. `POST /v1/admissions/inquiries` is public and rate-limited to 10 requests/minute per client IP.
- Admissions JSON responses are wrapped as `{success, data, request_id}` on success and `{success, error, request_id}` on errors. Billing and engagement return their route payloads directly.
- `/healthz` returns `{"status":"ok"}` on each service.
- Role labels in the tables are the values represented by the implementation: Principal/Admin (`principal`), Admin/Finance (`admin_finance`), Teacher (`teacher`), and Enrolled Parent (`enrolled_parent`).

## Admissions

Service: `admissions-svc`, local port `8000`.

| Method and path | Access | Purpose |
|---|---|---|
| `POST /v1/admissions/inquiries` | Public | Create an inquiry. Body: `name`, `contact`, `source`, `level_of_interest`; returns `lead_id`. |
| `GET /v1/admissions/leads` | Principal/Admin, Admin/Finance, Teacher | List leads; optional `lead_status`, `limit` (1–200, default 50), and `offset` (default 0). |
| `GET /v1/admissions/leads/{lead_id}` | Principal/Admin, Admin/Finance | Fetch one lead. |
| `PATCH /v1/admissions/leads/{lead_id}/status` | Principal/Admin, Admin/Finance | Change lead status; body accepts `lead_status` (legacy alias `status`). |
| `POST /v1/admissions/leads/{lead_id}/status` | Principal/Admin, Admin/Finance | Legacy status-update alias. |
| `POST /v1/admissions/leads/{lead_id}/enroll` | Principal/Admin, Admin/Finance | Create guardian/student and publish the enrollment event. |
| `POST /v1/admissions/leads/documents` | Principal/Admin, Admin/Finance | Multipart document upload; query: `guardian_id`, `doc_type`, optional `child_id`, `academic_year`, `semester`. |
| `GET /v1/admissions/leads/documents/{document_id}/download` | Principal/Admin, Admin/Finance | Return a short-lived document download URL. |
| `GET /v1/admissions/students` | Principal/Admin, Admin/Finance, Enrolled Parent | Student bio roster; parents see their own children. |
| `GET /v1/admissions/students/{student_id}/photos` | Principal/Admin, Admin/Finance, Enrolled Parent | Read URLs for student photos; parents are restricted to their own children. |
| `POST /v1/admissions/students/{student_id}/photos` | Principal/Admin, Admin/Finance | Upload/replace `headshot` or `fullbody` photo; jpeg/png/webp, at most 5 MB. |
| `GET /v1/admissions/guardians` | Principal/Admin, Admin/Finance, Enrolled Parent | Guardian roster; parents see their own record. |
| `GET /healthz` | No role dependency | Liveness probe. |

## Billing

Service: `billing-svc`, local port `8001`.

| Method and path | Access | Purpose |
|---|---|---|
| `GET /v1/billing/ledgers/students` | Principal/Admin, Admin/Finance, Enrolled Parent | Student/ledger summary roster; parent rows are owner-scoped. |
| `GET /v1/billing/ledgers/me` | Enrolled Parent | Return the caller's child ledgers. |
| `GET /v1/billing/ledgers/{student_id}` | Principal/Admin, Admin/Finance, Enrolled Parent | Read ledger and installment summary; parents may read their own child's ledger. |
| `POST /v1/billing/payments/proof` | Principal/Admin, Admin/Finance, Enrolled Parent | Submit payment proof; body: `ledger_id`, positive `amount_paid`, `payment_channel`, `proof_url`, optional `reference_no`. |
| `GET /v1/billing/payments` | Principal/Admin, Admin/Finance | List payments; optional `verification_sts` filter. |
| `PATCH /v1/billing/payments/{payment_id}/verify` | Principal/Admin, Admin/Finance | Set decision to `Verified` or `Rejected`; verified payment updates ledger balance and emits an event. |
| `POST /v1/billing/payments/{payment_id}/receipt` | Principal/Admin, Admin/Finance | Upload a paper-receipt photo (multipart `file`; jpeg/png/webp, max 5 MB). |
| `GET /v1/billing/payments/{payment_id}/receipt` | Principal/Admin, Admin/Finance | Return a short-lived receipt-photo URL and upload audit fields. |
| `POST /v1/billing/expenses` | Principal/Admin, Admin/Finance | Record an expense; `amount` must be positive. Actor is derived from the token. |
| `GET /v1/billing/cashflow?from=YYYY-MM-DD&to=YYYY-MM-DD` | Principal/Admin, Admin/Finance | Return verified collections, expenses, and net cash flow for the date window. |
| `POST /v1/billing/jobs/invoice-due/run` | Principal/Admin, Admin/Finance | Run invoice-due scan; body supports `now` and `upcoming_days` (default 30; range 1–365). |
| `POST /v1/billing/events` | Event Grid consumer | Handle the enrollment event and initialize a ledger. |
| `GET /healthz` | No role dependency | Liveness probe. |

## Engagement

Service: `engagement-svc`, local port `8002`.

| Method and path | Access | Purpose |
|---|---|---|
| `POST /v1/engagement/announcements` | Principal/Admin, Admin/Finance, Teacher | Publish announcement with `title`, `body`, optional `target_audience` (default `All Parents`). |
| `GET /v1/engagement/announcements` | Staff publisher roles or Enrolled Parent | List announcements; parents are scoped by audience and require a `student_level` claim. |
| `POST /v1/engagement/feedback` | Enrolled Parent | Submit feedback; `guardian_ref_id` comes from the token claim, not request data. |
| `GET /v1/engagement/feedback` | Principal/Admin, Admin/Finance | List feedback. |
| `PATCH /v1/engagement/feedback/{feedback_id}` | Principal/Admin, Admin/Finance | Reply and set status (`Answered` by default). |
| `POST /v1/engagement/events` | Event Grid consumer | Handle verified-payment and invoice-due events; deduplicates by event ID. |
| `GET /healthz` | No role dependency | Liveness probe. |

## Principal request/response types

Pydantic schemas are defined in each service's `schemas.py`; frontend types are in [`frontend/src/api/types.ts`](../frontend/src/api/types.ts).

| Model / enum | Important fields or values |
|---|---|
| `InquiryCreate` | `name`, `contact`, `source`, `level_of_interest` |
| `LeadStatus` | `New Inquiry`, `School Tour`, `Pending Docs`, `Enrolled`, `Withdrawn` |
| `EnrollmentStatus` | `Active`, `Inactive`, `Graduated`, `Withdrawn` |
| `LeadEnroll` | `guardian` (`full_name`, `mobile_no`, `email`, optional `relationship`, optional `home_address`), `student` (`full_name`, `dob`), `level_enrolled`, `school_year` |
| `StudentBioOut` | Student identity/name/date/level/status plus guardian contact fields and `has_headshot` / `has_fullbody` |
| `LedgerOut` | `ledger_id`, `student_ref_id`, `total_due`, `balance`, `ledger_status`, and `installments` |
| `PaymentOut` | `payment_id`, `ledger_id`, positive `amount_paid`, `payment_channel`, `verification_sts`, optional receipt/proof and audit fields |
| `PaymentChannel` | `Cash`, `GCash`, `Maya`, `Bank Transfer` |
| `VerificationStatus` | `Pending`, `Verified`, `Rejected` |
| `CashFlowOut` | `from_date`, `to_date`, `collections`, `expenses`, `cashflow` |
| `AnnouncementOut` | `announcement_id`, `title`, `body`, `target_audience`, `posted_by_role`, `published_at` |
| `FeedbackOut` | `feedback_id`, `guardian_ref_id`, `category`, `message`, `status`, optional `admin_reply`, `submitted_at` |

Billing `Money` values are non-negative `Decimal`s normalized to two decimal places. `ExpenseCreate.amount` and `ProofSubmit.amount_paid` must be greater than zero.

## Database schemas

| Schema | Representative tables | Data boundary |
|---|---|---|
| `admissions` | `inquiry_leads`, `guardians`, `students`, document records | Inquiry/enrollment lifecycle and student/guardian details. |
| `billing` | `fee_schedules`, `student_ledgers`, `payments`, `expenses` | Receivables and finance records; student reference is a UUID, not a cross-schema FK. |
| `engagement` | `announcements`, `parent_feedback`, `processed_events` | Broadcasts, feedback, and event-delivery deduplication. |

The response's `installments` are part of the billing API model. **TODO:** document their persistence/calculation contract if it changes; the base billing DDL defines no standalone installments table. Full schema definitions and later migrations are in [`infra/db/`](../infra/db/).
