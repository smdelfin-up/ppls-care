"""QA-01 — public inquiry intake (P-9.1).

Acceptance items (openapi/admissions.yaml, POST /v1/admissions/inquiries):

* a **valid** inquiry returns **201** and a tracking UUID;
* an **invalid** payload returns **422**;
* the **11th** request within one minute from the same client returns **429**
  (rate limit: 10 requests/minute per client IP).

Live-service test: runs against a running admissions-svc on 127.0.0.1:8000
(the ``qa.yml`` workflow seeds the admissions DDL and starts the service).
Skips when the service is unreachable, unless ``PPLS_QA_REQUIRE_LIVE=1``
(CI), in which case a missing service fails the run.
"""

from __future__ import annotations

import os
import socket
import uuid

import pytest
import requests

BASE_URL = "http://127.0.0.1:8000"
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"

VALID_INQUIRY = {
    "name": "Maria Dela Cruz",
    "contact": "09171234567",
    "source": "Facebook",
    "level_of_interest": "Kinder 1",
}


def _reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex(("127.0.0.1", 8000)) == 0


@pytest.fixture(autouse=True)
def _require_admissions_svc():
    """Fail in CI (PPLS_QA_REQUIRE_LIVE=1) or skip locally when unreachable.

    Mirrors the contract-test convention: a missing service is a *failure* in
    CI (the workflow is responsible for starting the stack) but a *skip* in
    local development.
    """
    if not _reachable():
        if REQUIRE_LIVE:
            pytest.fail("admissions-svc not reachable on 127.0.0.1:8000 (required in CI)")
        pytest.skip("admissions-svc not reachable on 127.0.0.1:8000 (start the service)")


def _post(path: str, payload: dict, headers: dict | None = None) -> requests.Response:
    return requests.post(f"{BASE_URL}{path}", json=payload, headers=headers or {}, timeout=10)


def test_healthz() -> None:
    """The service is up and serving the liveness probe (envelope-wrapped)."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"


def test_valid_inquiry_returns_201_with_tracking_uuid() -> None:
    """QA-01: a valid public inquiry is accepted and returns its tracking UUID."""
    r = _post("/v1/admissions/inquiries", VALID_INQUIRY)
    assert r.status_code == 201, r.text

    body = r.json()
    # PPLS-CARE envelope (middleware.py).
    assert body["success"] is True
    assert "request_id" in body

    data = body["data"]
    assert set(data) == {"lead_id"}
    lead_id = uuid.UUID(data["lead_id"])  # must parse as a UUID
    assert lead_id is not None


def test_valid_inquiry_echoes_supplied_request_id() -> None:
    """The supplied X-Request-Id is echoed in the envelope and the header."""
    request_id = "qa01-request-id-1234"
    r = _post("/v1/admissions/inquiries", VALID_INQUIRY, headers={"X-Request-Id": request_id})
    assert r.status_code == 201, r.text
    assert r.json()["request_id"] == request_id
    assert r.headers.get("x-request-id") == request_id


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},  # every field is required
        {"name": "", "contact": "09171234567", "source": "Referral", "level_of_interest": "Kinder 1"},
        {"name": "Maria Dela Cruz", "contact": "01", "source": "Referral", "level_of_interest": "Kinder 1"},
        {"name": "Maria Dela Cruz", "contact": "09171234567", "source": "Referral"},
    ],
    ids=["empty-body", "empty-name", "contact-too-short", "missing-field"],
)
def test_invalid_inquiry_returns_422(bad_payload: dict) -> None:
    """QA-01: a payload violating InquiryCreate constraints is rejected with 422."""
    r = _post("/v1/admissions/inquiries", bad_payload)
    assert r.status_code == 422, r.text

    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["message"]
    assert "request_id" in body


def test_rate_limit_returns_429_on_eleventh_request() -> None:
    """QA-01: 10 requests/minute per client; the 11th within the window is 429.

    The limiter is in-memory in the service, keyed by client IP, and this
    module's earlier tests share the same 127.0.0.1 budget — so we do not
    assume a clean window. We send requests until the first 429 (guaranteed
    within 11 sends: the window holds at most 10 hits, and a rejected request
    does not consume budget), then assert the next request is also 429 while
    the window is still full. This test must run last (it exhausts the
    per-client budget for the rest of the 60s window).
    """
    statuses: list[int] = []
    for _ in range(11):
        r = _post("/v1/admissions/inquiries", VALID_INQUIRY)
        statuses.append(r.status_code)
        if r.status_code == 429:
            break
    assert 429 in statuses, f"expected a 429 within 11 requests, got {statuses}"

    # The window is now full (10 hits); the very next request is also rejected.
    r = _post("/v1/admissions/inquiries", VALID_INQUIRY)
    assert r.status_code == 429, f"expected 429 after the window filled, got {r.status_code}"

    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "RATE_LIMITED"
    assert "request_id" in body
