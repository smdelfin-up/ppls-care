"""P-4.5 verification — ledger read endpoint (QA-04).

Verifies ``GET /v1/billing/ledgers/{studentId}`` end-to-end against the live
``ppls_care`` database:

  1. ``GET /healthz`` -> 200.
  2. Seed: a ``billing.fee_schedules`` row (Kinder 1, 2026-2027, tuition
     12000.00, sibling_disc_pct 15.00), an ``admissions.guardians`` row
     (``entra_user_id`` = the owner parent's ``oid``), an
     ``admissions.students`` row (``guardian_id`` = that guardian), and a
     ``billing.student_ledgers`` row (``student_ref_id`` = the student,
     ``total_due == balance == 10200.00``, ``ledger_status='Open'``).
  3. ``GET`` as a staff role (principal) -> 200 with the correct balance,
     status, fee fields, and one trailing Unpaid installment.
  4. ``GET`` as the owner enrolled_parent (``oid`` matches
     ``guardians.entra_user_id``) -> 200 (own child).
  5. ``GET`` as a NON-owner enrolled_parent -> 403.
  6. ``GET`` a missing student's ledger -> 404.
  7. Unauthenticated -> 401.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p45.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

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

import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from ppls_core.db import create_engine  # noqa: E402

SCHOOL_YEAR = "2026-2027"
LEVEL = "Kinder 1"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
EXPECTED = Decimal("10200.00")  # 12000.00 * (100 - 15) / 100


def _auth(oid: str, roles: list[str]) -> dict:
    """Mint a JWT (get_current_user decodes with verify_signature=False)."""
    token = jwt.encode(
        {
            "aud": "ppls-care",
            "roles": roles,
            "oid": oid,
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
        },
        "test-signing-key",
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


def main() -> None:
    app = create_app()
    url = os.environ["DATABASE_URL"]

    student_id = uuid4()
    guardian_id = uuid4()
    owner_oid = str(uuid4())       # the owner parent's Entra oid
    stranger_oid = str(uuid4())    # a non-owner parent's Entra oid

    # [1/7] Seed fee schedule + guardian + student + ledger BEFORE the HTTP
    # calls. Uses a standalone engine created + disposed inside its own
    # asyncio.run loop: the app's engine is bound to the TestClient's portal
    # event loop and cannot be reused from a second asyncio.run loop.
    seed_engine = create_engine(url)

    async def _seed() -> None:
        async with seed_engine.begin() as conn:
            fee_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.fee_schedules
                            (school_year, level_name, tuition_amount, sibling_disc_pct)
                        VALUES (:y, :l, :t, :d)
                        ON CONFLICT (school_year, level_name)
                        DO UPDATE SET tuition_amount = EXCLUDED.tuition_amount,
                                       sibling_disc_pct = EXCLUDED.sibling_disc_pct
                        RETURNING fee_id
                        """
                    ),
                    {"y": SCHOOL_YEAR, "l": LEVEL, "t": TUITION, "d": DISC},
                )
            ).scalar_one()
            await conn.execute(
                text(
                    """
                    INSERT INTO admissions.guardians
                        (guardian_id, entra_user_id, full_name, mobile_no, email)
                    VALUES (:gid, :eid, :fn, :mn, :em)
                    """
                ),
                {
                    "gid": guardian_id,
                    "eid": owner_oid,
                    "fn": "Owner Parent",
                    "mn": "09170000000",
                    "em": "owner.parent@example.com",
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO admissions.students
                        (student_id, guardian_id, full_name, dob, level_enrolled, enrollment_status)
                    VALUES (:sid, :gid, :fn, :dob, :lvl, 'Active')
                    """
                ),
                {
                    "sid": student_id,
                    "gid": guardian_id,
                    "fn": "Owner Child",
                    "dob": date(2018, 5, 1),
                    "lvl": LEVEL,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO billing.student_ledgers
                        (student_ref_id, fee_id, total_due, balance, ledger_status)
                    VALUES (:sid, :fid, :td, :bal, 'Open')
                    """
                ),
                {"sid": student_id, "fid": fee_id, "td": EXPECTED, "bal": EXPECTED},
            )
        await seed_engine.dispose()

    asyncio.run(_seed())
    print(f"[1/7] seeded fee schedule, guardian, student, ledger (student={student_id})")

    principal_auth = _auth(str(uuid4()), ["principal"])
    owner_auth = _auth(owner_oid, ["enrolled_parent"])
    stranger_auth = _auth(stranger_oid, ["enrolled_parent"])

    # Context manager so the FastAPI lifespan fires (db_session_factory is set).
    with TestClient(app) as client:
        # [2/7] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/7] GET /healthz -> 200")

        # [3/7] staff (principal) reads any student's ledger -> 200
        r = client.get(f"/v1/billing/ledgers/{student_id}", headers=principal_auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["student_ref_id"] == str(student_id), body
        assert Decimal(str(body["total_due"])) == EXPECTED, body
        assert Decimal(str(body["balance"])) == EXPECTED, body
        assert body["ledger_status"] == "Open", body
        assert body["school_year"] == SCHOOL_YEAR, body
        assert body["level_name"] == LEVEL, body
        assert Decimal(str(body["sibling_disc_pct"])) == DISC, body
        assert len(body["installments"]) == 1, body
        assert body["installments"][0]["status"] == "Unpaid", body
        assert Decimal(str(body["installments"][0]["amount"])) == EXPECTED, body
        print("[3/7] principal GET ledger -> 200 (balance + status + installments)")

        # [4/7] owner enrolled_parent reads own child's ledger -> 200
        r = client.get(f"/v1/billing/ledgers/{student_id}", headers=owner_auth)
        assert r.status_code == 200, r.text
        assert Decimal(str(r.json()["balance"])) == EXPECTED, r.text
        print("[4/7] owner parent GET own ledger -> 200")

        # [5/7] NON-owner enrolled_parent -> 403
        r = client.get(f"/v1/billing/ledgers/{student_id}", headers=stranger_auth)
        assert r.status_code == 403, r.text
        print("[5/7] non-owner parent GET ledger -> 403")

        # [6/7] missing student's ledger -> 404
        r = client.get(f"/v1/billing/ledgers/{uuid4()}", headers=principal_auth)
        assert r.status_code == 404, r.text
        print("[6/7] missing ledger -> 404")

        # [7/7] unauthenticated -> 401
        r = client.get(f"/v1/billing/ledgers/{student_id}")
        assert r.status_code == 401, r.text
        print("[7/7] unauthenticated -> 401")

    print("\nALL P-4.5 CHECKS PASSED")


if __name__ == "__main__":
    main()