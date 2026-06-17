"""FastAPI application entry point — bootstraps all services."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from prometheus_client import make_asgi_app
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from admins.router import admins_router
from admins.services.content_db_service import ContentDBService
from fastapi.staticfiles import StaticFiles
from chatbot.api.middleware.cors import add_cors_middleware
from chatbot.api.middleware.logging_middleware import LoggingMiddleware
from chatbot.api.middleware.rate_limiter import limiter
from chatbot.api.router import router
from chatbot.config import load_config
from chatbot.db.pgvector_client import clear_collection_cache, get_pgvector_collection
from chatbot.ingestion.embedder import Embedder
from chatbot.memory.memory_manager import MemoryManager
from chatbot.memory.session_store import create_session_store
from chatbot.utils.logger import setup_logging

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio as _asyncio

    # Mark as not yet ready — /health/ready will return 503 until this flips True
    app.state.startup_complete = False

    config = load_config()
    setup_logging(config.log_level, config.environment)
    log.info(f"Starting Techno-AI (env={config.environment})")

    # Initialize pgvector collection — run in a thread so the blocking psycopg2
    # call does not stall the event loop; 30 s timeout prevents a cold/slow DB
    # from hanging workers past Gunicorn's --timeout and triggering respawn loops.
    try:
        loop = _asyncio.get_running_loop()
        app.state.collection = await _asyncio.wait_for(
            loop.run_in_executor(
                None,
                get_pgvector_collection,
                config.vector_store.dsn,
                config.vector_store.table_name,
                config.vector_store.embedding_dim,
            ),
            timeout=30.0,
        )
    except Exception as e:
        log.error(f"pgvector connection failed — chat will be unavailable: {e}")
        app.state.collection = None

    # Initialize embedder
    app.state.embedder = Embedder(config=config.embedding)

    # Reranker: preload at startup in a thread so the first user request
    # never experiences model-download / model-load latency.
    # run_in_executor is used because load_reranker() is CPU/IO-bound
    # (downloads weights, allocates PyTorch tensors) and must not block
    # the event loop.
    if config.reranker.enabled and config.reranker.model:
        try:
            from chatbot.rag.reranker import load_reranker
            loop = _asyncio.get_running_loop()
            # 60 s timeout: weights are baked into the image at build time, so
            # this should resolve from local cache almost instantly. The
            # timeout exists as a safety net (e.g. RERANKER_MODEL overridden
            # to an un-cached model) so a slow/blocked download degrades to
            # "reranking disabled" instead of hanging the whole container
            # past Azure's 300s start limit.
            app.state.reranker = await _asyncio.wait_for(
                loop.run_in_executor(None, load_reranker, config.reranker.model),
                timeout=60.0,
            )
            if app.state.reranker:
                log.info("Reranker preloaded at startup: %s", config.reranker.model)
            else:
                log.warning("Reranker preload returned None — reranking disabled")
        except _asyncio.TimeoutError:
            log.warning(
                "Reranker preload timed out after 60s — reranking disabled for this instance"
            )
            app.state.reranker = None
        except Exception as e:
            log.warning(
                "Reranker preload failed: %s — reranking will be skipped at runtime", e
            )
            app.state.reranker = None
    else:
        app.state.reranker = None
        log.info("Reranker disabled by config")

    # Initialize session store + memory manager
    session_store = create_session_store(
        backend=config.memory.backend,
        redis_url=config.memory.redis_url,
        ttl=config.memory.session_ttl_seconds,
    )
    app.state.session_store = session_store
    app.state.memory_manager = MemoryManager(
        store=session_store,
        max_turns=config.memory.max_turns,
        answer_max_chars=config.memory.answer_storage_max_chars,
    )

    app.state.config = config

    # Initialize content DB — wrapped so a missing/unreachable DB does not crash the
    # entire worker.  Admin routes degrade gracefully; chatbot/RAG routes are unaffected.
    content_db = ContentDBService()
    try:
        loop = _asyncio.get_running_loop()
        await _asyncio.wait_for(
            loop.run_in_executor(None, content_db.initialize),
            timeout=30.0,
        )
        app.state.content_db = content_db
        log.info("Content DB initialized successfully")
    except Exception as e:
        log.error(
            "Content DB initialization failed — admin routes will be unavailable: %s", e
        )
        app.state.content_db = None

    app.state.startup_complete = True
    log.info("CORS active origins: %s", config.api.cors_origins)
    log.info("Techno-AI startup complete")
    yield
    log.info("Techno-AI shutting down")

    # Release the pooled pgvector connections so Gunicorn worker restarts
    # (recycle, deploy, SIGTERM) don't leak DB connections on the server side.
    try:
        clear_collection_cache()
    except Exception as e:
        log.warning("Error while clearing pgvector connection cache: %s", e)

    # Close the Redis client if this worker is using RedisSessionStore.
    # InMemorySessionStore has no _client attribute, so this is a no-op for it.
    try:
        store = getattr(app.state, "session_store", None)
        client = getattr(store, "_client", None)
        if client is not None:
            await client.aclose()
    except Exception as e:
        log.warning("Error while closing session store client: %s", e)

    log.info("Techno-AI shutdown complete")


def create_app() -> FastAPI:
    config = load_config()

    app = FastAPI(
        title="Techno-AI",
        description="RAG-based conversational assistant for Technossus",
        version="1.0.0",
        lifespan=lifespan,
    )

    # CORS
    add_cors_middleware(app, config.api.cors_origins)

    # Logging middleware
    app.add_middleware(LoggingMiddleware)

    # Rate limiting
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Routers
    app.include_router(router)
    app.include_router(admins_router)
    # WEBSITE_RUN_FROM_PACKAGE=1 makes /home/site/wwwroot read-only, so uploads
    # must live on /home (Azure persistent storage). UPLOADS_DIR is set in the
    # CD pipeline app settings; falls back to the project-relative path for local dev.
    uploads_dir = Path(os.environ.get("UPLOADS_DIR", str(Path(__file__).parent.parent / "uploads")))
    uploads_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(uploads_dir), html=False), name="uploads")

    # Prometheus metrics endpoint
    metrics_app = make_asgi_app()
    app.mount("/metrics", metrics_app)

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("chatbot.main:app", host="0.0.0.0", port=8000, reload=True)
