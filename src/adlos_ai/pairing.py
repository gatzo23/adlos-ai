"""QR-code generation for Adlos Messenger contact pairing (ASCII, PNG, local web preview)."""

from __future__ import annotations

import html
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import qrcode
import qrcode.image.svg


def build_pairing_payload(*, bot_id: str, bot_name: str, server_url: str) -> dict[str, str]:
    """Build the exact Adlos Messenger contact QR JSON payload."""
    return {
        "action": "adlos_contact",
        "id": bot_id,
        "name": bot_name,
        "server": server_url.rstrip("/"),
    }


def build_pairing_json(*, bot_id: str, bot_name: str, server_url: str) -> str:
    """Serialize the Adlos pairing payload as compact JSON."""
    payload = build_pairing_payload(bot_id=bot_id, bot_name=bot_name, server_url=server_url)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _make_qr(data: str) -> qrcode.QRCode:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr


def render_qr_ascii(data: str, *, invert: bool = True) -> str:
    """Render a QR code as terminal-friendly Unicode/ASCII art."""
    qr = _make_qr(data)
    buf = io.StringIO()
    qr.print_ascii(out=buf, invert=invert)
    return buf.getvalue()


def render_qr_svg(data: str) -> str:
    """Render a QR code as standalone SVG markup (requires no Pillow)."""
    qr = _make_qr(data)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def save_qr_png(data: str, output_path: Path) -> Path:
    """Save a QR code as a PNG image (requires optional 'pillow' dependency)."""
    try:
        from PIL import Image  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "PNG export requires Pillow. Install with: pip install 'adlos-ai[png]'"
        ) from exc

    qr = _make_qr(data)
    img = qr.make_image(fill_color="black", back_color="white")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path)
    return output_path


def start_qr_web_preview(
    *,
    bot_id: str,
    bot_name: str,
    server_url: str,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> tuple[HTTPServer, threading.Thread, str]:
    """Start a lightweight local HTTP server displaying the pairing QR code in a browser."""
    qr_json = build_pairing_json(bot_id=bot_id, bot_name=bot_name, server_url=server_url)
    svg_markup = render_qr_svg(qr_json)

    page_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Pair {html.escape(bot_name)} — Adlos AI</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      background: #0f172a;
      color: #f8fafc;
      display: flex;
      min-height: 100vh;
      margin: 0;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #1e293b;
      border: 1px solid #334155;
      border-radius: 16px;
      padding: 2rem;
      max-width: 420px;
      text-align: center;
      box-shadow: 0 20px 50px rgba(0,0,0,0.4);
    }}
    .qr {{
      background: #ffffff;
      border-radius: 12px;
      padding: 16px;
      display: inline-block;
      margin: 1rem 0;
    }}
    .qr svg {{ width: 260px; height: 260px; display: block; }}
    code {{
      display: block;
      background: #0f172a;
      color: #94a3b8;
      padding: 0.75rem;
      border-radius: 8px;
      font-size: 0.75rem;
      word-break: break-all;
      text-align: left;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{html.escape(bot_name)}</h1>
    <p>Scan this QR code in <strong>Adlos Messenger</strong> to pair your encrypted AI bridge.</p>
    <div class="qr">{svg_markup}</div>
    <code>{html.escape(qr_json)}</code>
  </div>
</body>
</html>
""".encode()

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_html)))
            self.end_headers()
            self.wfile.write(page_html)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = HTTPServer((host, port), _Handler)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="qr-web-preview")
    thread.start()
    return server, thread, url
