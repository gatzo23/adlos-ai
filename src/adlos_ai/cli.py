"""Command-line interface for adlos-ai."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys
from pathlib import Path

from adlos_ai import __version__
from adlos_ai.bridge import AdlosBridge
from adlos_ai.config import Settings
from adlos_ai.pairing import (
    build_pairing_json,
    render_qr_ascii,
    save_qr_png,
    start_qr_web_preview,
)
from adlos_ai.state import StateStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="adlos-ai",
        description="End-to-end encrypted bridge between Adlos Messenger and local AI backends.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"adlos-ai {__version__}",
    )
    parser.add_argument(
        "--pair",
        action="store_true",
        help="Enable pairing mode (accepts new Adlos handshakes and displays the QR code).",
    )
    parser.add_argument(
        "--show-qr",
        action="store_true",
        help="Print the pairing QR code and exit without starting the bridge.",
    )
    parser.add_argument(
        "--qr-png",
        type=Path,
        default=None,
        help="Save the pairing QR code to a PNG file (requires pillow).",
    )
    parser.add_argument(
        "--qr-web",
        action="store_true",
        help="Start a local HTTP preview server (127.0.0.1:8765) showing the QR code.",
    )
    parser.add_argument(
        "--qr-web-port",
        type=int,
        default=8765,
        help="Port for --qr-web local preview server (default: 8765).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Path to a custom .env configuration file.",
    )
    parser.add_argument(
        "--backend",
        choices=["ollama", "openai"],
        default=None,
        help="Override active LLM backend.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override default LLM model.",
    )
    parser.add_argument(
        "--relay",
        default=None,
        help="Override PocketBase relay URL (default: https://your-pocketbase.example.com).",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        help="Override logging level (DEBUG, INFO, WARNING, ERROR).",
    )
    return parser


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Prevent verbose third-party HTTP libraries from accidentally logging payloads
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _print_pairing_info(*, bot_id: str, bot_name: str, server_url: str) -> str:
    qr_json = build_pairing_json(bot_id=bot_id, bot_name=bot_name, server_url=server_url)
    print("\nScan this QR code in Adlos Messenger to pair:")
    print(render_qr_ascii(qr_json))
    print(f"Bot ID : {bot_id}")
    print(f"Name   : {bot_name}")
    print(f"Relay  : {server_url}")
    print(f"Payload: {qr_json}\n")
    return qr_json


async def _run_bridge(
    settings: Settings,
    state_store: StateStore,
    *,
    pair_mode: bool,
) -> None:
    bridge = AdlosBridge(settings, state_store, pair_mode=pair_mode)
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            # Windows event loops do not support add_signal_handler
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop_event.set)

    try:
        await bridge.run(stop_event=stop_event)
    finally:
        await bridge.close()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    settings_kwargs: dict[str, object] = {}
    if args.env_file is not None:
        settings_kwargs["_env_file"] = str(args.env_file)
    settings = Settings(**settings_kwargs)  # type: ignore[arg-type]

    if args.backend:
        settings.llm_backend = args.backend
    if args.model:
        settings.llm_model = args.model
    if args.relay:
        settings.relay_url = args.relay.rstrip("/")
    if args.log_level:
        settings.log_level = args.log_level

    _configure_logging(settings.log_level)

    state_store = StateStore(settings.state_file, fixed_bot_id=settings.bot_id)
    bot_id = state_store.state.bot_id

    qr_json = build_pairing_json(
        bot_id=bot_id,
        bot_name=settings.bot_name,
        server_url=settings.relay_url,
    )

    if args.qr_png is not None:
        saved = save_qr_png(qr_json, args.qr_png)
        print(f"Saved pairing QR code PNG to: {saved}")

    should_show_qr = args.show_qr or args.pair or not state_store.state.peers
    if should_show_qr:
        _print_pairing_info(
            bot_id=bot_id,
            bot_name=settings.bot_name,
            server_url=settings.relay_url,
        )

    if args.show_qr:
        return 0

    web_server = None
    if args.qr_web:
        web_server, _thread, url = start_qr_web_preview(
            bot_id=bot_id,
            bot_name=settings.bot_name,
            server_url=settings.relay_url,
            port=args.qr_web_port,
        )
        print(f"QR web preview available at: {url}")

    try:
        asyncio.run(
            _run_bridge(
                settings,
                state_store,
                pair_mode=args.pair or not state_store.state.peers,
            )
        )
    except KeyboardInterrupt:
        pass
    finally:
        if web_server is not None:
            web_server.shutdown()
            web_server.server_close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
