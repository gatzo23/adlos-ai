"""Chat slash-command parsing and execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from adlos_ai import __version__
from adlos_ai.backends.base import BackendError
from adlos_ai.state import PairedPeer
from adlos_ai.updater import check_for_update

if TYPE_CHECKING:
    from adlos_ai.bridge import AdlosBridge

HELP_TEXT = """Available commands:
/help — Show this help message
/models — List available models on the active backend
/model <name> — Switch active model for this chat
/backend <ollama|openai> — Switch LLM backend for this chat
/reset — Clear conversation history for this chat
/system <prompt> — Set custom system prompt (or /system to view current)
/status — Show current backend, model, relay, version, and session status
/update — Check GitHub Releases for a newer version of adlos-ai"""


@dataclass(slots=True)
class CommandResult:
    """Result of checking and optionally executing a slash command."""

    handled: bool
    reply: str = ""


async def handle_command(
    text: str,
    peer: PairedPeer,
    bridge: AdlosBridge,
) -> CommandResult:
    """Parse and execute a slash command if `text` starts with '/'."""
    stripped = text.strip()
    if not stripped.startswith("/"):
        return CommandResult(handled=False)

    parts = stripped.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "/help":
        return CommandResult(handled=True, reply=HELP_TEXT)

    if cmd == "/reset":
        bridge.clear_history(peer.room_id)
        return CommandResult(handled=True, reply="Conversation context cleared.")

    if cmd == "/models":
        backend = bridge.get_backend_for_peer(peer)
        try:
            models = await backend.list_models()
        except BackendError as exc:
            return CommandResult(
                handled=True,
                reply=f"Could not fetch models from '{backend.name}': {exc}",
            )
        if not models:
            return CommandResult(
                handled=True,
                reply=f"No models reported by backend '{backend.name}'.",
            )
        active = bridge.get_model_for_peer(peer)
        lines = [f"Available models ({backend.name}):"]
        for name in models:
            marker = " *" if name == active else ""
            lines.append(f"- {name}{marker}")
        return CommandResult(handled=True, reply="\n".join(lines))

    if cmd == "/model":
        if not arg:
            active = bridge.get_model_for_peer(peer)
            return CommandResult(
                handled=True,
                reply=f"Active model: {active}\nUsage: /model <model_name>",
            )
        peer.model = arg
        bridge.state_store.save()
        return CommandResult(handled=True, reply=f"Switched model to: {arg}")

    if cmd == "/backend":
        normalized = arg.lower()
        if normalized not in ("ollama", "openai"):
            active_backend = bridge.get_backend_name_for_peer(peer)
            return CommandResult(
                handled=True,
                reply=(
                    f"Active backend: {active_backend}\n"
                    "Usage: /backend ollama | /backend openai"
                ),
            )
        backend_choice: Literal["ollama", "openai"] = (
            "ollama" if normalized == "ollama" else "openai"
        )
        peer.backend = backend_choice
        bridge.state_store.save()
        return CommandResult(
            handled=True,
            reply=f"Switched backend to: {backend_choice}",
        )

    if cmd == "/system":
        if not arg:
            current = bridge.get_system_prompt_for_peer(peer)
            return CommandResult(
                handled=True,
                reply=f"Current system prompt:\n{current}",
            )
        if arg.lower() == "reset":
            peer.system_prompt = None
            bridge.state_store.save()
            return CommandResult(handled=True, reply="System prompt reset to default.")
        peer.system_prompt = arg
        bridge.state_store.save()
        return CommandResult(handled=True, reply="System prompt updated.")

    if cmd == "/status":
        backend_name = bridge.get_backend_name_for_peer(peer)
        model_name = bridge.get_model_for_peer(peer)
        history_len = len(bridge.get_history(peer.room_id))
        whisper = bridge.settings.whisper_mode
        update_info = await check_for_update(__version__)
        if update_info.get("status") == "update_available":
            version_line = f"Version: v{__version__} (update available: {update_info['latest']} -> {update_info['url']})"
        elif update_info.get("status") == "up_to_date":
            version_line = f"Version: v{__version__} (up to date)"
        else:
            version_line = f"Version: v{__version__}"
        lines = [
            f"Bot: {bridge.settings.bot_name} ({bridge.state.bot_id})",
            version_line,
            f"Relay: {bridge.settings.relay_url}",
            f"Backend: {backend_name}",
            f"Model: {model_name}",
            f"History: {history_len}/{bridge.settings.max_history_messages} messages",
            f"Voice (Whisper): {whisper}",
            f"Paired peers: {len(bridge.state.peers)}",
            f"Pairing mode: {'enabled' if bridge.pair_mode else 'locked'}",
        ]
        return CommandResult(handled=True, reply="\n".join(lines))

    if cmd == "/update":
        info = await check_for_update(__version__)
        if info.get("status") == "update_available":
            return CommandResult(
                handled=True,
                reply=(
                    f"Update available: {info['latest']} (installed: v{__version__})\n"
                    f"Download: {info['url']}\n"
                    "Docker: docker compose pull && docker compose up -d"
                ),
            )
        if info.get("status") == "up_to_date":
            return CommandResult(
                handled=True,
                reply=f"adlos-ai v{__version__} is up to date (latest: {info['latest']}).",
            )
        return CommandResult(
            handled=True,
            reply=f"Installed version: v{__version__}. Releases: {info['url']}",
        )

    return CommandResult(
        handled=True,
        reply=f"Unknown command '{cmd}'. Send /help for available commands.",
    )
