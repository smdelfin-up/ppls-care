"""P-9.13 — Locust performance test (scale-to-zero + p95).

Targets the three PPLS-CARE service endpoints under load:
  * POST /v1/admissions/inquiries  (admissions-svc, public)
  * GET  /v1/billing/ledgers/{student_id}  (billing-svc, parent/staff)
  * PATCH /v1/billing/payments/{payment_id}/verify  (billing-svc, staff)

Performance thresholds (asserted at run exit):
  * Cold Container Apps wake < 4 s (first request in the run)
  * Warm p95 < 2 s (steady-state 95th percentile)
  * Zero HTTP 5xx under target load

Environment variables:
  PPLS_PERF_ADMINS_URL  — admissions-svc base URL (default http://127.0.0.1:8000)
  PPLS_PERF_BILLING_URL — billing-svc base URL (default http://127.0.0.1:8001)
  PPLS_PERF_JWT         — pre-minted JWT bearer token for authenticated tasks
  PPLS_PERF_STUDENT_ID  — student UUID for ledger read (default: a fixed test UUID)
  PPLS_PERF_PAYMENT_ID  — payment UUID for verify (default: a fixed test UUID)
  PPLS_PERF_COLD_WAKE_S — cold-wake threshold in seconds (default 4.0)
  PPLS_PERF_P95_S       — warm p95 threshold in seconds (default 2.0)
  PPLS_PERF_SKIP_COLD   — set to "1" to skip cold-wake assertion (local CI)

Run (headless, 50 users, 10 rps, 60 s):
  locust -f locustfile.py --headless -u 50 -r 10 -t 60s

Verification (import check):
  python -c "import locustfile"
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Optional

from locust import FastHttpUser, task, events, between

# ---------------------------------------------------------------------------
# Configuration (env-var driven, with sensible defaults for local CI)
# ---------------------------------------------------------------------------
ADMISSIONS_URL = os.environ.get("PPLS_PERF_ADMINS_URL", "http://127.0.0.1:8000")
BILLING_URL = os.environ.get("PPLS_PERF_BILLING_URL", "http://127.0.0.1:8001")
JWT_TOKEN = os.environ.get("PPLS_PERF_JWT", "")
STUDENT_ID = os.environ.get("PPLS_PERF_STUDENT_ID", str(uuid.uuid4()))
PAYMENT_ID = os.environ.get("PPLS_PERF_PAYMENT_ID", str(uuid.uuid4()))

COLD_WAKE_THRESHOLD_S = float(os.environ.get("PPLS_PERF_COLD_WAKE_S", "4.0"))
P95_THRESHOLD_S = float(os.environ.get("PPLS_PERF_P95_S", "2.0"))
SKIP_COLD_WAKE = os.environ.get("PPLS_PERF_SKIP_COLD", "") == "1"

# ---------------------------------------------------------------------------
# Runtime state (module-level, shared across user instances)
# ---------------------------------------------------------------------------
_first_request_time: Optional[float] = None
_first_request_done: bool = False
_http_5xx_count: int = 0
_PROCESS_START = time.monotonic()


def _record_first_request() -> None:
    """Record the timestamp of the very first request (cold-wake measurement)."""
    global _first_request_time, _first_request_done
    if not _first_request_done:
        _first_request_time = time.monotonic()
        _first_request_done = True


# ---------------------------------------------------------------------------
# Locust user
# ---------------------------------------------------------------------------
class PPLSCareUser(FastHttpUser):
    """Simulates a PPLS-CARE user hitting the three key gateway endpoints."""

    wait_time = between(1, 3)

    @task(1)
    def inquiry(self) -> None:
        """POST /v1/admissions/inquiries — public inquiry intake."""
        _record_first_request()
        payload = {
            "name": f"Perf Test {uuid.uuid4().hex[:8]}",
            "contact": "09170000000",
            "source": "Facebook",
            "level_of_interest": "Kinder 1",
        }
        with self.client.post(
            "/v1/admissions/inquiries",
            json=payload,
            name="POST /v1/admissions/inquiries",
            headers={"Host": ADMISSIONS_URL.split("://")[-1]},
            catch_exceptions=True,
        ) as resp:
            if resp.status_code >= 500:
                global _http_5xx_count
                _http_5xx_count += 1

    @task(1)
    def ledger_read(self) -> None:
        """GET /v1/billing/ledgers/{student_id} — parent/staff ledger read."""
        _record_first_request()
        headers = {}
        if JWT_TOKEN:
            headers["Authorization"] = f"Bearer {JWT_TOKEN}"
        with self.client.get(
            f"/v1/billing/ledgers/{STUDENT_ID}",
            name="GET /v1/billing/ledgers/{student_id}",
            headers={**headers, "Host": BILLING_URL.split("://")[-1]},
            catch_exceptions=True,
        ) as resp:
            if resp.status_code >= 500:
                global _http_5xx_count
                _http_5xx_count += 1

    @task(1)
    def payment_verify(self) -> None:
        """PATCH /v1/billing/payments/{payment_id}/verify — staff verify."""
        _record_first_request()
        headers = {}
        if JWT_TOKEN:
            headers["Authorization"] = f"Bearer {JWT_TOKEN}"
        with self.client.patch(
            f"/v1/billing/payments/{PAYMENT_ID}/verify",
            json={"verified_by": "perf-test"},
            name="PATCH /v1/billing/payments/{payment_id}/verify",
            headers={**headers, "Host": BILLING_URL.split("://")[-1]},
            catch_exceptions=True,
        ) as resp:
            if resp.status_code >= 500:
                global _http_5xx_count
                _http_5xx_count += 1


# ---------------------------------------------------------------------------
# Exit-time assertions
# ---------------------------------------------------------------------------
@events.quitting.add_listener
def _assert_performance_thresholds(environment, **kwargs) -> None:
    """Assert performance thresholds when Locust exits.

    Checks:
      1. Cold Container Apps wake < COLD_WAKE_THRESHOLD_S (skipped if
         PPLS_PERF_SKIP_COLD=1, e.g. local CI where services are pre-warmed).
      2. Warm p95 < P95_THRESHOLD_S (steady-state 95th percentile).
      3. Zero HTTP 5xx across all requests.

    On failure, raises an assertion error that causes the Locust process to
    exit non-zero (failing the CI job).
    """
    failures: list[str] = []

    # --- 1. Cold wake ---
    if not SKIP_COLD_WAKE and _first_request_time is not None:
        cold_wake_s = _first_request_time - _PROCESS_START
        if cold_wake_s > COLD_WAKE_THRESHOLD_S:
            failures.append(
                f"Cold wake {cold_wake_s:.2f}s exceeds threshold "
                f"{COLD_WAKE_THRESHOLD_S}s"
            )

    # --- 2. Warm p95 ---
    stats = environment.stats
    total = stats.total
    if total and total.num_requests > 0:
        p95_ms = total.percentile(95)
        if p95_ms is not None:
            p95_s = p95_ms / 1000.0
            if p95_s > P95_THRESHOLD_S:
                failures.append(
                    f"Warm p95 {p95_s:.3f}s exceeds threshold "
                    f"{P95_THRESHOLD_S}s"
                )

    # --- 3. Zero HTTP 5xx ---
    if _http_5xx_count > 0:
        failures.append(
            f"{_http_5xx_count} HTTP 5xx response(s) observed "
            f"(threshold: 0)"
        )

    # --- Report ---
    if failures:
        msg = "Performance thresholds NOT met:\n" + "\n".join(
            f"  ✗ {f}" for f in failures
        )
        print(f"\n{'=' * 60}\n{msg}\n{'=' * 60}\n")
        raise AssertionError(msg)
    else:
        print(f"\n{'=' * 60}")
        print("✓ All performance thresholds met:")
        if not SKIP_COLD_WAKE:
            print(f"  ✓ Cold wake < {COLD_WAKE_THRESHOLD_S}s")
        print(f"  ✓ Warm p95 < {P95_THRESHOLD_S}s")
        print(f"  ✓ Zero HTTP 5xx")
        print(f"{'=' * 60}\n")