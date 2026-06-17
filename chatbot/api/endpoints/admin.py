"""Admin endpoints — protected by bearer token auth."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from chatbot.api.dependencies import get_config, verify_admin_token
from chatbot.config import ChatbotConfig
from chatbot.db.pgvector_client import clear_collection_cache, run_db
from chatbot.ingestion.pipeline import run_pipeline
from chatbot.rag.retriever import _invalidate_leadership_cache, _invalidate_service_cache
from crawler.status_store import (
    DEFAULT_STATUS_PATH as CRAWL_STATUS_FILE,
    is_process_alive,
    read_status as read_crawl_status,
    write_status as write_crawl_status,
)

router = APIRouter()
log = logging.getLogger(__name__)

# Crawls now run as a separate OS process (crawler/crawl_runner.py) so the
# API event loop is never occupied by the crawler's CPU-bound work. This
# lock only guards the brief "check current status, then spawn" critical
# section against two concurrent POST /admin/crawl requests racing each
# other — it is held for microseconds, never for the duration of a crawl.
_crawl_spawn_lock = asyncio.Lock()

# In-process state for ingestion.
_ingest_lock = asyncio.Lock()
_ingest_state: dict = {"running": False, "last_result": None, "last_error": None}


async def _run_ingest_safe(mode: str) -> None:
    # running flag is set by the caller BEFORE this task is scheduled
    async with _ingest_lock:
        _ingest_state["last_error"] = None
        try:
            stats = await run_pipeline(mode=mode)
            _ingest_state["last_result"] = stats
            _invalidate_leadership_cache()
            _invalidate_service_cache()
            log.info(f"Ingestion background task completed: {stats}")
        except Exception as e:
            log.exception("Ingestion failed")
            _ingest_state["last_error"] = str(e)
        finally:
            _ingest_state["running"] = False


@router.post("/admin/ingest")
async def trigger_ingest(
    background_tasks: BackgroundTasks,
    mode: str = "incremental",
    wait: bool = False,
    _token: str = Depends(verify_admin_token),
):
    """Run the ingestion pipeline. Set wait=true to block until it finishes (long!),
    otherwise it runs in the background and returns immediately.
    """
    log.info(f"Admin triggered ingestion (mode={mode})")

    if _ingest_state["running"]:
        raise HTTPException(status_code=409, detail="An ingestion is already running")

    # Mark running BEFORE scheduling so the status endpoint is accurate immediately
    _ingest_state["running"] = True
    _ingest_state["last_result"] = None
    _ingest_state["last_error"] = None

    if wait:
        await _run_ingest_safe(mode)
        if _ingest_state["last_error"]:
            raise HTTPException(status_code=500, detail=_ingest_state["last_error"])
        return {"status": "ok", "stats": _ingest_state["last_result"]}

    background_tasks.add_task(_run_ingest_safe, mode)
    return {
        "status": "started",
        "message": "Ingestion running in background. Poll /api/v1/admin/ingest/status.",
        "mode": mode,
    }


@router.get("/admin/ingest/status")
async def get_ingest_status(_token: str = Depends(verify_admin_token)):
    if _ingest_state["running"]:
        status = "running"
    elif _ingest_state["last_error"]:
        status = "failed"
    elif _ingest_state["last_result"]:
        status = "completed"
    else:
        status = "idle"
    return {
        "status": status,
        "running": _ingest_state["running"],
        "last_error": _ingest_state["last_error"],
        "last_result": _ingest_state["last_result"],
    }


async def _watch_crawl_process(proc: "asyncio.subprocess.Process", run_id: str) -> None:
    """Wait for the out-of-process crawl to exit, then reconcile API-process
    state for that run.

    Awaiting `proc.wait()` yields to the event loop — it does not occupy it
    the way running the crawl in-process did, so this task never blocks
    other requests (including /admin/crawl/status) regardless of how long
    the crawl takes.

    NOTE: SiteMetadataRegistry is intentionally NOT reloaded here. Crawling
    must stay fully independent of what the live chatbot serves — the
    registry (route map, intent filters, nav terms) is only reloaded by
    run_pipeline() once the newly crawled content has actually been
    ingested. Reloading on crawl-completion alone let a crawled-but-not-yet-
    ingested site (e.g. a different base_url) leak into live nav links and
    intent filters before any of its content was indexed.
    """
    await proc.wait()
    status = read_crawl_status(CRAWL_STATUS_FILE)
    if status.get("run_id") != run_id:
        return  # superseded — don't act on a stale run

    if status.get("state") == "running":
        # Process exited without writing a terminal status (crash/OOM-kill).
        # Self-heal so the status doesn't stay stuck "running" forever and
        # permanently block future crawls with a 409.
        log.error("Crawl process for run %s exited unexpectedly (code=%s)", run_id, proc.returncode)
        write_crawl_status(
            {
                **status,
                "running": False,
                "state": "failed",
                "pid": None,
                "finished_at": datetime.utcnow().isoformat(),
                "last_error": f"Crawl process exited unexpectedly (exit code {proc.returncode})",
            },
            path=CRAWL_STATUS_FILE,
        )


@router.post("/admin/crawl")
async def trigger_crawl(
    base_url: Optional[str] = None,
    max_pages: Optional[int] = None,
    extra_seeds: Optional[str] = None,
    seeds_only: bool = False,
    render_mode: Optional[str] = None,
    wait: bool = False,
    _token: str = Depends(verify_admin_token),
):
    """Run the site crawler for any base_url. Set wait=true to block until it finishes.

    base_url:    Target website to crawl (any URL — not hardcoded).
    extra_seeds: Comma-separated additional URLs to enqueue.
    seeds_only:  Skip sitemap + base_url seeding and crawl only extra_seeds.
    render_mode: "requests" | "playwright" | "auto"

    The crawl itself runs in a dedicated subprocess (crawler/crawl_runner.py)
    rather than in-process, so it can never block this API's event loop —
    in particular GET /admin/crawl/status stays instant throughout.
    """
    seeds_list = [s.strip() for s in extra_seeds.split(",")] if extra_seeds else None
    seeds_list = [s for s in (seeds_list or []) if s] or None

    if seeds_only and not seeds_list:
        raise HTTPException(status_code=400, detail="seeds_only=true requires extra_seeds")

    async with _crawl_spawn_lock:
        current = read_crawl_status(CRAWL_STATUS_FILE)
        if current.get("running") and is_process_alive(current.get("pid")):
            raise HTTPException(status_code=409, detail="A crawl is already running")

        run_id = str(uuid.uuid4())
        started_at = datetime.utcnow().isoformat()
        params = {
            "run_id": run_id,
            "base_url": base_url,
            "max_pages": max_pages,
            "extra_seeds": seeds_list,
            "seeds_only": seeds_only,
            "render_mode": render_mode,
            "status_file": CRAWL_STATUS_FILE,
            "started_at": started_at,
        }

        Path(CRAWL_STATUS_FILE).parent.mkdir(parents=True, exist_ok=True)
        fd, config_path = tempfile.mkstemp(prefix=".crawl_config_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(params, f)

        try:
            proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "crawler.crawl_runner", config_path)
        except Exception:
            try:
                os.unlink(config_path)
            except OSError:
                pass
            raise

        write_crawl_status(
            {
                "running": True,
                "state": "running",
                "run_id": run_id,
                "pid": proc.pid,
                "started_at": started_at,
                "finished_at": None,
                "last_result": None,
                "last_error": None,
            },
            path=CRAWL_STATUS_FILE,
        )

    watcher = asyncio.create_task(_watch_crawl_process(proc, run_id))

    if wait:
        await watcher
        final = read_crawl_status(CRAWL_STATUS_FILE)
        if final.get("state") == "failed":
            raise HTTPException(status_code=500, detail=final.get("last_error"))
        return {"status": "ok", "result": final.get("last_result")}

    return {
        "status": "started",
        "message": "Crawl running in background. Poll /api/v1/admin/crawl/status.",
        "run_id": run_id,
        "base_url": base_url,
        "max_pages": max_pages,
        "extra_seeds": seeds_list,
        "seeds_only": seeds_only,
        "render_mode": render_mode,
    }


@router.get("/admin/crawl/status")
async def get_crawl_status(_token: str = Depends(verify_admin_token)):
    """Always answers from the on-disk status record — a single small JSON
    file read, no DB/Redis/network calls, and no dependency on what the
    crawl subprocess happens to be doing right now. This is what makes the
    response latency independent of crawl activity.
    """
    status = read_crawl_status(CRAWL_STATUS_FILE)
    return {
        "running": status.get("running", False),
        "state": status.get("state", "idle"),
        "run_id": status.get("run_id"),
        "started_at": status.get("started_at"),
        "finished_at": status.get("finished_at"),
        "last_error": status.get("last_error"),
        "last_result": status.get("last_result"),
    }


@router.post("/admin/ingest/flush")
async def flush_and_ingest(
    _token: str = Depends(verify_admin_token),
    config: ChatbotConfig = Depends(get_config),
):
    log.info("Admin triggered full flush + re-ingest")
    clear_collection_cache()
    stats = await run_pipeline(mode="full")
    _invalidate_leadership_cache()
    _invalidate_service_cache()
    return {"status": "ok", "stats": stats}


@router.get("/admin/stats")
async def get_stats(
    request: Request,
    _token: str = Depends(verify_admin_token),
    config: ChatbotConfig = Depends(get_config),
):
    try:
        collection = request.app.state.collection
        count = await run_db(collection.count)
        return {
            "table_name": config.vector_store.table_name,
            "doc_count": count,
            "dsn": config.vector_store.dsn.split("@")[-1],
        }
    except Exception as e:
        return {"error": str(e)}


@router.delete("/admin/cache")
async def flush_cache(
    _token: str = Depends(verify_admin_token),
):
    clear_collection_cache()
    return {"status": "ok", "message": "Cache flushed"}
