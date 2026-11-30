"""Middleware verification: envelope + idempotency + rate limit (P-3.2 / P-3.4).

Run from services/admissions-svc:  python verify_middleware.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "shared"))

# Explicit (not setdefault): the shell may carry a stale DATABASE_URL.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care"
os.environ.setdefault("EVENTGRID_TOPIC_ENDPOINT", "http://localhost")
os.environ.setdefault("EVENTGRID_TOPIC_KEY", "dev")
os.environ.setdefault("BLOB_CONNECTION_STRING", "UseDevelopmentStorage=true")
os.environ.setdefault("JWT_AUDIENCE", "ppls-care")
os.environ.setdefault("CORS_ORIGINS", "*")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from ppls_core.db import create_engine  # noqa: E402
from routers.inquiries import limiter  # noqa: E402

VALID = {
    "name": "Maria Santos",
    "contact": "09189876543",
    "source": "Referral",
    "level_of_interest": "Grade 3",
}

app = create_app()

with TestClient(app) as client:
    # 1. Envelope success shape + X-Request-Id echo (body + header)
    limiter.reset()
    rid = str(uuid.uuid4())
    r = client.post("/v1/admissions/inquiries", json=VALID, headers={"X-Request-Id": rid})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["success"] is True, body
    assert body["request_id"] == rid, body
    assert r.headers["x-request-id"] == rid
    lead_id = body["data"]["lead_id"]
    uuid.UUID(lead_id)
    print("envelope + request-id OK")

    # 2. Idempotency: same key twice -> identical 201, single DB row
    limiter.reset()
    key = str(uuid.uuid4())
    r1 = client.post("/v1/admissions/inquiries", json=VALID, headers={"Idempotency-Key": key})
    r2 = client.post("/v1/admissions/inquiries", json=VALID, headers={"Idempotency-Key": key})
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    assert r1.json()["data"]["lead_id"] == r2.json()["data"]["lead_id"]
    print("idempotent replay OK")

    # 3. Error responses are NOT cached: 422 with a key, then a fixed
    #    payload under the SAME key must succeed (not replay the 422).
    limiter.reset()
    key2 = str(uuid.uuid4())
    bad = {k: v for k, v in VALID.items() if k != "source"}
    r1 = client.post("/v1/admissions/inquiries", json=bad, headers={"Idempotency-Key": key2})
    assert r1.status_code == 422, r1.text
    r2 = client.post("/v1/admissions/inquiries", json=VALID, headers={"Idempotency-Key": key2})
    assert r2.status_code == 201, f"error response was cached and replayed: {r2.text}"
    print("error-not-cached OK")

    # 4. Rate limit: 10 pass, 11th -> 429 RATE_LIMITED envelope
    limiter.reset()
    for i in range(10):
        r = client.post("/v1/admissions/inquiries", json=VALID)
        assert r.status_code == 201, (i, r.text)
    r = client.post("/v1/admissions/inquiries", json=VALID)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "RATE_LIMITED", r.text
    print("rate limit OK")

# 5. DB row content check (separate engine: the app's engine is bound to
#    the TestClient's event loop).
engine = create_engine(os.environ["DATABASE_URL"])


async def check_db() -> None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    """
                    SELECT parent_name, contact_no, target_level, source, lead_status
                    FROM admissions.inquiry_leads
                    WHERE lead_id = :id
                    """
                ),
                {"id": lead_id},
            )
        ).one()
        assert row == (
            "Maria Santos",
            "09189876543",
            "Grade 3",
            "Referral",
            "New Inquiry",
        ), row
        count = (
            await conn.execute(
                text("SELECT count(*) FROM admissions.inquiry_leads WHERE lead_id = :id"),
                {"id": lead_id},
            )
        ).scalar_one()
        assert count == 1, count
    await engine.dispose()  # same loop as the pool's connections


asyncio.run(check_db())

print("DB row OK")
print("ALL MIDDLEWARE CHECKS PASSED")
