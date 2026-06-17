"""Lightweight, externally-readable crawl status record.

`GET /admin/crawl/status` used to read an in-process dict that was written
to by the crawl itself running as a same-event-loop BackgroundTask. That
made the status read fast in isolation but starved of CPU time whenever the
crawl's synchronous work (HTML parsing, hashing, the post-crawl
ContextMerger/SiteAnalyzer pass) was occupying the only thread in the
process — see AuditReports root-cause analysis.

This module persists the status to a small JSON file instead, written
atomically (temp file + os.replace) so a concurrent reader never observes a
half-written file. The crawl now runs in a separate OS process (see
crawler/crawl_runner.py), so the API process's event loop is always free to
read this file instantly, regardless of what the crawl is doing.

Deliberately has no dependency on crawler.main or chatbot internals — it is
pure I/O glue, not crawler logic.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

def _default_status_dir() -> Path:
    """Pick a writable directory for the status file.

    On Azure App Service Linux, zip-deploy (`WEBSITE_RUN_FROM_PACKAGE`) mounts
    `/home/site/wwwroot` as a read-only squashfs image, so a relative path
    like `data/crawl_status.json` (resolved against that cwd) fails with
    `OSError: [Errno 30] Read-only file system` the moment we try to mkdir it
    — this broke both POST /admin/crawl and GET /admin/crawl/status in
    production. `/home` is the one directory App Service Linux guarantees is
    writable and persists across restarts, so default to that when running
    there (detected via the `WEBSITE_SITE_NAME` env var Azure always sets).
    An explicit `CRAWL_STATUS_DIR` env var always wins, for any environment.
    """
    override = os.getenv("CRAWL_STATUS_DIR")
    if override:
        return Path(override)
    if os.getenv("WEBSITE_SITE_NAME"):
        return Path("/home") / "data"
    return Path("data")


DEFAULT_STATUS_PATH = str(_default_status_dir() / "crawl_status.json")

# state: "idle" | "running" | "completed" | "failed"
_DEFAULT_STATUS: dict = {
    "running": False,
    "state": "idle",
    "run_id": None,
    "pid": None,
    "started_at": None,
    "finished_at": None,
    "last_result": None,
    "last_error": None,
}


def _resolve_path(path: Optional[str]) -> Path:
    p = Path(path) if path else Path(DEFAULT_STATUS_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def default_status() -> dict:
    return dict(_DEFAULT_STATUS)


def read_status(path: Optional[str] = None) -> dict:
    """Read the latest crawl status. Never raises — returns the idle
    default if no crawl has ever run, or if the file is missing/corrupt.

    Self-heals a stuck "running" record: this previously relied entirely on
    admin.py's in-memory `_watch_crawl_process` background task to notice the
    crawl subprocess died and write a terminal status. If the API process
    itself restarts (Azure App Service redeploy/recycle, OOM, manual
    restart) before the crawl subprocess finishes, that in-memory watcher is
    gone too, and a "running" record with a now-dead pid would be stuck
    forever, permanently blocking new crawls with a 409. Checking liveness
    on every read fixes this regardless of what crashed or restarted.
    """
    p = _resolve_path(path)
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(_DEFAULT_STATUS)
        merged.update(data)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return dict(_DEFAULT_STATUS)

    if merged.get("state") == "running" and not is_process_alive(merged.get("pid")):
        merged["state"] = "failed"
        merged["running"] = False
        merged["last_error"] = (
            "Crawl process (pid={}) is no longer running but left status "
            "stuck at 'running' — likely killed (OOM, container/App Service "
            "restart) without writing a terminal status. Marked failed on "
            "read so new crawls are not permanently blocked.".format(merged.get("pid"))
        )
        if not merged.get("finished_at"):
            merged["finished_at"] = datetime.now(timezone.utc).isoformat()
        try:
            write_status(merged, path=path)
        except OSError:
            pass  # best-effort heal; still return the healed dict to the caller

    return merged


def write_status(status: dict, path: Optional[str] = None) -> None:
    """Atomically persist a full status record.

    Callers should pass the complete set of fields each time (not a partial
    update) — this function does not merge against the previously-written
    file, only against the schema default, so omitted keys reset to their
    default rather than silently keeping a stale value.
    """
    p = _resolve_path(path)
    merged = dict(_DEFAULT_STATUS)
    merged.update(status)

    fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), prefix=".crawl_status_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(merged, f)
        os.replace(tmp_path, p)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def is_process_alive(pid: Optional[int]) -> bool:
    """Best-effort liveness check for the recorded crawl PID.

    Used to self-heal a stuck "running" status if the crawl process died
    without writing a terminal status (e.g. OOM-killed) — without this, a
    crashed crawl would permanently block new crawls with a 409.
    """
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but owned by another user — treat as alive.
        return True
    except OSError:
        return False
