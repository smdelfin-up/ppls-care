"""P-4.4 verification — ledger initialization consumer (live Postgres).

Verifies the ``admissions.student.enrolled`` consumer end-to-end against the
live ``ppls_care`` database:

  1. ``GET /healthz`` -> 200.
  2. Seed a ``billing.fee_schedules`` row (Kinder 1, 2026-2027, tuition
     12000.00, sibling_disc_pct 15.00).
  3. POST a ``StudentEnrolled`` Event Grid batch -> a ``student_ledgers`` row is
     created with ``total_due == balance == 10200.00`` (15% discount,
     NUMERIC(10,2)) and ``ledger_status == 'Open'``.
  4. Idempotency: POST the same event again -> still exactly ONE ledger row.
  5. No fee schedule match -> 404.

Run from the ``services/billing-svc`` directory:  python verify_p44.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal
from uuid import UUID, uuid4

# Explicit (not setdefault): the shell may carry a stale DATABASE_URL.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care"
os.environ["EVENTGRID_TOPIC_ENDPOINT"] = "http://127.0.0.1:9/unused"
os.environ["EVENTGRID_TOPIC_KEY"] = "dev"
os.environ.setdefault(
    "BLOB_CONNECTION_STRING",
    "DefaultEndpointsProtocol=https;AccountName=ppls-dev;AccountKey=ZGV2LWtleS1ub3QtcmVhbA==;EndpointSuffix=core.windows.net",
)
os.environ.setdefault("JWT_AUDIENCE", "ppls-care")
os.environ.setdefault("CORS_ORIGINS", "*")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from ppls_core.db import create_engine  # noqa: E402

SCHOOL_YEAR = "2026-2027"
LEVEL = "Kinder 1"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
EXPECTED = Decimal("10200.00")  # 12000.00 * (100 - 15) / 100


def _event(student_id: UUID, level: str, school_year: str) -> dict:
    return {
        "id": str(uuid4()),
        "source": "/admissions/students",
        "type": "admissions.student.enrolled",
        "subject": f"/admissions/students/{student_id}",
        "datacontenttype": "application/json",
        "data": {
            "student_id": str(student_id),
            "lead_id": str(uuid4()),
            "guardian_id": str(uuid4()),
            "full_name": "Verify Student",
            "level_enrolled": level,
            "school_year": school_year,
            "enrollment_status": "Active",
            "enrolled_at": "2026-01-01T00:00:00+00:00",
        },
    }


def main() -> None:
    app = create_app()
    url = os.environ["DATABASE_URL"]

    # [1/5] Seed the fee schedule BEFORE the HTTP call — the ledger service reads
    # billing.fee_schedules. Uses a standalone engine created + disposed inside
    # its own asyncio.run loop: the app's engine is bound to the TestClient's
    # portal event loop and cannot be reused from a second asyncio.run loop.
    seed_engine = create_engine(url)

    async def _seed() -> None:
        async with seed_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO billing.fee_schedules
                        (school_year, level_name, tuition_amount, sibling_disc_pct)
                    VALUES (:y, :l, :t, :d)
                    ON CONFLICT (school_year, level_name)
                    DO UPDATE SET tuition_amount = EXCLUDED.tuition_amount,
                                  sibling_disc_pct = EXCLUDED.sibling_disc_pct
                    """
                ),
                {"y": SCHOOL_YEAR, "l": LEVEL, "t": TUITION, "d": DISC},
            )
        await seed_engine.dispose()

    asyncio.run(_seed())
    print(f"[1/5] seeded fee_schedules ({LEVEL}, {SCHOOL_YEAR}, {TUITION}, {DISC}%)")

    # Context manager so the FastAPI lifespan fires (db_session_factory is set).
    with TestClient(app) as client:
        # [2/5] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/5] GET /healthz -> 200")

        # [3/5] deliver StudentEnrolled -> ledger created with correct discount math
        student_id = uuid4()
        r = client.post("/v1/billing/events", json=[_event(student_id, LEVEL, SCHOOL_YEAR)])
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["initialized"] == 1 and body["student_ref_ids"] == [str(student_id)], body
        print("[3/5] POST StudentEnrolled -> 200, ledger initialized")

        # re-deliver the same event (idempotency) — row count asserted in [5/5]
        r = client.post("/v1/billing/events", json=[_event(student_id, LEVEL, SCHOOL_YEAR)])
        assert r.status_code == 200, r.text

        # [4/5] no fee schedule match -> 404
        missing = uuid4()
        r = client.post(
            "/v1/billing/events", json=[_event(missing, "NoSuchLevel", SCHOOL_YEAR)]
        )
        assert r.status_code == 404, f"expected 404, got {r.status_code}: {r.text}"
        print("[4/5] no fee schedule match -> 404")

    # [5/5] DB row content + idempotency (separate engine: the app's engine is
    # bound to the TestClient's event loop).
    check_engine = create_engine(url)

    async def _check():
        async with check_engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT total_due, balance, ledger_status
                        FROM billing.student_ledgers
                        WHERE student_ref_id = :sid
                        """
                    ),
                    {"sid": student_id},
                )
            ).one()
            total_due, balance, status = row
            count = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM billing.student_ledgers"
                        " WHERE student_ref_id = :sid"
                    ),
                    {"sid": student_id},
                )
            ).scalar_one()
        await check_engine.dispose()
        return total_due, balance, status, count

    total_due, balance, status, count = asyncio.run(_check())
    assert total_due == EXPECTED, f"total_due {total_due} != {EXPECTED}"
    assert balance == EXPECTED, f"balance {balance} != {EXPECTED}"
    assert status == "Open", f"status {status!r} != 'Open'"
    assert count == 1, f"expected 1 ledger row, got {count}"
    print(
        f"[5/5] total_due={total_due} balance={balance} status={status!r}"
        f" (1 row, idempotent)"
    )

    print("\nALL P-4.4 CHECKS PASSED")


if __name__ == "__main__":
    main()
