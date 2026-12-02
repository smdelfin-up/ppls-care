"""P-4.10 verification — receipt generation (PDF) on PaymentVerified.

Verifies receipt generation end-to-end against the live ``ppls_care``
database, with a mock Event Grid topic server capturing the emitted events
and a mocked Blob store (in-memory stand-in for
``ppls_core.blobs.BlobDocumentStore``) capturing the uploaded PDFs:

  1. Seed: apply the P-4.10 DDL migration (idempotent), fee schedule
     (Kinder 1, 2026-2027, tuition 12000.00, disc 15.00 -> 10200.00),
     guardian, student, ledger (Open, 10200.00), 2 payments (Pending):
     A=2500.00 GCash, B=1000.00 Cash.
  2. GET /healthz -> 200.
  3. verify A (Verified) -> 200: balance 10200.00 -> 7700.00, Partially Paid.
  4. deliver the captured billing.payment.verified event to
     POST /v1/billing/events (simulating the Event Grid subscription)
     -> 200, receipt generated for A.
  5. mocked Blob: exactly 1 upload — receipts/{A}.pdf, a valid PDF
     (%PDF header) containing the receipt no, amount, channel, student.
  6. DB: payment A receipt_blob_path == blob://ppls-receipts/receipts/{A}.pdf;
     payment B receipt_blob_path is NULL.
  7. re-deliver the same event -> 200; still exactly 1 upload (idempotent).
  8. reject B (Rejected) -> 200 (balance unchanged); deliver its event ->
     200; no receipt for Rejected payments.
  9. HTML template renders with the same receipt data (canonical layout).
 10. graceful shutdown.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p410.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from contextlib import asynccontextmanager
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
from services.receipt import (  # noqa: E402
    RECEIPTS_CONTAINER,
    SCHOOL_NAME,
    ReceiptData,
    render_receipt_html,
)

SCHOOL_YEAR = "2026-2027"
LEVEL = "Kinder 1"
TUITION = Decimal("12000.00")
DISC = Decimal("15.00")
EXPECTED = Decimal("10200.00")  # 12000.00 * (100 - 15) / 100
AMOUNT_A = Decimal("2500.00")
AMOUNT_B = Decimal("1000.00")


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


class MockBlobStore:
    """In-memory stand-in for ppls_core.blobs.BlobDocumentStore (mocked Blob)."""

    def __init__(self) -> None:
        self.uploads: dict[str, bytes] = {}

    async def upload(self, path: str, data: bytes) -> str:
        self.uploads[path.lstrip("/")] = data
        return f"blob://{RECEIPTS_CONTAINER}/{path.lstrip('/')}"

    async def close(self) -> None:
        # No real connection to release; present for parity with BlobDocumentStore.
        return None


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

    # Swap the real Blob store for the mock AFTER the lifespan creates it.
    mock_blob = MockBlobStore()
    _orig_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def _patched_lifespan(app_):
        async with _orig_lifespan(app_):
            app_.state.blob_store = mock_blob
            yield

    app.router.lifespan_context = _patched_lifespan

    student_id = uuid4()
    guardian_id = uuid4()
    owner_oid = str(uuid4())
    pay_a_id = uuid4()
    pay_b_id = uuid4()
    seeded: dict[str, object] = {}

    seed_engine = create_engine(url)

    async def _seed() -> None:
        async with seed_engine.begin() as conn:
            # P-4.10 DDL migration (idempotent): receipt path on payments.
            await conn.execute(
                text(
                    "ALTER TABLE billing.payments "
                    "ADD COLUMN IF NOT EXISTS receipt_blob_path VARCHAR(255)"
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
            for pid, amount, channel, ref in (
                (pay_a_id, AMOUNT_A, "GCash", "P410-A"),
                (pay_b_id, AMOUNT_B, "Cash", "P410-B"),
            ):
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.payments
                            (payment_id, ledger_id, amount_paid, payment_channel,
                             reference_no, verification_sts)
                        VALUES (:pid, :lid, :amt, :ch, :ref, 'Pending')
                        """
                    ),
                    {"pid": pid, "lid": ledger_id, "amt": amount, "ch": channel, "ref": ref},
                )
        await seed_engine.dispose()
        seeded["ledger_id"] = ledger_id

    asyncio.run(_seed())
    print(
        f"[1/10] seeded P-4.10 migration, fee schedule, guardian, student,"
        f" ledger (ledger={seeded['ledger_id']}), 2 payments"
    )

    principal_auth = _auth(str(uuid4()), ["principal"])

    with TestClient(app) as client:
        # [2/10] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/10] GET /healthz -> 200")

        # [3/10] verify A (Verified) -> 200, balance 10200 -> 7700, Partially Paid
        r = client.patch(
            f"/v1/billing/payments/{pay_a_id}/verify",
            json={"decision": "Verified"},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["payment_id"] == str(pay_a_id), body
        assert body["verification_sts"] == "Verified", body
        assert Decimal(str(body["balance"])) == Decimal("7700.00"), body
        assert body["ledger_status"] == "Partially Paid", body
        print("[3/10] verify A (Verified) -> 200 (balance 7700.00, Partially Paid)")

        # [4/10] deliver the captured event to the consumer webhook
        ev_a = next(
            ev for ev in _MockEventGridHandler.events
            if ev["type"] == "billing.payment.verified"
            and ev["subject"] == str(pay_a_id)
        )
        r = client.post("/v1/billing/events", json=[ev_a])
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["receipts"] == [str(pay_a_id)], body
        print("[4/10] POST billing.payment.verified -> 200, receipt generated for A")

        # [5/10] mocked Blob: exactly 1 upload, a valid PDF with the data
        assert len(mock_blob.uploads) == 1, mock_blob.uploads.keys()
        blob_path = f"receipts/{pay_a_id}.pdf"
        assert blob_path in mock_blob.uploads, mock_blob.uploads.keys()
        pdf = mock_blob.uploads[blob_path]
        assert pdf.startswith(b"%PDF-"), pdf[:8]
        receipt_no = f"RCP-{pay_a_id.hex.upper()}"
        assert receipt_no.encode() in pdf, "receipt no missing from PDF"
        assert b"2,500.00" in pdf, "amount missing from PDF"
        assert b"GCash" in pdf, "channel missing from PDF"
        assert str(student_id).encode() in pdf, "student ref missing from PDF"
        print(f"[5/10] mocked blob: 1 upload ({blob_path}), valid PDF with receipt data")

        # [6/10] DB: receipt_blob_path persisted on A, NULL on B
        check_engine = create_engine(url)

        async def _check_paths() -> tuple[str, object]:
            async with check_engine.connect() as conn:
                path_a = (
                    await conn.execute(
                        text(
                            "SELECT receipt_blob_path FROM billing.payments"
                            " WHERE payment_id = :pid"
                        ),
                        {"pid": pay_a_id},
                    )
                ).scalar_one()
                path_b = (
                    await conn.execute(
                        text(
                            "SELECT receipt_blob_path FROM billing.payments"
                            " WHERE payment_id = :pid"
                        ),
                        {"pid": pay_b_id},
                    )
                ).scalar_one()
            await check_engine.dispose()
            return path_a, path_b

        path_a, path_b = asyncio.run(_check_paths())
        expected_uri = f"blob://{RECEIPTS_CONTAINER}/{blob_path}"
        assert path_a == expected_uri, path_a
        assert path_b is None, path_b
        print(f"[6/10] DB: A receipt_blob_path == {expected_uri}; B is NULL")

        # [7/10] re-deliver the same event -> idempotent, still 1 upload
        r = client.post("/v1/billing/events", json=[ev_a])
        assert r.status_code == 200, r.text
        assert r.json()["receipts"] == [str(pay_a_id)], r.text
        assert len(mock_blob.uploads) == 1, mock_blob.uploads.keys()
        print("[7/10] re-delivered event -> 200, no duplicate upload (idempotent)")

        # [8/10] reject B -> 200 (balance unchanged); its event yields no receipt
        r = client.patch(
            f"/v1/billing/payments/{pay_b_id}/verify",
            json={"decision": "Rejected", "note": "insufficient proof"},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        assert Decimal(str(r.json()["balance"])) == Decimal("7700.00"), r.text
        ev_b = next(
            ev for ev in _MockEventGridHandler.events
            if ev["type"] == "billing.payment.verified"
            and ev["subject"] == str(pay_b_id)
        )
        r = client.post("/v1/billing/events", json=[ev_b])
        assert r.status_code == 200, r.text
        assert r.json()["receipts"] == [], r.text
        assert len(mock_blob.uploads) == 1, mock_blob.uploads.keys()
        print("[8/10] reject B -> 200 (balance unchanged); no receipt for Rejected")

    # [9/10] HTML template renders with the same receipt data
    data = ReceiptData(
        receipt_no=receipt_no,
        school_name=SCHOOL_NAME,
        student_ref_id=str(student_id),
        level_name=LEVEL,
        school_year=SCHOOL_YEAR,
        amount_paid="2,500.00",
        payment_channel="GCash",
        reference_no="P410-A",
        paid_at="2026-12-02 12:00:00 UTC",
        balance="7,700.00",
        ledger_status="Partially Paid",
        verified_by="principal",
    )
    html = render_receipt_html(data)
    for needle in (SCHOOL_NAME, receipt_no, "2,500.00", "GCash", str(student_id)):
        assert needle in html, f"{needle!r} missing from HTML receipt"
    print("[9/10] HTML template renders with the same receipt data")

    # [10/10] graceful shutdown
    server.shutdown()
    print("[10/10] mock event grid server shut down")
    print("\nALL P-4.10 CHECKS PASSED")


if __name__ == "__main__":
    main()

