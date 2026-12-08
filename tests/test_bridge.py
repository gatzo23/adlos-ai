"""Integration tests for AdlosBridge: handshake, E2EE, commands, vision, audio, privacy."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from adlos_ai.audio import AudioTranscriber
from adlos_ai.backends.base import ChatMessage, LLMBackend
from adlos_ai.bridge import AdlosBridge
from adlos_ai.config import Settings
from adlos_ai.crypto import (
    decrypt_text,
    derive_room_id,
    derive_room_id_alt,
    encrypt_bytes,
    encrypt_text,
    generate_room_key,
)
from adlos_ai.pocketbase import MessageRecord
from adlos_ai.state import StateStore


class FakePocketBase:
    """In-memory PocketBase double recording sent messages, deletions, and files."""

    def __init__(self) -> None:
        self.sent: list[MessageRecord] = []
        self.deleted: list[str] = []
        self.files: dict[tuple[str, str], bytes] = {}
        self._counter = 0

    async def close(self) -> None:
        return

    async def send_text_message(
        self,
        *,
        room: str,
        sender: str,
        encrypted_text: str,
        msg_type: str = "text",
    ) -> MessageRecord:
        self._counter += 1
        rec = MessageRecord(
            id=f"sent_{self._counter}",
            room=room,
            sender=sender,
            type=msg_type,
            text=encrypted_text,
        )
        self.sent.append(rec)
        return rec

    async def download_file(self, record_id: str, filename: str) -> bytes:
        return self.files[(record_id, filename)]

    async def delete_message(self, record_id: str) -> None:
        self.deleted.append(record_id)


class FakeBackend(LLMBackend):
    def __init__(self, name: str, models: list[str]) -> None:
        self.name = name
        self.models = models
        self.calls: list[tuple[str, list[ChatMessage]]] = []

    async def chat(self, model: str, messages: list[ChatMessage]) -> str:
        self.calls.append((model, list(messages)))
        last = messages[-1]
        if last.images:
            return f"[{self.name}/{model}] Saw {len(last.images)} image(s): {last.content}"
        return f"[{self.name}/{model}] Echo: {last.content}"

    async def list_models(self) -> list[str]:
        return self.models

    async def close(self) -> None:
        return


class FakeTranscriber(AudioTranscriber):
    def __init__(self, settings: Settings, transcript: str) -> None:
        super().__init__(settings)
        self._transcript = transcript
        self.received_bytes: list[bytes] = []

    @property
    def is_enabled(self) -> bool:
        return True

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.m4a") -> str:
        self.received_bytes.append(audio_bytes)
        return self._transcript


def _make_bridge(
    tmp_path: Path,
    *,
    pair_mode: bool = False,
    whisper_transcript: str | None = None,
) -> tuple[AdlosBridge, FakePocketBase, FakeBackend, FakeBackend]:
    settings = Settings(
        _env_file=None,  # type: ignore[arg-type]
        relay_url="https://your-pocketbase.example.com",
        bot_name="Adlos AI",
        bot_id="adlos_ai_bot01",
        llm_backend="ollama",
        llm_model="llama3.2",
        state_file=tmp_path / "state.json",
    )
    store = StateStore(settings.state_file, fixed_bot_id=settings.bot_id)
    pb = FakePocketBase()
    ollama = FakeBackend("ollama", ["llama3.2", "llama3.2-vision"])
    openai = FakeBackend("openai", ["lmstudio-qwen"])
    transcriber: Any = (
        FakeTranscriber(settings, whisper_transcript)
        if whisper_transcript is not None
        else AudioTranscriber(settings)
    )
    bridge = AdlosBridge(
        settings,
        store,
        pb_client=pb,  # type: ignore[arg-type]
        ollama_backend=ollama,
        openai_backend=openai,
        transcriber=transcriber,
        pair_mode=pair_mode,
    )
    return bridge, pb, ollama, openai


@pytest.mark.asyncio
async def test_handshake_primary_and_alt_and_allowlist(tmp_path: Path) -> None:
    bridge, pb, _, _ = _make_bridge(tmp_path, pair_mode=False)
    room_key = generate_room_key()
    room_id = derive_room_id("alice_01", "adlos_ai_bot01")

    # 1. Handshake for a DIFFERENT bot is ignored
    other_hs = MessageRecord(
        id="rec_other",
        room=derive_room_id("alice_01", "someone_else"),
        sender="Alice",
        type="handshake",
        text=json.dumps(
            {
                "type": "handshake",
                "sender_id": "alice_01",
                "sender_name": "Alice",
                "room_key": room_key,
                "server_url": "https://your-pocketbase.example.com",
            }
        ),
    )
    assert await bridge.handle_record(other_hs) is False
    assert not pb.sent

    # 2. Valid first handshake is accepted even with pair_mode=False
    hs = MessageRecord(
        id="rec_hs_1",
        room=room_id,
        sender="Alice",
        type="handshake",
        text=json.dumps(
            {
                "type": "handshake",
                "sender_id": "alice_01",
                "sender_name": "Alice",
                "room_key": room_key,
                "server_url": "https://your-pocketbase.example.com",
            }
        ),
    )
    assert await bridge.handle_record(hs) is True
    assert "rec_hs_1" in pb.deleted
    assert len(pb.sent) == 1
    welcome = decrypt_text(pb.sent[0].text, room_key)
    assert "Connected to Adlos AI" in welcome

    # 3. Second unknown user is REJECTED when pair_mode=False
    bob_key = generate_room_key()
    bob_room_alt = derive_room_id_alt("bob_02", "adlos_ai_bot01")
    bob_hs = MessageRecord(
        id="rec_hs_bob_1",
        room=bob_room_alt,
        sender="Bob",
        type="handshake",
        text=json.dumps(
            {
                "type": "handshake",
                "sender_id": "bob_02",
                "sender_name": "Bob",
                "room_key": bob_key,
                "server_url": "https://your-pocketbase.example.com",
            }
        ),
    )
    assert await bridge.handle_record(bob_hs) is False
    assert "bob_02" not in bridge.state.peers

    # 4. Same Bob handshake (using deriveRoomIdAlt!) succeeds when pair_mode=True
    bridge.pair_mode = True
    bob_hs_retry = MessageRecord(
        id="rec_hs_bob_2",
        room=bob_room_alt,
        sender="Bob",
        type="handshake",
        text=bob_hs.text,
    )
    assert await bridge.handle_record(bob_hs_retry) is True
    assert "bob_02" in bridge.state.peers
    assert bridge.state.peers["bob_02"].room_id == bob_room_alt


@pytest.mark.asyncio
async def test_text_chat_commands_and_no_plaintext_logging(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    bridge, pb, ollama, openai = _make_bridge(tmp_path)
    room_key = generate_room_key()
    room_id = derive_room_id("alice_01", "adlos_ai_bot01")

    # Pair Alice
    await bridge.handle_record(
        MessageRecord(
            id="hs1",
            room=room_id,
            sender="Alice",
            type="handshake",
            text=json.dumps(
                {
                    "type": "handshake",
                    "sender_id": "alice_01",
                    "sender_name": "Alice",
                    "room_key": room_key,
                    "server_url": "https://your-pocketbase.example.com",
                }
            ),
        )
    )

    secret_user_text = "SUPER_SECRET_USER_PLAINTEXT_994411"
    await bridge.handle_record(
        MessageRecord(
            id="msg1",
            room=room_id,
            sender="Alice",
            type="text",
            text=encrypt_text(secret_user_text, room_key),
        )
    )
    assert "msg1" in pb.deleted
    reply_plain = decrypt_text(pb.sent[-1].text, room_key)
    assert secret_user_text in reply_plain

    # Verify NO plaintext message content or room_key was ever logged
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert secret_user_text not in all_logs
    assert room_key not in all_logs

    # Test slash commands: /help, /models, /model, /backend, /system, /status, /reset
    for idx, cmd in enumerate(
        [
            "/help",
            "/models",
            "/model llama3.2-vision",
            "/backend openai",
            "/models",
            "/system You are a pirate.",
            "/status",
            "/reset",
        ],
        start=2,
    ):
        await bridge.handle_record(
            MessageRecord(
                id=f"cmd_{idx}",
                room=room_id,
                sender="Alice",
                type="text",
                text=encrypt_text(cmd, room_key),
            )
        )

    replies = [decrypt_text(m.text, room_key) for m in pb.sent[-8:]]
    assert "/models" in replies[0]  # /help
    assert "llama3.2 *" in replies[1]  # /models (ollama)
    assert "Switched model to: llama3.2-vision" in replies[2]
    assert "Switched backend to: openai" in replies[3]
    assert "lmstudio-qwen" in replies[4]  # /models (openai)
    assert "System prompt updated" in replies[5]
    assert "Backend: openai" in replies[6]  # /status
    assert "Conversation context cleared" in replies[7]  # /reset
    assert len(bridge.get_history(room_id)) == 0
    assert len(ollama.calls) == 1
    assert len(openai.calls) == 0


@pytest.mark.asyncio
async def test_encrypted_image_and_audio_flow(tmp_path: Path) -> None:
    bridge, pb, ollama, _ = _make_bridge(
        tmp_path,
        whisper_transcript="What is the capital of Germany?",
    )
    room_key = generate_room_key()
    room_id = derive_room_id("alice_01", "adlos_ai_bot01")

    await bridge.handle_record(
        MessageRecord(
            id="hs1",
            room=room_id,
            sender="Alice",
            type="handshake",
            text=json.dumps(
                {
                    "type": "handshake",
                    "sender_id": "alice_01",
                    "sender_name": "Alice",
                    "room_key": room_key,
                    "server_url": "https://your-pocketbase.example.com",
                }
            ),
        )
    )

    # 1. Encrypted image with encrypted caption
    raw_png = b"\x89PNG\r\n\x1a\nfake_png_payload_123456"
    pb.files[("img1", "photo.png")] = encrypt_bytes(raw_png, room_key)
    await bridge.handle_record(
        MessageRecord(
            id="img1",
            room=room_id,
            sender="Alice",
            type="image",
            text=encrypt_text("Count the apples", room_key),
            file="photo.png",
        )
    )
    assert "img1" in pb.deleted
    img_reply = decrypt_text(pb.sent[-1].text, room_key)
    assert "Saw 1 image(s): Count the apples" in img_reply
    sent_msgs = ollama.calls[-1][1]
    assert sent_msgs[-1].images[0].data == raw_png
    assert sent_msgs[-1].images[0].mime_type == "image/png"

    # 2. Encrypted audio message
    raw_audio = b"OggS_fake_voice_note_bytes"
    pb.files[("aud1", "voice.ogg")] = encrypt_bytes(raw_audio, room_key)
    await bridge.handle_record(
        MessageRecord(
            id="aud1",
            room=room_id,
            sender="Alice",
            type="audio",
            text="",
            file="voice.ogg",
        )
    )
    assert "aud1" in pb.deleted
    audio_reply = decrypt_text(pb.sent[-1].text, room_key)
    assert "What is the capital of Germany?" in audio_reply
