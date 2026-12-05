"""QA-08 — Parent feedback lifecycle: submit → Open, admin reply → Answered, list role-gated.

Acceptance (tests/qa/README.md — QA-08):
  * parent submits → Open
  * admin replies → Answered
  * list role-gated
  * status transitions Open → Answered; role gating enforced

Service under test: engagement-svc (port 8002). Unlike admissions-svc,
engagement-svc has **no** envelope middleware: the 201 returns the raw
FeedbackOut JSON and errors are FastAPI ``{"detail": ...}`` bodies.

``guardian_ref_id`` is taken from the authenticated JWT claim (never the
request body, so it cannot be spoofed); an Enrolled Parent token without
the claim is rejected with 401 before any DB work.

Run: python -m pytest tests/qa/test_qa08_feedback.py -v
"""

import asyncio
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import jwt
import pytest
import requests
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE_URL = os.environ.get("PPLS_ENGAGEMENT_URL", "http://127.0.0.1:8002").rstrip("/")
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE", "").lower() in ("1", "true", "yes")

FEEDBACK_PATH = "/v1/engagement/feedback"

FEEDBACK_CATEGORY = "Complaint"
FEEDBACK_MESSAGE = "QA-08: The classroom fan is making a strange noise."
ADMIN_REPLY = "QA-08: Facilities has been notified; the fan will be serviced."
VALID_SUBMISSION = {"category": FEEDBACK_CATEGORY, "message": FEEDBACK_MESSAGE}


def _reachable(url: str) -> bool:
    parsed = urlparse(url)
    try:
        with socket.create_connection((parsed.hostname, parsed.port or 80), timeout=2):
            return True
    except OSError:
        return False


def _skip_or_fail(service: str, url: str) -> None:
    if _reachable(url):
        return
    if REQUIRE_LIVE:
        pytest.fail(f"{service} is not reachable at {url} (required in CI).")
    pytest.skip(f"{service} not reachable at {url}; start it to run this test.")


def make_jwt(role: str, **claims) -> str:
    payload = {
        "aud": JWT_AUDIENCE,
        "roles": [role],
        "oid": f"qa08-{uuid.uuid4().hex}",
        "exp": int(datetime.now(UTC).timestamp()) + 3600,
    }
    payload.update(claims)
    return jwt.encode(
        payload,
        "qa08-test-signing-key-0123456789",
        algorithm="HS256",
    )


def make_auth_headers(role: str, **claims) -> dict:
    return {"Authorization": f"Bearer {make_jwt(role, **claims)}"}


def _post(path: str, payload: dict, headers: dict) -> requests.Response:
    return requests.post(
        f"{BASE_URL}{path}",
        json=payload,
        headers=headers,
        timeout=10,
    )


def _patch(path: str, payload: dict, headers: dict) -> requests.Response:
    return requests.patch(
        f"{BASE_URL}{path}",
        json=payload,
        headers=headers,
        timeout=10,
    )


def _get(path: str, headers: dict) -> requests.Response:
    return requests.get(
        f"{BASE_URL}{path}",
        headers=headers,
        timeout=10,
    )


def _fetch_row(feedback_id: str):
    """Fetch the Postgres row; skip (or fail in CI) without DATABASE_URL."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        if REQUIRE_LIVE:
            pytest.fail("DATABASE_URL is not set (required in CI).")
        pytest.skip("DATABASE_URL not set; skipping DB persistence check.")

    async def _fetch():
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as conn:
                row = (
                    await conn.execute(
                        text(
                            "SELECT guardian_ref_id, category, message, status, admin_reply"
                            " FROM engagement.parent_feedback"
                            " WHERE feedback_id = :fid"
                        ),
                        {"fid": feedback_id},
                    )
                ).first()
        finally:
            await engine.dispose()
        return row

    return asyncio.run(_fetch())


def _delete_feedback(feedback_id: str) -> None:
    """Best-effort cleanup; the CI DB is seeded fresh per run."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        return

    async def _delete():
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM engagement.parent_feedback WHERE feedback_id = :fid"),
                    {"fid": feedback_id},
                )
        finally:
            await engine.dispose()

    asyncio.run(_delete())


@pytest.fixture(scope="module")
def service_up():
    """Skip (or fail in CI) if engagement-svc is not reachable."""
    _skip_or_fail("engagement-svc", BASE_URL)


@pytest.fixture(scope="module")
def guardian_ref_id() -> uuid.UUID:
    """The guardian UUID carried in the Enrolled Parent JWT claim."""
    return uuid.uuid4()


@pytest.fixture
def feedback(service_up, guardian_ref_id) -> dict:
    """Submit a QA-08 feedback item as an Enrolled Parent; clean it up afterwards."""
    r = _post(
        FEEDBACK_PATH,
        VALID_SUBMISSION,
        make_auth_headers("enrolled_parent", guardian_ref_id=str(guardian_ref_id)),
    )
    assert r.status_code == 201, r.text
    item = r.json()
    yield item
    _delete_feedback(item["feedback_id"])


def test_healthz(service_up):
    r = requests.get(f"{BASE_URL}/healthz", timeout=5)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_submit_requires_authentication(service_up):
    r = _post(FEEDBACK_PATH, VALID_SUBMISSION, {})
    assert r.status_code == 401
    assert r.json()["detail"] == "missing bearer token"


def test_submit_forbidden_for_teacher(service_up):
    r = _post(FEEDBACK_PATH, VALID_SUBMISSION, make_auth_headers("teacher"))
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


def test_submit_without_guardian_claim_401(service_up):
    """guardian_ref_id comes from the JWT claim; a token without it is rejected."""
    r = _post(FEEDBACK_PATH, VALID_SUBMISSION, make_auth_headers("enrolled_parent"))
    assert r.status_code == 401
    assert r.json()["detail"] == "token missing guardian_ref_id claim"


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"category": "Inquiry"}, id="missing-message"),
        pytest.param({"message": ""}, id="empty-message"),
        pytest.param({"category": "c" * 51, "message": "x"}, id="category-too-long"),
    ],
)
def test_invalid_payload_returns_422(service_up, guardian_ref_id, payload):
    # A valid Enrolled Parent token is required: auth dependencies run before
    # body validation, so an unauthenticated bad body would 401 instead of 422.
    r = _post(
        FEEDBACK_PATH,
        payload,
        make_auth_headers("enrolled_parent", guardian_ref_id=str(guardian_ref_id)),
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, list) and detail


def test_parent_submits_feedback_opens(feedback, guardian_ref_id):
    """Core QA-08 (1): parent submits → the row starts Open."""
    assert uuid.UUID(feedback["feedback_id"])  # valid UUID
    assert feedback["category"] == FEEDBACK_CATEGORY
    assert feedback["message"] == FEEDBACK_MESSAGE
    assert feedback["status"] == "Open"
    assert feedback["admin_reply"] is None
    assert feedback["guardian_ref_id"] == str(guardian_ref_id)
    submitted_at = datetime.fromisoformat(feedback["submitted_at"])
    age = datetime.now(UTC) - submitted_at
    assert timedelta(seconds=-10) <= age <= timedelta(minutes=5)
    row = _fetch_row(feedback["feedback_id"])
    assert row is not None, "feedback row missing from engagement.parent_feedback"
    assert row.status == "Open"
    assert row.admin_reply is None
    assert str(row.guardian_ref_id) == str(guardian_ref_id)


def test_guardian_ref_id_cannot_be_spoofed_via_body(service_up, guardian_ref_id):
    """The request body cannot override the JWT guardian_ref_id claim."""
    spoofed = str(uuid.uuid4())
    payload = dict(VALID_SUBMISSION, guardian_ref_id=spoofed)
    r = _post(
        FEEDBACK_PATH,
        payload,
        make_auth_headers("enrolled_parent", guardian_ref_id=str(guardian_ref_id)),
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["guardian_ref_id"] == str(guardian_ref_id)
    assert item["guardian_ref_id"] != spoofed
    _delete_feedback(item["feedback_id"])

def test_admin_reply_moves_to_answered(feedback):
    """Core QA-08 (2): admin replies → status transitions Open → Answered."""
    r = _patch(
        f"{FEEDBACK_PATH}/{feedback['feedback_id']}",
        {"admin_reply": ADMIN_REPLY},
        make_auth_headers("principal"),
    )
    assert r.status_code == 200, r.text
    item = r.json()
    assert item["status"] == "Answered"
    assert item["admin_reply"] == ADMIN_REPLY
    row = _fetch_row(feedback["feedback_id"])
    assert row is not None, "feedback row missing from engagement.parent_feedback"
    assert row.status == "Answered"
    assert row.admin_reply == ADMIN_REPLY


def test_reply_unknown_feedback_404(service_up):
    r = _patch(
        f"{FEEDBACK_PATH}/{uuid.uuid4()}",
        {"admin_reply": "x"},
        make_auth_headers("principal"),
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "Feedback not found."


def test_reply_closed_feedback_409(service_up, guardian_ref_id):
    """A Closed feedback cannot be replied to again (409 guard)."""
    r1 = _post(
        FEEDBACK_PATH,
        VALID_SUBMISSION,
        make_auth_headers("enrolled_parent", guardian_ref_id=str(guardian_ref_id)),
    )
    assert r1.status_code == 201, r1.text
    fid = r1.json()["feedback_id"]
    try:
        r2 = _patch(
            f"{FEEDBACK_PATH}/{fid}",
            {"admin_reply": "closing", "status": "Closed"},
            make_auth_headers("admin_finance"),
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["status"] == "Closed"
        r3 = _patch(
            f"{FEEDBACK_PATH}/{fid}",
            {"admin_reply": "again"},
            make_auth_headers("principal"),
        )
        assert r3.status_code == 409
        assert r3.json()["detail"] == "Feedback already closed."
    finally:
        _delete_feedback(fid)


def test_list_feedback_role_gated(feedback, guardian_ref_id):
    """Core QA-08 (3): the list is staff-only (Principal/Admin, Admin/Finance)."""
    # Enrolled Parent is denied the staff list...
    r = _get(FEEDBACK_PATH, make_auth_headers("enrolled_parent", guardian_ref_id=str(guardian_ref_id)))
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"
    # ...and a Teacher (not in the staff roles) is denied too.
    r = _get(FEEDBACK_PATH, make_auth_headers("teacher"))
    assert r.status_code == 403
    # Principal gets the list (newest first), including the seeded item.
    r = _get(FEEDBACK_PATH, make_auth_headers("principal"))
    assert r.status_code == 200, r.text
    items = r.json()
    assert isinstance(items, list)
    assert feedback["feedback_id"] in [item["feedback_id"] for item in items]


def test_list_feedback_requires_authentication(service_up):
    r = _get(FEEDBACK_PATH, {})
    assert r.status_code == 401
    assert r.json()["detail"] == "missing bearer token"

