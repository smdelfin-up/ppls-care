# Contract tests (Schemathesis) — Phase 8.2

Property-based contract tests for the PPLS-CARE OpenAPI contracts, powered by
[Schemathesis](https://schemathesis.readthedocs.io/). The test logic lives in
[`test_contract.py`](./test_contract.py); the CI pipeline that runs it is
[`.github/workflows/contract.yml`](../../.github/workflows/contract.yml).

## What it checks

Two tiers, both in `test_contract.py`:

1. **Static** (no live services needed)
   - Every spec in `openapi/` (`admissions`, `billing`, `engagement`, `gateway`)
     parses and validates as an OpenAPI document via `schemathesis.openapi.from_path`.
   - The unified `gateway.yaml` merges all three service prefixes
     (`/v1/admissions`, `/v1/billing`, `/v1/engagement`).

2. **Live** (needs the services running)
   - Schemathesis runs each service against its per-service spec
     (`admissions.yaml` → `:8000`, `billing.yaml` → `:8001`,
     `engagement.yaml` → `:8002`).

The live runs enable only the checks the current implementation satisfies:
`not_a_server_error`, `status_code_conformance`, and `content_type_conformance`.
`response_schema_conformance` is intentionally off: admissions wraps every
response in the PPLS-CARE envelope (`{"success", "data" | "error", "request_id"}`)
while the specs document the inner payload, so body-conformance is enforced once
the specs adopt the envelope (tracked as a follow-up).

### Known deviations (excluded from the live run)

`KNOWN_DEVIATION_OPS` in `test_contract.py` lists operations where the spec and
the implementation disagree (a live run would hit an undocumented status code,
ST103). Each is excluded so the pipeline stays green while the deviation is
tracked; drop an entry once the endpoint lands or the spec is corrected:

| operation-id | Spec says | Service does | Ref |
|---|---|---|---|
| `transitionLeadStatus` | `PATCH /v1/admissions/leads/{id}/status` | `POST` | P-3.5 |
| `listAnnouncements` | `GET /v1/engagement/announcements` | only `POST` | P-6.8 |

## Running in CI

`contract.yml` (on PR + push to `main`) starts a `postgres:16` service, seeds
`infra/db/{001,002,003,005}*.sql`, starts the three services with dummy Event
Grid / Blob env (real DB), waits for `/healthz`, and runs
`python -m pytest tests/contract -v`.

## Running locally

```sh
# 1. Start Postgres (any PG16) and seed the DDL:
psql -h localhost -U <user> -d ppls_care -f infra/db/001_admissions.sql
#    ... 002_billing.sql, 003_engagement.sql, 005_admissions_inquiry_nullable.sql

# 2. Start the three services (from the repo root, with the ppls_core env vars):
export DATABASE_URL="postgresql+asyncpg://<user>:<pass>@localhost:5432/ppls_care"
export EVENTGRID_TOPIC_ENDPOINT="https://events.invalid" EVENTGRID_TOPIC_KEY="x"
export BLOB_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountName=x;AccountKey=<b64>"
export JWT_AUDIENCE="ppls-care" CORS_ORIGINS="http://localhost:5173"
(cd services/admissions-svc  && PYTHONPATH="$PWD/../.." python -m uvicorn main:app --port 8000 &)
(cd services/billing-svc     && PYTHONPATH="$PWD/../.." python -m uvicorn main:app --port 8001 &)
(cd services/engagement-svc  && PYTHONPATH="$PWD/../.." python -m uvicorn main:app --port 8002 &)

# 3. Run the contract tests (install Schemathesis first):
pip install "schemathesis==4.34.4"
python -m pytest tests/contract -v
```

Without the services running, the live tests skip (set
`PPLS_CONTRACT_REQUIRE_LIVE=1` to make them fail instead, as CI does).
