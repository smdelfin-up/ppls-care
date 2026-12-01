"""P-4.7 verification — verify/reject payment endpoint (QA-05).

Verifies ``PATCH /v1/billing/payments/{payment_id}/verify`` end-to-end against
the live ``ppls_care`` database, with a mock Event Grid topic server capturing
the emitted events:

  1. Seed: fee schedule (Kinder 1, 2026-2027, tuition 12000.00, disc 15.00 ->
     expected 10200.00), student ledger (total_due == balance == 10200.00,
     Open), and 3 payments (Pending): A=2000.00, B=1500.00, C=99999.00.
  2. GET /healthz -> 200.
  3. verify A (Verified) -> 200: balance 10200.00 -> 8200.00, Partially Paid.
  4. re-verify A -> 409 (idempotent guard).
  5. reject B (Rejected) -> 200: balance unchanged (8200.00).
  6. verify C (overpay) -> 200: balance floored to 0.00, Paid.
  7. verify missing payment_id -> 404.
  8. unauthenticated verify -> 401.
  9. Event Grid: exactly 3 events, type billing.payment.verified, subject ==
     payment_id, correct decision/balance/ledger_status in the payload.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p47.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

# Explicit (not setdefault): the shell may carry a stale DATABASE_URL.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care"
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
AMOUNT_A = Decimal("2000.00")
AMOUNT_B = Decimal("1500.00")
AMOUNT_C = Decimal("99999.00")  # overpay: > balance


class _MockEventGridHandler(BaseHTTPRequestHandler):
    """Captures Event Grid topic POSTs (JSON batch) and always returns 200."""

    events: list[dict] = []
    _lock = threading.Lock()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else "[]"
        try:
            batch = json.loads(raw)
        except json.JSONDecodeError:
            batch = []
        if isinstance(batch, dict):
            batch = [batch]
        with _MockEventGridHandler._lock:
            _MockEventGridHandler.events.extend(batch)
        body = b"[]"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args, **kwargs) -> None:  # silence request log
        pass


def _start_mock_event_grid():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockEventGridHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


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
    # Start the mock Event Grid topic server BEFORE create_app() so the
    # publisher (built in the lifespan) points at a live endpoint.
    server, port = _start_mock_event_grid()
    os.environ["EVENTGRID_TOPIC_ENDPOINT"] = f"http://127.0.0.1:{port}/api/events"
    os.environ["EVENTGRID_TOPIC_KEY"] = "dev"

    app = create_app()
    url = os.environ["DATABASE_URL"]

    student_id = uuid4()
    guardian_id = uuid4()
    owner_oid = str(uuid4())
    pay_a_id = uuid4()
    pay_b_id = uuid4()
    pay_c_id = uuid4()
    seeded: dict[str, object] = {}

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
            for pid, amount, ref in (
                (pay_a_id, AMOUNT_A, "P47-A"),
                (pay_b_id, AMOUNT_B, "P47-B"),
                (pay_c_id, AMOUNT_C, "P47-C"),
            ):
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.payments
                            (payment_id, ledger_id, amount_paid, payment_channel,
                             reference_no, verification_sts)
                        VALUES (:pid, :lid, :amt, 'GCash', :ref, 'Pending')
                        """
                    ),
                    {"pid": pid, "lid": ledger_id, "amt": amount, "ref": ref},
                )
        await seed_engine.dispose()
        seeded["ledger_id"] = ledger_id

    asyncio.run(_seed())
    print(f"[1/10] seeded fee schedule, guardian, student, ledger (ledger={seeded['ledger_id']}), 3 payments")

    principal_auth = _auth(str(uuid4()), ["principal"])

    with TestClient(app) as client:
        # [2/10] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/10] GET /healthz -> 200")

        # [3/10] verify A (Verified) -> 200, balance 10200 -> 8200, Partially Paid
        r = client.patch(
            f"/v1/billing/payments/{pay_a_id}/verify",
            json={"decision": "Verified"},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["payment_id"] == str(pay_a_id), body
        assert body["verification_sts"] == "Verified", body
        assert Decimal(str(body["balance"])) == Decimal("8200.00"), body
        assert body["ledger_status"] == "Partially Paid", body
        print("[3/10] verify A (Verified) -> 200 (balance 8200.00, Partially Paid)")

        # [4/10] re-verify A -> 409 (idempotent guard)
        r = client.patch(
            f"/v1/billing/payments/{pay_a_id}/verify",
            json={"decision": "Verified"},
            headers=principal_auth,
        )
        assert r.status_code == 409, r.text
        print("[4/10] re-verify A -> 409 (already verified)")

        # [5/10] reject B (Rejected) -> 200, balance unchanged (8200.00)
        r = client.patch(
            f"/v1/billing/payments/{pay_b_id}/verify",
            json={"decision": "Rejected", "note": "insufficient proof"},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["payment_id"] == str(pay_b_id), body
        assert body["verification_sts"] == "Rejected", body
        assert Decimal(str(body["balance"])) == Decimal("8200.00"), body
        assert body["ledger_status"] == "Partially Paid", body
        print("[5/10] reject B (Rejected) -> 200 (balance unchanged 8200.00)")

        # [6/10] verify C (overpay) -> 200, balance floored to 0.00, Paid
        r = client.patch(
            f"/v1/billing/payments/{pay_c_id}/verify",
            json={"decision": "Verified"},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["payment_id"] == str(pay_c_id), body
        assert body["verification_sts"] == "Verified", body
        assert Decimal(str(body["balance"])) == Decimal("0.00"), body
        assert body["ledger_status"] == "Paid", body
        print("[6/10] verify C (overpay) -> 200 (balance 0.00, Paid)")

        # [7/10] missing payment_id -> 404
        r = client.patch(
            f"/v1/billing/payments/{uuid4()}/verify",
            json={"decision": "Verified"},
            headers=principal_auth,
        )
        assert r.status_code == 404, r.text
        print("[7/10] verify missing payment -> 404")

        # [8/10] unauthenticated -> 401
        r = client.patch(
            f"/v1/billing/payments/{pay_a_id}/verify",
            json={"decision": "Verified"},
        )
        assert r.status_code == 401, r.text
        print("[8/10] unauthenticated verify -> 401")

    # [9/10] Event Grid: exactly 3 events, correct decision/balance/status.
    events = list(_MockEventGridHandler.events)
    assert len(events) == 3, f"expected 3 events, got {len(events)}: {events}"
    assert all(ev["type"] == "billing.payment.verified" for ev in events), events
    by_subject = {ev["subject"]: ev for ev in events}

    ev_a = by_subject[str(pay_a_id)]
    assert ev_a["data"]["decision"] == "Verified", ev_a
    assert Decimal(str(ev_a["data"]["balance"])) == Decimal("8200.00"), ev_a
    assert ev_a["data"]["ledger_status"] == "Partially Paid", ev_a
    assert Decimal(str(ev_a["data"]["amount_paid"])) == AMOUNT_A, ev_a

    ev_b = by_subject[str(pay_b_id)]
    assert ev_b["data"]["decision"] == "Rejected", ev_b
    assert Decimal(str(ev_b["data"]["balance"])) == Decimal("8200.00"), ev_b
    assert ev_b["data"]["ledger_status"] == "Partially Paid", ev_b

    ev_c = by_subject[str(pay_c_id)]
    assert ev_c["data"]["decision"] == "Verified", ev_c
    assert Decimal(str(ev_c["data"]["balance"])) == Decimal("0.00"), ev_c
    assert ev_c["data"]["ledger_status"] == "Paid", ev_c
    print("[9/10] event grid: 3 events captured with correct decision/balance/status")

    # [10/10] graceful shutdown
    server.shutdown()
    print("[10/10] mock event grid server shut down")
    print("\nALL P-4.7 CHECKS PASSED")


if __name__ == "__main__":
    main()