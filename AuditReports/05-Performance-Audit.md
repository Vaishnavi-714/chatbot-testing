# 05 — Performance Audit Report

**Project:** Techno-AI (Technossus Website V2 API 1.0)  
**Audit Date:** June 8, 2026  
**Auditor Role:** Performance Engineering Lead  
**Audit Scope:** Request latency, throughput capacity, resource utilization, caching strategy, concurrency model, I/O bottlenecks, scaling configuration  
**Performance Score: 4.8 / 10**

---

## Executive Summary

The Techno-AI chatbot handles end-to-end RAG queries through a 5-stage pipeline that sequentially invokes intent classification, retrieval, reranking, answer generation, and follow-up question generation. Estimated P50 latency is **1.5–2.0 seconds** per request, dominated by three sequential LLM API calls (~1.0–2.5s combined). The application runs on **2 gunicorn workers** with a **120-second timeout**, limiting theoretical concurrent capacity to a small number of simultaneous requests.

The most critical performance issue is the **synchronous psycopg2 database driver** blocking the async event loop on every database call. Combined with a single shared connection per worker and no connection pooling, database operations serialize all concurrent requests. The cross-encoder reranker runs **synchronously on CPU** in the async event loop, blocking for ~50-200ms per rerank call. The nginx reverse proxy lacks response caching, connection keep-alive optimization, and request buffering configuration.

The application has no semantic caching, no response caching, and no CDN layer. Every identical query incurs the full pipeline cost. With current architecture, the system can realistically handle ~10-20 concurrent users before response times degrade significantly.

---

## Production Readiness Score

| Category | Score (/10) | Evidence | Rationale |
|---|---|---|---|
| Request Latency | 4 | ~1.5-2.0s P50; 3 sequential LLM calls | Suboptimal UX; no streaming |
| Throughput Capacity | 3 | 2 workers; single DB connection each; sync blocking | Cannot handle moderate concurrent load |
| Caching Strategy | 3 | Embedding cache (unbounded); LLM client cache | No semantic/response caching; no CDN |
| Concurrency Model | 4 | Async FastAPI but sync DB + sync reranker | Event loop blocked by sync I/O |
| Resource Utilization | 5 | 2 CPU, 2GB RAM per chatbot container | Adequate for low traffic |
| I/O Efficiency | 4 | Sync DB; async LLM; sync reranker | Mixed sync/async creates bottlenecks |
| Scaling Configuration | 5 | 2 replicas in prod compose; no auto-scaling | Horizontal scaling possible but manual |
| Network Optimization | 4 | Gzip enabled; no keep-alive tuning; no caching headers | Basic nginx config |
| Monitoring & Profiling | 5 | Prometheus metrics; latency histograms | Missing per-stage latency breakdown |
| **Overall** | **4.8** | | Weighted by latency and throughput limitations |

---

## Files Reviewed

| # | File Path | Performance Domain |
|---|---|---|
| 1 | `chatbot/api/endpoints/chat.py` | Pipeline Orchestration / Latency |
| 2 | `chatbot/rag/llm_client.py` | LLM Call Latency |
| 3 | `chatbot/rag/reranker.py` | CPU-bound Reranking |
| 4 | `chatbot/rag/retriever.py` | Database Query Performance |
| 5 | `chatbot/rag/intent_classifier.py` | LLM Call #1 |
| 6 | `chatbot/rag/answer_generator.py` | LLM Call #2 |
| 7 | `chatbot/rag/next_question_gen.py` | LLM Call #3 |
| 8 | `chatbot/db/pgvector_client.py` | Database I/O |
| 9 | `chatbot/ingestion/embedder.py` | Embedding Latency |
| 10 | `chatbot/utils/helpers.py` | Context Assembly |
| 11 | `chatbot/utils/metrics.py` | Performance Metrics |
| 12 | `chatbot/api/middleware/rate_limiter.py` | Rate Limiting |
| 13 | `chatbot/api/middleware/logging_middleware.py` | Request Logging |
| 14 | `docker/nginx.conf` | Reverse Proxy |
| 15 | `docker-compose.prod.yml` | Resource Limits |
| 16 | `startup.sh` | Worker Configuration |
| 17 | `chatbot/main.py` | Application Startup |

---

## Performance Findings

---

### Finding PERF-001: Synchronous Database Calls Block Async Event Loop

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 105-207 (all query methods)

**Current Assessment**
- **Severity:** **Critical**
- **Category:** Concurrency / I/O Blocking
- **Current Implementation:** All database methods (`count()`, `upsert()`, `query()`, `get()`, `delete()`) use synchronous `psycopg2` with blocking cursor operations. When called from async endpoint handlers, these operations block the uvicorn event loop, preventing other requests from being processed.

  With the async event loop blocked for ~10-50ms per database call, concurrent requests queue up behind the blocking call. For a single worker handling 10 concurrent requests, each waiting for a database query, total queue latency accumulates linearly.

  The `retriever.py` makes 1-3 database calls per request (main query + optional child expansion + optional blog fast-path). Each call blocks the event loop.
- **Risk Description:** Event loop starvation under moderate concurrency. Concurrent request capacity drops from theoretical hundreds (async) to practical single-digit throughput.
- **Business Impact:** Sluggish responses under even moderate concurrent usage; service appears unresponsive.
- **Production Impact:** P95 latency degrades proportionally with concurrent user count.

**Recommendation**
- **Suggested Fix:**
  1. **Best:** Migrate to `asyncpg` with native async I/O (see DB-001).
  2. **Interim:** Wrap synchronous calls in `asyncio.to_thread()` or `loop.run_in_executor()` to offload to a thread pool.
- **Expected Benefit:** Non-blocking database I/O; event loop remains responsive during queries.
- **Implementation Complexity:** Low (executor wrap) to High (asyncpg migration).
- **Risk of Change:** Low for executor wrap.

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py — synchronous, blocks event loop
def query(self, query_embeddings, n_results=10, include=None, where=None) -> dict:
    with self._conn.cursor() as cur:
        cur.execute("SET LOCAL ivfflat.probes = 5;")
        cur.execute(sql, params)       # BLOCKS async event loop
        rows = cur.fetchall()          # BLOCKS async event loop
```

Recommended Code:
```python
# Interim: wrap in executor to avoid event-loop blocking
import asyncio

class PgVectorCollectionAsync:
    """Async wrapper around sync PgVectorCollection."""

    def __init__(self, sync_collection: PgVectorCollection):
        self._sync = sync_collection

    async def query(self, query_embeddings, n_results=10, include=None, where=None) -> dict:
        return await asyncio.to_thread(
            self._sync.query, query_embeddings, n_results, include, where
        )

    async def count(self) -> int:
        return await asyncio.to_thread(self._sync.count)

    async def upsert(self, ids, embeddings, documents, metadatas) -> None:
        return await asyncio.to_thread(
            self._sync.upsert, ids, embeddings, documents, metadatas
        )
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — callers already use `await` on retriever methods.
- **Migration Requirements:** Wrap collection in async adapter at initialization.
- **Rollback Strategy:** Remove async wrapper; revert to direct sync calls.

**Validation**
- **Unit Testing Approach:** Verify queries execute without blocking event loop.
- **Integration Testing Approach:** Load test with concurrent requests; measure P95 latency.
- **Security Validation:** N/A.
- **Performance Validation:** Benchmark event loop availability during database calls.
- **Production Verification Steps:** Monitor P95 latency under concurrent load.

---

### Finding PERF-002: Cross-Encoder Reranker Runs Synchronously on CPU

**File Details**
- **File Name:** reranker.py
- **Full File Path:** `chatbot/rag/reranker.py`
- **Module / Component:** RAG → Reranking
- **Line Number(s):** 30-44

**Current Assessment**
- **Severity:** High
- **Category:** CPU-Bound Work in Async Loop
- **Current Implementation:** The cross-encoder reranker (`CrossEncoder.predict()`) is a CPU-bound PyTorch inference call that runs synchronously in the async event loop. For 20 candidate chunks (the `top_k_retrieval` default), the reranker processes 20 query-document pairs through a transformer model. This takes approximately:
  - 50-100ms on modern CPU for 20 pairs (MiniLM-L-6-v2 is small)
  - 100-200ms on Azure App Service CPU (lower single-core performance)
  
  During this time, the event loop is completely blocked.
- **Risk Description:** CPU-bound work in the async event loop prevents processing other requests. Combined with PERF-001, each request blocks the event loop for DB time + reranker time + any sync overhead.
- **Business Impact:** Additional latency and concurrency bottleneck per request.
- **Production Impact:** ~100-200ms of event loop blocking per request from reranking alone.

**Recommendation**
- **Suggested Fix:** Run `reranker.predict()` in a thread pool executor via `asyncio.to_thread()`.
- **Expected Benefit:** Event loop remains responsive during reranking.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/rag/reranker.py — sync CPU-bound work in async context
def rerank(query: str, chunks: List[dict], reranker, top_k: int = 5) -> List[dict]:
    pairs = [(query, chunk["document"]) for chunk in chunks]
    scores = reranker.predict(pairs)  # CPU-bound, blocks event loop
```

Recommended Code:
```python
import asyncio

async def rerank(query: str, chunks: List[dict], reranker, top_k: int = 5) -> List[dict]:
    if not reranker or not chunks:
        return chunks[:top_k]
    try:
        pairs = [(query, chunk["document"]) for chunk in chunks]
        scores = await asyncio.to_thread(reranker.predict, pairs)
        for i, chunk in enumerate(chunks):
            chunk["rerank_score"] = float(scores[i])
        ranked = sorted(chunks, key=lambda c: c.get("rerank_score", 0), reverse=True)
        return ranked[:top_k]
    except Exception as e:
        log.warning(f"Reranking failed: {e}. Returning top-{top_k} by retrieval score.")
        return sorted(chunks, key=lambda c: c.get("score", 0), reverse=True)[:top_k]
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Function signature changes from sync to async — callers must `await`.
- **Migration Requirements:** Update `chat.py` to `await reranker_module.rerank(...)`.
- **Rollback Strategy:** Revert to sync function.

**Validation**
- **Unit Testing Approach:** Test reranking with async call.
- **Integration Testing Approach:** Verify event loop is not blocked during reranking.
- **Security Validation:** N/A.
- **Performance Validation:** Measure event loop blocking time before/after.
- **Production Verification Steps:** Monitor P95 latency improvement.

---

### Finding PERF-003: No Semantic or Response Caching

**File Details**
- **File Name:** chat.py
- **Full File Path:** `chatbot/api/endpoints/chat.py`
- **Module / Component:** Pipeline Orchestration
- **Line Number(s):** 37-160 (entire handler)

**Current Assessment**
- **Severity:** High
- **Category:** Caching / Latency Optimization
- **Current Implementation:** Every request—even identical queries within seconds—executes the full RAG pipeline:
  1. Intent classification (~300-500ms LLM call)
  2. Embedding generation (~50-100ms API call)
  3. Vector search (~10-50ms database)
  4. Cross-encoder reranking (~50-200ms CPU)
  5. Answer generation (~800-1500ms LLM call)
  6. Next-question generation (~300-500ms LLM call)
  
  Total: ~1.5-3.0s per identical query. There is no caching at any layer:
  - No semantic cache (similar queries → cached answer)
  - No response cache (identical queries → cached response)
  - No embedding cache for queries (only in-memory unbounded dict)
  - No intent cache (same query → same intent)
  
  Common queries like "What services do you offer?" or "Tell me about your team" likely repeat frequently.
- **Risk Description:** Identical queries waste compute and API costs. Common questions incur full pipeline latency every time.
- **Business Impact:** Higher API costs; slower responses for common queries; wasted compute resources.
- **Production Impact:** No cost optimization for repetitive queries.

**Recommendation**
- **Suggested Fix:** Implement tiered caching:
  1. **Response cache (Redis):** Cache full responses by normalized query hash with TTL (e.g., 15 minutes).
  2. **Semantic cache:** Use embedding similarity to match near-identical queries to cached responses.
  3. **Intent cache:** Cache intent classification results by query hash.
- **Expected Benefit:** P50 latency <100ms for cached queries; reduced API costs by 30-60%.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — cache adds a fast-path; uncached queries follow existing pipeline.

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/chat.py — no caching at any layer
@router.post("/chat", response_model=ChatResponse)
async def chat(request_body: ChatRequest, ...):
    query = sanitize_query(...)
    # Full pipeline executed for every request, including duplicates
    intent_result = await intent_classifier.classify_intent(query, ...)
    chunks = await retriever.retrieve(query, ...)
    # ...
```

Recommended Code:
```python
# chatbot/api/endpoints/chat.py — with response caching
import hashlib

_response_cache: dict = {}  # Replace with Redis-backed cache in production

@router.post("/chat", response_model=ChatResponse)
async def chat(request_body: ChatRequest, ...):
    query = sanitize_query(...)

    # Check response cache (normalize query)
    cache_key = hashlib.sha256(query.lower().strip().encode()).hexdigest()
    cached = _response_cache.get(cache_key)
    if cached and (time.monotonic() - cached["timestamp"]) < 900:  # 15-min TTL
        log.debug(f"Cache hit for query hash {cache_key[:8]}")
        return cached["response"]

    # ... full pipeline ...

    # Cache the response
    _response_cache[cache_key] = {
        "response": final_response,
        "timestamp": time.monotonic(),
    }
    return final_response
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — cache is transparent to callers.
- **Migration Requirements:** Consider Redis-backed cache for multi-worker consistency.
- **Rollback Strategy:** Disable cache; all queries go through full pipeline.

**Validation**
- **Unit Testing Approach:** Test cache hit/miss behavior; verify TTL expiration.
- **Integration Testing Approach:** Send duplicate queries; verify second response is faster.
- **Security Validation:** Cache key should not leak query content; TTL prevents stale data.
- **Performance Validation:** Measure hit rate; target >30% for typical traffic patterns.
- **Production Verification Steps:** Monitor cache hit rate; compare API cost before/after.

---

### Finding PERF-004: Only 2 Gunicorn Workers with No Auto-Scaling

**File Details**
- **File Name:** startup.sh
- **Full File Path:** `startup.sh`
- **Module / Component:** Application Server
- **Line Number(s):** 10-13

**Current Assessment**
- **Severity:** Medium
- **Category:** Scalability / Capacity Planning
- **Current Implementation:** The application runs with exactly 2 gunicorn workers (`-w 2`), each running a uvicorn async worker. Azure App Service typically provides 1-2 CPU cores. With the sync database and reranker blocking, each worker can realistically handle only 1 concurrent request at a time (effectively synchronous due to PERF-001/PERF-002).

  The docker-compose.prod.yml specifies `replicas: 2` with `cpus: "2"` and `memory: 2G`, giving a total of 4 workers across 2 containers. However, there is no auto-scaling configuration — traffic spikes beyond 4 concurrent requests will degrade performance.
- **Risk Description:** Fixed worker count cannot adapt to traffic patterns. Peak traffic causes request queuing.
- **Business Impact:** Slow responses during traffic spikes; potential request timeouts.
- **Production Impact:** Limited to ~4-8 effective concurrent requests.

**Recommendation**
- **Suggested Fix:**
  1. Increase workers to `2 * CPU_CORES + 1` (standard formula) once sync blocking is resolved.
  2. Configure Azure App Service auto-scaling rules based on CPU utilization and response time.
  3. Add health-check-based readiness probes for graceful scaling.
- **Expected Benefit:** Elastic capacity that adapts to traffic.
- **Implementation Complexity:** Low (worker count) to Medium (auto-scaling).
- **Risk of Change:** Low

**Code Review**

Existing Code:
```bash
# startup.sh
exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --bind=0.0.0.0:8000 \
  --timeout 120
```

Recommended Code:
```bash
# startup.sh — dynamic worker count and tuning
import multiprocessing
WORKERS=${GUNICORN_WORKERS:-$(python -c "import multiprocessing; print(min(4, multiprocessing.cpu_count() * 2 + 1))")}

exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w $WORKERS \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --graceful-timeout 30 \
  --keep-alive 5 \
  --max-requests 1000 \
  --max-requests-jitter 50 \
  --access-logfile -
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** Configure Azure App Service scaling rules.
- **Rollback Strategy:** Revert to `-w 2`.

**Validation**
- **Unit Testing Approach:** N/A — infrastructure configuration.
- **Integration Testing Approach:** Load test with varying concurrency levels.
- **Security Validation:** N/A.
- **Performance Validation:** Benchmark throughput with different worker counts.
- **Production Verification Steps:** Monitor CPU utilization per worker; verify auto-scaling triggers.

---

### Finding PERF-005: No Per-Stage Latency Instrumentation

**File Details**
- **File Name:** metrics.py, chat.py
- **Full File Path:** `chatbot/utils/metrics.py`, `chatbot/api/endpoints/chat.py`
- **Module / Component:** Observability
- **Line Number(s):** metrics.py:12-17, chat.py:145-149

**Current Assessment**
- **Severity:** Medium
- **Category:** Observability / Performance Diagnosis
- **Current Implementation:** The application tracks overall `chatbot_latency_seconds` by pipeline type (playbook/guardrail/rag), but does not instrument individual pipeline stages. There is no way to determine:
  - How long intent classification takes per request
  - How long retrieval + embedding takes
  - How long reranking takes
  - How long answer generation takes
  - How long next-question generation takes
  - How long memory load/save takes
  
  Without per-stage metrics, performance optimization is guesswork. It's impossible to determine which stage dominates latency or whether specific stages are degrading over time.
- **Risk Description:** Cannot diagnose performance bottlenecks; optimization efforts are unguided.
- **Business Impact:** Wasted optimization effort on wrong stages; longer time to resolve performance issues.
- **Production Impact:** Performance issues take longer to diagnose and fix.

**Recommendation**
- **Suggested Fix:** Add Prometheus Histogram metrics for each pipeline stage. Instrument the chat endpoint to record per-stage latency.
- **Expected Benefit:** Precise performance diagnostics; data-driven optimization.
- **Implementation Complexity:** Low
- **Risk of Change:** Low — additive instrumentation.

**Code Review**

Existing Code:
```python
# chatbot/utils/metrics.py — only overall latency
chatbot_latency_seconds = Histogram(
    "chatbot_latency_seconds", "Chat request latency in seconds", ["pipeline"],
    buckets=[0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0, 10.0],
)
```

Recommended Code:
```python
# chatbot/utils/metrics.py — per-stage latency
chatbot_stage_latency = Histogram(
    "chatbot_stage_latency_seconds",
    "Per-stage latency in seconds",
    ["stage"],  # intent, retrieval, rerank, answer_gen, next_q, memory_load, memory_save
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0],
)

# chatbot/api/endpoints/chat.py — instrumentation
t0 = time.monotonic()
intent_result = await intent_classifier.classify_intent(query, config.llm, history_block)
chatbot_stage_latency.labels(stage="intent").observe(time.monotonic() - t0)

t1 = time.monotonic()
chunks = await retriever.retrieve(query, collection, embedder, config.vector_store, intent=intent_result.intent)
chatbot_stage_latency.labels(stage="retrieval").observe(time.monotonic() - t1)

t2 = time.monotonic()
ranked = reranker_module.rerank(query, chunks, reranker, config.vector_store.top_k_rerank)
chatbot_stage_latency.labels(stage="rerank").observe(time.monotonic() - t2)
# ... etc.
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive metrics.
- **Migration Requirements:** Update Grafana dashboards.
- **Rollback Strategy:** Remove instrumentation calls.

**Validation**
- **Unit Testing Approach:** Verify metrics are recorded for each stage.
- **Integration Testing Approach:** Send request; verify all stage metrics appear.
- **Security Validation:** No sensitive data in metric labels.
- **Performance Validation:** Prometheus instrumentation adds <1μs per metric call.
- **Production Verification Steps:** Build Grafana dashboard showing per-stage latency distribution.

---

### Finding PERF-006: Nginx Lacks Response Caching and Keep-Alive Tuning

**File Details**
- **File Name:** nginx.conf
- **Full File Path:** `docker/nginx.conf`
- **Module / Component:** Reverse Proxy
- **Line Number(s):** 1-22

**Current Assessment**
- **Severity:** Medium
- **Category:** Network Optimization
- **Current Implementation:** The nginx configuration is minimal:
  - No upstream keep-alive connections to the chatbot backend
  - No response buffering configuration
  - No proxy caching for static or semi-static responses
  - No request body size limits
  - No connection timeout tuning
  - Gzip enabled but no `gzip_min_length`, `gzip_comp_level`, or `gzip_vary` settings
  - No `proxy_read_timeout` for LLM-backed requests that take 1-3 seconds
  - Default `proxy_connect_timeout` (60s) is excessive for a local upstream
- **Risk Description:** Suboptimal network utilization; potential timeouts; no caching benefit.
- **Business Impact:** Higher network latency; inefficient connection management.
- **Production Impact:** Each request creates a new backend connection; no caching of common responses.

**Recommendation**
- **Suggested Fix:** Add upstream keep-alive, proxy buffering, timeouts, and security headers.
- **Expected Benefit:** Reduced connection overhead; better timeout handling; security improvements.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```nginx
location /api/ {
    proxy_pass http://chatbot:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection 'upgrade';
    proxy_set_header Host $host;
    proxy_cache_bypass $http_upgrade;
}
```

Recommended Code:
```nginx
upstream chatbot_backend {
    server chatbot:8000;
    keepalive 16;
}

location /api/ {
    proxy_pass http://chatbot_backend;
    proxy_http_version 1.1;
    proxy_set_header Connection "";  # Required for upstream keepalive
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    # Timeouts tuned for LLM-backed requests
    proxy_connect_timeout 5s;
    proxy_read_timeout 30s;
    proxy_send_timeout 10s;

    # Buffering
    proxy_buffering on;
    proxy_buffer_size 8k;
    proxy_buffers 8 8k;

    # Request limits
    client_max_body_size 1m;
}
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — nginx configuration change.
- **Migration Requirements:** None.
- **Rollback Strategy:** Revert to current nginx.conf.

**Validation**
- **Unit Testing Approach:** N/A — infrastructure.
- **Integration Testing Approach:** Verify keepalive connections; test timeout behavior.
- **Security Validation:** Ensure proxy headers are correctly forwarded.
- **Performance Validation:** Monitor connection reuse rate.
- **Production Verification Steps:** Verify nginx upstream keepalive connections in logs.

---

### Finding PERF-007: LLM Client Has No Retry Logic or Timeout Configuration

**File Details**
- **File Name:** llm_client.py
- **Full File Path:** `chatbot/rag/llm_client.py`
- **Module / Component:** RAG → LLM Integration
- **Line Number(s):** 39-90

**Current Assessment**
- **Severity:** Medium
- **Category:** Reliability / Timeout Management
- **Current Implementation:** The `AsyncOpenAI` / `AsyncAzureOpenAI` clients are created with default configuration:
  - No explicit `timeout` parameter (defaults to 600s / 10 minutes)
  - No `max_retries` configuration (defaults to 2 in the openai SDK)
  - No request-level timeout override
  
  A single slow LLM API call can block the request handler for up to 10 minutes. With 3 LLM calls per request, worst-case latency is 30 minutes before gunicorn kills the worker at 120s timeout.
- **Risk Description:** Slow or hanging LLM API calls cause worker starvation. Azure OpenAI can have latency spikes during high demand periods.
- **Business Impact:** Users wait indefinitely for responses during API provider issues.
- **Production Impact:** Worker becomes unavailable for 120s (gunicorn timeout) during LLM API issues.

**Recommendation**
- **Suggested Fix:** Configure explicit timeouts and retry behavior on the LLM client.
- **Expected Benefit:** Fast failure on LLM API issues; predictable error handling.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/rag/llm_client.py — no timeout configuration
_client_cache[cache_key] = AsyncAzureOpenAI(
    api_key=config.azure_openai_api_key,
    azure_endpoint=config.azure_openai_endpoint,
    api_version=config.azure_openai_api_version,
)
```

Recommended Code:
```python
from openai import AsyncAzureOpenAI
import httpx

_client_cache[cache_key] = AsyncAzureOpenAI(
    api_key=config.azure_openai_api_key,
    azure_endpoint=config.azure_openai_endpoint,
    api_version=config.azure_openai_api_version,
    timeout=httpx.Timeout(30.0, connect=5.0),  # 30s total, 5s connect
    max_retries=2,
)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — requests that take >30s will now fail (desirable).
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove timeout parameters.

**Validation**
- **Unit Testing Approach:** Mock LLM with slow responses; verify timeout triggers.
- **Integration Testing Approach:** Test with artificially throttled LLM endpoint.
- **Security Validation:** N/A.
- **Performance Validation:** Verify timeout prevents worker starvation.
- **Production Verification Steps:** Monitor timeout errors; tune timeout value based on P99 LLM latency.

---

### Finding PERF-008: No Response Streaming (SSE/WebSocket)

**File Details**
- **File Name:** chat.py, llm_client.py
- **Full File Path:** `chatbot/api/endpoints/chat.py`, `chatbot/rag/llm_client.py`
- **Module / Component:** Pipeline Orchestration / LLM Client
- **Line Number(s):** chat.py:37-160

**Current Assessment**
- **Severity:** Medium
- **Category:** User Experience / Perceived Latency
- **Current Implementation:** The chat endpoint waits for the entire pipeline to complete (1.5-3.0s) before returning any response to the client. The user sees no feedback during this time. Modern chat interfaces stream tokens as they are generated, reducing perceived latency to ~200-500ms (time to first token).

  The OpenAI SDK supports streaming via `stream=True`, which returns an async generator of token chunks. FastAPI supports SSE via `StreamingResponse`.
- **Risk Description:** Users perceive the chatbot as slow and unresponsive during the 1.5-3s wait.
- **Business Impact:** Poor user experience; higher abandonment rate for long-wait responses.
- **Production Impact:** Perceived latency of 1.5-3s vs. potential 200-500ms with streaming.

**Recommendation**
- **Suggested Fix:** Implement SSE (Server-Sent Events) streaming endpoint alongside the current synchronous endpoint. Stream answer tokens as they arrive from the LLM API.
- **Expected Benefit:** Time-to-first-token reduced to ~200-500ms; improved user experience.
- **Implementation Complexity:** High
- **Risk of Change:** Medium — requires new endpoint and frontend changes.

**Code Review**

Existing Code:
```python
# Current: wait for full answer, then return
answer = await answer_generator.generate_answer(query, context, ...)
# ... build full response ...
return formatter.build_chat_response(...)
```

Recommended Code:
```python
# New streaming endpoint alongside existing sync endpoint
from fastapi.responses import StreamingResponse
import json

@router.post("/chat/stream")
async def chat_stream(request_body: ChatRequest, ...):
    # ... intent classification, retrieval, reranking (same as sync) ...

    async def event_generator():
        # Stream answer tokens
        async for token in answer_generator.generate_answer_stream(query, context, ...):
            yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

        # Send metadata after answer completes
        yield f"data: {json.dumps({'type': 'metadata', 'intent': intent, ...})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — new endpoint; existing `/chat` unchanged.
- **Migration Requirements:** Frontend must implement SSE client.
- **Rollback Strategy:** Remove streaming endpoint; use existing sync endpoint.

**Validation**
- **Unit Testing Approach:** Test SSE event format and completeness.
- **Integration Testing Approach:** Measure time-to-first-token.
- **Security Validation:** SSE streams must respect same auth as sync endpoint.
- **Performance Validation:** Measure perceived latency improvement.
- **Production Verification Steps:** A/B test user engagement with streaming vs sync.

---

### Finding PERF-009: Rate Limiter Uses Default In-Memory Backend

**File Details**
- **File Name:** rate_limiter.py
- **Full File Path:** `chatbot/api/middleware/rate_limiter.py`
- **Module / Component:** Middleware → Rate Limiting
- **Line Number(s):** 7

**Current Assessment**
- **Severity:** Medium
- **Category:** Rate Limiting / Multi-Worker Consistency
- **Current Implementation:** The slowapi `Limiter` uses the default in-memory backend. With 2 workers (and 2 replicas in docker-compose.prod.yml), each worker maintains its own counter independently. A client can effectively make 60 × 4 = 240 requests per minute across 4 workers without being rate-limited.
- **Risk Description:** Rate limiting is ineffective in multi-worker/multi-replica deployments. Abusive clients can bypass limits.
- **Business Impact:** No effective rate limiting → higher API costs; potential abuse.
- **Production Impact:** Rate limit enforcement is 4x weaker than configured.

**Recommendation**
- **Suggested Fix:** Configure slowapi to use the Redis backend for shared rate limit counters.
- **Expected Benefit:** Consistent rate limiting across all workers and replicas.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
```

Recommended Code:
```python
import os
from slowapi import Limiter
from slowapi.util import get_remote_address

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["60/minute"],
    storage_uri=redis_url,
)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — same rate limit behavior, now shared.
- **Migration Requirements:** Requires Redis (already in the stack).
- **Rollback Strategy:** Revert to in-memory backend.

**Validation**
- **Unit Testing Approach:** Test rate limit enforcement across simulated workers.
- **Integration Testing Approach:** Send >60 requests/min across multiple workers; verify 429 responses.
- **Security Validation:** Rate limiting is a security control — Redis backend makes it effective.
- **Performance Validation:** Redis INCR is <1ms; negligible overhead.
- **Production Verification Steps:** Monitor 429 response rate; verify consistent enforcement.

---

### Finding PERF-010: Reranker Model Loaded on First Request (Cold Start)

**File Details**
- **File Name:** reranker.py, main.py
- **Full File Path:** `chatbot/rag/reranker.py`, `chatbot/main.py`
- **Module / Component:** RAG → Reranking
- **Line Number(s):** reranker.py:13-24

**Current Assessment**
- **Severity:** Low
- **Category:** Cold Start / Initialization
- **Current Implementation:** The reranker model (`CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")`) is loaded lazily on first use via `load_reranker()`, which is called from the app lifespan handler in `main.py`. While this does mean it loads at startup (not first request), the model loading:
  - Downloads the model on first startup if not cached (~25MB)
  - Loads PyTorch + model weights into memory (~100-200MB)
  - Takes 2-5 seconds on typical hardware
  
  If the model download fails or is slow, it logs a warning and disables reranking (graceful degradation). However, the first worker to restart after a container rebuild will have a cold start penalty.
- **Risk Description:** First request after deployment may have additional 2-5s latency if model isn't cached.
- **Business Impact:** Briefly degraded UX after deployments.
- **Production Impact:** Minor — model is loaded at startup, not per-request.

**Recommendation**
- **Suggested Fix:** Pre-download the model in the Docker build step so it's included in the image layer. Add a health check that verifies model availability before accepting traffic.
- **Expected Benefit:** Consistent startup time; no download dependency at runtime.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```dockerfile
# docker/Dockerfile.chatbot — model not pre-downloaded
COPY requirements.txt .
RUN pip install -r requirements.txt
```

Recommended Code:
```dockerfile
# docker/Dockerfile.chatbot — pre-download reranker model
COPY requirements.txt .
RUN pip install -r requirements.txt
# Pre-download reranker model into image layer
RUN python -c "from sentence_transformers import CrossEncoder; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — model is the same.
- **Migration Requirements:** Update Dockerfile.
- **Rollback Strategy:** Remove pre-download step.

**Validation**
- **Unit Testing Approach:** Verify model loads from local cache.
- **Integration Testing Approach:** Build image; verify startup time.
- **Security Validation:** N/A.
- **Performance Validation:** Startup time reduced by 2-5s.
- **Production Verification Steps:** Monitor startup duration in deployment logs.

---

## Latency Breakdown (Estimated)

```
┌─────────────────────────────────────────────────────────────────────┐
│                    End-to-End Request (~2.0s P50)                    │
├──────────┬──────────┬────────┬──────────┬──────────┬───────────────┤
│ Memory   │ Intent   │ Embed  │ Rerank   │ Answer   │ Next Qs       │
│ Load     │ Class.   │ + ANN  │ (CPU)    │ Gen      │ Gen           │
│ ~5ms     │ ~400ms   │ ~80ms  │ ~120ms   │ ~1000ms  │ ~400ms        │
│ (Redis)  │ (LLM #1) │ (API+  │ (sync    │ (LLM #2) │ (LLM #3)     │
│          │          │  DB)   │  block)  │          │               │
├──────────┴──────────┴────────┴──────────┴──────────┴───────────────┤
│  ↑ Blocks event loop ↑ ↑ Blocks event loop ↑                      │
│  (DB sync calls)       (CrossEncoder CPU)                          │
└─────────────────────────────────────────────────────────────────────┘
```

### Optimization Opportunities

| Stage | Current (est.) | Optimized (est.) | Strategy |
|---|---|---|---|
| Intent Classification | ~400ms | ~10ms | Local classifier (DistilBERT/embedding) |
| Embedding + ANN | ~80ms | ~80ms | Already efficient |
| Reranking | ~120ms | ~120ms | Same but non-blocking via thread pool |
| Answer Generation | ~1000ms | ~200ms TTFT | Streaming responses |
| Next Questions | ~400ms | ~0ms | Deferred / background |
| Event loop blocking | ~170ms | ~0ms | async DB + threaded reranker |
| Cache hit path | N/A | ~10ms | Semantic/response caching |

---

## Remediation Plan

### P0 — Immediate (this sprint)
1. **PERF-007:** Add LLM client timeouts (30s)
2. **PERF-005:** Add per-stage latency instrumentation

### P1 — Urgent (next 2 weeks)
3. **PERF-001:** Wrap sync DB calls in `asyncio.to_thread()`
4. **PERF-002:** Wrap reranker in `asyncio.to_thread()`
5. **PERF-009:** Use Redis backend for rate limiter
6. **PERF-010:** Pre-download reranker model in Docker build

### P2 — Important (next month)
7. **PERF-003:** Implement response caching (Redis-backed)
8. **PERF-006:** Optimize nginx with keep-alive and timeouts
9. **PERF-004:** Configure dynamic worker count and auto-scaling

### P3 — Strategic (next quarter)
10. **PERF-008:** Implement SSE streaming endpoint

---

**Report Status:** COMPLETE  
**Files Reviewed:** 17  
**Findings:** 10  
**Critical Severity:** 1  
**High Severity:** 3  
**Next Audit:** 06-DevOps-Audit.md
