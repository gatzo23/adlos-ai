"""GitHub Releases update checker for adlos-ai."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Tuple

from adlos_ai import __version__

GITHUB_REPO = "gatzo23/adlos-ai"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_WEB_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"


def _parse_version(tag: str) -> Tuple[int, ...]:
    cleaned = tag.strip().lstrip("vV").split("-", 1)[0]
    parts = []
    for part in cleaned.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0,)


def check_for_update_sync(
    current_version: str = __version__,
    timeout: float = 4.0,
) -> dict:
    """Query the public GitHub Releases API for a newer adlos-ai version."""
    req = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"adlos-ai/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latest_tag = str(data.get("tag_name", "")).strip()
        html_url = str(data.get("html_url", RELEASES_WEB_URL)).strip() or RELEASES_WEB_URL
        if not latest_tag:
            return {"status": "unknown", "current": current_version, "latest": None, "url": RELEASES_WEB_URL}
        update_available = _parse_version(latest_tag) > _parse_version(current_version)
        return {
            "status": "update_available" if update_available else "up_to_date",
            "current": current_version,
            "latest": latest_tag,
            "url": html_url,
        }
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"status": "no_release", "current": current_version, "latest": None, "url": RELEASES_WEB_URL}
        return {"status": "error", "current": current_version, "error": f"HTTP {exc.code}", "url": RELEASES_WEB_URL}
    except Exception as exc:
        return {"status": "error", "current": current_version, "error": str(exc), "url": RELEASES_WEB_URL}


async def check_for_update(
    current_version: str = __version__,
    timeout: float = 4.0,
) -> dict:
    """Async wrapper around check_for_update_sync."""
    return await asyncio.to_thread(check_for_update_sync, current_version, timeout)
