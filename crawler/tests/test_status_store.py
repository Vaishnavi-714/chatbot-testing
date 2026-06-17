"""Unit tests for crawler/status_store.py — in particular the self-heal
logic in read_status() that rewrites a stuck "running" record to "failed"
when the recorded pid is no longer alive. This makes crawl status
reconciliation robust to the API process itself restarting (Azure App
Service redeploy/recycle/OOM), not just the in-memory watcher in admin.py
surviving — see crawler/status_store.py's read_status() docstring.
"""

import os

from crawler.status_store import is_process_alive, read_status, write_status


def _dead_pid() -> int:
    """A pid that is guaranteed not to belong to a live process."""
    pid = os.getpid() + 1
    # Walk upward until we find one that really isn't alive (extremely
    # unlikely to need more than one hop in a test sandbox).
    while is_process_alive(pid):
        pid += 1
    return pid


def test_read_status_heals_stuck_running_with_dead_pid(tmp_path):
    status_file = str(tmp_path / "crawl_status.json")
    dead_pid = _dead_pid()
    write_status(
        {
            "running": True,
            "state": "running",
            "run_id": "abc123",
            "pid": dead_pid,
            "started_at": "2026-06-17T00:00:00+00:00",
            "finished_at": None,
            "last_result": None,
            "last_error": None,
        },
        path=status_file,
    )

    healed = read_status(path=status_file)

    assert healed["state"] == "failed"
    assert healed["running"] is False
    assert healed["finished_at"] is not None
    assert "no longer running" in healed["last_error"]

    # The heal must be persisted, not just returned — a second read (e.g.
    # after the API process itself restarts) must see the same healed
    # state, not flip back to "running".
    second_read = read_status(path=status_file)
    assert second_read["state"] == "failed"


def test_read_status_does_not_touch_running_with_live_pid(tmp_path):
    status_file = str(tmp_path / "crawl_status.json")
    live_pid = os.getpid()  # this test process is, definitionally, alive
    write_status(
        {
            "running": True,
            "state": "running",
            "run_id": "abc123",
            "pid": live_pid,
            "started_at": "2026-06-17T00:00:00+00:00",
            "finished_at": None,
            "last_result": None,
            "last_error": None,
        },
        path=status_file,
    )

    result = read_status(path=status_file)

    assert result["state"] == "running"
    assert result["running"] is True


def test_read_status_does_not_touch_completed_state(tmp_path):
    status_file = str(tmp_path / "crawl_status.json")
    dead_pid = _dead_pid()
    write_status(
        {
            "running": False,
            "state": "completed",
            "run_id": "abc123",
            "pid": dead_pid,
            "started_at": "2026-06-17T00:00:00+00:00",
            "finished_at": "2026-06-17T01:00:00+00:00",
            "last_result": {"pages": 71},
            "last_error": None,
        },
        path=status_file,
    )

    result = read_status(path=status_file)

    assert result["state"] == "completed"
    assert result["last_result"] == {"pages": 71}


def test_read_status_missing_file_returns_idle_default(tmp_path):
    status_file = str(tmp_path / "does_not_exist.json")
    result = read_status(path=status_file)
    assert result["state"] == "idle"
    assert result["running"] is False


def test_is_process_alive_false_for_none_pid():
    assert is_process_alive(None) is False


def test_is_process_alive_true_for_self():
    assert is_process_alive(os.getpid()) is True
