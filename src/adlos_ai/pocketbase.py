"""Async PocketBase relay client with Realtime SSE and automatic polling fallback."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MessageRecord:
    """Represents a record in the PocketBase 'messages' collection."""

    id: str
    room: str
    sender: str
    type: str
    text: str
    file: str = ""
    created: str = ""
    raw: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MessageRecord:
        return cls(
            id=str(data.get("id", "")),
            room=str(data.get("room", "")),
            sender=str(data.get("sender", "")),
            type=str(data.get("type", "")),
            text=str(data.get("text", "")),
            file=str(data.get("file", "")),
            created=str(data.get("created", "")),
            raw=data,
        )


class PocketBaseClient:
    """Async client for the Adlos PocketBase relay."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> PocketBaseClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def list_messages(
        self,
        *,
        filter_expr: str | None = None,
        per_page: int = 50,
    ) -> list[MessageRecord]:
        """Fetch messages from the 'messages' collection ordered oldest-first."""
        params: dict[str, str | int] = {"sort": "created", "perPage": per_page}
        if filter_expr:
            params["filter"] = filter_expr

        resp = await self._client.get(
            f"{self.base_url}/api/collections/messages/records",
            params=params,
        )
        resp.raise_for_status()
        payload = resp.json()
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return [MessageRecord.from_dict(item) for item in items if isinstance(item, dict)]

    async def send_text_message(
        self,
        *,
        room: str,
        sender: str,
        encrypted_text: str,
        msg_type: str = "text",
    ) -> MessageRecord:
        """Create an encrypted text message record on the relay."""
        resp = await self._client.post(
            f"{self.base_url}/api/collections/messages/records",
            json={
                "room": room,
                "sender": sender,
                "type": msg_type,
                "text": encrypted_text,
            },
        )
        resp.raise_for_status()
        return MessageRecord.from_dict(resp.json())

    async def send_file_message(
        self,
        *,
        room: str,
        sender: str,
        encrypted_bytes: bytes,
        filename: str,
        msg_type: str = "file",
        encrypted_text: str = "",
        content_type: str = "application/octet-stream",
    ) -> MessageRecord:
        """Upload an encrypted binary file record (IV + ciphertext) to the relay."""
        data = {
            "room": room,
            "sender": sender,
            "type": msg_type,
            "text": encrypted_text,
        }
        files = {
            "file": (filename, encrypted_bytes, content_type),
        }
        resp = await self._client.post(
            f"{self.base_url}/api/collections/messages/records",
            data=data,
            files=files,
        )
        resp.raise_for_status()
        return MessageRecord.from_dict(resp.json())

    async def download_file(self, record_id: str, filename: str) -> bytes:
        """Download an encrypted file attachment from PocketBase."""
        url = f"{self.base_url}/api/files/messages/{record_id}/{filename}"
        resp = await self._client.get(url)
        resp.raise_for_status()
        return resp.content

    async def delete_message(self, record_id: str) -> None:
        """Delete a processed message record from the relay (ignores 404)."""
        resp = await self._client.delete(
            f"{self.base_url}/api/collections/messages/records/{record_id}"
        )
        if resp.status_code == 404:
            return
        resp.raise_for_status()

    async def _subscribe(self, client_id: str, topics: list[str]) -> None:
        resp = await self._client.post(
            f"{self.base_url}/api/realtime",
            json={"clientId": client_id, "subscriptions": topics},
        )
        resp.raise_for_status()

    async def stream_realtime_creates(
        self,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> AsyncIterator[MessageRecord]:
        """Connect to PocketBase Realtime SSE (/api/realtime) and yield created MessageRecords.

        Raises httpx.HTTPError / ConnectionError if the stream breaks so the caller can
        switch to polling fallback and reconnect with backoff.
        """
        timeout = httpx.Timeout(connect=15.0, read=None, write=15.0, pool=15.0)
        async with self._client.stream(
            "GET",
            f"{self.base_url}/api/realtime",
            headers={"Accept": "text/event-stream"},
            timeout=timeout,
        ) as response:
            response.raise_for_status()
            event_name = ""
            data_lines: list[str] = []

            async for line in response.aiter_lines():
                if stop_event and stop_event.is_set():
                    return

                if line == "":
                    if data_lines:
                        raw_data = "\n".join(data_lines)
                        record = await self._handle_sse_event(event_name, raw_data)
                        if record is not None:
                            yield record
                    event_name = ""
                    data_lines = []
                    continue

                if line.startswith(":"):
                    # SSE comment / keepalive
                    continue
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())

    async def _handle_sse_event(self, event_name: str, raw_data: str) -> MessageRecord | None:
        try:
            payload = json.loads(raw_data)
        except json.JSONDecodeError:
            logger.debug("Ignoring non-JSON SSE payload for event '%s'.", event_name)
            return None

        if event_name == "PB_CONNECT":
            client_id = payload.get("clientId")
            if client_id:
                await self._subscribe(str(client_id), ["messages"])
                logger.info("Connected to PocketBase Realtime SSE (client=%s).", client_id)
            return None

        if (
            (event_name == "messages" or event_name.startswith("messages/"))
            and payload.get("action") == "create"
            and isinstance(payload.get("record"), dict)
        ):
            return MessageRecord.from_dict(payload["record"])

        return None
