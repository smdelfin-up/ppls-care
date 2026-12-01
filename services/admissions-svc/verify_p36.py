"""P-3.6 verification: enroll endpoint + StudentEnrolled event (QA-02).

Run from services/admissions-svc:  python verify_p36.py

Checks (against the live Postgres, like verify_p34.py):
  1. healthz still works.
  2. Enroll a lead -> 201 + Student payload (enrollment_status Active).
  3. Idempotent replay (same Idempotency-Key) -> identical 201, same student_id.
  4. Re-enroll with a NEW key -> 409 CONFLICT (already enrolled).
  5. Enroll a non-existent lead -> 404 NOT_FOUND.
  6. Unauthenticated -> 401.
  7. The StudentEnrolled event was published with the correct payload
     (captured by a local mock Event Grid topic endpoint).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "shared"))

# --- Mock Event Grid topic endpoint: records every published event batch. ---
captured_events: list = []


class _EGHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 (http.server API)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        captured_events.append(json.loads(body))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *args):  # silence request logging
        pass


_eg_server = HTTPServer(("127.0.0.1", 0), _EGHandler)
_eg_port = _eg_server.server_address[1]
threading.Thread(target=_eg_server.serve_forever, daemon=True).start()

# Explicit (not setdefault): the shell may carry a stale DATABASE_URL.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care"
os.environ["EVENTGRID_TOPIC_ENDPOINT"] = f"http://127.0.0.1:{_eg_port}"
os.environ["EVENTGRID_TOPIC_KEY"] = "dev"
os.environ.setdefault(
    "BLOB_CONNECTION_STRING",
    "DefaultEndpointsProtocol=https;AccountName=ppls-dev;AccountKey=ZGV2LWtleS1ub3QtcmVhbA==;EndpointSuffix=core.windows.net",
)
os.environ.setdefault("JWT_AUDIENCE", "ppls-care")
os.environ.setdefault("CORS_ORIGINS", "*")

import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import create_app  # noqa: E402
from routers.inquiries import limiter  # noqa: E402

# Staff JWT (audience ppls-care, role principal). get_current_user decodes with
# verify_signature=False, so only aud/exp/roles are checked — a locally signed
# token is sufficient.
TOKEN = jwt.encode(
    {
        "aud": "ppls-care",
        "roles": ["principal"],
        "oid": str(uuid.uuid4()),
        "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
    },
    "test-signing-key",
    algorithm="HS256",
)
AUTH = {"Authorization": f"Bearer {TOKEN}"}

ENROLL = {
    "guardian": {
        "full_name": "Juan Dela Cruz",
        "mobile_no": "09171234567",
        "email": "juan.dela.cruz@example.com",
    },
    "student": {"full_name": "Juanito Dela Cruz", "dob": "2018-05-01"},
    "level_enrolled": "Kinder 1",
    "school_year": "2026-2027",
}

app = create_app()

with TestClient(app) as client:
    # 1. healthz still works.
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["data"] == {"status": "ok"}, r.text
    print("healthz OK")

    # 2. Create a lead via the public intake endpoint (fresh, enroll-able).
    limiter.reset()
    r = client.post(
        "/v1/admissions/inquiries",
        json={
            "name": "Juan Dela Cruz",
            "contact": "09171234567",
            "source": "Facebook",
            "level_of_interest": "Kinder 1",
        },
    )
    assert r.status_code == 201, r.text
    lead_id = r.json()["data"]["lead_id"]
    print("lead created:", lead_id)

    # 3. Enroll the lead -> 201 + Student payload.
    key = str(uuid.uuid4())
    r = client.post(
        f"/v1/admissions/leads/{lead_id}/enroll",
        json=ENROLL,
        headers={**AUTH, "Idempotency-Key": key},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["success"] is True, body
    student = body["data"]
    uuid.UUID(student["student_id"])  # must parse as UUID
    assert student["lead_id"] == lead_id, student
    assert student["enrollment_status"] == "Active", student
    assert student["level_enrolled"] == "Kinder 1", student
    print("201 OK, student_id =", student["student_id"])

    # 4. Idempotent replay: same key -> identical 201, same student_id.
    r2 = client.post(
        f"/v1/admissions/leads/{lead_id}/enroll",
        json=ENROLL,
        headers={**AUTH, "Idempotency-Key": key},
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["data"]["student_id"] == student["student_id"], (r.text, r2.text)
    print("idempotent replay OK")

    # 5. Re-enroll with a NEW key -> 409 CONFLICT (lead already enrolled).
    r = client.post(
        f"/v1/admissions/leads/{lead_id}/enroll",
        json=ENROLL,
        headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "CONFLICT", r.text
    print("409 OK (already enrolled)")

    # 6. Enroll a non-existent lead -> 404 NOT_FOUND.
    r = client.post(
        f"/v1/admissions/leads/{uuid.uuid4()}/enroll",
        json=ENROLL,
        headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 404, r.text
    assert r.json()["error"]["code"] == "NOT_FOUND", r.text
    print("404 OK (lead not found)")

    # 7. Unauthenticated -> 401.
    r = client.post(
        f"/v1/admissions/leads/{lead_id}/enroll",
        json=ENROLL,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 401, r.text
    print("401 OK (unauthenticated)")

# 8. Assert the StudentEnrolled event was captured with the correct payload.
assert captured_events, "no StudentEnrolled event captured"
batch = captured_events[0]
assert isinstance(batch, list) and len(batch) == 1, batch
event = batch[0]
assert event["type"] == "admissions.student.enrolled", event
assert event["subject"] == f"/admissions/students/{student['student_id']}", event
assert event["data"]["student_id"] == student["student_id"], event
assert event["data"]["lead_id"] == lead_id, event
assert event["data"]["enrollment_status"] == "Active", event
assert event["data"]["level_enrolled"] == "Kinder 1", event
assert event["data"]["school_year"] == "2026-2027", event
print("StudentEnrolled event OK:", event["type"])

_eg_server.shutdown()
print("ALL P-3.6 CHECKS PASSED")
