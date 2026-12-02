"""P-4.8 verification — expense entry + cash-flow endpoint (QA-06).

Verifies ``POST /v1/billing/expenses`` and ``GET /v1/billing/cashflow``
end-to-end against the live ``ppls_care`` database:

  1. Seed: fee schedule (Kinder 1, 2026-2027, tuition 12000.00, disc 15.00 ->
     expected 10200.00), student ledger (total_due == balance == 10200.00,
     Open), 3 payments (A=2000.00 Verified in-window, B=1500.00 Pending
     in-window, C=99999.00 Verified out-of-window), 2 expenses (E1=300.00
     in-window, E2=700.00 out-of-window).
  2. GET /healthz -> 200.
  3. POST /v1/billing/expenses (principal, 100.00 in-window) -> 201,
     ExpenseOut, recorded_by == principal oid.
  4. POST expense amount=0 -> 422.
  5. POST expense unauthenticated -> 401.
  6. POST expense enrolled_parent -> 403.
  7. GET /v1/billing/cashflow?from&to (in-window) -> collections 2000.00
     (A only: B pending, C out-of-window), expenses 400.00 (E1 + new),
     cashflow 1600.00.
  8. GET cashflow out-of-window -> collections 99999.00, expenses 700.00,
     cashflow 99299.00.
  9. GET cashflow missing from/to -> 422.
 10. GET cashflow unauthenticated -> 401.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p48.py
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

# Cash-flow window: [WIN_START, WIN_END] inclusive.
WIN_START = date(2026, 1, 1)
WIN_END = date(2026, 1, 31)
OUT_START = date(2026, 2, 1)
OUT_END = date(2026, 2, 28)

AMOUNT_A = Decimal("2000.00")  # Verified, in-window
AMOUNT_B = Decimal("1500.00")  # Pending, in-window (never counts)
AMOUNT_C = Decimal("99999.00")  # Verified, out-of-window
EXP_E1 = Decimal("300.00")  # in-window
EXP_E2 = Decimal("700.00")  # out-of-window
EXP_NEW = Decimal("100.00")  # created via POST, in-window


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
    owner_oid = str(uuid4())
    pay_a_id = uuid4()
    pay_b_id = uuid4()
    pay_c_id = uuid4()
    exp_e1_id = uuid4()
    exp_e2_id = uuid4()
    seeded: dict[str, object] = {}

    seed_engine = create_engine(url)

    async def _seed() -> None:
        async with seed_engine.begin() as conn:
            # Idempotency: the cash-flow endpoint sums every row in the window,
            # so remove rows left behind by a previous run of this script.
            await conn.execute(
                text(
                    "DELETE FROM billing.payments "
                    "WHERE reference_no IN ('P48-A', 'P48-B', 'P48-C')"
                )
            )
            await conn.execute(
                text(
                    "DELETE FROM billing.expenses "
                    "WHERE recorded_by IN ('seed', 'p48-principal')"
                )
            )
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
            for pid, amount, ref, sts, paid_at in (
                (pay_a_id, AMOUNT_A, "P48-A", "Verified", WIN_START),
                (pay_b_id, AMOUNT_B, "P48-B", "Pending", WIN_START),
                (pay_c_id, AMOUNT_C, "P48-C", "Verified", OUT_START),
            ):
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.payments
                            (payment_id, ledger_id, amount_paid, payment_channel,
                             reference_no, verification_sts, paid_at)
                        VALUES (:pid, :lid, :amt, 'GCash', :ref, :sts, :paid)
                        """
                    ),
                    {
                        "pid": pid,
                        "lid": ledger_id,
                        "amt": amount,
                        "ref": ref,
                        "sts": sts,
                        "paid": paid_at,
                    },
                )
            for eid, amount, edate in (
                (exp_e1_id, EXP_E1, WIN_START),
                (exp_e2_id, EXP_E2, OUT_START),
            ):
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.expenses
                            (expense_id, category, description, amount, expense_date, recorded_by)
                        VALUES (:eid, 'Utilities', 'P48 seed expense', :amt, :edate, :by)
                        """
                    ),
                    {"eid": eid, "amt": amount, "edate": edate, "by": "seed"},
                )
        await seed_engine.dispose()
        seeded["ledger_id"] = ledger_id

    asyncio.run(_seed())
    print(f"[1/10] seeded fee schedule, guardian, student, ledger (ledger={seeded['ledger_id']}), 3 payments, 2 expenses")
    # Fixed (not random) so the idempotency cleanup above can find expenses
    # created via POST by a previous run.
    principal_oid = "p48-principal"
    principal_auth = _auth(principal_oid, ["principal"])

    with TestClient(app) as client:
        # [2/10] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/10] GET /healthz -> 200")

        # [3/10] POST expense (principal) -> 201, ExpenseOut, recorded_by == oid
        r = client.post(
            "/v1/billing/expenses",
            json={
                "category": "Supplies",
                "description": "Chalk and markers",
                "amount": str(EXP_NEW),
                "expense_date": WIN_START.isoformat(),
            },
            headers=principal_auth,
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["category"] == "Supplies", body
        assert body["description"] == "Chalk and markers", body
        assert Decimal(str(body["amount"])) == EXP_NEW, body
        assert body["expense_date"] == WIN_START.isoformat(), body
        assert body["recorded_by"] == principal_oid, body
        assert "expense_id" in body and "created_at" in body, body
        print("[3/10] POST expense (principal) -> 201 (recorded_by == principal oid)")

        # [4/10] POST expense amount=0 -> 422
        r = client.post(
            "/v1/billing/expenses",
            json={
                "category": "Supplies",
                "description": "zero amount",
                "amount": "0.00",
                "expense_date": WIN_START.isoformat(),
            },
            headers=principal_auth,
        )
        assert r.status_code == 422, r.text
        print("[4/10] POST expense amount=0 -> 422")

        # [5/10] POST expense unauthenticated -> 401
        r = client.post(
            "/v1/billing/expenses",
            json={
                "category": "Supplies",
                "description": "no auth",
                "amount": "10.00",
                "expense_date": WIN_START.isoformat(),
            },
        )
        assert r.status_code == 401, r.text
        print("[5/10] unauthenticated POST expense -> 401")

        # [6/10] POST expense enrolled_parent -> 403
        r = client.post(
            "/v1/billing/expenses",
            json={
                "category": "Supplies",
                "description": "wrong role",
                "amount": "10.00",
                "expense_date": WIN_START.isoformat(),
            },
            headers=_auth(str(uuid4()), ["enrolled_parent"]),
        )
        assert r.status_code == 403, r.text
        print("[6/10] POST expense (enrolled_parent) -> 403")

        # [7/10] GET cashflow in-window: collections 2000.00 (A only),
        #        expenses 400.00 (E1 + new), cashflow 1600.00
        r = client.get(
            "/v1/billing/cashflow",
            params={"from": WIN_START.isoformat(), "to": WIN_END.isoformat()},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["from_date"] == WIN_START.isoformat(), body
        assert body["to_date"] == WIN_END.isoformat(), body
        assert Decimal(str(body["collections"])) == AMOUNT_A, body
        assert Decimal(str(body["expenses"])) == EXP_E1 + EXP_NEW, body
        assert Decimal(str(body["cashflow"])) == AMOUNT_A - EXP_E1 - EXP_NEW, body
        print("[7/10] GET cashflow (Jan) -> 200 (2000.00 - 400.00 = 1600.00)")

        # [8/10] GET cashflow out-of-window: collections 99999.00 (C),
        #        expenses 700.00 (E2), cashflow 99299.00
        r = client.get(
            "/v1/billing/cashflow",
            params={"from": OUT_START.isoformat(), "to": OUT_END.isoformat()},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert Decimal(str(body["collections"])) == AMOUNT_C, body
        assert Decimal(str(body["expenses"])) == EXP_E2, body
        assert Decimal(str(body["cashflow"])) == AMOUNT_C - EXP_E2, body
        print("[8/10] GET cashflow (Feb) -> 200 (99999.00 - 700.00 = 99299.00)")

        # [9/10] GET cashflow missing from/to -> 422
        r = client.get("/v1/billing/cashflow", headers=principal_auth)
        assert r.status_code == 422, r.text
        print("[9/10] GET cashflow missing from/to -> 422")

        # [10/10] GET cashflow unauthenticated -> 401
        r = client.get(
            "/v1/billing/cashflow",
            params={"from": WIN_START.isoformat(), "to": WIN_END.isoformat()},
        )
        assert r.status_code == 401, r.text
        print("[10/10] unauthenticated GET cashflow -> 401")

    print("\nALL P-4.8 CHECKS PASSED")


if __name__ == "__main__":
    main()

