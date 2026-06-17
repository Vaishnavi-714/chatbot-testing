"""Health check endpoints — liveness and component-level readiness."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from chatbot.db.pgvector_client import run_db

router = APIRouter()
log = logging.getLogger(__name__)

# Each /health/detailed sub-check gets its own budget so a stalled dependency
# (Redis, content DB) can't hold the event loop or the response open
# indefinitely — it just gets reported as "error" for that component.
_CHECK_TIMEOUT_SECONDS = 5.0


def _ping_redis(redis_url: str) -> None:
    import redis
    r = redis.from_url(redis_url)
    r.ping()


def _get_content_db_user(email: str):
    from admins.services.content_db_service import ContentDBService
    svc = ContentDBService()
    return svc.get_user_by_email(email)


class HealthResponse(BaseModel):
    status: str
    version: str = "1.0.0"


class DetailedHealthResponse(BaseModel):
    status: str
    components: dict


@router.get("/health", response_model=HealthResponse)
async def health():
    """Liveness probe — returns 200 as soon as the process is alive."""
    return HealthResponse(status="ok")


@router.get("/health/ready")
async def health_ready(request: Request):
    """Readiness probe — returns 200 only after the lifespan startup has completed.

    Use this endpoint in the Azure DevOps smoke test and any load-balancer
    readiness check so that traffic is not sent to workers that are still
    initialising their database connections and embedder.
    """
    startup_complete = getattr(request.app.state, "startup_complete", False)
    if not startup_complete:
        return JSONResponse(
            status_code=503,
            content={"status": "starting", "message": "App is still initialising"},
        )
    return HealthResponse(status="ok")


@router.get("/health/detailed", response_model=DetailedHealthResponse)
async def health_detailed(request: Request):
    components = {}

    # Check pgvector
    try:
        collection = request.app.state.collection
        count = await asyncio.wait_for(run_db(collection.count), timeout=_CHECK_TIMEOUT_SECONDS)
        components["pgvector"] = {"status": "ok", "doc_count": count}
    except Exception as e:
        components["pgvector"] = {"status": "error", "error": str(e)}

    # Check OpenAI / Azure OpenAI (config-level only — no live ping to avoid latency)
    try:
        from chatbot.config import load_config
        cfg = load_config()
        provider = cfg.llm.provider
        if provider == "azure":
            configured = bool(cfg.llm.azure_openai_api_key and cfg.llm.azure_openai_endpoint)
        else:
            configured = bool(cfg.llm.openai_api_key)
        components["llm"] = {"status": "ok" if configured else "misconfigured", "provider": provider}
    except Exception as e:
        components["llm"] = {"status": "error", "error": str(e)}

    # Check Redis (if configured)
    try:
        store = request.app.state.session_store
        if hasattr(store, "_redis_url"):
            await asyncio.wait_for(
                asyncio.to_thread(_ping_redis, store._redis_url),
                timeout=_CHECK_TIMEOUT_SECONDS,
            )
            components["redis"] = {"status": "ok"}
        else:
            components["redis"] = {"status": "in_memory"}
    except Exception as e:
        components["redis"] = {"status": "error", "error": str(e)}

    try:
        import os
        secret = os.environ.get("JWT_SECRET_KEY", "")
        components["jwt"] = {
            "status": "ok" if (secret and secret != "change-me-in-production") else "misconfigured",
            "is_set": bool(secret),
            "is_default": secret == "change-me-in-production"
        }
    except Exception as e:
        components["jwt"] = {"status": "error", "error": str(e)}

    try:
        user = await asyncio.wait_for(
            asyncio.to_thread(_get_content_db_user, "puja.kumari@technossus.com"),
            timeout=_CHECK_TIMEOUT_SECONDS,
        )
        components["content_db"] = {
            "status": "ok",
            "user_found": user is not None
        }
    except Exception as e:
        components["content_db"] = {"status": "error", "error": str(e)}

    all_ok = all(c.get("status") == "ok" or c.get("status") == "in_memory"
                 for c in components.values())
    return DetailedHealthResponse(
        status="ok" if all_ok else "degraded",
        components=components,
    )
