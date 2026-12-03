"""Structured audit trail helper for PPLS-CARE.

``audit_log(event, actor, action, resource, outcome)`` writes a structured
record used for RBAC security denials and the financial audit trail. The
helper is dependency-light: it always writes to the JSON logger and, when an
optional sink is registered (e.g. a database writer), forwards the record.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ppls_core.logging import get_logger

AUDIT_LOGGER_NAME = "ppls_core.audit"

# Optional sink: a callable that receives each structured audit record.
_sink: Callable[[dict[str, Any]], None] | None = None


def set_audit_sink(sink: Callable[[dict[str, Any]], None] | None) -> None:
    """Register (or clear) an optional sink for audit records."""
    global _sink
    _sink = sink


def audit_log(
    event: str,
    actor: str,
    action: str,
    resource: str,
    outcome: str,
) -> dict[str, Any]:
    """Record a structured audit entry and return the record.

    Args:
        event: logical event name (e.g. ``"rbac.check"``).
        actor: principal identifier (user id / service name).
        action: the action attempted (e.g. ``"verify_payment"``).
        resource: the resource targeted (e.g. ``"billing.payments:<id>"``).
        outcome: ``"ok"``, ``"denied"``, ``"error"``, etc.
    """
    record: dict[str, Any] = {
        "event": event,
        "actor": actor,
        "action": action,
        "resource": resource,
        "outcome": outcome,
    }
    get_logger(AUDIT_LOGGER_NAME).info(json.dumps(record))
    if _sink is not None:
        _sink(record)
    return record
