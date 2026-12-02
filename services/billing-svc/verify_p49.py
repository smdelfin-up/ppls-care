"""P-4.9 verification — InvoiceDue scheduler + event.

Verifies ``POST /v1/billing/jobs/invoice-due/run`` end-to-end against the
live ``ppls_care`` database:

  1. Seed: fee schedule + 5 ledgers keyed by fixed student UUIDs (idempotent
     cleanup first), created_at at UTC noon for timezone-safe due dates:
       L1  Open,           balance 5000.00, due now-40d  -> overdue
       L5  Partially Paid, balance 1500.00, due now-5d   -> overdue
       L2  Open,           balance 3000.00, due now+10d  -> upcoming
       L4  Open,           balance 2000.00, due now+60d  -> outside window
       L3  Paid,           balance 0.00,    due now-40d  -> skipped
  2. GET /healthz -> 200.
  3. POST run unauthenticated -> 401.
  4. POST run enrolled_parent -> 403.
  5. POST run (principal, now=today) -> 200: summary exactly matches the
     pre-computed scan set (L1/L5 overdue, L2 upcoming, L4 outside window,
     L3 skipped; pre-existing ledgers from earlier verify runs included).
  6. DB: L1/L5 now 'Overdue'; L2/L4 still 'Open'; L3 'Paid'.
  7. Recorded events: one billing.invoice.due per flagged/upcoming ledger,
     payload exactly {ledger_id, student_ref_id, due_date, balance}.
  8. Re-run -> identical summary (idempotent; L1/L5 already Overdue),
     events emitted again.
  9. POST run upcoming_days=0 -> 422.
 10. POST run now='not-a-date' -> 422.

Run from the workspace root:  python ppls-care/services/billing-svc/verify_p49.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any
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

import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from ppls_core.db import create_engine  # noqa: E402

SCHOOL_YEAR = "2026-2027"
LEVEL = "P49 Seed"
TUITION = Decimal("10000.00")
DISC = Decimal("0.00")

TODAY = date.today()

# Fixed student refs so the idempotency cleanup below can find the seeded
# ledgers left behind by a previous run of this script.
S1 = UUID("61343901-0000-4000-8000-000000000001")  # L1 overdue (Open)
S2 = UUID("61343902-0000-4000-8000-000000000002")  # L2 upcoming
S3 = UUID("61343903-0000-4000-8000-000000000003")  # L3 Paid
S4 = UUID("61343904-0000-4000-8000-000000000004")  # L4 far future
S5 = UUID("61343905-0000-4000-8000-000000000005")  # L5 overdue (Partially Paid)
ALL_STUDENTS = [S1, S2, S3, S4, S5]

# (student_ref, ledger_status, balance, due_date)
SEED_LEDGERS: list[tuple[UUID, str, Decimal, date]] = [
    (S1, "Open", Decimal("5000.00"), TODAY - timedelta(days=40)),
    (S2, "Open", Decimal("3000.00"), TODAY + timedelta(days=10)),
    (S3, "Paid", Decimal("0.00"), TODAY - timedelta(days=40)),
    (S4, "Open", Decimal("2000.00"), TODAY + timedelta(days=60)),
    (S5, "Partially Paid", Decimal("1500.00"), TODAY - timedelta(days=5)),
]


def _ts(d: date) -> datetime:
    """UTC noon: the due date (created_at::date) is timezone-safe."""
    return datetime.combine(d, time(12, 0), tzinfo=timezone.utc)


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


class RecordingPublisher:
    """Captures events instead of POSTing (the dev endpoint is dead)."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def publish(self, topic: str, subject: str, data: dict[str, Any]) -> None:
        self.events.append({"topic": topic, "subject": subject, "data": data})

    async def close(self) -> None:
        pass


def main() -> None:
    app = create_app()
    url = os.environ["DATABASE_URL"]

    seeded: dict[str, object] = {}

    seed_engine = create_engine(url)

    async def _seed() -> None:
        async with seed_engine.begin() as conn:
            # Idempotency: remove ledgers (and any payments) left behind by a
            # previous run of this script.
            await conn.execute(
                text(
                    "DELETE FROM billing.payments WHERE ledger_id IN ("
                    "SELECT ledger_id FROM billing.student_ledgers"
                    " WHERE student_ref_id = ANY(:sids))"
                ),
                {"sids": ALL_STUDENTS},
            )
            await conn.execute(
                text(
                    "DELETE FROM billing.student_ledgers"
                    " WHERE student_ref_id = ANY(:sids)"
                ),
                {"sids": ALL_STUDENTS},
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
            for sid, status, balance, due in SEED_LEDGERS:
                await conn.execute(
                    text(
                        """
                        INSERT INTO billing.student_ledgers
                            (student_ref_id, fee_id, total_due, balance,
                             ledger_status, created_at)
                        VALUES (:sid, :fid, :td, :bal, :sts, :created)
                        """
                    ),
                    {
                        "sid": sid,
                        "fid": fee_id,
                        "td": balance,
                        "bal": balance,
                        "sts": status,
                        "created": _ts(due),
                    },
                )
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT student_ref_id, ledger_id
                        FROM billing.student_ledgers
                        WHERE student_ref_id = ANY(:sids)
                        """
                    ),
                    {"sids": ALL_STUDENTS},
                )
            ).all()
            # Pre-existing ledgers from earlier verify runs are part of the
            # scan set too — capture the full expected scan set (pre-job
            # statuses) so the assertions stay exact.
            scan_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT ledger_id, student_ref_id, created_at, balance
                        FROM billing.student_ledgers
                        WHERE ledger_status IN ('Open', 'Partially Paid', 'Overdue')
                          AND balance > 0
                        ORDER BY created_at
                        """
                    )
                )
            ).all()
        await seed_engine.dispose()
        seeded["ledgers"] = {str(r[0]): str(r[1]) for r in rows}
        seeded["scan"] = [
            {
                "ledger_id": str(r[0]),
                "student_ref_id": str(r[1]),
                "due_date": r[2].date().isoformat(),
                "balance": str(r[3]),
            }
            for r in scan_rows
        ]

    asyncio.run(_seed())
    ledgers = seeded["ledgers"]
    print(
        f"[1/10] seeded fee schedule + 5 ledgers "
        f"(L1={ledgers[str(S1)]}, L2={ledgers[str(S2)]}, L3={ledgers[str(S3)]}, "
        f"L4={ledgers[str(S4)]}, L5={ledgers[str(S5)]})"
    )
    expected_rows: list[dict[str, str]] = seeded["scan"]
    expected_overdue = [
        e for e in expected_rows if e["due_date"] < TODAY.isoformat()
    ]
    expected_upcoming = [
        e
        for e in expected_rows
        if TODAY.isoformat() <= e["due_date"] <= (TODAY + timedelta(days=30)).isoformat()
    ]
    # Sanity: the seeded ledgers must be in the expected sets.
    assert any(e["ledger_id"] == ledgers[str(S1)] for e in expected_overdue)
    assert any(e["ledger_id"] == ledgers[str(S5)] for e in expected_overdue)
    assert any(e["ledger_id"] == ledgers[str(S2)] for e in expected_upcoming)
    # L4 is in the scan set (Open, balance > 0) but outside the window.
    assert any(e["ledger_id"] == ledgers[str(S4)] for e in expected_rows)
    assert not any(e["ledger_id"] == ledgers[str(S4)] for e in expected_overdue + expected_upcoming)
    # L3 (Paid, balance 0.00) is not in the scan set at all.
    assert not any(e["ledger_id"] == ledgers[str(S3)] for e in expected_rows)

    principal_auth = _auth("p49-principal", ["principal"])

    recorder = RecordingPublisher()
    with TestClient(app) as client:
        # The lifespan installed a real publisher pointing at a dead dev
        # endpoint; swap in the recorder so we can assert on the payloads.
        app.state.event_grid = recorder

        # [2/10] healthz
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[2/10] GET /healthz -> 200")

        # [3/10] POST run unauthenticated -> 401
        r = client.post("/v1/billing/jobs/invoice-due/run", json={})
        assert r.status_code == 401, r.text
        print("[3/10] unauthenticated POST run -> 401")

        # [4/10] POST run enrolled_parent -> 403
        r = client.post(
            "/v1/billing/jobs/invoice-due/run",
            json={},
            headers=_auth(str(uuid4()), ["enrolled_parent"]),
        )
        assert r.status_code == 403, r.text
        print("[4/10] POST run (enrolled_parent) -> 403")

        # [5/10] POST run (principal, now=today) -> 200
        r = client.post(
            "/v1/billing/jobs/invoice-due/run",
            json={"now": TODAY.isoformat()},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["now"] == TODAY.isoformat(), body
        assert body["upcoming_days"] == 30, body
        assert body["scanned"] == len(expected_rows), body
        assert body["overdue_flagged"] == expected_overdue, body
        assert body["upcoming"] == expected_upcoming, body
        assert body["events_emitted"] == len(expected_overdue) + len(expected_upcoming), body
        print(
            f"[5/10] POST run (principal) -> 200 "
            f"(scanned {body['scanned']}, flagged {len(expected_overdue)}, "
            f"upcoming {len(expected_upcoming)}, events {body['events_emitted']})"
        )


        # [6/10] DB: L1/L5 flagged Overdue; L2/L4 untouched; L3 Paid
        check_engine = create_engine(url)

        async def _statuses() -> dict[str, str]:
            async with check_engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT student_ref_id, ledger_status
                            FROM billing.student_ledgers
                            WHERE student_ref_id = ANY(:sids)
                            """
                        ),
                        {"sids": ALL_STUDENTS},
                    )
                ).all()
            # Dispose in the same loop the connection was created in.
            await check_engine.dispose()
            return {str(r[0]): r[1] for r in rows}

        statuses = asyncio.run(_statuses())
        assert statuses[str(S1)] == "Overdue", statuses
        assert statuses[str(S5)] == "Overdue", statuses
        assert statuses[str(S2)] == "Open", statuses
        assert statuses[str(S4)] == "Open", statuses
        assert statuses[str(S3)] == "Paid", statuses
        print("[6/10] DB: L1/L5 'Overdue'; L2/L4 'Open'; L3 'Paid'")

        # [7/10] events: one billing.invoice.due per flagged/upcoming ledger,
        #         payload exactly {ledger_id, student_ref_id, due_date, balance}
        n_expected_events = len(expected_overdue) + len(expected_upcoming)
        assert len(recorder.events) == n_expected_events, len(recorder.events)
        by_ledger = {ev["data"]["ledger_id"]: ev for ev in recorder.events}
        for entry in expected_overdue + expected_upcoming:
            ev = by_ledger[entry["ledger_id"]]
            assert ev["topic"] == "billing.invoice.due", ev
            assert ev["subject"] == entry["ledger_id"], ev
            assert ev["data"] == entry, ev
        # Spot-check the seeded ledgers' exact payload values.
        assert by_ledger[ledgers[str(S1)]]["data"] == {
            "ledger_id": ledgers[str(S1)],
            "student_ref_id": str(S1),
            "due_date": (TODAY - timedelta(days=40)).isoformat(),
            "balance": "5000.00",
        }
        assert by_ledger[ledgers[str(S5)]]["data"] == {
            "ledger_id": ledgers[str(S5)],
            "student_ref_id": str(S5),
            "due_date": (TODAY - timedelta(days=5)).isoformat(),
            "balance": "1500.00",
        }
        assert by_ledger[ledgers[str(S2)]]["data"] == {
            "ledger_id": ledgers[str(S2)],
            "student_ref_id": str(S2),
            "due_date": (TODAY + timedelta(days=10)).isoformat(),
            "balance": "3000.00",
        }
        print(f"[7/10] events: {n_expected_events} x billing.invoice.due with exact {{ledger_id, student_ref_id, due_date, balance}} payload")

        # [8/10] re-run -> identical summary (idempotent; L1/L5 already
        #         Overdue), same events emitted again
        r = client.post(
            "/v1/billing/jobs/invoice-due/run",
            json={"now": TODAY.isoformat()},
            headers=principal_auth,
        )
        assert r.status_code == 200, r.text
        body2 = r.json()
        assert body2["scanned"] == body["scanned"], body2
        assert body2["overdue_flagged"] == body["overdue_flagged"], body2
        assert body2["upcoming"] == body["upcoming"], body2
        assert body2["events_emitted"] == body["events_emitted"], body2
        assert len(recorder.events) == 2 * n_expected_events, len(recorder.events)
        print("[8/10] re-run -> identical summary (idempotent), events emitted again")

        # [9/10] upcoming_days=0 -> 422
        r = client.post(
            "/v1/billing/jobs/invoice-due/run",
            json={"upcoming_days": 0},
            headers=principal_auth,
        )
        assert r.status_code == 422, r.text
        print("[9/10] POST run upcoming_days=0 -> 422")

        # [10/10] invalid now -> 422
        r = client.post(
            "/v1/billing/jobs/invoice-due/run",
            json={"now": "not-a-date"},
            headers=principal_auth,
        )
        assert r.status_code == 422, r.text
        print("[10/10] POST run now='not-a-date' -> 422")

    print("\nALL P-4.9 CHECKS PASSED")


if __name__ == "__main__":
    main()

