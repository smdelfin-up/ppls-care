# Getting Started

These instructions target the application repository in [`ppls-care/`](../). Run commands from that directory unless otherwise noted. The local stack launcher is Windows PowerShell-specific.

## Prerequisites

- Python 3.12 (the workspace version in `pyproject.toml`)
- Node.js 20 (the CI frontend build version)
- Docker Desktop with Docker Compose
- Git

## Install dependencies

From the app repository:

```powershell
Set-Location .\ppls-care
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install "ruff==0.17.6" "pytest==8.4.1" `
  -r services/admissions-svc/requirements.txt `
  -r services/billing-svc/requirements.txt `
  -r services/engagement-svc/requirements.txt
Set-Location .\frontend
npm ci
Set-Location ..
```

If PowerShell blocks activation, use the Python executable directly in the commands below (or follow your organization's execution-policy guidance).

## Environment variables

The shared service settings are defined in [`shared/ppls_core/config.py`](../shared/ppls_core/config.py). Values are read from the environment or an optional `.env` file:

| Variable | Required? | Purpose |
|---|---:|---|
| `DATABASE_URL` | Yes | Async PostgreSQL DSN (`postgresql+asyncpg://...`). |
| `EVENTGRID_TOPIC_ENDPOINT` | Yes | Event Grid publishing endpoint. |
| `EVENTGRID_TOPIC_KEY` | Yes | Event Grid topic key. |
| `BLOB_CONNECTION_STRING` | Yes | Azure Blob Storage connection string. |
| `BLOB_CONTAINER` | No | Document container; defaults to `ppls-docs`. Billing uses the receipt container configured by its service. |
| `NOTIFICATION_PROVIDER` | No | `acs` (default) or `android_gateway`; selects the engagement notification provider. |
| `JWT_AUDIENCE` | Yes | Expected bearer-token audience. |
| `CORS_ORIGINS` | Yes | Comma-separated allowed browser origins. |
| `REDIS_URL` | No | Admissions idempotency cache; absent means in-process storage. |

The local launcher supplies local-development database and dummy Azure integration values. Do not copy production credentials into source files or commit `.env` files. For frontend builds, `VITE_API_BASE_URL` sets the API base URL; `frontend/.env.example` also documents the optional `VITE_DEV_AUTH_TOKEN`.

## Start the local stack

First install the Python and frontend dependencies above, then apply the local database schema and seed:

```powershell
powershell -ExecutionPolicy Bypass -File .\infra\db\apply_seed.ps1
```

Start the services and Vite frontend:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
  -Python .\.venv\Scripts\python.exe
```

To omit the frontend:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
  -Python .\.venv\Scripts\python.exe -NoFrontend
```

The script starts PostgreSQL if needed, then admissions on `:8000`, billing on `:8001`, engagement on `:8002`, and (unless `-NoFrontend`) Vite on `:5173`. It waits for each service's `/healthz`. Local Azure endpoint values are placeholders; operations requiring actual Azure storage/Event Grid resources need appropriate local or deployed configuration.

**TODO:** [`frontend/.env.example`](../frontend/.env.example) describes admissions as port 8001 while the local launcher and frontend default configure it at port 8000. Reconcile this comment and document a verified local cross-service API routing setup.

## Run and test

From the app repository root:

```powershell
python -m pytest
ruff check .
python -m pytest tests/qa -v
python -m pytest tests/contract -v
```

The QA and contract suites exercise live services and database behavior; start and seed the local stack first. In CI, QA sets `PPLS_QA_REQUIRE_LIVE=1` so unreachable services do not silently count as a successful run. Frontend commands (from `frontend/`):

```powershell
npm test
npm run build
npm run dev
```

The root `Makefile` exposes `make test`, `make qa-test`, and `make lint`; its `install` and `up-local` targets are currently stubs. The local stack script is [`scripts/run-local.ps1`](../scripts/run-local.ps1).
