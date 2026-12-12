"""QA-02 — enrollment + StudentEnrolled event (P-9.2).

Acceptance items (openapi/admissions.yaml, POST /v1/admissions/leads/{id}/enroll):

* enrolling a lead creates a student with ``enrollment_status = 'Active'``;
* the guardian's optional ``home_address`` is captured on the ``guardians``
  row (surfaces as ``guardian_home_address`` on the Student Bios roster) and
  an over-long address is rejected with 422;
* the ``admissions.student.enrolled`` (StudentEnrolled) event is emitted with the
  correct payload (student/lead/guardian ids, level, school year, status) and
  subject ``/admissions/students/{student_id}``;
* the endpoint is staff-gated — a request with no JWT is rejected with 401.

Live-service test: runs against a running admissions-svc on 127.0.0.1:8000
(the ``qa.yml`` workflow seeds the DDL, starts the service, and points its
``EVENTGRID_TOPIC_ENDPOINT`` at the in-process mock below). Skips when the
service is unreachable, unless ``PPLS_QA_REQUIRE_LIVE=1`` (CI), in which case
a missing service fails the run.

The ``StudentEnrolled`` event is observed by pointing the service's Event Grid
topic endpoint at a mock (this module starts it on ``PPLS_MOCK_EVENTGRID_PORT``)
that records every published batch, so the test can assert on the payload.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
import pytest
import requests

BASE_URL = os.environ.get("PPLS_ADMISSIONS_URL", "http://127.0.0.1:8000")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE") == "1"
MOCK_PORT = int(os.environ.get("PPLS_MOCK_EVENTGRID_PORT", "9000"))
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")

VALID_INQUIRY = {
    "name": "QA Enrollment Guardian",
    "contact": "09170000002",
    "source": "Referral",
    "level_of_interest": "Kinder 1",
}

ENROLL = {
    "guardian": {
        "full_name": "QA Guardian",
        "mobile_no": "09170000002",
        "email": "qa.guardian@example.com",
        "home_address": "12 QA Street, Bagong Ilog, Pasig City",
    },
    "student": {"full_name": "QA Student", "dob": "2018-05-01"},
    "level_enrolled": "Kinder 1",
    "school_year": "2026-2027",
}


# --- Mock Event Grid topic endpoint (records published event batches). ---
CAPTURED_EVENTS: list = []
_CAPTURE_LOCK = threading.Lock()


class _EGHandler(BaseHTTPRequestHandler):
    """Accepts the Event Grid topic POST (a single-event batch) and records it."""

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        batch = json.loads(self.rfile.read(length))
        with _CAPTURE_LOCK:
            CAPTURED_EVENTS.extend(batch)
        self.send_response(202)
        self.end_headers()

    def log_message(self, *args):  # silence request logging
        pass


@pytest.fixture(scope="module", autouse=True)
def _mock_eventgrid():
    """Serve the mock Event Grid topic endpoint the service publishes to.

    ``qa.yml`` sets the service's ``EVENTGRID_TOPIC_ENDPOINT`` to
    ``http://127.0.0.1:<MOCK_PORT>``, so the ``StudentEnrolled`` event emitted
    on enroll is captured here for assertion.
    """
    server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), _EGHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield
    server.shutdown()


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


def _principal_token() -> str:
    """A locally-signed principal JWT.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` — so
    a locally signed token is sufficient for the live test.
    """
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": ["principal"],
            "oid": str(uuid.uuid4()),
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        "qa02-test-signing-key",
        algorithm="HS256",
    )


def _create_lead() -> str:
    """Create a fresh lead via the public intake endpoint.

    The intake is rate-limited to 10 req/min per client IP (QA-01's last test
    exhausts that 60s window), so this retries on 429 until the window clears.
    """
    deadline = time.monotonic() + 75.0
    while True:
        r = _post("/v1/admissions/inquiries", VALID_INQUIRY)
        if r.status_code == 201:
            return r.json()["data"]["lead_id"]
        if r.status_code == 429 and time.monotonic() < deadline:
            time.sleep(3)
            continue
        pytest.fail(f"unexpected inquiry status {r.status_code}: {r.text}")


def test_healthz() -> None:
    """The service is up and serving the liveness probe (envelope-wrapped)."""
    r = requests.get(f"{BASE_URL}/healthz", timeout=10)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"


def test_enroll_requires_authentication() -> None:
    """QA-02: enrolling without a staff JWT is rejected with 401."""
    r = _post(f"/v1/admissions/leads/{uuid.uuid4()}/enroll", ENROLL)
    assert r.status_code == 401, r.text
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


def test_enroll_creates_active_student_and_emits_student_enrolled() -> None:
    """QA-02: enroll -> student Active + StudentEnrolled emitted w/ payload."""
    lead_id = _create_lead()
    headers = {
        "Authorization": f"Bearer {_principal_token()}",
        "Idempotency-Key": str(uuid.uuid4()),
    }
    r = _post(f"/v1/admissions/leads/{lead_id}/enroll", ENROLL, headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["success"] is True
    student = body["data"]
    student_id = uuid.UUID(student["student_id"])  # must parse as a UUID
    assert student["lead_id"] == lead_id
    assert student["enrollment_status"] == "Active"
    assert student["level_enrolled"] == ENROLL["level_enrolled"]

    # The StudentEnrolled event was emitted with the correct payload + subject.
    with _CAPTURE_LOCK:
        events = [
            e for e in CAPTURED_EVENTS if e.get("data", {}).get("student_id") == str(student_id)
        ]
    assert events, "no StudentEnrolled event captured"
    event = events[-1]
    assert (event.get("type") or event.get("eventType")) == "admissions.student.enrolled"
    assert event["subject"] == f"/admissions/students/{student_id}"
    data = event["data"]
    assert data["student_id"] == str(student_id)
    assert data["lead_id"] == lead_id
    assert data["guardian_id"] == student["guardian_id"]
    assert data["full_name"] == ENROLL["student"]["full_name"]
    assert data["level_enrolled"] == ENROLL["level_enrolled"]
    assert data["school_year"] == ENROLL["school_year"]
    assert data["enrollment_status"] == "Active"
    assert data["enrolled_at"]

    # The captured guardian home address is persisted on the guardians row and
    # surfaces on the Student Bios roster (GET /v1/admissions/students).
    r = requests.get(
        f"{BASE_URL}/v1/admissions/students",
        headers={"Authorization": f"Bearer {_principal_token()}"},
        timeout=10,
    )
    assert r.status_code == 200, r.text
    roster = r.json()["data"]
    row = next(
        (s for s in roster if s["student_id"] == str(student_id)),
        None,
    )
    assert row is not None, "enrolled student missing from Student Bios roster"
    assert row["guardian_home_address"] == ENROLL["guardian"]["home_address"]


def test_enroll_rejects_oversized_home_address() -> None:
    """QA-02: a home_address over 250 chars is rejected with 422 (no insert)."""
    lead_id = _create_lead()
    headers = {
        "Authorization": f"Bearer {_principal_token()}",
        "Idempotency-Key": str(uuid.uuid4()),
    }
    payload = json.loads(json.dumps(ENROLL))  # deep copy
    payload["guardian"]["home_address"] = "x" * 251
    r = _post(f"/v1/admissions/leads/{lead_id}/enroll", payload, headers)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
