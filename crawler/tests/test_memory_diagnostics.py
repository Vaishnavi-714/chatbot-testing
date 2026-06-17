"""Unit tests for crawler/memory_diagnostics.py — the psutil-based
process-tree memory instrumentation added to fix `baseline_rss=unknown` /
`final_rss=unknown` log lines on local (macOS) dev, where the old
`/proc/self/status`-only reader silently returned None with no explanation.

Covers: the happy path (current process, psutil available), the explicit
error paths (process gone, permission denied), the stdlib `resource`
fallback when psutil is unavailable, and the exact `[MEMORY] ...` log-line
formatting — in particular that "unknown" never appears without an
accompanying `memory_error="..."`.
"""

import os

import psutil
import pytest

from crawler import memory_diagnostics as md


# ── collect_process_tree_metrics() — happy path (psutil available) ────────

def test_collect_metrics_for_current_process_has_no_error():
    metrics = md.collect_process_tree_metrics()
    assert metrics["pid"] == os.getpid()
    assert metrics["error"] is None
    assert metrics["parent_rss_mb"] is not None and metrics["parent_rss_mb"] > 0
    assert metrics["parent_vms_mb"] is not None
    assert metrics["child_count"] >= 0
    assert metrics["total_tree_rss_mb"] >= metrics["parent_rss_mb"]
    assert isinstance(metrics["top_children"], list)
    assert len(metrics["top_children"]) <= 10


def test_collect_metrics_explicit_pid_matches():
    metrics = md.collect_process_tree_metrics(pid=os.getpid())
    assert metrics["pid"] == os.getpid()


# ── collect_process_tree_metrics() — explicit error paths ──────────────────

def test_process_no_longer_exists_sets_explicit_error(monkeypatch):
    def _raise(pid):
        raise psutil.NoSuchProcess(pid)

    monkeypatch.setattr(md.psutil, "Process", _raise)
    metrics = md.collect_process_tree_metrics(pid=999999)
    assert metrics["error"] == "process no longer exists"
    assert metrics["parent_rss_mb"] is None
    assert metrics["parent_vms_mb"] is None
    assert metrics["total_tree_rss_mb"] is None


def test_permission_denied_sets_explicit_error(monkeypatch):
    def _raise(pid):
        raise psutil.AccessDenied(pid)

    monkeypatch.setattr(md.psutil, "Process", _raise)
    metrics = md.collect_process_tree_metrics(pid=1)
    assert metrics["error"] == "permission denied"
    assert metrics["parent_rss_mb"] is None


def test_unexpected_error_is_captured_not_raised(monkeypatch):
    def _raise(pid):
        raise RuntimeError("boom")

    monkeypatch.setattr(md.psutil, "Process", _raise)
    metrics = md.collect_process_tree_metrics(pid=os.getpid())
    assert metrics["error"] is not None
    assert "boom" in metrics["error"]


# ── resource-module fallback when psutil is unavailable ────────────────────

def test_resource_fallback_used_when_psutil_unavailable(monkeypatch):
    monkeypatch.setattr(md, "_PSUTIL_AVAILABLE", False)
    metrics = md.collect_process_tree_metrics()  # defaults to current pid
    assert metrics["pid"] == os.getpid()
    assert metrics["parent_rss_mb"] is not None and metrics["parent_rss_mb"] > 0
    assert metrics["parent_vms_mb"] is None
    assert metrics["child_count"] == 0
    assert metrics["total_tree_rss_mb"] == metrics["parent_rss_mb"]
    # Numeric data is present, but children are NOT visible in this mode —
    # that limitation must always be surfaced via `error`, never silently.
    assert metrics["error"] is not None
    assert "psutil not installed" in metrics["error"]


def test_resource_fallback_for_other_pid_cannot_measure(monkeypatch):
    monkeypatch.setattr(md, "_PSUTIL_AVAILABLE", False)
    other_pid = os.getpid() + 1
    metrics = md.collect_process_tree_metrics(pid=other_pid)
    assert metrics["parent_rss_mb"] is None
    assert metrics["error"] is not None
    assert "psutil not installed" in metrics["error"]


# ── format_memory_log() — exact required format ────────────────────────────

def test_format_memory_log_no_error_no_unknown():
    metrics = {
        "pid": 123,
        "parent_rss_mb": 256.4,
        "parent_vms_mb": 512.1,
        "child_count": 2,
        "child_rss_mb": 100.0,
        "total_tree_rss_mb": 356.4,
        "top_children": [],
        "error": None,
    }
    line = md.format_memory_log("crawl_completion", metrics)
    assert line.startswith("[MEMORY] stage=crawl_completion pid=123")
    assert "rss_mb=256.4" in line
    assert "vms_mb=512.1" in line
    assert "child_count=2" in line
    assert "child_rss_mb=100.0" in line
    assert "total_tree_rss_mb=356.4" in line
    assert "top_children=none" in line
    assert "unknown" not in line
    assert "memory_error" not in line


def test_format_memory_log_unknown_always_paired_with_error():
    metrics = md._empty_metrics(456, "process no longer exists")
    line = md.format_memory_log("crawl_runner_finish", metrics)
    assert "unknown" in line
    assert 'memory_error="process no longer exists"' in line


def test_format_memory_log_top_children_rendering():
    metrics = {
        "pid": 1,
        "parent_rss_mb": 50.0,
        "parent_vms_mb": 80.0,
        "child_count": 2,
        "child_rss_mb": 30.0,
        "total_tree_rss_mb": 80.0,
        "top_children": [
            {"pid": 11, "name": "chromium", "rss_mb": 20.0},
            {"pid": 12, "name": "chromium-renderer", "rss_mb": 10.0},
        ],
        "error": None,
    }
    line = md.format_memory_log("every_5_pages", metrics)
    assert "top_children=chromium(pid=11,rss_mb=20.0),chromium-renderer(pid=12,rss_mb=10.0)" in line


# ── log_memory() ─────────────────────────────────────────────────────────

def test_log_memory_logs_and_returns_metrics(caplog):
    with caplog.at_level("INFO", logger="crawler.memory_diagnostics"):
        metrics = md.log_memory("test_stage")
    assert metrics["pid"] == os.getpid()
    assert any("[MEMORY] stage=test_stage" in r.message for r in caplog.records)


@pytest.mark.parametrize("stage", ["crawler_startup", "before_playwright_launch"])
def test_log_memory_never_logs_unknown_without_error(caplog, stage):
    """Guards the acceptance criterion: 'unknown' must never appear in a
    [MEMORY] line without an explicit memory_error alongside it."""
    with caplog.at_level("INFO", logger="crawler.memory_diagnostics"):
        md.log_memory(stage)
    for record in caplog.records:
        if "[MEMORY]" in record.message and "unknown" in record.message:
            assert "memory_error=" in record.message
