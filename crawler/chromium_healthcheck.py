"""Standalone Chromium-launch validation, run once at container startup.

This is deliberately separate from crawler/main.py: it exists to answer one
narrow question as early as possible — "can this environment actually
launch a Playwright/Chromium browser?" — before any crawl is requested, so
a broken Azure deployment (missing OS shared libraries, missing browser
binary, sandbox/permission issues) is visible in the startup logs and in a
small JSON status file, instead of only surfacing later as a confusing
"Azure crawls fewer pages than localhost" symptom.

Usage: python -m crawler.chromium_healthcheck
Exit code 0 = launch OK, 1 = launch failed. Always best-effort from the
caller's perspective (see startup.sh) — a failure here must not block the
API from starting, since the chatbot/API still works without the crawler.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
log = logging.getLogger(__name__)


def _status_path() -> Path:
    """Mirror status_store._default_status_dir()'s writable-directory logic
    so this status file lands somewhere that survives Azure's read-only
    /home/site/wwwroot squashfs mount."""
    override = os.getenv("CHROMIUM_HEALTH_STATUS_PATH")
    if override:
        return Path(override)
    if os.getenv("WEBSITE_SITE_NAME"):
        return Path("/home/data/chromium_health.json")
    return Path("data/chromium_health.json")


async def _check() -> dict:
    started = time.time()
    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            await browser.close()
        return {
            "ok": True,
            "error": None,
            "checked_at": time.time(),
            "duration_ms": int((time.time() - started) * 1000),
        }
    except Exception as exc:  # noqa: BLE001 — must capture and report, not crash
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "checked_at": time.time(),
            "duration_ms": int((time.time() - started) * 1000),
        }


def main() -> int:
    result = asyncio.run(_check())

    path = _status_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f)
    except OSError as exc:
        log.warning("Could not write Chromium health status to %s: %s", path, exc)

    if result["ok"]:
        log.info(
            "CHROMIUM LAUNCH OK — Chromium launched and closed successfully in %dms",
            result["duration_ms"],
        )
        return 0

    log.error(
        "CHROMIUM LAUNCH FAILED — %s. Crawls that need JS rendering (Next.js/SPA pages) will "
        "be fetched via plain HTTP and come back thin/empty until this is fixed. Check that "
        "`playwright install chromium` ran during deploy and that required OS shared "
        "libraries (libgobject-2.0, libnss3, libatk-1.0, etc.) are present — see startup.sh "
        "and LD_LIBRARY_PATH.",
        result["error"],
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
