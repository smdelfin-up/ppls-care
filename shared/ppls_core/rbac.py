"""RBAC for PPLS-CARE.

Roles (from the ``roles`` claim of the Entra External ID JWT):
  - principal            Principal/Administrator
  - admin_finance        Administrative/Finance Officer
  - teacher              Teacher / Teacher Aide
  - enrolled_parent      Enrolled Parent/Guardian
  - prospective_parent   Prospective Parent

``RBAC_MATRIX`` mirrors Table 4 (Role-Based Access Control Matrix) of the
manuscript. ``require_role(*roles)`` returns a FastAPI dependency that allows
the request when the current user holds any of the given roles; denials emit
a structured audit record and raise 403.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from fastapi import HTTPException, Request

from ppls_core.audit import audit_log


class Role(str, Enum):
    PRINCIPAL = "principal"
    ADMIN_FINANCE = "admin_finance"
    TEACHER = "teacher"
    ENROLLED_PARENT = "enrolled_parent"
    PROSPECTIVE_PARENT = "prospective_parent"


@dataclass(frozen=True)
class UserPrincipal:
    """Authenticated principal extracted from the JWT."""

    user_id: str
    roles: tuple[str, ...]
    claims: dict[str, Any] = field(default_factory=dict)

    def has_any(self, roles: Role | tuple[Role, ...]) -> bool:
        if isinstance(roles, Role):
            roles = (roles,)
        return any(r.value in self.roles for r in roles)


# Table 4. Role-Based Access Control Matrix for PPLS-CARE
# role -> {domain: permission}
RBAC_MATRIX: dict[Role, dict[str, str]] = {
    Role.PRINCIPAL: {
        "admissions": "full_approve",
        "docs": "full",
        "engagement": "full_broadcast",
        "billing_ar": "full_configure",
        "cash_flow": "full",
    },
    Role.ADMIN_FINANCE: {
        "admissions": "manage_intake",
        "docs": "verify_update",
        "engagement": "post_replies",
        "billing_ar": "reconcile_receipt",
        "cash_flow": "entry_report",
    },
    Role.TEACHER: {
        "admissions": "view_only",
        "docs": "assigned_class",
        "engagement": "posts_logs",
        "billing_ar": "no_access",
        "cash_flow": "no_access",
    },
    Role.ENROLLED_PARENT: {
        "admissions": "n_a",
        "docs": "own_child",
        "engagement": "view_feedback",
        "billing_ar": "balance_upload",
        "cash_flow": "no_access",
    },
    Role.PROSPECTIVE_PARENT: {
        "admissions": "submit_track",
        "docs": "initial_docs",
        "engagement": "no_access",
        "billing_ar": "no_access",
        "cash_flow": "no_access",
    },
}


def require_role(*roles: Role):
    """Return a FastAPI dependency that allows any of ``roles``.

    The current user is read from ``request.state.user`` (populated by
    ``ppls_core.dependencies.get_current_user``). Unauthenticated requests
    get 401; role denials are audited and get 403.
    """

    def _dependency(request: Request) -> UserPrincipal:
        principal: UserPrincipal | None = getattr(request.state, "user", None)
        if principal is None:
            raise HTTPException(status_code=401, detail="unauthenticated")
        if not principal.has_any(roles):
            audit_log(
                event="rbac.denied",
                actor=principal.user_id,
                action="require_role",
                resource=",".join(r.value for r in roles),
                outcome="denied",
            )
            raise HTTPException(status_code=403, detail="forbidden")
        return principal

    return _dependency
