"""QA-11 — RBAC matrix: 5 roles × 25 endpoints across 3 services.

Verifies the role-based access-control gate on every non-SAS endpoint:

* **Allowed** roles pass the RBAC gate (response is NOT 401/403; may be
  200/201/404/422/409 depending on data and body validation).
* **Denied** roles are rejected with **403** before any data access.
* **Unauthenticated** requests to non-public endpoints are rejected with
  **401**.
* The single **public** endpoint (POST /v1/admissions/inquiries) requires no
  token and is exercised via the persona cross-product (no auth header).

Endpoint count: **25** non-SAS routes (the SAS document-download route
``GET /v1/admissions/leads/documents/{id}/download`` is excluded — it is a
blob-URL generator, not a data endpoint, and is covered by the SAS QA item;
the student-photos SAS route ``GET /v1/admissions/students/{id}/photos``
IS included — it is a data endpoint gated like the roster, covered further
by QA-12).

Services:
  admissions-svc  → 127.0.0.1:8000  (10 endpoints)
  billing-svc     → 127.0.0.1:8001  (11 endpoints)
  engagement-svc  → 127.0.0.1:8002  (4 endpoints)

Roles (from ``ppls_core.rbac.Role``):
  principal, admin_finance, teacher, enrolled_parent, prospective_parent

Run: python -m pytest tests/qa/test_rbac_matrix.py -v
"""

from __future__ import annotations

import os
import re
import socket
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

import jwt
import pytest
import requests

# ---------------------------------------------------------------------------
# Service URLs (env-overridable for non-default deployments)
# ---------------------------------------------------------------------------
ADMISSIONS_URL = os.environ.get("PPLS_ADMISSIONS_URL", "http://127.0.0.1:8000").rstrip("/")
BILLING_URL = os.environ.get("PPLS_BILLING_URL", "http://127.0.0.1:8001").rstrip("/")
ENGAGEMENT_URL = os.environ.get("PPLS_ENGAGEMENT_URL", "http://127.0.0.1:8002").rstrip("/")

JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "ppls-care")
REQUIRE_LIVE = os.environ.get("PPLS_QA_REQUIRE_LIVE", "").lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
ROLES = [
    "principal",
    "admin_finance",
    "teacher",
    "enrolled_parent",
    "prospective_parent",
]

# ---------------------------------------------------------------------------
# Endpoint definitions (25 non-SAS routes)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str  # template with {param} placeholders
    service: str  # "admissions" | "billing" | "engagement"
    allowed_roles: tuple[str, ...]  # empty tuple = public (no auth)
    short_name: str  # for test IDs


ENDPOINTS: list[Endpoint] = [
    # --- admissions-svc (10) ---
    Endpoint("POST", "/v1/admissions/inquiries", "admissions", (), "inquiries"),
    Endpoint(
        # Student Bios roster: all students for staff, own children for parents.
        "GET", "/v1/admissions/students", "admissions",
        ("principal", "admin_finance", "enrolled_parent"), "students_bios",
    ),
    Endpoint(
        # Student photos (SAS URLs): staff see all, parents own children.
        "GET", "/v1/admissions/students/{student_id}/photos", "admissions",
        ("principal", "admin_finance", "enrolled_parent"), "student_photos",
    ),
    Endpoint(
        # Student photo upload: staff-only (parents are read-only).
        "POST", "/v1/admissions/students/{student_id}/photos", "admissions",
        ("principal", "admin_finance"), "student_photos_upload",
    ),
    Endpoint(
        # Guardians roster: all guardians for staff, own record for parents.
        "GET", "/v1/admissions/guardians", "admissions",
        ("principal", "admin_finance", "enrolled_parent"), "guardians",
    ),
    Endpoint(
        "GET", "/v1/admissions/leads", "admissions",
        # openapi/admissions.yaml x-roles for listLeads includes Teacher
        # (read-only lead pipeline + Teacher dashboard).
        ("principal", "admin_finance", "teacher"), "leads_list",
    ),
    Endpoint(
        "GET", "/v1/admissions/leads/{lead_id}", "admissions",
        ("principal", "admin_finance"), "leads_get",
    ),
    Endpoint(
        "POST", "/v1/admissions/leads/{lead_id}/status", "admissions",
        ("principal", "admin_finance"), "leads_status",
    ),
    Endpoint(
        "POST", "/v1/admissions/leads/documents", "admissions",
        ("principal", "admin_finance"), "leads_documents",
    ),
    Endpoint(
        "POST", "/v1/admissions/leads/{lead_id}/enroll", "admissions",
        ("principal", "admin_finance"), "leads_enroll",
    ),
    # --- billing-svc (11) ---
    Endpoint(
        "GET", "/v1/billing/ledgers/{student_id}", "billing",
        ("principal", "admin_finance", "enrolled_parent"), "ledgers_get",
    ),
    Endpoint(
        # Parent-only "my children" ledger lookup (no student UUID needed).
        "GET", "/v1/billing/ledgers/me", "billing",
        ("enrolled_parent",), "ledgers_me",
    ),
    Endpoint(
        # My Ledger roster: all students for staff, own children for parents.
        "GET", "/v1/billing/ledgers/students", "billing",
        ("principal", "admin_finance", "enrolled_parent"), "ledgers_students",
    ),
    Endpoint(
        "POST", "/v1/billing/payments/proof", "billing",
        ("principal", "admin_finance", "enrolled_parent"), "payments_proof",
    ),
    Endpoint(
        "GET", "/v1/billing/payments", "billing",
        ("principal", "admin_finance"), "payments_list",
    ),
    Endpoint(
        "PATCH", "/v1/billing/payments/{payment_id}/verify", "billing",
        ("principal", "admin_finance"), "payments_verify",
    ),
    Endpoint(
        # BIR paper receipt photo upload: staff-only (P-4.10, revised).
        "POST", "/v1/billing/payments/{payment_id}/receipt", "billing",
        ("principal", "admin_finance"), "payments_receipt_upload",
    ),
    Endpoint(
        # Receipt photo SAS URL: staff-only (P-4.10, revised).
        "GET", "/v1/billing/payments/{payment_id}/receipt", "billing",
        ("principal", "admin_finance"), "payments_receipt_view",
    ),
    Endpoint(
        "POST", "/v1/billing/expenses", "billing",
        ("principal", "admin_finance"), "expenses_create",
    ),
    Endpoint(
        "GET", "/v1/billing/cashflow", "billing",
        ("principal", "admin_finance"), "cashflow_get",
    ),
    Endpoint(
        "POST", "/v1/billing/jobs/invoice-due/run", "billing",
        ("principal", "admin_finance"), "invoice_due_run",
    ),
    # --- engagement-svc (4) ---
    Endpoint(
        "POST", "/v1/engagement/announcements", "engagement",
        ("principal", "admin_finance", "teacher"), "announcements_create",
    ),
    Endpoint(
        "POST", "/v1/engagement/feedback", "engagement",
        ("enrolled_parent",), "feedback_submit",
    ),
    Endpoint(
        "GET", "/v1/engagement/feedback", "engagement",
        ("principal", "admin_finance"), "feedback_list",
    ),
    Endpoint(
        "PATCH", "/v1/engagement/feedback/{feedback_id}", "engagement",
        ("principal", "admin_finance"), "feedback_reply",
    ),
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _service_url(service: str) -> str:
    return {
        "admissions": ADMISSIONS_URL,
        "billing": BILLING_URL,
        "engagement": ENGAGEMENT_URL,
    }[service]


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


def _ensure_service(service: str) -> None:
    _skip_or_fail(f"{service}-svc", _service_url(service))


def make_jwt(role: str, **claims) -> str:
    """Mint a locally-signed JWT for the given role.

    ``get_current_user`` decodes with ``verify_signature=False`` (the gateway
    verifies signatures upstream), checking only ``aud``/``exp``/``roles`` —
    so a locally signed token is sufficient for the live test.
    """
    payload = {
        "aud": JWT_AUDIENCE,
        "roles": [role],
        "oid": f"qa11-{uuid.uuid4().hex}",
        "exp": int(datetime.now(UTC).timestamp()) + 3600,
    }
    payload.update(claims)
    return jwt.encode(payload, "qa11-test-signing-key", algorithm="HS256")


def make_auth_headers(role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_jwt(role)}"}


def _fill_path(template: str) -> str:
    """Replace ``{param}`` placeholders with random UUIDs."""
    return re.sub(r"\{(\w+)\}", lambda m: str(uuid.uuid4()), template)


def _request(endpoint: Endpoint, headers: dict | None = None) -> requests.Response:
    """Send an HTTP request to the endpoint with optional auth headers.

    Body is ``{}`` (empty JSON) for POST/PATCH — sufficient for the RBAC gate
    because router-level dependencies (``get_current_user``, ``require_role``)
    run before body validation in FastAPI.
    """
    base = _service_url(endpoint.service)
    url = base + _fill_path(endpoint.path)
    h = headers or {}
    if endpoint.method == "GET":
        return requests.get(url, headers=h, timeout=10)
    elif endpoint.method == "POST":
        return requests.post(url, json={}, headers=h, timeout=10)
    elif endpoint.method == "PATCH":
        return requests.patch(url, json={}, headers=h, timeout=10)
    else:
        raise ValueError(f"Unsupported method: {endpoint.method}")


# ---------------------------------------------------------------------------
# Parametrize cases
# ---------------------------------------------------------------------------

RBAC_CASES = [(ep, role) for ep in ENDPOINTS for role in ROLES]
RBAC_IDS = [
    f"{ep.service}__{ep.method.lower()}__{ep.short_name}__{role}"
    for ep, role in RBAC_CASES
]

NO_AUTH_CASES = [(ep,) for ep in ENDPOINTS if ep.allowed_roles]
NO_AUTH_IDS = [
    f"{ep.service}__{ep.method.lower()}__{ep.short_name}" for (ep,) in NO_AUTH_CASES
]

HEALTHZ_CASES = [
    ("admissions", ADMISSIONS_URL),
    ("billing", BILLING_URL),
    ("engagement", ENGAGEMENT_URL),
]
HEALTHZ_IDS = [name for name, _ in HEALTHZ_CASES]

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("service", "url"), HEALTHZ_CASES, ids=HEALTHZ_IDS)
def test_healthz(service: str, url: str) -> None:
    """Each service is up and serving the liveness probe."""
    _skip_or_fail(f"{service}-svc", url)
    r = requests.get(f"{url}/healthz", timeout=10)
    assert r.status_code == 200, f"{service}-svc /healthz returned {r.status_code}"


@pytest.mark.parametrize(("endpoint",), NO_AUTH_CASES, ids=NO_AUTH_IDS)
def test_no_auth_rejected(endpoint: Endpoint) -> None:
    """Non-public endpoints reject unauthenticated requests with 401."""
    _ensure_service(endpoint.service)
    r = _request(endpoint, headers={})
    assert r.status_code == 401, (
        f"{endpoint.method} {endpoint.path} accepted unauthenticated request: "
        f"got {r.status_code}, expected 401"
    )


@pytest.mark.parametrize(("endpoint", "role"), RBAC_CASES, ids=RBAC_IDS)
def test_rbac_matrix(endpoint: Endpoint, role: str) -> None:
    """5 roles × 25 endpoints: allowed roles pass, denied roles get 403.

    The RBAC gate (``get_current_user`` + ``require_role``) is a router-level
    dependency that runs before body validation, so an empty ``{}`` body is
    sufficient: denied roles get 403 before the body is parsed, and allowed
    roles pass the gate (may get 422 for body validation, but never 403).
    """
    _ensure_service(endpoint.service)
    headers = make_auth_headers(role)
    r = _request(endpoint, headers)

    if not endpoint.allowed_roles:
        # Public endpoint: all roles should pass the gate (no auth checked).
        assert r.status_code not in (401, 403), (
            f"Public endpoint {endpoint.method} {endpoint.path} rejected role "
            f"'{role}': got {r.status_code}, expected not 401/403"
        )
    elif role in endpoint.allowed_roles:
        # Allowed role: should pass the RBAC gate.
        assert r.status_code not in (401, 403), (
            f"Allowed role '{role}' on {endpoint.method} {endpoint.path} "
            f"rejected: got {r.status_code}, expected not 401/403"
        )
    else:
        # Denied role: should get 403.
        assert r.status_code == 403, (
            f"Denied role '{role}' on {endpoint.method} {endpoint.path} "
            f"not rejected: got {r.status_code}, expected 403"
        )