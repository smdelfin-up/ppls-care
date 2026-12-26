# Architecture

## Components

| Component | Responsibility | Code |
|---|---|---|
| Web client | React 19 + TypeScript/Vite application; typed API client and role-aware screens. | [`frontend/src/`](../frontend/src/) |
| Admissions service | Inquiry, lead, enrollment, student/guardian roster, and document/photo operations. | [`services/admissions-svc/`](../services/admissions-svc/) |
| Billing service | Ledgers, payments, verification, receipts, expenses, cash flow, and invoice-due scanning. | [`services/billing-svc/`](../services/billing-svc/) |
| Engagement service | Announcements, feedback, and notifications from announcements and billing events. | [`services/engagement-svc/`](../services/engagement-svc/) |
| Shared Python package | Settings, database helpers, JWT principal/RBAC, event publishing, blob operations, audit, and logging. | [`shared/ppls_core/`](../shared/ppls_core/) |
| PostgreSQL | One PostgreSQL database with `admissions`, `billing`, and `engagement` schemas; schema definitions are in SQL migrations. | [`infra/db/`](../infra/db/) |
| Azure resources | Bicep modules define networking, PostgreSQL, Container Apps, Event Grid, Blob Storage, Key Vault, API Management, Static Web Apps, and the invoice timer. | [`infra/main.bicep`](../infra/main.bicep) |

The web client uses a single `VITE_API_BASE_URL`. In the deployed architecture, the documented entry point is Azure API Management, which routes the three versioned path groups to their services. Local development starts the services independently on ports 8000, 8001, and 8002. **TODO:** confirm the intended local routing/proxy arrangement for frontend requests to all three services; the current frontend default is `http://localhost:8000`.

## Data and event flow

```mermaid
flowchart LR
    Browser[Browser / React frontend] -->|HTTPS JSON + bearer token| APIM[Azure API Management]
    APIM -->|/v1/admissions/*| Admissions[Admissions FastAPI]
    APIM -->|/v1/billing/*| Billing[Billing FastAPI]
    APIM -->|/v1/engagement/*| Engagement[Engagement FastAPI]

    Admissions -->|admissions schema| DB[(PostgreSQL)]
    Billing -->|billing schema| DB
    Engagement -->|engagement schema| DB
    Admissions -->|documents and student photos| Blob[(Azure Blob Storage)]
    Billing -->|receipt photos| Blob

    Admissions -->|admissions.student.enrolled| Events[Azure Event Grid]
    Events -->|webhook: /v1/billing/events| Billing
    Billing -->|billing.payment.verified / billing.invoice.due| Events
    Events -->|webhook: /v1/engagement/events| Engagement
    Engagement --> Notify[Notification provider]

    Timer[Azure Functions timer] -->|POST invoice-due job| Billing
```

### Main workflows

1. A prospective parent submits an inquiry to admissions. Staff can manage the lead; enrollment creates guardian/student records and publishes `admissions.student.enrolled`.
2. Billing consumes that event and initializes the student's ledger.
3. A parent or staff member submits proof of payment. The payment remains Pending until staff verifies or rejects it. A Verified decision updates the ledger and publishes `billing.payment.verified`.
4. Engagement consumes verified-payment and invoice-due events and dispatches notifications. It deduplicates consumed events by event ID.
5. Staff publish announcements; parents submit feedback; staff can reply to feedback.

Event names and handlers are implemented in [`services/admissions-svc/routers/enrollment.py`](../services/admissions-svc/routers/enrollment.py), [`services/billing-svc/consumers/enrolled.py`](../services/billing-svc/consumers/enrolled.py), [`services/billing-svc/routers/verify.py`](../services/billing-svc/routers/verify.py), and [`services/engagement-svc/consumers/payments.py`](../services/engagement-svc/consumers/payments.py).

## Identity and boundaries

The shared role names are `principal`, `admin_finance`, `teacher`, `enrolled_parent`, and `prospective_parent`. Route dependencies enforce role gates; parent-scoped queries use identity claims to limit access to their own children or guardian record.

`get_current_user` decodes a bearer token with audience checking and does not verify its signature in the service. Its code comment says signature verification is performed upstream by the API gateway. **TODO:** verify that the deployed API Management policy performs the stated signature validation and that direct service ingress cannot bypass it.

Database schemas are domain-separated. Cross-domain identifiers such as `billing.student_ledgers.student_ref_id` and `engagement.parent_feedback.guardian_ref_id` are plain UUID references rather than cross-schema foreign keys. Service-role grants are defined in [`infra/db/004_roles.sql`](../infra/db/004_roles.sql).
