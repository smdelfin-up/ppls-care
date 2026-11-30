"""Azure Blob Storage document store for PPLS-CARE (no SDK).

Minimal async client using the Blob REST API with Shared Key
(connection-string) authentication. Document paths are stored under a single
container; returned URIs use the ``blob://container/path`` form.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from ppls_core.logging import get_logger

logger = get_logger("ppls_core.blobs")


class BlobDocumentStore:
    """Minimal async Azure Blob client (Shared Key auth via connection string)."""

    def __init__(self, connection_string: str, container: str = "ppls-docs") -> None:
        parts = dict(
            part.split("=", 1)
            for part in connection_string.split(";")
            if "=" in part
        )
        self._account = parts["AccountName"]
        self._key = parts["AccountKey"]
        suffix = parts.get("EndpointSuffix", "core.windows.net")
        protocol = parts.get("DefaultEndpointsProtocol", "https")
        self._base = f"{protocol}://{self._account}.{suffix}"
        self._container = container
        self._client = httpx.AsyncClient(timeout=30.0)

    def _auth_headers(
        self,
        verb: str,
        canonicalized_resource: str,
        content_type: str = "",
        content_length: str = "",
    ) -> dict[str, str]:
        """Build Shared Key authorization headers for a blob operation."""
        date = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        canonicalized_headers = "x-ms-blob-type:BlockBlob\n" if verb == "PUT" else ""
        string_to_sign = "\n".join(
            [
                verb,
                "",  # Content-Encoding
                "",  # Content-Language
                content_length,
                "",  # Content-MD5
                content_type,
                "",  # Date (x-ms-date used instead)
                "",  # If-Modified-Since
                "",  # If-Match
                "",  # If-None-Match
                "",  # If-Unmodified-Since
                "",  # Range
                canonicalized_headers,
                canonicalized_resource,
            ]
        )
        key = base64.b64decode(self._key)
        signature = base64.b64encode(
            hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).digest()
        ).decode("ascii")
        headers = {
            "Authorization": f"SharedKey {self._account}:{signature}",
            "x-ms-date": date,
        }
        if verb == "PUT":
            headers["x-ms-blob-type"] = "BlockBlob"
        return headers

    async def upload(self, path: str, data: bytes) -> str:
        """PUT ``data`` to blob ``path``; returns the ``blob://`` URI."""
        blob = path.lstrip("/")
        url = f"{self._base}/{self._container}/{quote(blob)}"
        headers = self._auth_headers(
            "PUT",
            f"/{self._container}/{blob}",
            content_type="application/octet-stream",
            content_length=str(len(data)),
        )
        headers["Content-Type"] = "application/octet-stream"
        resp = await self._client.put(url, content=data, headers=headers)
        resp.raise_for_status()
        logger.info(f"blob.uploaded {blob}")
        return f"blob://{self._container}/{blob}"

    async def download(self, path: str) -> bytes:
        """GET the bytes of blob ``path``."""
        blob = path.lstrip("/")
        url = f"{self._base}/{self._container}/{quote(blob)}"
        headers = self._auth_headers("GET", f"/{self._container}/{blob}")
        resp = await self._client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.content

    async def close(self) -> None:
        await self._client.aclose()
