"""In-memory voice message transcription via local Whisper API or faster-whisper."""

from __future__ import annotations

import asyncio
import io
from typing import Any

import httpx

from adlos_ai.config import Settings


class TranscriptionError(RuntimeError):
    """Raised when audio transcription fails or is unavailable."""


def _detect_audio_mime(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".ogg") or lower.endswith(".opus"):
        return "audio/ogg"
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".m4a") or lower.endswith(".aac"):
        return "audio/mp4"
    if lower.endswith(".webm"):
        return "audio/webm"
    return "application/octet-stream"


class AudioTranscriber:
    """Transcribes decrypted audio bytes completely in memory."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=settings.llm_timeout_seconds)
        self._local_model: Any | None = None

    @property
    def is_enabled(self) -> bool:
        return self.settings.whisper_mode != "disabled"

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.m4a") -> str:
        """Transcribe audio bytes and return plaintext transcript."""
        mode = self.settings.whisper_mode
        if mode == "disabled":
            raise TranscriptionError(
                "Voice transcription is disabled. Set ADLOS_AI_WHISPER_MODE=api or local."
            )
        if mode == "api":
            return await self._transcribe_via_api(audio_bytes, filename)
        if mode == "local":
            return await asyncio.to_thread(self._transcribe_locally, audio_bytes)
        raise TranscriptionError(f"Unsupported whisper_mode: {mode}")

    async def _transcribe_via_api(self, audio_bytes: bytes, filename: str) -> str:
        headers: dict[str, str] = {}
        if self.settings.whisper_api_key:
            headers["Authorization"] = f"Bearer {self.settings.whisper_api_key}"

        mime = _detect_audio_mime(filename)
        try:
            resp = await self._client.post(
                self.settings.whisper_api_url,
                headers=headers,
                data={"model": self.settings.whisper_model},
                files={"file": (filename or "voice.m4a", audio_bytes, mime)},
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise TranscriptionError(f"Whisper API request failed: {exc}") from exc

        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                data = resp.json()
            except ValueError as exc:
                raise TranscriptionError("Whisper API returned invalid JSON.") from exc
            text = str(data.get("text", "")).strip()
        else:
            text = resp.text.strip()

        if not text:
            raise TranscriptionError("Whisper API returned an empty transcript.")
        return text

    def _transcribe_locally(self, audio_bytes: bytes) -> str:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise TranscriptionError(
                "faster-whisper is not installed. Install it with: pip install 'adlos-ai[whisper]'"
            ) from exc

        if self._local_model is None:
            self._local_model = WhisperModel(
                self.settings.whisper_local_model,
                device=self.settings.whisper_local_device,
                compute_type=self.settings.whisper_local_compute_type,
            )

        segments, _info = self._local_model.transcribe(io.BytesIO(audio_bytes))
        transcript = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        if not transcript:
            raise TranscriptionError("Local Whisper returned an empty transcript.")
        return transcript
