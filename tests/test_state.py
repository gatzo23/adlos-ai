"""Tests for persistent state storage and peer allowlist rules."""

from __future__ import annotations

import os
from pathlib import Path

from adlos_ai.crypto import generate_room_key
from adlos_ai.state import PairedPeer, StateStore


def test_state_store_creates_stable_bot_id_and_persists(tmp_path: Path) -> None:
    state_path = tmp_path / "config" / "state.json"
    store1 = StateStore(state_path)
    bot_id = store1.state.bot_id
    assert bot_id.startswith("adlos_ai_")
    assert state_path.exists()

    if os.name == "posix":
        mode = state_path.stat().st_mode & 0o777
        assert mode == 0o600

    # Reloading preserves bot_id
    store2 = StateStore(state_path)
    assert store2.state.bot_id == bot_id


def test_allowlist_policy_first_peer_vs_pair_mode(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")

    # No peers yet: first peer is allowed even without --pair
    assert store.state.is_sender_allowed("user_1", pair_mode=False) is True

    store.state.upsert_peer(
        PairedPeer(
            sender_id="user_1",
            sender_name="Alice",
            room_id="1234567890abcde",
            room_key=generate_room_key(),
            server_url="https://your-pocketbase.example.com",
        )
    )
    store.save()

    # Existing peer always allowed (re-handshake)
    assert store.state.is_sender_allowed("user_1", pair_mode=False) is True
    # New peer rejected unless pair_mode=True
    assert store.state.is_sender_allowed("user_2", pair_mode=False) is False
    assert store.state.is_sender_allowed("user_2", pair_mode=True) is True
