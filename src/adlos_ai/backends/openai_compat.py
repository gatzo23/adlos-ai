"""OpenAI-compatible backend for LM Studio, vLLM, LocalAI, OpenWebUI, etc."""

from __future__ import annotations

from typing import Any

import httpx

from adlos_ai.backends.base import BackendError, ChatMessage, LLMBackend


class OpenAICompatBackend(LLMBackend):
    """Client for OpenAI-compatible /v1/chat/completions and /v1/models endpoints."""

    name = "openai"

    def __init__(
        self,
        base_url: str = "http://localhost:1234/v1",
        *,
        api_key: str = "not-needed",
        timeout: float = 180.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def chat(self, model: str, messages: list[ChatMessage]) -> str:
        payload_messages: list[dict[str, Any]] = []
        for msg in messages:
            if msg.images:
                parts: list[dict[str, Any]] = []
                if msg.content:
                    parts.append({"type": "text", "text": msg.content})
                for img in msg.images:
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": img.data_url},
                        }
                    )
                payload_messages.append({"role": msg.role, "content": parts})
            else:
                payload_messages.append({"role": msg.role, "content": msg.content})

        try:
            resp = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json={
                    "model": model,
                    "messages": payload_messages,
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise BackendError(f"OpenAI-compatible request failed: {exc}") from exc
        except ValueError as exc:
            raise BackendError("OpenAI-compatible backend returned invalid JSON.") from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise BackendError("OpenAI-compatible response missing 'choices'.")

        message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            texts = [
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            return "\n".join(t for t in texts if t).strip()

        raise BackendError("OpenAI-compatible response missing message content.")

    async def list_models(self) -> list[str]:
        try:
            resp = await self._client.get(
                f"{self.base_url}/models",
                headers=self._headers(),
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise BackendError(f"Failed to list OpenAI-compatible models: {exc}") from exc
        except ValueError as exc:
            raise BackendError("OpenAI-compatible /models returned invalid JSON.") from exc

        items = data.get("data", []) if isinstance(data, dict) else []
        names = [str(item["id"]) for item in items if isinstance(item, dict) and "id" in item]
        return sorted(names)
