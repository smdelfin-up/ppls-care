"""Public inquiry intake router (QA-01, P-3.4).

POST /v1/admissions/inquiries — public (no JWT), rate-limited to 10
requests/minute per client IP (openapi/admissions.yaml). Inserts an
``inquiry_leads`` row with ``lead_status = 'New Inquiry'`` and returns the
tracking UUID. Child details are captured later during follow-up.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from schemas import InquiryCreate, InquiryCreated, LeadStatus

RATE_LIMIT_PER_MINUTE = 10
WINDOW_SECONDS = 60.0


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by client IP."""

    def __init__(self, limit: int = RATE_LIMIT_PER_MINUTE, window: float = WINDOW_SECONDS):
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = [t for t in self._hits.get(key, []) if now - t < self.window]
        if len(hits) >= self.limit:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        return True

    def reset(self) -> None:
        self._hits.clear()


limiter = SlidingWindowRateLimiter()


async def rate_limit(request: Request) -> None:
    """FastAPI dependency: 429 when the client exceeds the window budget."""
    client = request.client
    key = client.host if client else "unknown"
    if not limiter.allow(key):
        raise HTTPException(status_code=429, detail="rate limit exceeded")


router = APIRouter(prefix="/v1/admissions", tags=["inquiries"])


@router.post(
    "/inquiries",
    status_code=201,
    response_model=InquiryCreated,
    dependencies=[Depends(rate_limit)],
)
async def create_inquiry(payload: InquiryCreate, request: Request) -> dict:
    """Insert a new lead from the public inquiry form."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.db_session_factory
    async with factory() as session:
        async with session.begin():
            result = await session.execute(
                text(
                    """
                    INSERT INTO admissions.inquiry_leads
                        (parent_name, contact_no, target_level, source, lead_status)
                    VALUES
                        (:parent_name, :contact_no, :target_level, :source, :lead_status)
                    RETURNING lead_id
                    """
                ),
                {
                    "parent_name": payload.name,
                    "contact_no": payload.contact,
                    "target_level": payload.level_of_interest,
                    "source": payload.source,
                    "lead_status": LeadStatus.NEW_INQUIRY.value,
                },
            )
            lead_id = result.scalar_one()
    return {"lead_id": lead_id}
