"""Process-tree memory diagnostics for the crawler.

Diagnostic-only module: it observes and logs memory usage, and never changes
crawl/retry/Playwright/business logic. It exists because the old
`crawler.main._get_process_rss_mb()` read `/proc/self/status` directly —
Linux-only — so on local macOS dev it silently returned `None` for every
call, which then rendered as `baseline_rss=unknown` / `final_rss=unknown` in
`crawler/crawl_runner.py`'s logs with no indication of *why*. It also only
ever measured the single Python process, never the Playwright Node driver,
the Chromium browser process, or Chromium's renderer/GPU child processes —
which is where most of the memory a long crawl accumulates actually lives.

This module fixes both problems:
  - Prefers `psutil` (works cross-platform, can walk the full process tree).
  - Falls back to the stdlib `resource` module if psutil is unavailable,
    but that fallback can only ever see the current process's own peak RSS
    (no children) — the returned dict's `error` field says so explicitly.
  - Never returns/logs "unknown" without an explicit `memory_error="..."`
    string explaining exactly why (psutil missing, process gone, permission
    denied, etc.) — see `format_memory_log()`.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional

log = logging.getLogger(__name__)

try:
    import psutil  # type: ignore
    _PSUTIL_AVAILABLE = True
    _PSUTIL_IMPORT_ERROR: Optional[str] = None
except ImportError as _imp_err:
    psutil = None  # type: ignore
    _PSUTIL_AVAILABLE = False
    _PSUTIL_IMPORT_ERROR = f"{type(_imp_err).__name__}: {_imp_err}"
    # Not silently swallowed: logged once at import time so it shows up near
    # the top of any log file, not just buried inside the first metrics call.
    log.warning(
        "psutil is not installed (%s) — falling back to the stdlib `resource` "
        "module for memory diagnostics. This means Playwright/Chromium child "
        "process memory will NOT be visible. Install psutil (see "
        "requirements.txt) to get full process-tree memory metrics.",
        _PSUTIL_IMPORT_ERROR,
    )

_TOP_CHILDREN_LIMIT = 10


def _empty_metrics(pid: int, error: Optional[str]) -> dict:
    return {
        "pid": pid,
        "parent_rss_mb": None,
        "parent_vms_mb": None,
        "child_count": 0,
        "child_rss_mb": None,
        "total_tree_rss_mb": None,
        "top_children": [],
        "error": error,
    }


def _collect_with_psutil(pid: int) -> dict:
    try:
        proc = psutil.Process(pid)
        mem = proc.memory_info()
        parent_rss_mb = mem.rss / (1024 * 1024)
        parent_vms_mb = mem.vms / (1024 * 1024)
    except psutil.NoSuchProcess:
        return _empty_metrics(pid, "process no longer exists")
    except psutil.AccessDenied:
        return _empty_metrics(pid, "permission denied")
    except Exception as exc:  # noqa: BLE001 — must report a reason, not vanish
        return _empty_metrics(pid, f"{type(exc).__name__}: {exc}")

    children_info: list[dict] = []
    try:
        children = proc.children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    except psutil.AccessDenied:
        children = []
    except Exception:
        children = []

    child_rss_mb_total = 0.0
    for child in children:
        try:
            c_mem = child.memory_info()
            c_rss_mb = c_mem.rss / (1024 * 1024)
            child_rss_mb_total += c_rss_mb
            try:
                c_name = child.name()
            except Exception:
                c_name = "?"
            children_info.append({"pid": child.pid, "name": c_name, "rss_mb": round(c_rss_mb, 1)})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            # Child exited or became inaccessible between enumeration and
            # read — skip just that one child rather than failing the whole
            # collection.
            continue
        except Exception:
            continue

    children_info.sort(key=lambda c: c["rss_mb"], reverse=True)
    top_children = children_info[:_TOP_CHILDREN_LIMIT]

    return {
        "pid": pid,
        "parent_rss_mb": round(parent_rss_mb, 1),
        "parent_vms_mb": round(parent_vms_mb, 1),
        "child_count": len(children),
        "child_rss_mb": round(child_rss_mb_total, 1),
        "total_tree_rss_mb": round(parent_rss_mb + child_rss_mb_total, 1),
        "top_children": top_children,
        "error": None,
    }


def _collect_with_resource_fallback(pid: int) -> dict:
    """Best-effort fallback when psutil is unavailable.

    Only valid for the *current* process — `resource.getrusage` has no
    concept of an arbitrary pid or of child processes, so this can never see
    Playwright/Chromium memory. The `error` field is set even though numeric
    data is returned, since "succeeded but can't see children" is still
    something callers/log readers need to know.
    """
    if pid != os.getpid():
        return _empty_metrics(
            pid, "psutil not installed — resource fallback can only measure the current process"
        )

    try:
        import resource
    except ImportError as exc:
        return _empty_metrics(pid, f"psutil not installed; resource fallback unavailable: {exc}")

    try:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        raw_maxrss = usage.ru_maxrss
        # ru_maxrss is KB on Linux, bytes on macOS (darwin).
        parent_rss_mb = (raw_maxrss / 1024) if sys.platform != "darwin" else (raw_maxrss / (1024 * 1024))
    except Exception as exc:  # noqa: BLE001
        return _empty_metrics(pid, f"psutil not installed; resource fallback failed: {exc}")

    return {
        "pid": pid,
        "parent_rss_mb": round(parent_rss_mb, 1),
        "parent_vms_mb": None,
        "child_count": 0,
        "child_rss_mb": 0.0,
        "total_tree_rss_mb": round(parent_rss_mb, 1),
        "top_children": [],
        "error": (
            "psutil not installed — using stdlib `resource` fallback, which only "
            "reports this process's own peak RSS; Playwright/Chromium child "
            "process memory is not visible in this mode"
        ),
    }


def collect_process_tree_metrics(pid: Optional[int] = None) -> dict:
    """Collect memory metrics for `pid` (default: current process) and its
    full descendant tree (Playwright driver, Chromium browser, Chromium
    renderer/GPU children).

    Returns a dict with keys:
        pid, parent_rss_mb, parent_vms_mb, child_count, child_rss_mb,
        total_tree_rss_mb, top_children (list of up to 10
        {"pid", "name", "rss_mb"} dicts, sorted descending by rss_mb),
        error (None, or an explicit reason metrics could not be fully
        collected — e.g. "psutil not installed", "process no longer
        exists", "permission denied").

    Never raises — any unexpected failure is captured into `error` instead.
    """
    target_pid = pid if pid is not None else os.getpid()

    if not _PSUTIL_AVAILABLE:
        return _collect_with_resource_fallback(target_pid)

    try:
        return _collect_with_psutil(target_pid)
    except Exception as exc:  # noqa: BLE001 — diagnostics must never crash the crawl
        return _empty_metrics(target_pid, f"unexpected error collecting metrics: {exc}")


def _fmt_num(value: Optional[float]) -> str:
    return "unknown" if value is None else f"{value:.1f}"


def _fmt_top_children(top_children: list[dict]) -> str:
    if not top_children:
        return "none"
    return ",".join(
        f"{c.get('name', '?')}(pid={c['pid']},rss_mb={c['rss_mb']:.1f})" for c in top_children
    )


def format_memory_log(stage: str, metrics: dict) -> str:
    """Render `metrics` (as returned by `collect_process_tree_metrics`) into
    the required `[MEMORY] stage=... pid=... ...` log line. Numeric fields
    that are `None` render as the literal string "unknown", and a trailing
    `memory_error="..."` is appended only when `metrics["error"]` is set —
    so "unknown" never appears without an explicit reason alongside it.
    """
    line = (
        f"[MEMORY] stage={stage} pid={metrics.get('pid')} "
        f"rss_mb={_fmt_num(metrics.get('parent_rss_mb'))} "
        f"vms_mb={_fmt_num(metrics.get('parent_vms_mb'))} "
        f"child_count={metrics.get('child_count', 0)} "
        f"child_rss_mb={_fmt_num(metrics.get('child_rss_mb'))} "
        f"total_tree_rss_mb={_fmt_num(metrics.get('total_tree_rss_mb'))} "
        f"top_children={_fmt_top_children(metrics.get('top_children') or [])}"
    )
    if metrics.get("error"):
        line += f' memory_error="{metrics["error"]}"'
    return line


def log_memory(stage: str, pid: Optional[int] = None, level: int = logging.INFO) -> dict:
    """Collect metrics for `stage`, log them in the required format, and
    return the raw metrics dict so callers can track running peaks
    (e.g. peak_parent_rss_mb / peak_total_tree_rss_mb across a crawl)."""
    metrics = collect_process_tree_metrics(pid)
    log.log(level, format_memory_log(stage, metrics))
    return metrics
