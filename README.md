# PPLS-CARE

**PPLS-CARE** (Centralized Admissions, Receivables, and Engagement Information System)
is a cloud-based, MACH-style (Microservices, API-first, Cloud-native SaaS, Headless)
information system for a K-12 school. It centralizes the workflow from prospective
inquiry through enrollment, student sub-ledger and digital proof-of-payment
reconciliation, and parent engagement. Three domain-bounded FastAPI microservices
(Admissions, Billing/Receivables, Parent Engagement) run on scale-to-zero Azure
Container Apps, unified through Azure API Management with asynchronous Azure Event
Grid choreography, backed by one Azure Database for PostgreSQL (Flexible Server)
with three isolated schemas, and paired with a decoupled React + TypeScript
frontend on Azure Static Web Apps.

## Project status

> **73 of 73** prompts done — **All phases complete**. Per-prompt tracking lives in
> `References/MODULE_PROMPTS_Qwen3.8-27B-UD-IQ3_S.md` (in the parent `PPLS-CARE/` repo).

| Phase | Scope | Status |
|---|---|---|
| 0 | Repository scaffolding | ✅ 6/6 |
| 1 | Database DDL | ✅ 4/4 |
| 2 | OpenAPI contracts | ✅ 4/4 |
| 3 | admissions-svc | ✅ 8/8 |
| 4 | billing-svc | ✅ 11/11 |
| 5 | engagement-svc | ✅ 7/7 |
| 6 | Frontend (React/TS/Tailwind) | ✅ 9/9 |
| 7 | Azure Bicep infra | ✅ 6/6 |
| 8 | CI/CD (GitHub Actions) | ✅ 3/3 |
| 9 | Testing & QA | ✅ 15/15 |

**CI/CD (Phase 8)** — `.github/workflows/ci.yml` (P-8.1) runs `ruff` lint + `pytest` (shared `ppls_core` + all three service `requirements.txt`) + the frontend `npm run build` on PR and push to `main` (pinned `ruff==0.17.6`, `pytest==8.4.1`). `.github/workflows/contract.yml` (P-8.2) is a Schemathesis contract-test job: it starts a `postgres:16` service, seeds `infra/db/{001,002,003,005,007,008,009}*.sql`, starts the three services (ephemeral uvicorn with dummy Event Grid/Blob env + the real DB), waits for `/healthz`, and runs `python -m pytest tests/contract -v`. The tests (`tests/contract/test_contract.py`) validate every spec statically (`schemathesis.openapi.from_path`) and run Schemathesis `--phases=coverage` live against each service; `response_schema_conformance` is off (the admissions envelope wraps payloads the specs don't yet model) and two spec/implementation deviations (`transitionLeadStatus`, `listAnnouncements`) are excluded via `--exclude-operation-id` (tracked in `KNOWN_DEVIATION_OPS`). `.github/workflows/cd.yml` (P-8.3) is the CD pipeline, triggered on push to `main` (plus `workflow_dispatch`): it logs in via an OIDC federated credential (no long-lived Azure secrets in GitHub), builds and pushes the three service images to GitHub Container Registry tagged with the git SHA (`ghcr.io/<owner>/ppls-care-{admissions,billing,engagement}:${{ github.sha }}`, build context = repo root), runs `az bicep build` on `infra/main.bicep` as a compile gate, then `az deployment group create` with `infra/params/cd.parameters.json` (all `deploy*` toggles `true`, so the Static Web App frontend deploys in the same ARM deployment) — `imageRepo`/`imageTag` are overridden per run and `pgAdminPassword`/`registryPassword` (a GHCR PAT with `read:packages`) are injected from GitHub Actions secrets at runtime.

**Testing & QA (Phase 9)** — `.github/workflows/qa.yml` (P-9.1) spins up a `postgres:16` service, seeds the schema DDL + DB roles (`infra/db/{001,002,003,005,007,008,009,004}*.sql`), starts the three services (ephemeral uvicorn at `:8000/:8001/:8002`), waits for `/healthz`, and runs `python -m pytest tests/qa -v` with `PPLS_QA_REQUIRE_LIVE=1`. `tests/qa/` holds one focused acceptance test per manuscript QA item (QA-01 … QA-13), named `test_qaNN_<area>.py`; each is a live-service test that skips when its service is unreachable (fails under the CI flag), mirroring `tests/contract`. QA-01 (`test_qa01_inquiry.py`) covers the public inquiry intake: valid → 201 + tracking UUID, invalid → 422, and the 10 req/min rate limit → 429. QA-02 (`test_qa02_enroll.py`) covers enrollment: enrolling a lead (staff JWT) creates an `Active` student and emits the `admissions.student.enrolled` event, asserted against an in-process mock Event Grid topic endpoint (the workflow points the service's `EVENTGRID_TOPIC_ENDPOINT` at it) so the payload is checked. QA-03 (`test_qa03_sas.py`) covers document SAS URLs: a Principal/Admin download of an existing document returns a read-only Azure Blob SAS URL (container `ppls-docs`, `sp` includes `r` but not `w`/`d`, expiry ~1 h), a non-staff role → 403, and a missing document → 404. QA-04 (`test_qa04_ledger.py`) covers the ledger read endpoint: the student's own parent (JWT `oid` matching the student's guardian) gets 200 with `total_due`/`balance`/`ledger_status` and `installments` (one `Paid` row per Verified payment plus a trailing `Unpaid` row equal to the balance), a non-guardian parent → 403 (owner-only read), a disallowed role → 403, and an unknown student → 404. QA-05 (`test_qa05_verify.py`) covers payment verification: verifying a `Pending` payment (`PATCH /v1/billing/payments/{id}/verify`, Principal/Admin or Admin/Finance) decrements the ledger `balance` by `amount_paid` (NUMERIC(10,2), floored at 0) and emits the `billing.payment.verified` event (observed via the same in-process mock Event Grid endpoint), while a wrong role → 403, a missing payment → 404, and re-verifying an already-`Verified` payment → 409. QA-06 (`test_qa06_cashflow.py`) covers cash-flow aggregation: `GET /v1/billing/cashflow?from=&to=` (Principal/Admin or Admin/Finance) returns `collections` (SUM of `amount_paid` over `Verified` payments in the window — Pending/Rejected never count), `expenses` (SUM of expenses in the window), and `cashflow` = collections − expenses (NUMERIC(10,2), serialized as strings); a reversed `from`/`to` window is normalized (swapped) and echoed back, a missing window → 422, a wrong role → 403, and no token → 401. QA-07 (`test_qa07_announcement.py`) covers announcement broadcast: `POST /v1/engagement/announcements` (Principal/Admin/Teacher) returns a 201 echo of the announcement with `posted_by_role` recorded from the JWT (engagement-svc has no PPLS-CARE envelope — raw `AnnouncementOut` JSON, FastAPI `{"detail": ...}` errors); the broadcast is scoped to exactly the `target_audience` ('Kinder 1 Parents', not 'All Parents'), asserted in the response and against the Postgres row; and the notification dispatch side-effect is verified by driving `services/notify.py` in-process — the default ACS stub and the selectable Android FCM gateway provider each dispatch to exactly the target audience with status `dispatched`, asserted for both 'All Parents' and per-level; no token → 401, a non-staff role → 403, and an invalid payload → 422. QA-08 (`test_qa08_feedback.py`) covers the feedback lifecycle: an Enrolled Parent submits via `POST /v1/engagement/feedback` → 201 with the row starting `Open` (`guardian_ref_id` taken from the JWT claim, never the request body — a token without the claim → 401, and a body-spoofed `guardian_ref_id` is ignored), a Principal/Admin or Admin/Finance reply via `PATCH /v1/engagement/feedback/{id}` moves it `Open` → `Answered` with `admin_reply` set (asserted in the response and against the Postgres row), replying to an unknown id → 404 and to a `Closed` row → 409, and the `GET /v1/engagement/feedback` list is role-gated (Enrolled Parent/Teacher → 403, staff → 200 newest-first); no token → 401, a non-parent role → 403, and an invalid payload → 422. QA-09 (`test_qa09_db_roles.py`) covers least-privilege DB roles (DB-level, no HTTP): connecting directly to Postgres as each of the three LOGIN roles from `infra/db/004_roles.sql` (`admissions_svc_role`, `billing_svc_role`, `engagement_svc_role`), each role reads/writes its own schema (count on its own tables; an INSERT→verify→DELETE round-trip on a standalone row) while any cross-schema `SELECT`/`INSERT` raises `InsufficientPrivilege` (SQLSTATE 42501, "permission denied for schema ..."); the workflow now applies `004_roles.sql` last in the seed step (so its ALL-TABLES grants cover every table) using the `*_SVC_PASSWORD` env vars.
QA-10 (`test_qa10_e2e.py`) covers the end-to-end enrollment→ledger→verification flow: it drives the full cross-service journey (inquiry → enroll → `StudentEnrolled` → ledger created → proof upload → verify → `PaymentVerified` → parent notification), acting as the Event Grid broker (the module captures each published event from the in-process mock topic endpoint and forwards it to the consumer webhook that would receive it in production), and asserts the whole chain plus the NUMERIC(10,2) balance (10,200.00 → 8,200.00 after a 2,000.00 payment), that verification produces no receipt artifact (official receipts are BIR-issued paper receipts photographed and uploaded by staff — QA-13 — so the payment carries no `receipt_blob_path` until then), and the parent notification dispatch. QA-11 (`test_rbac_matrix.py`) covers the RBAC matrix: 5 roles × 25 non-SAS endpoints across all three services — allowed roles pass the RBAC gate (not 401/403), denied roles are rejected with 403, unauthenticated requests to non-public endpoints are rejected with 401, and the single public endpoint (POST /v1/admissions/inquiries) is exercised with no auth header. QA-12 (`test_qa12_student_photos.py`) covers student photos: headshot/full-body SAS URLs, staff-only upload, and the 401/403/404/422 gates. QA-13 (`test_qa13_receipt_photos.py`) covers the BIR receipt photo upload (P-4.10, revised): staff-only multipart upload (jpeg/png/webp, ≤ 5 MB) validated with 422 **before** the blob store is touched, `GET .../receipt` returning a read-only ~1 h SAS URL for the `ppls-receipts` container, 404s for unknown payments / no photo on file, and the `receipt_blob_path`/`receipt_uploaded_by`/`receipt_uploaded_at` audit fields on the staff payments list. `.github/workflows/security.yml` (P-9.12) runs an OWASP ZAP baseline scan against all three services: it spins up the same Postgres 16 + service stack as `qa.yml`, then invokes `zaproxy/action-baseline-v2@v0.12.0` with `fail_on: "High,Critical"` and the scan configuration from `tests/security/zap_baseline.conf` (three service targets, Bearer JWT auth context, Default Policy active scan, `/healthz` excluded); the ZAP HTML+JSON report is uploaded as a `zap-baseline-report` artifact (30-day retention). `tests/perf/locustfile.py` (P-9.13) is a Locust load-test scenario targeting the three gateway endpoints (POST inquiry, GET ledger, PATCH verify) with a `FastHttpUser` (3 equally-weighted tasks, `wait_time=between(1,3)`); an `@events.quitting.add_listener` asserts at exit that cold Container Apps wake < 4 s, warm p95 < 2 s, and zero HTTP 5xx were observed (`PPLS_PERF_SKIP_COLD=1` gates the cold-wake check for local CI where services are pre-warmed). `tests/usability/sus_scoring.py` (P-9.14) implements the 10-item System Usability Scale (SUS) scoring: `score(responses)` computes the 0–100 SUS score from 10 Likert values (odd items `(r-1)*2.5`, even items `(5-r)*2.5`, clamped [0,100]); `score_mean`, `passes_release_gate(mean >= 75.0)`, and `interpret(score)` support multi-respondent aggregation and qualitative interpretation. `tests/usability/sus_survey.md` is the full questionnaire + runbook for administering the SUS to the 5 personas (Principal, Admin/Finance, Teacher, Enrolled Parent, Prospective Parent) with the release gate of mean SUS ≥ 75.0. `tests/release_gate.py` (P-9.15) is the release-gate aggregator: it evaluates 5 gates (QA JUnit XML, ZAP JSON, defect JSON, perf JSON, SUS JSON) from artefact files (env-var overridable paths), prints a pass/fail report, and exits non-zero if any gate fails; `--dry-run` prints the checklist without evaluating. `docs/release-checklist.md` documents each gate with thresholds, source, artefact format, and a sign-off table.

**admissions-svc** is fully built and verified: public inquiry intake, the staff-gated lead pipeline
(create / list / get / status-change), docs upload + SAS URLs, and the **enrollment endpoint**
(`POST /v1/admissions/leads/{lead_id}/enroll`) that creates the guardian + student rows, marks the lead
`Enrolled`, and emits the `admissions.student.enrolled` event for billing-svc (QA-02). Every endpoint is
idempotent (`Idempotency-Key`), returns the `{success, data | error}` envelope, and is gated by the shared
HS256 RBAC middleware.

**billing-svc** is complete (11 of 11 prompts): the app factory + `/healthz`, SQLAlchemy models, Pydantic schemas, the `StudentEnrolled` ledger-init consumer (idempotent, applies `sibling_disc_pct`), `GET /v1/billing/ledgers/{studentId}` (owner-gated), `POST /v1/billing/payments/proof` (creates a `Pending` payment without touching the balance), the **payment verify endpoint** (`PATCH /v1/billing/payments/{payment_id}/verify`) that marks a payment `Verified`/`Rejected`, decrements the ledger balance on verify (NUMERIC(10,2), floored at 0; status `Partially Paid`/`Paid`), guards re-verify with 409, and emits the `billing.payment.verified` event (QA-05), plus **expense entry** (`POST /v1/billing/expenses`, Principal/Admin, `amount` > 0, `recorded_by` from the JWT) and the **cash-flow endpoint** (`GET /v1/billing/cashflow?from=&to=`) that aggregates verified collections minus expenses over the window (QA-06), plus the **InvoiceDue scheduler** (`POST /v1/billing/jobs/invoice-due/run`, Principal/Admin) that scans open/partially-paid ledgers, flags past-due ones `Overdue`, and emits the `billing.invoice.due` event (`{ledger_id, student_ref_id, due_date, balance}`) for upcoming/overdue installments — due date is the ledger `created_at` (due at enrollment), since the billing schema has no installments table, plus the **BIR receipt photo upload** (P-4.10, revised): official receipts are BIR-issued paper receipts — the system never generates PDFs — so staff photograph the paper receipt and upload it via `POST /v1/billing/payments/{payment_id}/receipt` (multipart `file`; jpeg/png/webp, ≤ 5 MB, validated before the blob store is touched) into the `ppls-receipts` Blob container, persisting the `blob://` URI to `billing.payments.receipt_blob_path` with `receipt_uploaded_by`/`receipt_uploaded_at` audit columns, and `GET .../receipt` returns a read-only ~1 h SAS URL (QA-13), plus a **Dockerfile + local run** (same pattern as admissions-svc: repo-root build context, `PYTHONPATH=/app/shared`, port 8000, deps = admissions set + `python-multipart`; `docker build` succeeds and the container's `/healthz` → 200). Endpoints are gated by the shared HS256 RBAC middleware.

**engagement-svc** is complete (7 of 7 prompts): the app factory + `/healthz` (same pattern as
P-3.1: JSON request logging, CORS from shared settings, lifespan creating the async engine +
Event Grid publisher, uvicorn on port 8002), the SQLAlchemy models
`Announcement` → `engagement.announcements` and `Feedback` → `engagement.parent_feedback`
(`guardian_ref_id` a plain UUID, deliberately NOT a FK; `status` CHECK `Open`/`Answered`/`Closed`),
the Pydantic v2 schemas (`AnnouncementCreate`/`AnnouncementOut`,
`FeedbackCreate`/`FeedbackOut`/`FeedbackReply`, `FeedbackStatus` enum), and the
**announcement publish endpoint** (`POST /v1/engagement/announcements`, Principal/Admin/Teacher)
that inserts the row with `posted_by_role` from the authenticated JWT, then dispatches a push
notification to `target_audience` via the `NOTIFICATION_PROVIDER` env switch (`services/notify.py`
abstracts both providers — ACS stub default, Android FCM gateway stub — and records the dispatch
result as a structured log line), plus the **feedback endpoints** (`routers/feedback.py`):
`POST /v1/engagement/feedback` (Enrolled Parent; `guardian_ref_id` from the JWT claim, never the
body; row starts `Open`), `GET /v1/engagement/feedback` (Principal/Admin, Admin/Finance; newest
first), and `PATCH /v1/engagement/feedback/{id}` (same staff roles; sets `admin_reply` +
`status='Answered'`; 404 unknown, 409 already `Closed`), plus the **event consumers**
(`consumers/payments.py`, `POST /v1/engagement/events`, same Event Grid webhook pattern as
billing-svc): `billing.payment.verified` (Verified decisions only) → "payment received"
notification to the parent, `billing.invoice.due` → "installment due/overdue" reminder
(overdue when `due_date` < today), dispatched through the `NOTIFICATION_PROVIDER` stub
(audience = `student_ref_id`); idempotent per event id via the new
`engagement.processed_events` dedup table (`INSERT … ON CONFLICT (event_id) DO NOTHING`
before dispatch — re-delivered events never re-notify), plus a **Dockerfile + local run**
(same pattern as admissions/billing: repo-root build context, `PYTHONPATH=/app/shared`,
port 8000, deps = base set + `firebase-admin` + `azure-communication-email` +
`azure-identity`; `docker build` succeeds and the container's `/healthz` → 200).

**frontend** is scaffolded (P-6.1) with the API client + auth context (P-6.2) and the public
inquiry intake (P-6.3): a Vite +
React 19 + TypeScript app with Tailwind CSS v3 (base layout only — no business logic yet): a
role-aware sidebar (`src/components/Sidebar.tsx`) that filters nav items by role (roles mirror
`shared/ppls_core/rbac.py::Role`: principal, admin_finance, teacher, enrolled_parent,
prospective_parent), and the API base URL defined from the `VITE_API_BASE_URL` env var
(`src/config.ts`, `.env.example`; fallback `http://localhost:8000`). Auth (P-6.2):
`src/auth/AuthContext.tsx` holds the Entra External ID JWT and decodes the principal exactly as
`shared/ppls_core/dependencies.py::get_current_user` does (`oid`/`sub` → user id, `roles` claim →
role list); `useRequireRole(...roles)` gates UI on the current role; 401s from the API clear the
session. `src/api/client.ts` is a typed `fetch` wrapper with one function per
`openapi/gateway.yaml` operation (typed request/response schemas in `src/api/types.ts`); 401/403
surface as `ApiError` + auth events. The dev-only role switcher now mints a local unsigned JWT
(`mintDevToken`) so the real decode → role-gate pipeline runs without a live Entra tenant
(optional `VITE_DEV_AUTH_TOKEN` skips the dev sign-in screen). Routing (P-6.3):
`react-router-dom` serves the **public** inquiry intake form at `/`
(`src/pages/InquiryForm.tsx` — posts `InquiryCreate` to `POST /v1/admissions/inquiries`, inline
validation mirroring the gateway schema, success screen shows the tracking UUID per QA-01) and the
auth-gated staff shell (DevSignIn) at `/app`. Lead pipeline (P-6.4): the staff shell's "Leads" nav
item renders `src/pages/LeadPipeline.tsx` — a kanban of `GET /v1/admissions/leads` grouped by
`lead_status` (New Inquiry → School Tour → Pending Docs → Enrolled → Withdrawn); read access is
Principal/Admin/Teacher, and the per-card status dropdown (Principal/Admin only) calls
`PATCH /v1/admissions/leads/{lead_id}/status` and moves the card from the server-returned lead.
Enrollment (P-6.5): `src/pages/Enrollment.tsx` + `src/components/DocUpload.tsx` — lead
enrollment (`POST /v1/admissions/leads/{lead_id}/enroll`) plus required-docs upload with SAS
URL retrieval. My Ledger (P-6.6): `src/pages/Ledger.tsx` — role-gated ledger view with two
roster tables: **Current Students** (`enrollment_status = Active`) and **Previous Students**
(Inactive / Graduated / Withdrawn). Both are fed by the new `GET /v1/billing/ledgers/students`
(staff — Principal/Admin, Admin/Finance — see every student; an Enrolled Parent sees only
their own children, resolved server-side from the JWT `oid` via the guardian join), and each
row shows a ledger summary (school year, balance, status badge). Clicking a row loads that
student's ledger (`GET /v1/billing/ledgers/{studentId}`) — no UUID input anywhere; students
whose ledger does not exist yet show a "no ledger" notice. Installments
table and the proof-of-payment form (`POST /v1/billing/payments/proof`); the
balance is shown read-only until admin verification (QA-05). Finance views (P-6.7):
`src/pages/VerifyPayments.tsx` (`/billing/verify`) lists payments via the new staff endpoint
`GET /v1/billing/payments[?verification_sts=...]` (added to billing-svc as `staff_router` in
`routers/payments.py`) with Pending/Verified/Rejected/All filters and Verify/Reject buttons
calling `PATCH /v1/billing/payments/{id}/verify`, and `src/pages/CashFlow.tsx`
(`/billing/cashflow`) renders `GET /v1/billing/cashflow?from=&to=` as summary cards
(collections / expenses / net, sign-colored) plus a Tailwind bar comparison (no chart
library). Verified: `npm run build` exits 0
(tsc clean; Tailwind utilities compile into `dist/`), `npm test` passes (Vitest + Testing
Library: role-gated button renders/hides per the JWT `roles` claim; inquiry form shows inline
errors on invalid submit and the tracking UUID on success; `createInquiry` 201 round-trip against
a live stub HTTP server; lead pipeline groups leads by status with the status action hidden for
Teacher), and `npm run dev` serves the app on :5173. Engagement views (P-6.8):
`src/pages/Announcements.tsx` (`/announcements`) — staff-only composer (Principal, Admin/Finance,
Teacher) calling `POST /v1/engagement/announcements` with a title/body/audience form
(All Parents / Kinder 1–3; QA-07 note that publishing dispatches a notification to the audience);
the "published" list is session-local React state because the backend (P-5.4) implements only the
publish endpoint — no GET list endpoint exists yet. `src/pages/Feedback.tsx` (`/feedback`) —
role-gated: staff (Principal, Admin/Finance) get the list via `GET /v1/engagement/feedback` with
inline reply via `PATCH /v1/engagement/feedback/{id}` (reply input disabled for `Closed` rows,
matching the backend 409 guard; Open/Answered/Closed badges); Enrolled Parents get a category +
message form via `POST /v1/engagement/feedback` (`guardian_ref_id` is extracted server-side from
the JWT, never from the request body). Sidebar: the "Feedback" item now includes `enrolled_parent`.
Verified: `npm run build` exits 0. Deploy (P-6.9): `npm run build` runs `tsc --noEmit &&
vite build` and emits the static site to `frontend/dist/` (index.html + hashed assets). The
single API entry point is `VITE_API_BASE_URL` (see `frontend/.env.example`) — set it to the
Azure API Management gateway URL as a build argument / Static Web Apps environment variable in
production; it is inlined at build time by Vite. `frontend/public/staticwebapp.config.json`
(copied to the root of `dist/` by Vite) provides the Azure Static Web Apps SPA fallback (all
non-file routes rewrite to `/index.html` so
react-router deep links such as `/dashboard/ledger` survive a hard refresh); no SWA Functions
(`api_location`) are needed because the backend services are separate containers behind the
gateway. The real Bicep module for the Static Web App lands in Phase 7 —
`infra/staticwebapp.bicep` is a documented placeholder.

## Repository layout (monorepo)

```
ppls-care/
  services/
    admissions-svc/     # FastAPI microservice (domain: admissions)
    billing-svc/        # FastAPI microservice (domain: billing/receivables)
    engagement-svc/     # FastAPI microservice (domain: engagement)
  shared/
    ppls_core/          # shared Python package: config, db, events, rbac, models
  frontend/             # React + TS + Tailwind (Azure Static Web Apps)
  infra/                # Bicep modules for Azure
  .github/workflows/    # CI/CD
  openapi/              # OpenAPI 3.1 specs per service + unified gateway
  docs/                 # architecture, RBAC matrix, runbooks
  tests/                # cross-service integration + QA test harness
  docker/               # local container assets
```

## Infrastructure (Bicep)

`infra/main.bicep` is the root module; `infra/modules/network.bicep` (P-7.1) creates the
VNet, the app + data subnets, and the NSG rules; the root module also creates a single
Log Analytics workspace (`<prefix>-logs`, PerGB2018, 7-day retention, 1 GB/day ingest cap)
and wires it into the Container Apps environment for logs; `infra/modules/postgres.bicep` (P-7.2)
creates the PostgreSQL Flexible Server 16 (`<prefix>-pg`, `Standard_B1ms`/Burstable —
the cheapest compute tier; note that Flexible Server has **no dedicated $0 free offer**
like the legacy Single-Server V1 free tier, so this SKU is sized to fit Azure free
credits, and `az postgres flexible-server stop -g ppls-care-rg -n <prefix>-pg` pauses
compute billing when idle — storage still bills) and the `ppls-care` database,
gated by the `deployPostgres` parameter (default `false` until the Key Vault secrets
exist — P-7.5); `infra/modules/containerapps.bicep` (P-7.3) creates the Container Apps
environment (`<prefix>-cae`) plus the three service apps (admissions, billing, engagement)
with scale-to-zero (min 0 replicas), public FQDN endpoints, GHCR image pulls (`imageRepo`
+ `registryUsername`/`registryPassword`), and env vars resolved from
Key Vault references — gated by `deployContainerApps` (default `false`, same P-7.5
dependency); `infra/modules/eventgrid.bicep` (P-7.4) creates the Event Grid topic
(`<prefix>-events`) plus two WebHook subscriptions — `admissions.student.enrolled` →
billing-svc `POST /v1/billing/events`, and `billing.payment.verified`/`billing.invoice.due`
→ engagement-svc `POST /v1/engagement/events` — targeting the P-7.3 public FQDNs
(overridable via `billingEndpoint`/`engagementEndpoint` params), with the topic key
stored in Key Vault as `<prefix>-eventgrid-topic-key` (P-7.5) — gated by `deployEventGrid`
(default `false`); `infra/modules/storage.bicep` (P-7.5) creates the storage account
(`<prefix>`, `StorageV2`/`Standard_LRS`, SAS enabled, public access off) with the `docs`
+ `receipts` containers, `infra/modules/keyvault.bicep` (P-7.5) creates the Key Vault
(`<prefix>`, standard SKU, soft-delete 90d) holding the five secrets the P-7.3 apps
reference (`<prefix>-{admissions,billing,engagement}-dsn`, `<prefix>-eventgrid-topic-key`,
`<prefix>-blob-connection-string`) and emits the `az keyvault secret set` one-liner for the
CD pipeline, and `infra/modules/entra.bicep` (P-7.5) defines the 5 role claims (from
`shared/ppls_core/rbac.py`), emits the `az ad app create` one-liner for the External ID app,
and assigns it Contributor once `entraAppClientId` is known — all gated by
`deployStorageKeyVault` (default `false`). `infra/modules/apimgw.bicep` (P-7.6)
creates the Azure API Management gateway (`<prefix>-apim`, Consumption
tier — pay-per-call, free-tier eligible) — the single public API entry point — with an in-line policy that
validates the Entra External ID JWT (issuer + audience, JWK set fetched from
the Entra token endpoint), maps the `role` claim to the
`x-ms-client-Principal-Role` header, rate-limits the public inquiry endpoint
to 10 req/10s per client, and enables CORS for the Static Web Apps origin;
the three P-7.3 public Container Apps FQDNs are declared as backends and routed
by path prefix (`/v1/admissions/*`, `/v1/billing/*`, `/v1/engagement/*`) —
gated by `deployApiManagement` (default `false`; JWT validation is disabled
until the P-7.5 External ID app exists, `enableJwtValidation=false`);
`infra/modules/staticwebapp.bicep` (P-7.6) creates the Azure Static Web App
(`<prefix>-web`) hosting the Vite SPA from `frontend/` (build command
`npm run build`, artifact `frontend/dist/`, SPA fallback from
`frontend/public/staticwebapp.config.json`) with `VITE_API_BASE_URL` set to
the APIM gateway URL — gated by `deployStaticWebApp` (default `false`);
`infra/modules/invoice_due_timer.bicep` (P-7.6) creates a Consumption-plan
Azure Functions app (`<prefix>-invoice-due`) with a timer trigger (every 30
minutes) that POSTs to the billing-svc endpoint
`POST /v1/billing/jobs/invoice-due/run` (P-4.9) with a client-credentials
JWT from the P-7.5 External ID app — gated by `deployInvoiceDueTimer`
(default `false`). `infra/params/main.parameters.json` holds the deployment values (default
region `eastasia`, prefix `ppls-care`, VNet `10.1.0.0/16` with app `10.1.1.0/24` + data
`10.1.2.0/24`). The CD pipeline (P-8.3) lives in `.github/workflows/cd.yml` and deploys via
`infra/params/cd.parameters.json` (all `deploy*` toggles `true`).
`infra/staticwebapp.bicep` is a documented pointer to
`infra/modules/staticwebapp.bicep` (P-7.6).

```sh
az bicep build --file infra/main.bicep
az deployment group create --resource-group ppls-care-rg \
  --template-file infra/main.bicep --parameters infra/params/main.parameters.json
```

`infra/db/` holds the SQL migrations (`001`–`005`) and `infra/deploy/` holds the legacy
ARM templates used to provision the initial PostgreSQL server.

## Quick start

```sh
make install      # install workspace dependencies
make test         # run test suites
make lint         # run linters
make up-local     # start the local stack
```

See `docs/` for architecture notes, the RBAC matrix, and runbooks.
