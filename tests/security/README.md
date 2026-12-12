# Security Tests — OWASP ZAP Baseline Scan (P-9.12)

## Overview

This directory contains the OWASP ZAP baseline scan configuration for PPLS-CARE.
The scan runs in CI via `.github/workflows/security.yml` on every PR and push to
`main`. It spins up Postgres 16 + all three services, then runs a ZAP baseline
scan (spider + active scan) against each service individually.

**Failure threshold:** Any finding at **High** or **Critical** severity fails the
CI job. Informational and Low findings are reported but do not block.

## Files

| File | Purpose |
|------|---------|
| `zap_baseline.conf` | Reference documentation of the scan policy (targets, auth method, spider depth, active-scan threads, exclusions, output formats). Not loaded directly by the ZAP action — the action uses its built-in Default Policy. |
| `README.md` | This file. |

## Scan Configuration

| Parameter | Value | Notes |
|-----------|-------|-------|
| Targets | `:8000` (admissions), `:8001` (billing), `:8002` (engagement) | Each service scanned individually |
| Scan type | Baseline (spider + active) | ZAP action `action-baseline-v2` |
| Spider depth | 2 (action default) | Sufficient for flat REST APIs |
| Active scan threads | 10 (action default) | Balanced for CI runners |
| Auth | None (unauthenticated scan) | Tests the public attack surface; authenticated scans are a future enhancement |
| Exclusions | `/healthz` | Liveness probes are not application logic |
| Fail threshold | High, Critical | `fail_on` in the workflow |
| Timeout per service | 10 minutes | Generous for small APIs |
| Report formats | HTML + JSON | Uploaded as `zap-baseline-report` artifact (30-day retention) |

## CI Workflow

- **File:** `.github/workflows/security.yml`
- **Trigger:** `pull_request` + `push` to `main`
- **Runner:** `ubuntu-latest` with Postgres 16 service container
- **Steps:**
  1. Install Python 3.12 + service dependencies
  2. Seed Postgres with DDL (`infra/db/*.sql`)
  3. Start all three services (uvicorn, ports 8000/8001/8002)
  4. ZAP scan admissions → preserve report
  5. ZAP scan billing → preserve report
  6. ZAP scan engagement → preserve report
  7. Upload all reports as artifact

## Running Locally

### Prerequisites

- Docker (for ZAP container)
- Python 3.12 + service dependencies installed
- Postgres 16 running locally (or Docker)

### Option A: Docker (recommended)

```bash
# Start Postgres
docker run -d --name ppls-pg -p 5432:5432 \
  -e POSTGRES_DB=ppls_care \
  -e POSTGRES_USER=ppls \
  -e POSTGRES_PASSWORD=ppls \
  postgres:16

# Seed schema
for f in infra/db/001_admissions.sql infra/db/002_billing.sql \
         infra/db/003_engagement.sql infra/db/005_admissions_inquiry_nullable.sql \
         infra/db/007_guardian_home_address.sql infra/db/008_student_photos.sql \
         infra/db/004_roles.sql; do
  docker exec -i ppls-pg psql -U ppls -d ppls_care -v ON_ERROR_STOP=1 < "$f"
done

# Start services
export DATABASE_URL="postgresql+asyncpg://ppls:ppls@localhost:5432/ppls_care"
export EVENTGRID_TOPIC_ENDPOINT="http://127.0.0.1:9000"
export EVENTGRID_TOPIC_KEY="fake-key"
export BLOB_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountName=local;AccountKey=aW52YWxpZC1rZXk="
export JWT_AUDIENCE="ppls-care"
export CORS_ORIGINS="http://localhost:5173"
export PPLS_MOCK_EVENTGRID_PORT="9000"
export PYTHONPATH="$(pwd)/shared"

(cd services/admissions-svc && uvicorn main:app --host 127.0.0.1 --port 8000 &)
(cd services/billing-svc && uvicorn main:app --host 127.0.0.1 --port 8001 &)
(cd services/engagement-svc && uvicorn main:app --host 127.0.0.1 --port 8002 &)

# Run ZAP against one service
docker run --rm --network host \
  -v "$(pwd)/zap-reports:/zap/wrk" \
  ghcr.io/zaproxy/zaproxy:stable \
  zap.sh -t http://127.0.0.1:8000 \
    -cmd-autop-scan \
    -J /zap/wrk/zap-admissions.json \
    -r /zap/wrk/zap-admissions.html
```

### Option B: GitHub Actions (CI parity)

Push to a branch and watch the `Security` workflow run in the GitHub Actions UI.
Download the `zap-baseline-report` artifact from the job summary.

## Baseline Policy

The scan uses ZAP's built-in **Default Policy** (all active scan plugins enabled).
This is appropriate for a baseline security gate. For production hardening:

- Add authenticated scan contexts (JWT bearer tokens per role)
- Enable AJAX spider for SPA routes
- Add custom scan policies for PCI/OWASP Top 10 compliance
- Increase spider depth for nested resource URLs

## Interpreting Results

| Severity | Action |
|----------|--------|
| **Critical** | Block release. Fix before merge. |
| **High** | Block release. Fix or document accepted risk. |
| **Medium** | Review. Fix if feasible; otherwise document. |
| **Low / Informational** | Informational only. No action required. |

## References

- [OWASP ZAP Documentation](https://www.zaptest.org/docs/)
- [zaproxy/action-baseline-v2](https://github.com/zaproxy/action-baseline-v2)
- [OWASP Top 10](https://owasp.org/www-project-top-ten/)
