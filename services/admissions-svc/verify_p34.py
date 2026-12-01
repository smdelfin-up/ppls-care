"""P-3.4 verification: TestClient smoke tests against the live Postgres.

Run from services/admissions-svc:  python verify_p34.py
"""

from __future__ import annotations

import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "shared"))

# Explicit (not setdefault): the shell may carry a stale DATABASE_URL.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care"
os.environ.setdefault("EVENTGRID_TOPIC_ENDPOINT", "http://localhost")
os.environ.setdefault("EVENTGRID_TOPIC_KEY", "dev")
os.environ.setdefault(
    "BLOB_CONNECTION_STRING",
    "DefaultEndpointsProtocol=https;AccountName=ppls-dev;AccountKey=ZGV2LWtleS1ub3QtcmVhbA==;EndpointSuffix=core.windows.net",
)
os.environ.setdefault("JWT_AUDIENCE", "ppls-care")
os.environ.setdefault("CORS_ORIGINS", "*")

from fastapi.testclient import TestClient  # noqa: E402

from app import create_app  # noqa: E402
from routers.inquiries import limiter  # noqa: E402

VALID = {
    "name": "Juan Dela Cruz",
    "contact": "09171234567",
    "source": "Facebook",
    "level_of_interest": "Kinder 1",
}

app = create_app()

with TestClient(app) as client:
    # 1. healthz still works
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["data"] == {"status": "ok"}, r.text
    print("healthz OK")

    # 2. valid payload -> 201 + lead_id
    limiter.reset()
    r = client.post("/v1/admissions/inquiries", json=VALID)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["success"] is True, body
    lead_id = body["data"]["lead_id"]
    uuid.UUID(lead_id)  # must parse as UUID
    print("201 OK, lead_id =", lead_id)

    # 3. invalid payload (missing field) -> 422 VALIDATION_ERROR
    limiter.reset()
    bad = {k: v for k, v in VALID.items() if k != "source"}
    r = client.post("/v1/admissions/inquiries", json=bad)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR", r.text
    print("422 OK")

    # 4. rate limit: 10 requests pass, 11th -> 429 RATE_LIMITED
    limiter.reset()
    for i in range(10):
        r = client.post("/v1/admissions/inquiries", json=VALID)
        assert r.status_code == 201, (i, r.text)
    r = client.post("/v1/admissions/inquiries", json=VALID)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "RATE_LIMITED", r.text
    print("429 OK after 10 requests")

print("ALL P-3.4 CHECKS PASSED")
