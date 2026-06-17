# 07 — Reliability Audit Report

**Project:** Techno-AI (Technossus Website V2 API 1.0)  
**Audit Date:** June 8, 2026  
**Auditor Role:** Site Reliability Engineering (SRE) Lead  
**Audit Scope:** Error handling, fault tolerance, graceful degradation, health checks, circuit breaking, retry logic, data durability, failover, availability  
**Reliability Score: 5.2 / 10**

---

## Executive Summary

The Techno-AI application demonstrates some reliability awareness: the health check endpoint (`/health/detailed`) checks pgvector, LLM configuration, and Redis availability. The reranker implements graceful degradation (falls back to retrieval-score ordering when unavailable). Session storage has an in-memory fallback when Redis is down. The cross-encoder model loading logs warnings and disables reranking on failure rather than crashing.

However, critical reliability gaps exist. There is **no circuit breaker** for the LLM API — every request makes 3 LLM calls even during API outages, leading to cascading timeouts. The single database connection per worker has **no reconnection logic** — a connection drop renders the worker permanently non-functional. Error handling in the chat endpoint uses bare `except Exception` catches that silently swallow errors rather than exposing them for diagnosis. There is no **retry logic** for transient failures (database timeouts, embedding API errors, Redis timeouts). The application has no **graceful shutdown** for in-flight requests — gunicorn's 120s timeout is the only protection.

---

## Production Readiness Score

| Category | Score (/10) | Evidence | Rationale |
|---|---|---|---|
| Error Handling | 5 | Try/except in most modules; but bare catches hide failures | Inconsistent; errors silently swallowed |
| Fault Tolerance | 4 | Reranker degradation; in-memory session fallback | No circuit breakers; no retry logic |
| Health Checks | 6 | Liveness + detailed readiness; component checks | No dependency health gating; health check uses sync Redis |
| Graceful Degradation | 6 | Reranker fallback; confidence-tiered RAG; guardrail responses | Good design; but LLM failure has no fallback |
| Data Durability | 5 | Redis AOF for sessions; PostgreSQL for vectors | No backup verification; destructive full-ingest |
| Recovery / Failover | 3 | No auto-reconnection; no failover; single DB connection | Manual recovery required |
| Observability for Reliability | 5 | Latency + request metrics; structured logging | No error rate tracking by type; no SLI/SLO |
| Timeout Management | 3 | Gunicorn 120s timeout only; no per-call timeouts | No LLM timeout; no DB timeout; no Redis timeout |
| **Overall** | **5.2** | | Decent degradation patterns; critical gaps in recovery |

---

## Files Reviewed

| # | File Path | Reliability Domain |
|---|---|---|
| 1 | `chatbot/api/endpoints/chat.py` | Error Handling / Pipeline |
| 2 | `chatbot/api/endpoints/health.py` | Health Checks |
| 3 | `chatbot/api/endpoints/admin.py` | Background Task Reliability |
| 4 | `chatbot/main.py` | Application Lifecycle |
| 5 | `chatbot/db/pgvector_client.py` | Database Recovery |
| 6 | `chatbot/rag/llm_client.py` | LLM Fault Tolerance |
| 7 | `chatbot/rag/reranker.py` | Graceful Degradation |
| 8 | `chatbot/rag/retriever.py` | Retrieval Fault Tolerance |
| 9 | `chatbot/rag/answer_generator.py` | Answer Generation Recovery |
| 10 | `chatbot/rag/intent_classifier.py` | Intent Classification Recovery |
| 11 | `chatbot/memory/session_store.py` | Session Reliability |
| 12 | `chatbot/memory/memory_manager.py` | Memory Recovery |
| 13 | `chatbot/ingestion/embedder.py` | Embedding Fault Tolerance |
| 14 | `chatbot/conversation/guardrails.py` | Guardrail Responses |
| 15 | `chatbot/api/dependencies.py` | Dependency Injection |
| 16 | `startup.sh` | Worker Lifecycle |
| 17 | `docker-compose.prod.yml` | Container Restart Policy |

---

## Reliability Findings

---

### Finding REL-001: No Circuit Breaker for LLM API Calls

**File Details**
- **File Name:** llm_client.py
- **Full File Path:** `chatbot/rag/llm_client.py`
- **Module / Component:** RAG → LLM Client
- **Line Number(s):** 20-90

**Current Assessment**
- **Severity:** **Critical**
- **Category:** Fault Tolerance / Cascading Failure Prevention
- **Current Implementation:** The LLM client makes API calls to Azure OpenAI / OpenAI without any circuit breaker pattern. During an API outage or rate-limiting event:
  - Every incoming chat request makes 3 LLM calls
  - Each call waits for the default 600s timeout (SDK default)
  - All 3 calls fail sequentially after long waits
  - Workers are blocked waiting for failed API responses
  - Incoming requests queue up behind blocked workers
  - The entire service becomes unresponsive
  
  With 2 workers × 3 calls × 600s timeout = workers can be blocked for 30 minutes before gunicorn kills them.
- **Risk Description:** LLM API issues cause cascading service failure. The chatbot becomes completely unresponsive during OpenAI/Azure OpenAI outages or rate limiting events.
- **Business Impact:** Complete service outage proportional to LLM API downtime; no degraded-mode responses.
- **Production Impact:** Service unavailable during any LLM API issue.

**Recommendation**
- **Suggested Fix:** Implement a circuit breaker that:
  1. Tracks LLM call failure rate over a sliding window
  2. Opens the circuit (stops making calls) when failure rate exceeds threshold
  3. Returns cached responses or fallback guardrail responses during open state
  4. Periodically attempts a probe call to detect recovery (half-open state)
- **Expected Benefit:** Service remains partially functional during LLM API outages; fast failure instead of timeout blocking.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — additive protection layer.

**Code Review**

Existing Code:
```python
# chatbot/rag/llm_client.py — no circuit breaker
async def chat(messages, config, temperature=None, max_tokens=None, stop=None) -> str:
    if config.provider.lower() == "openai":
        return await _call_openai(messages, config, temperature, max_tokens, stop)
    return await _call_azure(messages, config, temperature, max_tokens, stop)
    # Each call blocks until response or (default) 600s timeout
```

Recommended Code:
```python
import time

# Circuit breaker state
_circuit_state = {
    "failures": 0,
    "last_failure": 0.0,
    "state": "closed",  # closed, open, half-open
    "threshold": 5,     # failures before opening
    "reset_timeout": 60, # seconds before half-open probe
}

async def chat(messages, config, temperature=None, max_tokens=None, stop=None) -> str:
    state = _circuit_state

    # Check if circuit is open
    if state["state"] == "open":
        if time.monotonic() - state["last_failure"] > state["reset_timeout"]:
            state["state"] = "half-open"
            log.info("Circuit breaker: attempting half-open probe")
        else:
            raise CircuitBreakerOpen("LLM API circuit breaker is open")

    try:
        if config.provider.lower() == "openai":
            result = await _call_openai(messages, config, temperature, max_tokens, stop)
        else:
            result = await _call_azure(messages, config, temperature, max_tokens, stop)
        # Success — reset circuit
        state["failures"] = 0
        state["state"] = "closed"
        return result
    except Exception as e:
        state["failures"] += 1
        state["last_failure"] = time.monotonic()
        if state["failures"] >= state["threshold"]:
            state["state"] = "open"
            log.error(f"Circuit breaker OPEN after {state['failures']} failures")
        raise

class CircuitBreakerOpen(Exception):
    pass
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Callers must handle `CircuitBreakerOpen` exception.
- **Migration Requirements:** Add fallback responses in chat endpoint for circuit breaker open state.
- **Rollback Strategy:** Remove circuit breaker; revert to direct calls.

**Validation**
- **Unit Testing Approach:** Test circuit state transitions; verify open/half-open/closed behavior.
- **Integration Testing Approach:** Simulate LLM API failure; verify circuit opens and fallback activates.
- **Security Validation:** N/A.
- **Performance Validation:** Fast failure (<1ms) when circuit is open vs 600s timeout.
- **Production Verification Steps:** Monitor circuit breaker state transitions; tune threshold values.

---

### Finding REL-002: Chat Endpoint Has No Global Error Handler

**File Details**
- **File Name:** chat.py
- **Full File Path:** `chatbot/api/endpoints/chat.py`
- **Module / Component:** Pipeline Orchestration
- **Line Number(s):** 37-160

**Current Assessment**
- **Severity:** High
- **Category:** Error Handling / User Experience
- **Current Implementation:** The chat endpoint handler has no top-level try/except block. If any pipeline stage throws an unhandled exception (LLM API error, database connection error, embedding failure, JSON parse error), FastAPI's default exception handler returns a generic 500 Internal Server Error with no useful information for the client.

  The only error handling in the endpoint is:
  - `try/except` around `next_question_gen.generate_next_questions()` (line 132) — falls back to empty list
  - No error handling around intent classification, retrieval, reranking, or answer generation
  
  An LLM API failure during answer generation crashes the entire request with a 500 error.
- **Risk Description:** Any pipeline stage failure produces an unhelpful 500 error. Users get no feedback about what went wrong or when to retry.
- **Business Impact:** Poor user experience; no graceful degradation for individual stage failures.
- **Production Impact:** 500 errors for any transient failure in the pipeline.

**Recommendation**
- **Suggested Fix:** Wrap the entire pipeline in a top-level error handler that returns a friendly error response. Add per-stage error handling with fallback strategies.
- **Expected Benefit:** Graceful error responses; partial results when possible.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/chat.py — no global error handler
@router.post("/chat", response_model=ChatResponse)
async def chat(request_body: ChatRequest, ...):
    # Any exception here produces a 500 error
    intent_result = await intent_classifier.classify_intent(query, ...)
    chunks = await retriever.retrieve(query, ...)
    # ...
```

Recommended Code:
```python
@router.post("/chat", response_model=ChatResponse)
async def chat(request_body: ChatRequest, ...):
    start_time = time.monotonic()
    session_id = request_body.session_id or str(uuid.uuid4())
    query = sanitize_query(...)

    try:
        # ... full pipeline ...
        return formatter.build_chat_response(...)

    except CircuitBreakerOpen:
        log.warning("LLM circuit breaker open — returning fallback response")
        chatbot_requests_total.labels(intent="unknown", pipeline="fallback", status="circuit_open").inc()
        return formatter.build_chat_response(
            session_id=session_id,
            response=BotResponse(
                text="I'm having trouble connecting to my AI services right now. "
                     "Please try again in a moment, or contact us directly.",
                links=[], quick_reply_chips=[],
            ),
            next_questions=get_fallback_questions("general_help"),
            intent="unknown", confidence=0.0, pipeline="fallback",
            latency_ms=int((time.monotonic() - start_time) * 1000),
            turn_index=0, history_turns_used=0,
        )

    except Exception as e:
        log.exception(f"Chat pipeline error: {e}")
        chatbot_requests_total.labels(intent="unknown", pipeline="error", status="error").inc()
        return formatter.build_chat_response(
            session_id=session_id,
            response=BotResponse(
                text="I'm sorry, I encountered an unexpected issue. Please try again.",
                links=[], quick_reply_chips=[],
            ),
            next_questions=get_fallback_questions("general_help"),
            intent="unknown", confidence=0.0, pipeline="error",
            latency_ms=int((time.monotonic() - start_time) * 1000),
            turn_index=0, history_turns_used=0,
        )
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — error responses now return 200 with error information instead of 500.
- **Migration Requirements:** Frontend should handle error pipeline responses gracefully.
- **Rollback Strategy:** Remove try/except; revert to FastAPI default 500 handler.

**Validation**
- **Unit Testing Approach:** Simulate each pipeline stage failure; verify graceful error response.
- **Integration Testing Approach:** Force LLM API failure; verify user-friendly error message.
- **Security Validation:** Error responses must not leak stack traces or internal details.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Monitor error pipeline responses; verify user experience.

---

### Finding REL-003: Database Connection Has No Reconnection Logic

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 66-73, 105-207

**Current Assessment**
- **Severity:** **Critical**
- **Category:** Recovery / Connection Management
- **Current Implementation:** As detailed in DB-002, the single database connection has no health checking or reconnection capability. When the connection drops (Azure PostgreSQL maintenance, network timeout, idle timeout), all subsequent operations fail with `psycopg2.OperationalError` or `psycopg2.InterfaceError`. The error handler calls `self._conn.rollback()`, which itself fails on a dead connection.

  The only recovery path is restarting the worker process. With gunicorn's `--timeout 120`, a worker with a dead connection continues accepting requests that all fail for up to 120 seconds before being replaced.
- **Risk Description:** Single connection failure renders worker permanently non-functional until gunicorn recycles it.
- **Business Impact:** Up to 120 seconds of failed requests per worker on connection drop.
- **Production Impact:** Intermittent but recurring outages during Azure PostgreSQL maintenance windows.

**Recommendation**
- **Suggested Fix:** See DB-002 for detailed recommendation. Implement connection health checking with automatic reconnection.
- **Expected Benefit:** Self-healing database connections.
- **Implementation Complexity:** Low (health check wrapper) to High (asyncpg migration).
- **Risk of Change:** Low for health check wrapper.

**Code Review**

*(See DB-002 for full code review — cross-referenced to avoid duplication.)*

**Validation**
- **Production Verification Steps:** Monitor reconnection events; verify zero failed requests on connection drop.

---

### Finding REL-004: No Retry Logic for Transient Failures

**File Details**
- **File Name:** llm_client.py, embedder.py, pgvector_client.py
- **Full File Path:** `chatbot/rag/llm_client.py`, `chatbot/ingestion/embedder.py`, `chatbot/db/pgvector_client.py`
- **Module / Component:** All External Integrations
- **Line Number(s):** Various

**Current Assessment**
- **Severity:** High
- **Category:** Fault Tolerance / Transient Error Handling
- **Current Implementation:** No retry logic exists for any external call:
  - **LLM API calls:** The OpenAI SDK has a default `max_retries=2`, but the application doesn't configure or verify this. Rate limiting errors (429) are not handled with backoff.
  - **Embedding API calls:** Same SDK defaults; no explicit retry configuration.
  - **Database queries:** A transient `OperationalError` (network blip) fails immediately with no retry.
  - **Redis operations:** The `RedisSessionStore` catches exceptions and returns empty/no-op, but doesn't retry.
  
  Transient network issues, brief rate limiting, or momentary database unavailability cause immediate request failures.
- **Risk Description:** Transient errors that would resolve with a retry cause request failures and error responses.
- **Business Impact:** Higher error rate than necessary; reduced perceived reliability.
- **Production Impact:** Each transient failure produces a user-visible error.

**Recommendation**
- **Suggested Fix:** Implement retry with exponential backoff for external calls. Use `tenacity` library for configurable retries.
- **Expected Benefit:** Transparent recovery from transient failures; reduced error rate.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/rag/llm_client.py — no retry configuration
response = await client.chat.completions.create(**kwargs)
return response.choices[0].message.content.strip()
# If this fails (429, 500, network error), error propagates immediately
```

Recommended Code:
```python
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import openai

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type((openai.APITimeoutError, openai.RateLimitError, openai.APIConnectionError)),
    before_sleep=lambda retry_state: log.warning(
        f"LLM call retry {retry_state.attempt_number}: {retry_state.outcome.exception()}"
    ),
)
async def _call_azure(messages, config, temperature, max_tokens, stop) -> str:
    client = _get_or_create_client(config)
    response = await client.chat.completions.create(**kwargs)
    return response.choices[0].message.content.strip()
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — retries are transparent to callers.
- **Migration Requirements:** Add `tenacity` to requirements.
- **Rollback Strategy:** Remove retry decorators.

**Validation**
- **Unit Testing Approach:** Mock transient failures; verify retry behavior.
- **Integration Testing Approach:** Throttle LLM API; verify requests succeed after retry.
- **Security Validation:** Ensure retries don't amplify abuse potential.
- **Performance Validation:** Retries add latency only on failure (backoff).
- **Production Verification Steps:** Monitor retry counts; tune retry parameters.

---

### Finding REL-005: Health Check Uses Sync Redis Client

**File Details**
- **File Name:** health.py
- **Full File Path:** `chatbot/api/endpoints/health.py`
- **Module / Component:** Health Checks
- **Line Number(s):** 62-67

**Current Assessment**
- **Severity:** Medium
- **Category:** Health Check Reliability
- **Current Implementation:** The detailed health check creates a new synchronous `redis.from_url()` client to check Redis, even though the session store uses `redis.asyncio`. This:
  - Blocks the event loop during the sync `r.ping()` call
  - Creates a new connection on every health check (no pooling)
  - Doesn't test the actual async Redis connection used by the session store
  - Accesses `store._redis_url` — a private attribute (fragile)
- **Risk Description:** Health check may report Redis as healthy while the actual async connection is broken, or vice versa. Sync call blocks event loop during health checks (which are called frequently by load balancers).
- **Business Impact:** Inaccurate health status; event loop blocking during health checks.
- **Production Impact:** Health check latency contributes to event loop blocking.

**Recommendation**
- **Suggested Fix:** Use the session store's actual connection for health checking. Add an async `ping()` method to `SessionStore` protocol.
- **Expected Benefit:** Accurate health check; no event loop blocking.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/health.py — sync Redis check
store = request.app.state.session_store
if hasattr(store, "_redis_url"):
    import redis
    r = redis.from_url(store._redis_url)  # Sync client, new connection
    r.ping()  # Blocks event loop
```

Recommended Code:
```python
# chatbot/api/endpoints/health.py — async health check
store = request.app.state.session_store
if hasattr(store, "ping"):
    healthy = await store.ping()
    components["redis"] = {"status": "ok" if healthy else "error"}
else:
    components["redis"] = {"status": "in_memory"}

# chatbot/memory/session_store.py — add ping to RedisSessionStore
class RedisSessionStore:
    async def ping(self) -> bool:
        try:
            client = await self._get_client()
            return await client.ping()
        except Exception:
            return False
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** Add `ping()` method to session stores.
- **Rollback Strategy:** Revert to sync Redis check.

**Validation**
- **Unit Testing Approach:** Test health check with healthy and unhealthy Redis.
- **Integration Testing Approach:** Verify health endpoint reports accurate component status.
- **Security Validation:** N/A.
- **Performance Validation:** Async ping is non-blocking.
- **Production Verification Steps:** Monitor health check latency.

---

### Finding REL-006: Background Tasks Have No Dead-Letter or Alerting

**File Details**
- **File Name:** admin.py
- **Full File Path:** `chatbot/api/endpoints/admin.py`
- **Module / Component:** Admin → Background Tasks
- **Line Number(s):** 30-43, 105-130

**Current Assessment**
- **Severity:** Medium
- **Category:** Background Task Reliability
- **Current Implementation:** Crawl and ingest background tasks:
  - Log errors but don't send notifications (no Slack/email/PagerDuty alerts)
  - Store last error in module-level dict (lost on worker restart)
  - Have no dead-letter mechanism — failed tasks are simply logged
  - No automatic retry for failed background tasks
  - State is in-process only — not shared across workers/replicas
  - A failed background task requires manual polling of `/admin/*/status` to discover
- **Risk Description:** Failed crawl or ingestion operations go unnoticed until manually checked. Critical data updates may silently fail.
- **Business Impact:** Stale knowledge base from undetected ingestion failures.
- **Production Impact:** Knowledge base freshness depends on manual monitoring.

**Recommendation**
- **Suggested Fix:**
  1. Send failure notifications (webhook, email) on background task errors.
  2. Persist task state in Redis for cross-worker visibility.
  3. Add retry logic for transient failures.
- **Expected Benefit:** Automated failure notification; cross-worker state visibility.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/admin.py — error stored in-process, no alerting
async def _run_ingest_safe(mode: str) -> None:
    try:
        stats = await run_pipeline(mode=mode)
        _ingest_state["last_result"] = stats
    except Exception as e:
        log.exception("Ingestion failed")
        _ingest_state["last_error"] = str(e)
    finally:
        _ingest_state["running"] = False
```

Recommended Code:
```python
async def _run_ingest_safe(mode: str) -> None:
    try:
        stats = await run_pipeline(mode=mode)
        _ingest_state["last_result"] = stats
        # Persist to Redis for cross-worker visibility
        await _persist_task_state("ingest", "completed", stats=stats)
    except Exception as e:
        log.exception("Ingestion failed")
        _ingest_state["last_error"] = str(e)
        await _persist_task_state("ingest", "failed", error=str(e))
        # Send failure notification
        await _notify_failure("ingestion", str(e))
    finally:
        _ingest_state["running"] = False

async def _notify_failure(task_name: str, error: str):
    """Send failure notification via configured webhook."""
    webhook_url = os.getenv("ALERT_WEBHOOK_URL")
    if not webhook_url:
        return
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            await client.post(webhook_url, json={
                "text": f"Techno-AI {task_name} failed: {error}",
            })
    except Exception:
        log.warning("Failed to send alert notification")
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive alerting.
- **Migration Requirements:** Configure webhook URL environment variable.
- **Rollback Strategy:** Remove notification logic.

**Validation**
- **Unit Testing Approach:** Simulate task failure; verify notification sent.
- **Integration Testing Approach:** Trigger failed ingestion; verify webhook fired.
- **Security Validation:** Webhook URL stored as environment variable.
- **Performance Validation:** Async notification; no request latency impact.
- **Production Verification Steps:** Verify notifications arrive in Slack/Teams.

---

### Finding REL-007: No Graceful Shutdown for In-Flight Requests

**File Details**
- **File Name:** main.py, startup.sh
- **Full File Path:** `chatbot/main.py`, `startup.sh`
- **Module / Component:** Application Lifecycle
- **Line Number(s):** main.py:27-60, startup.sh:10-13

**Current Assessment**
- **Severity:** Medium
- **Category:** Application Lifecycle / Deployment
- **Current Implementation:** The gunicorn configuration (`startup.sh`) has:
  - `--timeout 120` — kills workers that don't respond within 120s
  - No `--graceful-timeout` — defaults to 30s for graceful shutdown
  - No drain period for in-flight requests during deployment
  
  The FastAPI lifespan handler's shutdown phase (`yield` in `lifespan()`) only logs "Techno-AI shutting down" without:
  - Waiting for in-flight requests to complete
  - Closing the database connection gracefully
  - Draining the Redis connection
  - Canceling background tasks
  
  During deployment, workers are killed and in-flight requests receive connection resets.
- **Risk Description:** Users with in-flight requests during deployment get connection errors. Database connections may be left in dirty state.
- **Business Impact:** Brief user-visible errors during deployments.
- **Production Impact:** Connection resets for requests in progress during deploys.

**Recommendation**
- **Suggested Fix:** Add graceful shutdown logic: close database connections, drain Redis, configure gunicorn graceful timeout.
- **Expected Benefit:** Zero-disruption deployments for in-flight requests.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/main.py — minimal shutdown
@asynccontextmanager
async def lifespan(app: FastAPI):
    # ... startup ...
    yield
    log.info("Techno-AI shutting down")
    # No cleanup
```

Recommended Code:
```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    # ... startup ...
    yield
    log.info("Techno-AI shutting down — cleaning up resources")

    # Close database connections
    from chatbot.db.pgvector_client import clear_collection_cache
    clear_collection_cache()

    # Close Redis connections
    if hasattr(app.state, "session_store") and hasattr(app.state.session_store, "_client"):
        try:
            if app.state.session_store._client:
                await app.state.session_store._client.close()
        except Exception:
            pass

    log.info("Techno-AI shutdown complete")
```

```bash
# startup.sh — add graceful timeout
exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --graceful-timeout 30 \
  --keep-alive 5
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove cleanup logic.

**Validation**
- **Unit Testing Approach:** Test lifespan shutdown; verify connections closed.
- **Integration Testing Approach:** Deploy during active requests; verify no connection resets.
- **Security Validation:** N/A.
- **Performance Validation:** Shutdown adds <1s delay.
- **Production Verification Steps:** Monitor error rate during deployments.

---

### Finding REL-008: Module-Level State Is Not Worker-Safe

**File Details**
- **File Name:** admin.py, llm_client.py, reranker.py, pgvector_client.py
- **Full File Path:** Multiple files
- **Module / Component:** Various
- **Line Number(s):** admin.py:22-28, llm_client.py:17, reranker.py:10, pgvector_client.py:17

**Current Assessment**
- **Severity:** Medium
- **Category:** Concurrency / State Management
- **Current Implementation:** Multiple modules use module-level state:
  - `admin.py`: `_crawl_lock`, `_crawl_state`, `_ingest_lock`, `_ingest_state` (asyncio.Lock + dict)
  - `llm_client.py`: `_client_cache` (dict)
  - `reranker.py`: `_reranker_cache` (object)
  - `pgvector_client.py`: `_collection_cache` (dict)
  
  With gunicorn's preforking model, each worker gets its own copy of module-level state. This means:
  - `asyncio.Lock` in admin.py only prevents concurrent crawls within the same worker — another worker can start a second crawl simultaneously
  - `_crawl_state` is not shared — polling status from a different worker shows stale data
  - This is generally acceptable for caches (each worker caches independently) but problematic for coordination state (locks, running flags)
- **Risk Description:** Concurrent crawl/ingest operations across workers; inconsistent status reporting.
- **Business Impact:** Possible data corruption from concurrent ingestion operations.
- **Production Impact:** Two simultaneous ingestion calls could both proceed if they hit different workers.

**Recommendation**
- **Suggested Fix:** Use Redis-backed locks for cross-worker coordination. Use Redis for shared task state.
- **Expected Benefit:** True mutual exclusion across workers; consistent status reporting.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/admin.py — worker-local state
_crawl_lock = asyncio.Lock()  # Only protects within one worker
_crawl_state: dict = {"running": False, ...}  # Not shared across workers
```

Recommended Code:
```python
# Use Redis-based distributed lock
import redis.asyncio as aioredis

class DistributedLock:
    def __init__(self, redis_client, key: str, ttl: int = 3600):
        self._redis = redis_client
        self._key = f"lock:{key}"
        self._ttl = ttl

    async def acquire(self) -> bool:
        return await self._redis.set(self._key, "locked", nx=True, ex=self._ttl)

    async def release(self):
        await self._redis.delete(self._key)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — same API, shared state.
- **Migration Requirements:** Requires Redis (already in stack).
- **Rollback Strategy:** Revert to asyncio.Lock.

**Validation**
- **Unit Testing Approach:** Test distributed lock with multiple simulated workers.
- **Integration Testing Approach:** Send concurrent crawl requests; verify only one executes.
- **Security Validation:** Lock TTL prevents permanent lock (dead worker recovery).
- **Performance Validation:** Redis SET NX is <1ms.
- **Production Verification Steps:** Monitor concurrent task execution; verify mutual exclusion.

---

### Finding REL-009: No SLI/SLO Definitions

**File Details**
- **File Name:** N/A
- **Full File Path:** N/A
- **Module / Component:** Observability / SRE
- **Line Number(s):** N/A

**Current Assessment**
- **Severity:** Medium
- **Category:** Observability / SRE Practice
- **Current Implementation:** The application has Prometheus metrics but no defined:
  - **SLIs (Service Level Indicators):** What to measure (e.g., latency P95, error rate, availability)
  - **SLOs (Service Level Objectives):** Target values (e.g., P95 latency < 3s, availability > 99.5%)
  - **Error budgets:** Acceptable error rates before feature freeze
  - **Alerting based on SLO burn rate**
  
  Without SLIs/SLOs, there is no objective measure of service reliability and no framework for prioritizing reliability work.
- **Risk Description:** Cannot objectively assess service health; reliability improvements are not data-driven.
- **Business Impact:** No reliability commitments; no data-driven prioritization.
- **Production Impact:** No way to measure if the service is meeting user expectations.

**Recommendation**
- **Suggested Fix:** Define SLIs and SLOs; implement SLO-based alerting.
- **Expected Benefit:** Data-driven reliability management; clear reliability commitments.
- **Implementation Complexity:** Low (definition) to Medium (automated alerting).
- **Risk of Change:** Low — purely additive.

**Code Review**

Recommended SLI/SLO Definitions:
```yaml
# config/slo.yaml
slis:
  availability:
    metric: "1 - (sum(rate(chatbot_requests_total{status='error'}[5m])) / sum(rate(chatbot_requests_total[5m])))"
    description: "Percentage of requests that don't return errors"
  latency_p95:
    metric: "histogram_quantile(0.95, rate(chatbot_latency_seconds_bucket[5m]))"
    description: "95th percentile end-to-end latency"
  latency_p50:
    metric: "histogram_quantile(0.50, rate(chatbot_latency_seconds_bucket[5m]))"
    description: "50th percentile end-to-end latency"

slos:
  availability:
    target: 0.995  # 99.5% availability
    window: 30d
  latency_p95:
    target: 3.0    # 3 seconds
    window: 30d
  latency_p50:
    target: 2.0    # 2 seconds
    window: 30d
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive.
- **Migration Requirements:** Create SLO dashboard; configure burn-rate alerting.
- **Rollback Strategy:** N/A — documentation and configuration only.

**Validation**
- **Production Verification Steps:** Monitor SLO adherence; adjust targets based on baseline data.

---

### Finding REL-010: Embedding API Failure Has No Fallback

**File Details**
- **File Name:** embedder.py, retriever.py
- **Full File Path:** `chatbot/ingestion/embedder.py`, `chatbot/rag/retriever.py`
- **Module / Component:** RAG → Embedding
- **Line Number(s):** embedder.py:39-45, retriever.py:30-90

**Current Assessment**
- **Severity:** Medium
- **Category:** Fault Tolerance / Graceful Degradation
- **Current Implementation:** If the embedding API call fails (during `embedder.embed(query)`), the error propagates up to the chat endpoint with no fallback. There is no:
  - Cached embedding for the query (embedding cache exists but only for exact string matches)
  - Fallback to a local embedding model
  - Pre-computed embeddings for common queries
  - Graceful degradation to keyword-based search
  
  The reranker has graceful degradation (falls back to retrieval-score ordering), but the embedding call is a hard dependency.
- **Risk Description:** Embedding API failure prevents all RAG queries. Even simple queries that could be handled by keyword search fail completely.
- **Business Impact:** Complete RAG failure during embedding API outages.
- **Production Impact:** All chat queries fail when embedding API is unavailable.

**Recommendation**
- **Suggested Fix:** Add a fallback for embedding failures:
  1. Cache embeddings for common/recent queries
  2. Fall back to PostgreSQL full-text search (keyword-based) when embedding fails
  3. Return a graceful "service degraded" response
- **Expected Benefit:** Partial functionality during embedding API outages.
- **Implementation Complexity:** Medium (FTS fallback) to Low (graceful error response).
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/rag/retriever.py — hard dependency on embedding
async def retrieve(query, collection, embedder, config, intent=None):
    q_embedding = await embedder.embed(query)
    # If this fails, everything fails
    if q_embedding is None:
        return []  # Returns empty, but chat endpoint may not handle this well
```

Recommended Code:
```python
async def retrieve(query, collection, embedder, config, intent=None):
    try:
        q_embedding = await embedder.embed(query)
    except Exception as e:
        log.warning(f"Embedding failed: {e} — falling back to FTS")
        return await _fallback_fts_search(query, collection, config)

    if q_embedding is None:
        return await _fallback_fts_search(query, collection, config)

    # ... normal ANN search ...

async def _fallback_fts_search(query, collection, config):
    """Fallback to PostgreSQL full-text search when embedding is unavailable."""
    # Use ts_rank with plainto_tsquery for keyword matching
    sql = f"""
        SELECT id, document, url, title, page_type, relationship_type,
               ts_rank(to_tsvector('english', document), plainto_tsquery('english', %s)) as score
        FROM {collection._table}
        WHERE to_tsvector('english', document) @@ plainto_tsquery('english', %s)
        ORDER BY score DESC LIMIT %s
    """
    # ... execute and return results ...
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — fallback is transparent.
- **Migration Requirements:** Create GIN index on `to_tsvector('english', document)` for FTS performance.
- **Rollback Strategy:** Remove FTS fallback; revert to hard embedding dependency.

**Validation**
- **Unit Testing Approach:** Simulate embedding failure; verify FTS results returned.
- **Integration Testing Approach:** Disable embedding API; verify chat still returns relevant answers.
- **Security Validation:** FTS query uses parameterized queries.
- **Performance Validation:** FTS is fast with GIN index; quality lower than semantic search.
- **Production Verification Steps:** Monitor fallback activation rate; verify answer quality.

---

## Reliability Architecture Assessment

### Current Failure Modes

| Failure | Impact | Recovery | MTTR |
|---|---|---|---|
| LLM API outage | All chat requests fail (500) | Wait for API recovery | Hours |
| Database connection drop | Worker permanently broken | Gunicorn kills worker after 120s | 2+ min |
| Redis outage | Sessions lost; falls back to in-memory | Auto-fallback (partial) | Immediate |
| Embedding API failure | All RAG queries fail | Wait for API recovery | Hours |
| Reranker failure | Fallback to retrieval-score ordering | Auto-fallback (full) | Immediate |
| Background task failure | Stale knowledge base | Manual re-trigger | Unknown |

### Target Failure Modes (Post-Remediation)

| Failure | Impact | Recovery | MTTR |
|---|---|---|---|
| LLM API outage | Circuit breaker → cached/fallback responses | Auto-recovery when API returns | Seconds |
| Database connection drop | Auto-reconnect via pool | Automatic | Seconds |
| Redis outage | Sessions lost; falls back to in-memory | Auto-fallback | Immediate |
| Embedding API failure | FTS fallback for basic results | Auto-fallback (degraded) | Immediate |
| Reranker failure | Fallback to retrieval-score ordering | Auto-fallback | Immediate |
| Background task failure | Alert notification; auto-retry | Semi-automatic | Minutes |

---

## Remediation Plan

### P0 — Immediate (this sprint)
1. **REL-002:** Add global error handler to chat endpoint
2. **REL-003:** Add database connection health checking (cross-ref DB-002)
3. **REL-007:** Add graceful shutdown cleanup

### P1 — Urgent (next 2 weeks)
4. **REL-001:** Implement circuit breaker for LLM API
5. **REL-004:** Add retry logic with tenacity
6. **REL-005:** Fix health check to use async Redis

### P2 — Important (next month)
7. **REL-006:** Add background task alerting
8. **REL-008:** Use Redis-backed distributed locks
9. **REL-010:** Add embedding fallback (FTS)
10. **REL-009:** Define SLIs/SLOs

---

**Report Status:** COMPLETE  
**Files Reviewed:** 17  
**Findings:** 10  
**Critical Severity:** 2  
**High Severity:** 2  
**Next Audit:** 08-Compliance-Audit.md
