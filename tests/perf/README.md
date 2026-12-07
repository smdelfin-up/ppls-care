# Performance tests (Phase 9 — P-9.13)

Locust load-test scenario for PPLS-CARE gateway endpoints, asserting the
manuscript performance exit criteria:

| Threshold | Value | Applies to |
|-----------|-------|------------|
| Cold Container Apps wake | < 4 s | First request after scale-to-zero (deployed env only) |
| Warm p95 latency | < 2 s | Steady-state 95th percentile across all endpoints |
| HTTP 5xx | 0 | All requests under target load |

## Endpoints under test

| Task | Method | Path | Service | Auth |
|------|--------|------|---------|------|
| `inquiry` | POST | `/v1/admissions/inquiries` | admissions (:8000) | none (public) |
| `ledger_read` | GET | `/v1/billing/ledgers/{student_id}` | billing (:8001) | Bearer JWT (parent/staff) |
| `payment_verify` | PATCH | `/v1/billing/payments/{payment_id}/verify` | billing (:8001) | Bearer JWT (staff) |

## Running locally

```bash
# Install Locust (if not already present)
pip install locust

# Headless run: 50 users, 10 rps, 60 s duration
cd tests/perf
locust -f locustfile.py --headless -u 50 -r 10 -t 60s

# With a pre-minted JWT (for authenticated tasks):
PPLS_PERF_JWT="eyJ..." locust -f locustfile.py --headless -u 50 -r 10 -t 60s

# Skip cold-wake assertion (local CI, services already warm):
PPLS_PERF_SKIP_COLD=1 locust -f locustfile.py --headless -u 50 -r 10 -t 60s
```

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PPLS_PERF_ADMINS_URL` | `http://127.0.0.1:8000` | Admissions-svc base URL |
| `PPLS_PERF_BILLING_URL` | `http://127.0.0.1:8001` | Billing-svc base URL |
| `PPLS_PERF_JWT` | *(empty)* | Bearer JWT for authenticated tasks |
| `PPLS_PERF_STUDENT_ID` | *(random UUID)* | Student ID for ledger read |
| `PPLS_PERF_PAYMENT_ID` | *(random UUID)* | Payment ID for verify |
| `PPLS_PERF_COLD_WAKE_S` | `4.0` | Cold-wake threshold (seconds) |
| `PPLS_PERF_P95_S` | `2.0` | Warm p95 threshold (seconds) |
| `PPLS_PERF_SKIP_COLD` | *(unset)* | Set `1` to skip cold-wake assertion |

## CI integration

The Locust test is designed to run as a CI job (similar pattern to `qa.yml`):
1. Seed Postgres 16 + start the three services.
2. Mint a test JWT (HS256, `roles=["principal"]`).
3. Run Locust headless with `PPLS_PERF_SKIP_COLD=1` (local services are
   pre-warmed; cold-wake only applies to the deployed Container Apps).
4. The `quitting` listener asserts p95 < 2 s and zero 5xx; non-zero exit
   fails the job.

For the **cold Container Apps wake** threshold (< 4 s), a separate
deployment-integration step (outside this repo's CI) hits the production
Container Apps endpoint after a confirmed scale-to-zero and measures the
first-response latency.

## Verification

```bash
cd tests/perf
python -c "import locustfile"
```

Exits 0 if the Locust file is syntactically valid and all imports resolve.
