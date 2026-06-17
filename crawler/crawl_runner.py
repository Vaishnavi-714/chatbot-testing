"""Out-of-process entrypoint for running a single crawl.

`chatbot/api/endpoints/admin.py` spawns this as a separate OS process via
`asyncio.create_subprocess_exec`, instead of running the crawl as a
same-event-loop BackgroundTask. This is purely an execution harness: it
imports and calls `crawler.main.crawl()` unchanged, then records the
outcome via `crawler.status_store`. No crawler algorithm/logic lives here.

Rationale: the crawl performs a lot of synchronous, CPU-bound work
(BeautifulSoup parsing, content hashing, the post-crawl
ContextMerger/SiteAnalyzer pass) with no `await` points in between. Running
that in the API server's process — even "in the background" — monopolizes
the single asyncio event loop / GIL and starves every other request,
including trivial ones like GET /admin/crawl/status. Running it in its own
process makes that structurally impossible: the API process's event loop
never executes a single line of crawler code.

Usage: python -m crawler.crawl_runner <path-to-config-json>

The config JSON is written by admin.py and contains:
    run_id, base_url, max_pages, extra_seeds, seeds_only, render_mode,
    status_file, started_at
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime

from crawler.config import load_config as load_crawler_config
from crawler.main import crawl as run_crawl
from crawler.memory_diagnostics import log_memory
from crawler.status_store import write_status

log = logging.getLogger(__name__)


def _log_memory_summary(
    peak_parent_rss_mb,
    peak_total_tree_rss_mb,
    final_parent_rss_mb,
    final_total_tree_rss_mb,
    pages_crawled,
    elapsed_s: float,
) -> None:
    def _fmt(v):
        return "unknown" if v is None else f"{v:.1f}"

    log.info(
        "[MEMORY_SUMMARY] peak_parent_rss_mb=%s peak_total_tree_rss_mb=%s "
        "final_parent_rss_mb=%s final_total_tree_rss_mb=%s pages_crawled=%s elapsed_s=%.1f",
        _fmt(peak_parent_rss_mb), _fmt(peak_total_tree_rss_mb),
        _fmt(final_parent_rss_mb), _fmt(final_total_tree_rss_mb),
        pages_crawled if pages_crawled is not None else "unknown",
        elapsed_s,
    )


async def _main(config_path: str) -> int:
    with open(config_path, encoding="utf-8") as f:
        params = json.load(f)
    try:
        os.unlink(config_path)
    except OSError:
        pass

    run_id = params["run_id"]
    started_at = params.get("started_at")
    status_file = params.get("status_file")
    pid = os.getpid()

    # Baseline memory for this subprocess at startup. This process is
    # isolated from the Gunicorn API workers (separate OS process, see
    # module docstring), so its memory footprint is independent of how many
    # Gunicorn workers are configured — logging it here gives a concrete
    # number to compare against playwright_memory_restart_mb / the App
    # Service plan's RAM limit, instead of inferring it indirectly from
    # mid-crawl restart logs in crawler/main.py. Uses
    # crawler.memory_diagnostics (psutil-based, full process-tree aware,
    # falls back to the stdlib `resource` module) instead of the old
    # Linux-only /proc/self/status read, which silently produced "unknown"
    # on local macOS dev with no explanation.
    _baseline_metrics = log_memory("crawl_runner_starting", pid=pid)
    _run_started = time.monotonic()
    log.info("crawl_runner starting | run_id=%s | pid=%d", run_id, pid)

    try:
        cfg = load_crawler_config(base_url=params.get("base_url"))
        if params.get("max_pages"):
            cfg.max_pages = int(params["max_pages"])
        if params.get("render_mode"):
            cfg.render_mode = params["render_mode"]

        result = await run_crawl(
            cfg,
            extra_seeds=params.get("extra_seeds"),
            seeds_only=params.get("seeds_only", False),
        )

        _final_metrics = log_memory("crawl_runner_finish", pid=pid)
        _elapsed_s = time.monotonic() - _run_started
        log.info(
            "crawl_runner finished | run_id=%s | pid=%d | elapsed_s=%.1f",
            run_id, pid, _elapsed_s,
        )
        _peak_parent_rss_mb = max(
            (v for v in (
                _baseline_metrics.get("parent_rss_mb"),
                result.get("peak_parent_rss_mb"),
                _final_metrics.get("parent_rss_mb"),
            ) if v is not None),
            default=None,
        )
        _peak_total_tree_rss_mb = max(
            (v for v in (
                _baseline_metrics.get("total_tree_rss_mb"),
                result.get("peak_total_tree_rss_mb"),
                _final_metrics.get("total_tree_rss_mb"),
            ) if v is not None),
            default=None,
        )
        _log_memory_summary(
            peak_parent_rss_mb=_peak_parent_rss_mb,
            peak_total_tree_rss_mb=_peak_total_tree_rss_mb,
            final_parent_rss_mb=_final_metrics.get("parent_rss_mb"),
            final_total_tree_rss_mb=_final_metrics.get("total_tree_rss_mb"),
            pages_crawled=result.get("total_pages_crawled"),
            elapsed_s=_elapsed_s,
        )
        write_status(
            {
                "running": False,
                "state": "completed",
                "run_id": run_id,
                "pid": pid,
                "started_at": started_at,
                "finished_at": datetime.utcnow().isoformat(),
                "last_result": result,
                "last_error": None,
            },
            path=status_file,
        )
        return 0
    except Exception as exc:  # noqa: BLE001 — must always record failure, never crash silently
        _final_metrics = log_memory("crawl_runner_finish", pid=pid)
        _elapsed_s = time.monotonic() - _run_started
        log.error(
            "crawl_runner FAILED | run_id=%s | pid=%d | elapsed_s=%.1f | error=%s",
            run_id, pid, _elapsed_s, exc,
            exc_info=True,
        )
        _peak_parent_rss_mb = max(
            (v for v in (
                _baseline_metrics.get("parent_rss_mb"),
                _final_metrics.get("parent_rss_mb"),
            ) if v is not None),
            default=None,
        )
        _peak_total_tree_rss_mb = max(
            (v for v in (
                _baseline_metrics.get("total_tree_rss_mb"),
                _final_metrics.get("total_tree_rss_mb"),
            ) if v is not None),
            default=None,
        )
        _log_memory_summary(
            peak_parent_rss_mb=_peak_parent_rss_mb,
            peak_total_tree_rss_mb=_peak_total_tree_rss_mb,
            final_parent_rss_mb=_final_metrics.get("parent_rss_mb"),
            final_total_tree_rss_mb=_final_metrics.get("total_tree_rss_mb"),
            pages_crawled=None,
            elapsed_s=_elapsed_s,
        )
        write_status(
            {
                "running": False,
                "state": "failed",
                "run_id": run_id,
                "pid": pid,
                "started_at": started_at,
                "finished_at": datetime.utcnow().isoformat(),
                "last_result": None,
                "last_error": str(exc),
            },
            path=status_file,
        )
        return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m crawler.crawl_runner <config_json_path>", file=sys.stderr)
        sys.exit(2)
    sys.exit(asyncio.run(_main(sys.argv[1])))
