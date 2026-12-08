"""Base types and abstract interface for local LLM backends."""

from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


class BackendError(RuntimeError):
    """Raised when an LLM backend request fails or returns an invalid response."""


def detect_image_mime(data: bytes, filename: str = "") -> str:
    """Detect image MIME type from magic bytes with filename extension fallback."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    lower = filename.lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    return "image/jpeg"


@dataclass(slots=True)
class ImageAttachment:
    """In-memory decrypted image ready for multimodal LLM requests."""

    data: bytes
    mime_type: str = "image/jpeg"

    @property
    def base64_str(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    @property
    def data_url(self) -> str:
        return f"data:{self.mime_type};base64,{self.base64_str}"


@dataclass(slots=True)
class ChatMessage:
    """Normalized chat message passed to LLM backends."""

    role: Literal["system", "user", "assistant"]
    content: str
    images: list[ImageAttachment] = field(default_factory=list)


class LLMBackend(ABC):
    """Abstract interface for LLM providers (Ollama, OpenAI-compatible, etc.)."""

    name: str

    @abstractmethod
    async def chat(self, model: str, messages: list[ChatMessage]) -> str:
        """Send chat messages to the model and return the assistant's text reply."""

    @abstractmethod
    async def list_models(self) -> list[str]:
        """Return available model identifiers from the backend."""

    @abstractmethod
    async def close(self) -> None:
        """Release any underlying HTTP resources."""
