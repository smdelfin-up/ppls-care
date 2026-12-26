# PPLS-CARE

PPLS-CARE is a school information system focused on admissions, receivables, and parent engagement. The application code and this wiki are in the project repository root.

The running application consists of three FastAPI services, a React + TypeScript web client, PostgreSQL, and Azure integrations. The service contracts are grouped under `/v1/admissions`, `/v1/billing`, and `/v1/engagement`. The implementation and infrastructure are the source of truth; project claims that cannot be confirmed there are marked TODO.

## Domain scope

- **Admissions:** public inquiries, lead tracking, enrollment, student and guardian rosters, and document/photo storage.
- **Billing and receivables:** student ledgers, payment proof and verification, receipt photos, expense entry, cash-flow reporting, and invoice-due events.
- **Engagement:** parent-facing announcements, notifications, and feedback/replies.
- **Web application:** public inquiry intake and role-aware staff/parent screens.

The repository does not establish that PPLS-CARE replaces every function of a school information system. **TODO:** document any additional in-scope school operations if they are implemented.

## Glossary

| Term | Meaning in this codebase |
|---|---|
| Lead | A prospective enrollment record in `admissions.inquiry_leads`; statuses are New Inquiry, School Tour, Pending Docs, Enrolled, and Withdrawn. |
| Guardian | Parent/contact record in `admissions.guardians`, linked to an Entra user ID. |
| Student | Enrolled child record in `admissions.students`. |
| Ledger | A student's receivables record in `billing.student_ledgers`; money is stored as `NUMERIC(10,2)`. |
| Payment proof | A submitted payment record initially marked Pending; a staff verification action changes its status and can update the ledger balance. |
| Receipt photo | Staff-uploaded image of the paper receipt; the service stores a Blob URI and returns a short-lived read URL. |
| Domain event | An Event Grid message published by one service and handled by another, such as `admissions.student.enrolled`. |
| SAS URL | A time-limited Azure Blob Storage URL generated for reading a stored document or photo. |
| Role | One of `principal`, `admin_finance`, `teacher`, `enrolled_parent`, or `prospective_parent`, carried in the JWT `roles` claim. |

## Wiki

- [Architecture](Architecture.md) — services, storage, and event/data flows
- [Getting Started](Getting-Started.md) — prerequisites, configuration, local run, and tests
- [API and Data Models](API-and-Data-Models.md) — implemented routes and principal schemas
- [Workflows and Runbooks](Workflows-and-Runbooks.md) — common developer/operator procedures

## Source references

- [`README.md`](../README.md)
- [`openapi/`](../openapi/)
- [`infra/db/`](../infra/db/)
- [`scripts/`](../scripts/)
