"""Core Adlos-to-LLM E2EE bridge orchestration."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from typing import Literal

from adlos_ai.audio import AudioTranscriber, TranscriptionError
from adlos_ai.backends.base import (
    BackendError,
    ChatMessage,
    ImageAttachment,
    LLMBackend,
    detect_image_mime,
)
from adlos_ai.backends.ollama import OllamaBackend
from adlos_ai.backends.openai_compat import OpenAICompatBackend
from adlos_ai.commands import handle_command
from adlos_ai.config import Settings
from adlos_ai.crypto import (
    CryptoError,
    decode_room_key,
    decrypt_bytes,
    decrypt_text,
    derive_room_id,
    derive_room_id_alt,
    encrypt_text,
)
from adlos_ai.pocketbase import MessageRecord, PocketBaseClient
from adlos_ai.state import BotState, PairedPeer, StateStore

logger = logging.getLogger(__name__)

_DEFAULT_IMAGE_PROMPT = "Please describe and analyze this image."


class AdlosBridge:
    """End-to-end encrypted bridge between Adlos Messenger and local AI backends.

    Privacy guarantee:
    Plaintext message contents, captions, transcripts, and room keys are NEVER logged.
    """

    def __init__(
        self,
        settings: Settings,
        state_store: StateStore,
        *,
        pb_client: PocketBaseClient | None = None,
        ollama_backend: LLMBackend | None = None,
        openai_backend: LLMBackend | None = None,
        transcriber: AudioTranscriber | None = None,
        pair_mode: bool = False,
    ) -> None:
        self.settings = settings
        self.state_store = state_store
        self.pair_mode = pair_mode

        self.pb = pb_client or PocketBaseClient(settings.relay_url)
        self._owns_pb = pb_client is None

        self.backends: dict[Literal["ollama", "openai"], LLMBackend] = {
            "ollama": ollama_backend
            or OllamaBackend(
                settings.ollama_base_url,
                timeout=settings.llm_timeout_seconds,
            ),
            "openai": openai_backend
            or OpenAICompatBackend(
                settings.openai_base_url,
                api_key=settings.openai_api_key,
                timeout=settings.llm_timeout_seconds,
            ),
        }
        self._owns_ollama = ollama_backend is None
        self._owns_openai = openai_backend is None

        self.transcriber = transcriber or AudioTranscriber(settings)
        self._owns_transcriber = transcriber is None

        self._histories: dict[str, list[ChatMessage]] = {}
        self._seen_ids: set[str] = set()
        self._seen_queue: deque[str] = deque()
        self._max_seen = 4096
        self._sse_connected = False

    @property
    def state(self) -> BotState:
        return self.state_store.state

    async def close(self) -> None:
        if self._owns_pb:
            await self.pb.close()
        if self._owns_ollama:
            await self.backends["ollama"].close()
        if self._owns_openai:
            await self.backends["openai"].close()
        if self._owns_transcriber:
            await self.transcriber.close()

    # --- Per-room config & history helpers ---

    def get_backend_name_for_peer(self, peer: PairedPeer) -> Literal["ollama", "openai"]:
        return peer.backend or self.settings.llm_backend

    def get_backend_for_peer(self, peer: PairedPeer) -> LLMBackend:
        return self.backends[self.get_backend_name_for_peer(peer)]

    def get_model_for_peer(self, peer: PairedPeer) -> str:
        return peer.model or self.settings.llm_model

    def get_system_prompt_for_peer(self, peer: PairedPeer) -> str:
        return peer.system_prompt or self.settings.system_prompt

    def get_history(self, room_id: str) -> list[ChatMessage]:
        return self._histories.setdefault(room_id, [])

    def clear_history(self, room_id: str) -> None:
        self._histories[room_id] = []

    def _append_history(self, room_id: str, message: ChatMessage) -> None:
        limit = self.settings.max_history_messages
        if limit <= 0:
            return
        history = self._histories.setdefault(room_id, [])
        history.append(message)
        if len(history) > limit:
            del history[:-limit]

    def _mark_seen(self, record_id: str) -> bool:
        """Record an ID as seen. Returns False if it was already seen."""
        if not record_id or record_id in self._seen_ids:
            return False
        self._seen_ids.add(record_id)
        self._seen_queue.append(record_id)
        while len(self._seen_queue) > self._max_seen:
            oldest = self._seen_queue.popleft()
            self._seen_ids.discard(oldest)
        return True

    # --- Record processing ---

    async def handle_record(self, record: MessageRecord) -> bool:
        """Process a single PocketBase message record.

        Returns True if the record was addressed to this bot and handled.
        """
        if not record.id or not self._mark_seen(record.id):
            return False

        # Ignore our own outgoing messages
        if record.sender == self.settings.bot_name and record.type != "handshake":
            return False

        # 1. Check for handshake messages
        if record.type == "handshake":
            return await self._handle_handshake(record)

        # 2. Check if record belongs to a paired room
        peer = self.state.get_peer_by_room(record.room)
        if peer is None:
            return False

        logger.info(
            "Received message record=%s room=%s type=%s has_file=%s",
            record.id,
            record.room,
            record.type or "text",
            bool(record.file),
        )

        # Download attachment BEFORE deleting the record from the relay
        encrypted_file_bytes: bytes | None = None
        if record.file:
            try:
                encrypted_file_bytes = await self.pb.download_file(record.id, record.file)
            except Exception as exc:
                logger.warning(
                    "Failed to download attachment for record=%s room=%s: %s",
                    record.id,
                    record.room,
                    exc,
                )

        # Delete processed direct message from relay right away
        await self._safe_delete(record.id)

        msg_type = (record.type or "text").lower()
        if msg_type == "image":
            await self._handle_image_message(peer, record, encrypted_file_bytes)
        elif msg_type == "audio":
            await self._handle_audio_message(peer, record, encrypted_file_bytes)
        else:
            await self._handle_text_message(peer, record)

        return True

    async def _handle_handshake(self, record: MessageRecord) -> bool:
        try:
            payload = json.loads(record.text)
        except (json.JSONDecodeError, TypeError):
            return False

        if not isinstance(payload, dict) or payload.get("type") != "handshake":
            return False

        sender_id = str(payload.get("sender_id", "")).strip()
        sender_name = str(payload.get("sender_name") or record.sender or "").strip()
        room_key = str(payload.get("room_key", "")).strip()
        server_url = str(payload.get("server_url") or self.settings.relay_url).strip()

        if not sender_id or not room_key:
            return False

        expected_primary = derive_room_id(sender_id, self.state.bot_id)
        expected_alt = derive_room_id_alt(sender_id, self.state.bot_id)
        if record.room not in (expected_primary, expected_alt):
            # Handshake is for a different bot/user pair on the shared relay.
            return False

        # Validate 32-byte key format before trusting it
        try:
            decode_room_key(room_key)
        except CryptoError:
            logger.warning(
                "Rejected handshake record=%s room=%s: invalid room_key format.",
                record.id,
                record.room,
            )
            return False

        # Enforce allowlist
        if not self.state.is_sender_allowed(sender_id, pair_mode=self.pair_mode):
            logger.warning(
                "Rejected handshake from unpaired sender_id=%s room=%s "
                "(restart with --pair to allow new peers).",
                sender_id,
                record.room,
            )
            return False

        peer = PairedPeer(
            sender_id=sender_id,
            sender_name=sender_name,
            room_id=record.room,
            room_key=room_key,
            server_url=server_url.rstrip("/"),
        )
        self.state.upsert_peer(peer)
        self.state_store.save()

        logger.info(
            "Paired peer sender_id=%s room=%s (total_peers=%d).",
            sender_id,
            record.room,
            len(self.state.peers),
        )

        # Delete handshake record from relay and send encrypted greeting
        await self._safe_delete(record.id)

        greeting = (
            f"Connected to {self.settings.bot_name} (E2EE active).\n"
            f"Backend: {self.get_backend_name_for_peer(peer)} | "
            f"Model: {self.get_model_for_peer(peer)}\n"
            "Send /help to see available commands."
        )
        await self._send_encrypted_reply(peer, greeting)
        return True

    async def _handle_text_message(self, peer: PairedPeer, record: MessageRecord) -> None:
        if not record.text:
            return
        try:
            plaintext = decrypt_text(record.text, peer.room_key)
        except CryptoError as exc:
            logger.warning(
                "Failed to decrypt text message record=%s room=%s: %s",
                record.id,
                record.room,
                exc,
            )
            return

        # Check slash commands first
        cmd_result = await handle_command(plaintext, peer, self)
        if cmd_result.handled:
            logger.info("Executed chat command in room=%s.", peer.room_id)
            if cmd_result.reply:
                await self._send_encrypted_reply(peer, cmd_result.reply)
            return

        await self._generate_and_reply(peer, user_text=plaintext)

    async def _handle_image_message(
        self,
        peer: PairedPeer,
        record: MessageRecord,
        encrypted_file_bytes: bytes | None,
    ) -> None:
        if not encrypted_file_bytes:
            await self._send_encrypted_reply(
                peer,
                "Could not download the encrypted image attachment from the relay.",
            )
            return

        try:
            image_bytes = decrypt_bytes(encrypted_file_bytes, peer.room_key)
        except CryptoError as exc:
            logger.warning(
                "Failed to decrypt image record=%s room=%s: %s",
                record.id,
                record.room,
                exc,
            )
            await self._send_encrypted_reply(peer, "Failed to decrypt image attachment.")
            return

        caption = ""
        if record.text:
            try:
                caption = decrypt_text(record.text, peer.room_key).strip()
            except CryptoError:
                caption = ""

        mime_type = detect_image_mime(image_bytes, record.file)
        attachment = ImageAttachment(data=image_bytes, mime_type=mime_type)
        prompt = caption or _DEFAULT_IMAGE_PROMPT

        logger.info(
            "Decrypted image in-memory room=%s mime=%s bytes=%d.",
            peer.room_id,
            mime_type,
            len(image_bytes),
        )
        await self._generate_and_reply(
            peer,
            user_text=prompt,
            images=[attachment],
            history_text=caption or "[Image]",
        )

    async def _handle_audio_message(
        self,
        peer: PairedPeer,
        record: MessageRecord,
        encrypted_file_bytes: bytes | None,
    ) -> None:
        if not self.transcriber.is_enabled:
            await self._send_encrypted_reply(
                peer,
                "Voice transcription is currently disabled. "
                "Enable ADLOS_AI_WHISPER_MODE=api or local to process voice messages.",
            )
            return

        if not encrypted_file_bytes:
            await self._send_encrypted_reply(
                peer,
                "Could not download the encrypted audio attachment from the relay.",
            )
            return

        try:
            audio_bytes = decrypt_bytes(encrypted_file_bytes, peer.room_key)
        except CryptoError as exc:
            logger.warning(
                "Failed to decrypt audio record=%s room=%s: %s",
                record.id,
                record.room,
                exc,
            )
            await self._send_encrypted_reply(peer, "Failed to decrypt voice message.")
            return

        logger.info(
            "Decrypted audio in-memory room=%s bytes=%d.",
            peer.room_id,
            len(audio_bytes),
        )
        try:
            transcript = await self.transcriber.transcribe(
                audio_bytes,
                filename=record.file or "voice.m4a",
            )
        except TranscriptionError as exc:
            logger.warning("Audio transcription failed in room=%s: %s", peer.room_id, exc)
            await self._send_encrypted_reply(peer, f"Voice transcription failed: {exc}")
            return

        await self._generate_and_reply(peer, user_text=transcript)

    async def _generate_and_reply(
        self,
        peer: PairedPeer,
        *,
        user_text: str,
        images: list[ImageAttachment] | None = None,
        history_text: str | None = None,
    ) -> None:
        backend = self.get_backend_for_peer(peer)
        model = self.get_model_for_peer(peer)
        system_prompt = self.get_system_prompt_for_peer(peer)

        messages: list[ChatMessage] = []
        if system_prompt:
            messages.append(ChatMessage(role="system", content=system_prompt))
        messages.extend(self.get_history(peer.room_id))
        messages.append(ChatMessage(role="user", content=user_text, images=images or []))

        try:
            reply = await backend.chat(model=model, messages=messages)
        except BackendError as exc:
            logger.warning(
                "LLM backend '%s' failed for room=%s model=%s: %s",
                backend.name,
                peer.room_id,
                model,
                exc,
            )
            await self._send_encrypted_reply(
                peer,
                f"LLM error ({backend.name}/{model}): {exc}",
            )
            return

        if not reply:
            reply = "(Empty response from model)"

        # Persist text-only history to avoid retaining raw image buffers in RAM
        self._append_history(
            peer.room_id,
            ChatMessage(role="user", content=history_text or user_text),
        )
        self._append_history(
            peer.room_id,
            ChatMessage(role="assistant", content=reply),
        )
        await self._send_encrypted_reply(peer, reply)

    async def _send_encrypted_reply(self, peer: PairedPeer, plaintext: str) -> None:
        encrypted = encrypt_text(plaintext, peer.room_key)
        created = await self.pb.send_text_message(
            room=peer.room_id,
            sender=self.settings.bot_name,
            encrypted_text=encrypted,
            msg_type="text",
        )
        if created.id:
            self._mark_seen(created.id)
        logger.info(
            "Sent encrypted reply record=%s room=%s bytes=%d.",
            created.id,
            peer.room_id,
            len(encrypted),
        )

    async def _safe_delete(self, record_id: str) -> None:
        try:
            await self.pb.delete_message(record_id)
        except Exception as exc:
            logger.warning("Failed to delete relay record=%s: %s", record_id, exc)

    # --- Event loops: Realtime SSE + Polling fallback ---

    async def poll_once(self) -> int:
        """Fetch recent messages from the relay and process any addressed to this bot."""
        records = await self.pb.list_messages(per_page=50)
        handled = 0
        for record in records:
            if await self.handle_record(record):
                handled += 1
        return handled

    async def run(self, stop_event: asyncio.Event | None = None) -> None:
        """Run the bridge with PocketBase Realtime SSE and automatic polling fallback."""
        stop = stop_event or asyncio.Event()
        logger.info(
            "Starting %s (bot_id=%s, relay=%s, backend=%s, model=%s, pair_mode=%s)",
            self.settings.bot_name,
            self.state.bot_id,
            self.settings.relay_url,
            self.settings.llm_backend,
            self.settings.llm_model,
            self.pair_mode,
        )

        # Initial catch-up poll for messages sent while offline
        try:
            await self.poll_once()
        except Exception as exc:
            logger.warning("Initial poll failed: %s", exc)

        sse_task = asyncio.create_task(self._sse_loop(stop), name="pocketbase-sse")
        poll_task = asyncio.create_task(self._polling_loop(stop), name="pocketbase-poll")

        try:
            await stop.wait()
        finally:
            sse_task.cancel()
            poll_task.cancel()
            await asyncio.gather(sse_task, poll_task, return_exceptions=True)

    async def _sse_loop(self, stop: asyncio.Event) -> None:
        backoff = 1.0
        while not stop.is_set():
            try:
                self._sse_connected = True
                async for record in self.pb.stream_realtime_creates(stop_event=stop):
                    backoff = 1.0
                    await self.handle_record(record)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._sse_connected = False
                logger.warning(
                    "Realtime SSE disconnected (%s); polling fallback active. "
                    "Reconnecting in %.1fs.",
                    exc,
                    backoff,
                )
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=backoff)
                backoff = min(backoff * 2.0, 30.0)
            else:
                self._sse_connected = False

    async def _polling_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            interval = (
                max(self.settings.poll_interval_seconds * 5.0, 15.0)
                if self._sse_connected
                else self.settings.poll_interval_seconds
            )
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                return
            except TimeoutError:
                pass

            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Polling fallback error: %s", exc)
