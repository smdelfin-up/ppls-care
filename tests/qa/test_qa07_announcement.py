"""QA-07 — Teacher broadcasts a classroom announcement to 'Kinder 1 Parents'.

Acceptance (tests/qa/README.md — QA-07):
  * 201 echo + posted_by_role
  * 422 / 401 / 403
  * broadcast scoped to 'Kinder 1 Parents' (visibility restricted to that
    audience, not 'All Parents')
  * notification dispatch to the target audience (services/notify.py)

Service under test: engagement-svc (port 8002). Unlike admissions-svc,
engagement-svc has **no** envelope middleware: the 201 returns the raw
AnnouncementOut JSON and errors are FastAPI ``{"detail": ...}`` bodies.

Notification dispatch runs inline in the POST handler **before** the 201
response is returned (a dispatch failure surfaces as 500), and the dispatch
result is only logged server-side. The dispatch mechanics (provider
selection, audience scoping, status) are therefore also verified by driving
``services.notify`` directly in-process.

Run: python -m pytest tests/qa/test_qa07_announcement.py -v
"""

import asyncio
import os
import socket
import sys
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

ANNOUNCEMENTS_PATH = "/v1/engagement/announcements"

KINDER1_AUDIENCE = "Kinder 1 Parents"
BROADCAST_TITLE = "QA-07: Parent-teacher conference moved to Friday"
BROADCAST_BODY = "The Kinder 1 parent-teacher conference is moved to Friday 10:00."
VALID_BROADCAST = {
    "title": BROADCAST_TITLE,
    "body": BROADCAST_BODY,
    "target_audience": KINDER1_AUDIENCE,
}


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


def make_jwt(role: str) -> str:
    return jwt.encode(
        {
            "aud": JWT_AUDIENCE,
            "roles": [role],
            "oid": f"qa07-{uuid.uuid4().hex}",
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
        "qa07-test-signing-key-0123456789",
        algorithm="HS256",
    )


def make_auth_headers(role: str) -> dict:
    return {"Authorization": f"Bearer {make_jwt(role)}"}


def _post(path: str, payload: dict, headers: dict) -> requests.Response:
    return requests.post(
        f"{BASE_URL}{path}",
        json=payload,
        headers=headers,
        timeout=10,
    )


@pytest.fixture(scope="module")
def service_up():
    """Skip (or fail in CI) if engagement-svc is not reachable."""
    _skip_or_fail("engagement-svc", BASE_URL)


@pytest.fixture(scope="module")
def broadcast(service_up) -> dict:
    """Publish the QA-07 classroom announcement as a Teacher.

    The 201 is only returned **after** notification dispatch completes
    inline in the handler, so a successful broadcast also proves the
    dispatch side-effect ran without failure.
    """
    r = _post(ANNOUNCEMENTS_PATH, VALID_BROADCAST, make_auth_headers("teacher"))
    assert r.status_code == 201, r.text
    return r.json()


def _import_notify():
    """Import engagement-svc's ``services.notify`` module in-process.

    ``ppls_core`` resolves via pytest's ``pythonpath = ["shared"]``; the
    service directory is added here so ``services.notify`` resolves.
    """
    svc_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "services", "engagement-svc")
    )
    # Ensure engagement-svc is first on the path so 'services' resolves here,
    # not to billing-svc's services package (also on the path via pyproject.toml).
    if svc_dir in sys.path:
        sys.path.remove(svc_dir)
    sys.path.insert(0, svc_dir)
    # Clear any cached 'services' package so the import re-resolves.
    for key in list(sys.modules):
        if key == "services" or key.startswith("services."):
            del sys.modules[key]
    # ``ppls_core.config.get_settings()`` requires these; CI (qa.yml) provides
    # real values, so setdefault keeps local runs working without overriding.
    os.environ.setdefault(
        "DATABASE_URL", "postgresql+asyncpg://qa07:qa07@127.0.0.1:5432/ppls_care"
    )
    os.environ.setdefault("EVENTGRID_TOPIC_ENDPOINT", "http://127.0.0.1:9000")
    os.environ.setdefault("EVENTGRID_TOPIC_KEY", "qa07-fake-eventgrid-key")
    os.environ.setdefault(
        "BLOB_CONNECTION_STRING",
        "DefaultEndpointsProtocol=https;AccountName=qa07;AccountKey=cXExYTctZmFrZS1rZXk=",
    )
    os.environ.setdefault("JWT_AUDIENCE", JWT_AUDIENCE)
    os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")
    from services import notify

    return notify


def test_healthz(service_up):
    r = requests.get(f"{BASE_URL}/healthz", timeout=5)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_publish_requires_authentication(service_up):
    r = _post(ANNOUNCEMENTS_PATH, VALID_BROADCAST, {})
    assert r.status_code == 401
    assert r.json()["detail"] == "missing bearer token"


def test_publish_forbidden_for_enrolled_parent(service_up):
    r = _post(ANNOUNCEMENTS_PATH, VALID_BROADCAST, make_auth_headers("enrolled_parent"))
    assert r.status_code == 403
    assert r.json()["detail"] == "forbidden"


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({}, id="missing-title-and-body"),
        pytest.param({"title": "", "body": "x"}, id="empty-title"),
        pytest.param({"title": "x", "body": ""}, id="empty-body"),
        pytest.param({"title": "t" * 201, "body": "x"}, id="title-too-long"),
        pytest.param(
            {"title": "t", "body": "x", "target_audience": "a" * 51},
            id="audience-too-long",
        ),
    ],
)
def test_invalid_payload_returns_422(service_up, payload):
    # A valid Teacher token is required: auth dependencies run before body
    # validation, so an unauthenticated bad body would 401 instead of 422.
    r = _post(ANNOUNCEMENTS_PATH, payload, make_auth_headers("teacher"))
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, list) and detail


def test_teacher_broadcasts_classroom_announcement(broadcast):
    """201 echo: the announcement is stored and echoed back with the
    Teacher role recorded as poster."""
    assert uuid.UUID(broadcast["announcement_id"])  # valid UUID
    assert broadcast["title"] == BROADCAST_TITLE
    assert broadcast["body"] == BROADCAST_BODY
    assert broadcast["target_audience"] == KINDER1_AUDIENCE
    assert broadcast["posted_by_role"] == "teacher"
    published_at = datetime.fromisoformat(broadcast["published_at"])
    age = datetime.now(UTC) - published_at
    assert timedelta(seconds=-10) <= age <= timedelta(minutes=5)


def test_broadcast_scoped_to_kinder1_parents_only(broadcast):
    """Visibility restriction: the announcement is scoped to exactly
    'Kinder 1 Parents' — not 'All Parents' and not any other level."""
    assert broadcast["target_audience"] == KINDER1_AUDIENCE
    assert broadcast["target_audience"] != "All Parents"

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
                            "SELECT title, body, target_audience, posted_by_role"
                            " FROM engagement.announcements"
                            " WHERE announcement_id = :aid"
                        ),
                        {"aid": broadcast["announcement_id"]},
                    )
                ).first()
        finally:
            await engine.dispose()
        return row

    row = asyncio.run(_fetch())
    assert row is not None, "announcement row missing from engagement.announcements"
    assert row.title == BROADCAST_TITLE
    assert row.body == BROADCAST_BODY
    assert row.target_audience == KINDER1_AUDIENCE
    assert row.posted_by_role == "teacher"


def test_notification_dispatched_to_target_audience():
    """Dispatch side-effect: the configured provider dispatches to exactly
    the target audience (only 'Kinder 1 Parents' parents are notified)."""
    notify = _import_notify()
    result = asyncio.run(
        notify.create_provider().dispatch(
            audience=KINDER1_AUDIENCE, title=BROADCAST_TITLE, body=BROADCAST_BODY
        )
    )
    assert result.provider == "acs"
    assert result.audience == KINDER1_AUDIENCE
    assert result.audience != "All Parents"
    assert result.title == BROADCAST_TITLE
    assert result.status == "dispatched"


def test_notification_dispatched_to_all_parents():
    """Acceptance: dispatch is also asserted for the 'All Parents' audience
    (the schema default), not only per-level."""
    notify = _import_notify()
    result = asyncio.run(
        notify.create_provider().dispatch(
            audience="All Parents", title=BROADCAST_TITLE, body=BROADCAST_BODY
        )
    )
    assert result.provider == "acs"
    assert result.audience == "All Parents"
    assert result.status == "dispatched"


def test_notification_provider_android_gateway():
    """The FCM gateway provider is selectable and dispatches the same way."""
    notify = _import_notify()
    provider = notify.create_provider("android_gateway")
    assert provider.name == "android_gateway"
    result = asyncio.run(
        provider.dispatch(
            audience=KINDER1_AUDIENCE, title=BROADCAST_TITLE, body=BROADCAST_BODY
        )
    )
    assert result.provider == "android_gateway"
    assert result.audience == KINDER1_AUDIENCE
    assert result.status == "dispatched"