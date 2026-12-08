"""Persistent local state for bot identity, paired peers, and room settings."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


def generate_bot_id() -> str:
    """Generate a stable, URL-safe bot contact ID such as 'adlos_ai_a1b2c3d4e5f6'."""
    return f"adlos_ai_{secrets.token_hex(6)}"


class PairedPeer(BaseModel):
    """Represents a paired Adlos user and their E2EE room credentials."""

    sender_id: str
    sender_name: str = ""
    room_id: str
    room_key: str
    server_url: str
    paired_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    # Per-room overrides (optional)
    model: str | None = None
    backend: Literal["ollama", "openai"] | None = None
    system_prompt: str | None = None


class BotState(BaseModel):
    """Serialized state stored in state.json."""

    version: int = 1
    bot_id: str = Field(default_factory=generate_bot_id)
    peers: dict[str, PairedPeer] = Field(
        default_factory=dict,
        description="Mapping of sender_id -> PairedPeer.",
    )

    def get_peer_by_room(self, room_id: str) -> PairedPeer | None:
        """Look up a paired peer by room_id."""
        for peer in self.peers.values():
            if peer.room_id == room_id:
                return peer
        return None

    def is_sender_allowed(self, sender_id: str, *, pair_mode: bool = False) -> bool:
        """Check whether a handshake from sender_id is permitted.

        Security policy:
        - Already-paired sender_ids are always allowed (supports re-pairing / key rotation).
        - New sender_ids are ONLY accepted when pair_mode is active OR no peer is paired yet.
        """
        if sender_id in self.peers:
            return True
        return bool(pair_mode or not self.peers)

    def upsert_peer(self, peer: PairedPeer) -> None:
        """Add or update a paired peer, preserving per-room overrides on re-handshake."""
        existing = self.peers.get(peer.sender_id)
        if existing is not None:
            if peer.model is None:
                peer.model = existing.model
            if peer.backend is None:
                peer.backend = existing.backend
            if peer.system_prompt is None:
                peer.system_prompt = existing.system_prompt
        self.peers[peer.sender_id] = peer


class StateStore:
    """Manages loading and atomic, permission-hardened saving of BotState."""

    def __init__(self, path: Path, fixed_bot_id: str | None = None) -> None:
        self.path = path
        self.fixed_bot_id = fixed_bot_id
        self.state = self._load_or_init()

    def _load_or_init(self) -> BotState:
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            state = BotState.model_validate(raw)
            if self.fixed_bot_id and state.bot_id != self.fixed_bot_id:
                state.bot_id = self.fixed_bot_id
                self._write(state)
            return state

        state = BotState(bot_id=self.fixed_bot_id or generate_bot_id())
        self._write(state)
        return state

    def save(self) -> None:
        """Atomically persist current state to disk."""
        self._write(self.state)

    def _write(self, state: BotState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = state.model_dump_json(indent=2) + "\n"

        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=".state.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            if os.name == "posix":
                os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
