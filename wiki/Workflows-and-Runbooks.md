# Workflows and Runbooks

## Local developer workflow

1. Install the prerequisites and dependencies in [Getting Started](Getting-Started.md).
2. Apply the database schema and demo seed:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\infra\db\apply_seed.ps1
   ```
3. Start the stack:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
     -Python .\.venv\Scripts\python.exe
   ```
4. Check `http://127.0.0.1:8000/healthz`, `http://127.0.0.1:8001/healthz`, and `http://127.0.0.1:8002/healthz`. The frontend runs at `http://localhost:5173`.

`run-local.ps1` writes service stdout/stderr logs under `logs/`. It starts the database through `infra/db/apply_seed.ps1` only when the expected container is not running; apply the seed script yourself when a running database still needs schema/seed initialization.

## Common tasks

### Apply schema and seed

Use [`infra/db/apply_seed.ps1`](../infra/db/apply_seed.ps1) for local PostgreSQL. It applies the numbered DDL and demo seed; it skips optional service-role creation. The script is designed for repeat use.

For an Azure PostgreSQL server, [`scripts/reseed-db.ps1`](../scripts/reseed-db.ps1) applies schema updates, optional roles, and seed data. It requires `psql` and prompts for the administrator password. Review its parameters before use; it modifies the target database.

### Run checks

- Python unit tests: `python -m pytest`
- Python lint: `ruff check .`
- QA tests: `python -m pytest tests/qa -v` (requires the live stack)
- Contract tests: `python -m pytest tests/contract -v` (requires the live stack)
- Frontend tests/build: from `frontend/`, `npm test` and `npm run build`

The CI workflows define the automated baselines in [`.github/workflows/`](../.github/workflows/).

### Follow the enrollment-to-payment flow

1. Submit an inquiry through the public admissions route.
2. A staff role advances the lead and enrolls it.
3. Admissions publishes `admissions.student.enrolled`; billing consumes it and initializes a ledger.
4. Submit proof of payment. The record remains Pending until a staff member verifies or rejects it.
5. Verification may update the ledger and publishes `billing.payment.verified`; engagement handles notification events.

For event names, webhook routes, and payload models, see [Architecture](Architecture.md) and [API and Data Models](API-and-Data-Models.md).

## Troubleshooting

| Symptom | Checks |
|---|---|
| A service fails during startup | Confirm all required shared settings are present; inspect the matching `logs\<service>-svc.err.log` and `.log` files. |
| Health check does not return 200 | Confirm the service is listening on its expected port and PostgreSQL is ready; the launcher waits up to 60 seconds and reports services still pending. |
| Database connection fails | Check that `ppls-postgres` is running, the database is named `ppls_care`, and the `DATABASE_URL` uses the intended host/port/user. |
| Browser request fails/CORS error | Check `CORS_ORIGINS` includes the frontend origin and that `VITE_API_BASE_URL` points to a reachable API entry point. |
| Event-triggered behavior is absent locally | The local launcher supplies dummy Event Grid and blob settings. Use a configured local mock or real Azure integration for operations that publish/consume events or access blobs. |
| Repeated POST has unexpected replay behavior | Admissions idempotency is in memory unless `REDIS_URL` is set; an `Idempotency-Key` cache entry lasts 24 hours. |

**TODO:** document a supported local Event Grid emulator/mock workflow if one is added; test workflows currently use an in-process mock endpoint.

## Deployment notes

- CI runs Python lint/tests and the frontend build on pull requests and pushes to `main`.
- CD is defined in [`.github/workflows/cd.yml`](../.github/workflows/cd.yml): it builds the three service images, compiles `infra/main.bicep`, deploys the resource group, and deploys the invoice timer function. Azure login uses GitHub OIDC.
- Infrastructure is parameterized through [`infra/params/cd.parameters.json`](../infra/params/cd.parameters.json) and [`infra/main.bicep`](../infra/main.bicep). Cloud deployment requires the GitHub variables/secrets listed in the workflow; do not copy secret values into this wiki.
- The timer function is configured for a 30-minute schedule and calls `POST /v1/billing/jobs/invoice-due/run`.
- The existing [`MIGRATION-RUNBOOK.md`](../MIGRATION-RUNBOOK.md) describes the account migration procedure. Verify current Azure subscription, resource names, and deployment settings before following environment-specific steps.

**TODO:** document a repeatable non-production deployment and rollback procedure with current environment owners/approvals; these details cannot be established from application source alone.
