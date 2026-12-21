# QA tests (Phase 9)

Focused acceptance tests, one file per manuscript QA item (QA-01 … QA-13),
named `test_qaNN_<area>.py`. Each file maps 1:1 to a Phase 9 prompt (P-9.1 …
P-9.11; QA-12/QA-13 are later extensions) and to the matching exit criterion
in the manuscript.

**Live-service tests.** Like `tests/contract`, the QA tests run against the
real services on their local dev ports (admissions :8000, billing :8001,
engagement :8002). A test file skips when its service is unreachable, unless
`PPLS_QA_REQUIRE_LIVE=1` (set by the `qa.yml` workflow), in which case a
missing service fails the run.

**CI.** `.github/workflows/qa.yml` seeds the schema DDL into a Postgres 16
service, starts the required service(s), and runs `pytest tests/qa`.

**Event capture.** Services publish domain events to their Event Grid topic
endpoint. In CI the workflow points that endpoint at an in-process mock
(`PPLS_MOCK_EVENTGRID_PORT`, default `9000`) that a QA module starts and
records, so tests can assert on emitted events (e.g. `StudentEnrolled`).

| File | QA item | Service |
| --- | --- | --- |
| `test_qa01_inquiry.py` | QA-01 Inquiry intake (201 / 422 / 429) | admissions |
| `test_qa02_enroll.py` | QA-02 Enrollment (student Active + StudentEnrolled event) | admissions |
| `test_qa03_sas.py` | QA-03 Document SAS download (read-only URL; 401/403/404) | admissions |
| `test_qa04_ledger.py` | QA-04 Ledger read (balance/status/installments; owner-only 403) | billing |
| `test_qa05_verify.py` | QA-05 Payment verify (balance decremented + PaymentVerified event; re-verify 409) | billing |
| `test_qa06_cashflow.py` | QA-06 Cash flow (verified collections − expenses over window; Pending excluded) | billing |
| `test_qa07_announcement.py` | QA-07 Announcement broadcast (201 echo + posted_by_role; 422/401/403) | engagement |
| `test_qa08_feedback.py` | QA-08 Feedback lifecycle (submit → Open; reply → Answered; list role-gated) | engagement |
| `test_qa09_db_roles.py` | QA-09 Least-privilege DB roles (own-schema read/write OK; cross-schema denied) | Postgres 16 (DB roles) |
| `test_qa10_e2e.py` | QA-10 E2E enrollment→ledger→verification (inquiry→enroll→ledger→proof→verify→PaymentVerified + parent notification; no receipt artifact — receipts are staff-uploaded, QA-13) | all three (admissions/billing/engagement) |
| `test_rbac_matrix.py` | QA-11 RBAC matrix (5 roles × 25 endpoints; allowed pass, denied 403, unauthenticated 401) | all three |
| `test_qa12_student_photos.py` | QA-12 Student photos (headshot/full-body SAS URLs; staff-only upload; 401/403/404/422 gates; roster flags) | admissions |
| `test_qa13_receipt_photos.py` | QA-13 BIR receipt photos (staff-only multipart upload; 422 validation pre-blob; read-only SAS; 401/403/404 gates; audit fields) | billing |
