"""Response envelope + idempotency middleware for PPLS-CARE services.

EnvelopeMiddleware
    Wraps every JSON response in the PPLS-CARE envelope:
      success: {"success": true,  "data": ..., "request_id": "..."}
      error:   {"success": false, "error": {"code": "...", "message": "..."},
                "request_id": "..."}
    Reads X-Request-Id from the request (generates a UUID when absent) and
    echoes it in the envelope and the response header.

IdempotencyMiddleware
    For POSTs carrying an Idempotency-Key header, caches the final response
    under idem:<key> for 24 hours and replays it on duplicates, so a retried
    request never double-inserts.

Store: Redis when REDIS_URL is set (production, P-6.2), otherwise an
in-process store (local dev / tests).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

REQUEST_ID_HEADER = "x-request-id"
IDEMPOTENCY_KEY_HEADER = "idempotency-key"
IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60  # 24 hours

_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
}


def _scope_headers(scope) -> dict[str, str]:
    return {k.lower().decode(): v.decode() for k, v in scope.get("headers", [])}


def _error_message(payload: Any) -> str:
    """Extract a human message from a FastAPI error body ({"detail": ...})."""
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = [
            str(item.get("msg", item)) if isinstance(item, dict) else str(item)
            for item in detail
        ]
        return "; ".join(parts) or "Request failed."
    if payload is None:
        return "Request failed."
    return json.dumps(payload)


class EnvelopeMiddleware:
    """Wrap all JSON responses in the PPLS-CARE envelope (see module docstring).

    Non-JSON responses pass through untouched.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _scope_headers(scope).get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        state: dict[str, Any] = {"status": 500, "start": None, "chunks": [], "json": False}

        async def send_wrapper(message):
            mtype = message["type"]
            if mtype == "http.response.start":
                state["status"] = message["status"]
                state["start"] = message
                ctype = ""
                for k, v in message.get("headers", []):
                    if k.lower() == b"content-type":
                        ctype = v.decode().lower()
                        break
                state["json"] = ctype.startswith("application/json")
                if not state["json"]:
                    await send(message)
                return
            if mtype != "http.response.body" or not state["json"]:
                await send(message)
                return
            state["chunks"].append(message.get("body", b""))
            if message.get("more_body"):
                return
            await self._emit_wrapped(send, state, request_id)

        await self.app(scope, receive, send_wrapper)

    async def _emit_wrapped(self, send, state, request_id):
        raw = b"".join(state["chunks"])
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = None
        status = state["status"]
        if status < 400:
            wrapped = {"success": True, "data": payload, "request_id": request_id}
        else:
            wrapped = {
                "success": False,
                "error": {
                    "code": _ERROR_CODES.get(status, f"HTTP_{status}"),
                    "message": _error_message(payload),
                },
                "request_id": request_id,
            }
        body = json.dumps(wrapped).encode()
        headers = [
            (k, v)
            for k, v in state["start"].get("headers", [])
            if k.lower() not in (b"content-length", b"content-type")
        ]
        headers += [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (REQUEST_ID_HEADER.encode(), request_id.encode()),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
class _MemoryIdempotencyStore:
    """In-process idempotency cache (local dev / tests)."""

    def __init__(self):
        self._data: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        if time.time() > item[0]:
            self._data.pop(key, None)
            return None
        return item[1]

    async def set(self, key: str, value: str, ttl: int) -> None:
        self._data[key] = (time.time() + ttl, value)


class _RedisIdempotencyStore:
    """Redis-backed idempotency cache (production; REDIS_URL)."""

    def __init__(self, url: str):
        import redis.asyncio as redis

        self._client = redis.from_url(url)

    async def get(self, key: str) -> str | None:
        value = await self._client.get(key)
        return value.decode() if value else None

    async def set(self, key: str, value: str, ttl: int) -> None:
        await self._client.set(key, value, ex=ttl)


def create_idempotency_store():
    """Redis when REDIS_URL is set, otherwise the in-process store."""
    url = os.environ.get("REDIS_URL")
    if url:
        try:
            return _RedisIdempotencyStore(url)
        except ImportError:
            pass
    return _MemoryIdempotencyStore()


class IdempotencyMiddleware:
    """Replay cached responses for POSTs carrying an Idempotency-Key header.

    Cache key: idem:<key>, TTL 24 hours. Caches the successful (2xx) response
    (status, headers, body) so a retried request returns the identical
    response without re-executing the handler (no double insert). Error
    responses are never cached: they are transient or fixable and must not
    pin a retried request to a stale failure.
    """

    def __init__(self, app, store=None):
        self.app = app
        self.store = store or create_idempotency_store()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        key = _scope_headers(scope).get(IDEMPOTENCY_KEY_HEADER)
        if not key:
            await self.app(scope, receive, send)
            return

        cache_key = f"idem:{key}"
        cached = await self.store.get(cache_key)
        if cached is not None:
            status, headers, body_hex = json.loads(cached)
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [(bytes.fromhex(k), bytes.fromhex(v)) for k, v in headers],
                }
            )
            await send({"type": "http.response.body", "body": bytes.fromhex(body_hex)})
            return

        state: dict[str, Any] = {"status": 500, "headers": [], "chunks": []}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                state["headers"] = [tuple(h) for h in message.get("headers", [])]
                return
            if message["type"] != "http.response.body":
                return
            state["chunks"].append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(state["chunks"])
            # Cache only successful responses. Errors (422/429/500) are
            # transient or fixable; replaying them would pin a retried
            # request to a stale failure for the full 24 h TTL.
            if state["status"] < 300:
                await self.store.set(
                    cache_key,
                    json.dumps(
                        [
                            state["status"],
                            [[k.hex(), v.hex()] for k, v in state["headers"]],
                            body.hex(),
                        ]
                    ),
                    IDEMPOTENCY_TTL_SECONDS,
                )
            await send(
                {
                    "type": "http.response.start",
                    "status": state["status"],
                    "headers": state["headers"],
                }
            )
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, send_wrapper)

