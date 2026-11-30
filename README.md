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

## Quick start

```sh
make install      # install workspace dependencies
make test         # run test suites
make lint         # run linters
make up-local     # start the local stack
```

See `docs/` for architecture notes, the RBAC matrix, and runbooks.
