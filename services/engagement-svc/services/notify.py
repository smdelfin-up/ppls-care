"""Notification dispatch abstraction (P-5.4, QA-07).

Abstracts the push-notification provider used when an announcement is
published. The active provider is switchable by the ``NOTIFICATION_PROVIDER``
environment variable (``acs`` | ``android_gateway``, default ``acs``).

Both providers are stubs: they record the dispatch as a structured log line
and return a :class:`DispatchResult` without contacting a real gateway.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ppls_core.config import get_settings
from ppls_core.logging import get_logger

logger = get_logger("engagement-svc.notify")


@dataclass(frozen=True)
class DispatchResult:
    """Recorded outcome of a single notification dispatch."""

    provider: str
    audience: str
    title: str
    status: str  # 'dispatched' | 'failed'


class NotificationProvider(Protocol):
    """A push-notification gateway for announcement broadcasts."""

    name: str

    async def dispatch(self, audience: str, title: str, body: str) -> DispatchResult:
        """Push ``title``/``body`` to every guardian in ``audience``."""
        ...


class AcsProvider:
    """Azure Communication Services provider (default).

    STUB: a real implementation would resolve the recipients for
    ``audience`` and send via the ACS SDK.
    """

    name = "acs"

    async def dispatch(self, audience: str, title: str, body: str) -> DispatchResult:
        logger.info(
            "notification.dispatched provider=acs audience=%s title=%r",
            audience,
            title,
        )
        return DispatchResult(
            provider=self.name, audience=audience, title=title, status="dispatched"
        )


class AndroidGatewayProvider:
    """Android FCM gateway provider.

    STUB: a real implementation would push via the Android gateway / FCM.
    """

    name = "android_gateway"

    async def dispatch(self, audience: str, title: str, body: str) -> DispatchResult:
        logger.info(
            "notification.dispatched provider=android_gateway audience=%s title=%r",
            audience,
            title,
        )
        return DispatchResult(
            provider=self.name, audience=audience, title=title, status="dispatched"
        )


def create_provider(name: str | None = None) -> NotificationProvider:
    """Build the notification provider.

    ``name`` overrides the ``NOTIFICATION_PROVIDER`` env var; the default
    (env unset or ``acs``) is the ACS provider.
    """
    provider = (name or get_settings().NOTIFICATION_PROVIDER).lower()
    if provider == "android_gateway":
        return AndroidGatewayProvider()
    return AcsProvider()
