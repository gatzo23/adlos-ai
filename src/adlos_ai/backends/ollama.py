"""Native Ollama backend using /api/chat and /api/tags."""

from __future__ import annotations

from typing import Any

import httpx

from adlos_ai.backends.base import BackendError, ChatMessage, LLMBackend


class OllamaBackend(LLMBackend):
    """Client for Ollama's native REST API (/api/chat, /api/tags)."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        *,
        timeout: float = 180.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def chat(self, model: str, messages: list[ChatMessage]) -> str:
        payload_messages: list[dict[str, Any]] = []
        for msg in messages:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.images:
                entry["images"] = [img.base64_str for img in msg.images]
            payload_messages.append(entry)

        try:
            resp = await self._client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": model,
                    "messages": payload_messages,
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise BackendError(f"Ollama request failed: {exc}") from exc
        except ValueError as exc:
            raise BackendError("Ollama returned invalid JSON.") from exc

        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict) or "content" not in message:
            raise BackendError("Ollama response missing 'message.content'.")
        return str(message["content"]).strip()

    async def list_models(self) -> list[str]:
        try:
            resp = await self._client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise BackendError(f"Failed to list Ollama models: {exc}") from exc
        except ValueError as exc:
            raise BackendError("Ollama /api/tags returned invalid JSON.") from exc

        models = data.get("models", []) if isinstance(data, dict) else []
        names = [str(item["name"]) for item in models if isinstance(item, dict) and "name" in item]
        return sorted(names)
