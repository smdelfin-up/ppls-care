"""Azure Event Grid publisher for PPLS-CARE domain events.

Events are posted to the topic endpoint as a single-event batch with the
``aeg-sas-key`` header (topic key authentication).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from ppls_core.logging import get_logger

logger = get_logger("ppls_core.events")


class EventGridPublisher:
    """Publishes domain events to an Azure Event Grid topic endpoint."""

    def __init__(self, topic_endpoint: str, topic_key: str) -> None:
        self._endpoint = topic_endpoint
        self._key = topic_key
        self._client = httpx.AsyncClient(timeout=10.0)

    async def publish(self, topic: str, subject: str, data: dict[str, Any]) -> None:
        """Publish one event of type ``topic`` for ``subject`` with payload ``data``.

        Wire format is the EventGridEvent schema (``eventType``/``eventTime``/
        ``dataVersion``): the live topic ``ppls-care-events`` is configured with
        that schema and rejects CloudEvent-shaped bodies (``source``/``type``/
        ``time``) with 400 "unexpected property 'source'". Consumers read
        ``type`` or ``eventType`` so both shapes dispatch.
        """
        event = {
            "id": str(uuid.uuid4()),
            "eventType": topic,
            "eventTime": datetime.now(UTC).isoformat(),
            "dataVersion": "2.0",
            "subject": subject,
            "data": data,
        }
        resp = await self._client.post(
            self._endpoint,
            json=[event],
            headers={"aeg-sas-key": self._key},
        )
        resp.raise_for_status()
        logger.info(f"event.published type={topic} subject={subject}")

    async def close(self) -> None:
        await self._client.aclose()
