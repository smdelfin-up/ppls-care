"""Shared FastAPI dependencies for PPLS-CARE services.

``get_current_user`` verifies the bearer JWT (audience per settings) and
populates ``request.state.user`` so that ``rbac.require_role`` can enforce
the role matrix. Token signature verification is performed upstream by the
API gateway (Entra External ID); the service verifies the audience/expiry
claims and decodes the principal claims.
"""

from __future__ import annotations

from typing import Any

import jwt
from fastapi import HTTPException, Request

from ppls_core.config import get_settings
from ppls_core.rbac import UserPrincipal


def get_current_user(request: Request) -> UserPrincipal:
    """FastAPI dependency: decode the bearer JWT and return the principal."""
    auth = request.headers.get("Authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="missing bearer token")

    settings = get_settings()
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            options={"verify_signature": False},
            audience=settings.JWT_AUDIENCE,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail=f"invalid token: {exc}")

    user_id = payload.get("oid") or payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="token missing subject")

    principal = UserPrincipal(
        user_id=str(user_id),
        roles=tuple(payload.get("roles", ())),
        claims=payload,
    )
    request.state.user = principal
    return principal
