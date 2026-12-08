"""Tests for QR-code pairing payload and output formats."""

from __future__ import annotations

import json
from pathlib import Path

from adlos_ai.pairing import (
    build_pairing_json,
    build_pairing_payload,
    render_qr_ascii,
    render_qr_svg,
    save_qr_png,
)


def test_pairing_payload_matches_adlos_spec() -> None:
    payload = build_pairing_payload(
        bot_id="adlos_ai_123456abcdef",
        bot_name="Adlos AI",
        server_url="https://your-pocketbase.example.com/",
    )
    assert payload == {
        "action": "adlos_contact",
        "id": "adlos_ai_123456abcdef",
        "name": "Adlos AI",
        "server": "https://your-pocketbase.example.com",
    }

    serialized = build_pairing_json(
        bot_id="adlos_ai_123456abcdef",
        bot_name="Adlos AI",
        server_url="https://your-pocketbase.example.com",
    )
    assert json.loads(serialized) == payload


def test_render_qr_ascii_and_svg() -> None:
    data = build_pairing_json(
        bot_id="adlos_ai_test",
        bot_name="Adlos AI",
        server_url="https://your-pocketbase.example.com",
    )
    ascii_qr = render_qr_ascii(data)
    assert len(ascii_qr.splitlines()) > 10

    svg_qr = render_qr_svg(data)
    assert "<svg" in svg_qr


def test_save_qr_png(tmp_path: Path) -> None:
    data = build_pairing_json(
        bot_id="adlos_ai_test",
        bot_name="Adlos AI",
        server_url="https://your-pocketbase.example.com",
    )
    out = tmp_path / "pair.png"
    save_qr_png(data, out)
    assert out.exists()
    assert out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
