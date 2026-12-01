"""P-4.6 verification — proof-of-payment upload endpoint (QA-05).

Verifies ``POST /v1/billing/payments/proof`` end-to-end against the live
``ppls_care`` database:

  1. ``GET /healthz`` -> 200.
  2. Seed: a ``billing.fee_schedules`` row (Kinder 1, 2026-2027, tuition
     12000.00, sibling_disc_pct 15.00), an ``admissions.guardians`` row
     (``entra_user_id`` = the owner parent's ``oid``), an
     ``admissions.students`` row (``guardian_id`` = that guardian), and a
     ``billing.student_ledgers`` row (``student_ref_id`` = the student,
     ``total_due == balance == 10200.00``, ``ledger_status='Open'``).
  3. ``POST`` proof as the owner enrolled_parent (own child's ledger) -> 201,
     row created with ``verification_sts='Pending'``, ``amount_paid > 0``,
     correct channel/proof_url/reference_no.
  4. ``POST`` proof as staff (principal) for the same ledger -> 201 (staff may
     upload for any ledger).
  5. Ledger balance unchanged by the uploads (``total_due == balance ==
     10200.00``) — verification (P-4.7) is what decrements it.
  6. ``POST`` proof as a NON-owner enrolled_parent -> 403.
  7. ``POST`` proof for a missing ledger -> 404.
  8. Unauthenticated ``POST`` -> 401.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p46.py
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
AMOUNT_PAID = Decimal("2000.00")
PROOF_URL = "https://storage.example.com/proof/p46-owner.jpg"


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
    seeded: dict[str, object] = {}

    # [1/8] Seed fee schedule + guardian + student + ledger BEFORE the HTTP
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
            ledger_id = (
                await conn.execute(
                    text(
                        """
                        SELECT ledger_id
                        FROM billing.student_ledgers
                        WHERE student_ref_id = :sid
                        """
                    ),
                    {"sid": student_id},
                )
            ).scalar_one()
        await seed_engine.dispose()
        seeded["ledger_id"] = ledger_id

    asyncio.run(_seed())
    ledger_id = seeded["ledger_id"]
    print(f"[1/8] seeded fee schedule, guardian, student, ledger (ledger={ledger_id})")

    principal_auth = _auth(str(uuid4()), ["principal"])
    owner_auth = _auth(owner_oid, ["enrolled_parent"])
    stranger_auth = _auth(stranger_oid, ["enrolled_parent"])

    proof_payload = {
        "ledger_id": str(ledger_id),
        "amount_paid": str(AMOUNT_PAID),
        "payment_channel": "GCash",
        "proof_url": PROOF_URL,
        "reference_no": "GCASH-REF-001",
    }

    # Context manager so the FastAPI lifespan fires (db_session_factory is set).
    with TestClient(app) as client:
        # [2/8] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/8] GET /healthz -> 200")

        # [3/8] owner enrolled_parent uploads proof for own child's ledger -> 201, Pending
        r = client.post("/v1/billing/payments/proof", json=proof_payload, headers=owner_auth)
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["verification_sts"] == "Pending", body
        assert Decimal(str(body["amount_paid"])) == AMOUNT_PAID, body
        assert body["payment_channel"] == "GCash", body
        assert body["proof_blob_url"] == PROOF_URL, body
        assert body["ledger_id"] == str(ledger_id), body
        assert body["reference_no"] == "GCASH-REF-001", body
        print("[3/8] owner parent POST proof -> 201 (Pending, amount, channel, proof_url)")

        # [4/8] staff (principal) uploads proof for the same ledger -> 201, Pending
        staff_payload = dict(proof_payload)
        staff_payload["reference_no"] = "GCASH-REF-002"
        r = client.post("/v1/billing/payments/proof", json=staff_payload, headers=principal_auth)
        assert r.status_code == 201, r.text
        assert r.json()["verification_sts"] == "Pending", r.text
        print("[4/8] principal POST proof (any ledger) -> 201 (Pending)")

        # [5/8] balance unchanged by the uploads (verification P-4.7 decrements it)
        r = client.get(f"/v1/billing/ledgers/{student_id}", headers=principal_auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert Decimal(str(body["total_due"])) == EXPECTED, body
        assert Decimal(str(body["balance"])) == EXPECTED, body
        assert body["ledger_status"] == "Open", body
        print("[5/8] ledger balance unchanged after uploads (still", EXPECTED, ")")

        # [6/8] NON-owner enrolled_parent -> 403
        r = client.post("/v1/billing/payments/proof", json=proof_payload, headers=stranger_auth)
        assert r.status_code == 403, r.text
        print("[6/8] non-owner parent POST proof -> 403")

        # [7/8] missing ledger -> 404
        missing = dict(proof_payload)
        missing["ledger_id"] = str(uuid4())
        r = client.post("/v1/billing/payments/proof", json=missing, headers=principal_auth)
        assert r.status_code == 404, r.text
        print("[7/8] missing ledger POST proof -> 404")

        # [8/8] unauthenticated -> 401
        r = client.post("/v1/billing/payments/proof", json=proof_payload)
        assert r.status_code == 401, r.text
        print("[8/8] unauthenticated POST proof -> 401")

    print("\nALL P-4.6 CHECKS PASSED")


if __name__ == "__main__":
    main()