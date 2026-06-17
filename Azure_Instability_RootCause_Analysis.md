# Root-Cause Analysis: Azure Backend Unresponsiveness & Instance Restarts

**Date:** 2026-06-17
**Scope:** Full codebase review of `chatbot/`, `admins/`, `crawler/`, deployment config (`startup.sh`, `azure-pipelines-cd.yml`, Dockerfiles), and cross-check against prior audit reports (`AuditReports/`) and the prior `Azure_503_Deployment_Fix_Plan.md`.
**Method:** Every claim below was verified directly against the current state of the code (not assumed from prior audits). Findings from the June 8 audit reports that have since been fixed are explicitly called out as resolved so they are not mistaken for the current issue.

---

## Summary

The reported symptoms — "backend occasionally becomes unresponsive" and "Azure instances appear to stop or restart unexpectedly" — are consistent with **event-loop blocking** inside the FastAPI/Gunicorn/UvicornWorker process model, compounded by **unbounded in-process memory growth**. Both mechanisms independently explain the two symptoms, and both are confirmed present in the current code:

1. Every chat request and every background ingestion run executes **synchronous, un-threaded PostgreSQL calls directly inside `async def` request handlers**. While such a call is in flight, the entire worker process — including its ability to answer Azure's own health ping — is frozen.
2. Two **unbounded, never-evicted in-memory caches** (session history and embedding cache) grow for the lifetime of each worker process with no TTL, no size cap, and no cleanup, producing exactly the "degrades over time" pattern described.
3. The LLM client has **no timeout or circuit breaker**, so any Azure OpenAI slowdown can hold a request open indefinitely instead of failing fast.

A number of issues identified in the June 8 audit reports have already been fixed since then (reranker threading, DB connection pooling/reconnection, worker count, crawl process isolation, startup-crash hardening). These are listed in the "Ruled Out" section so they are not re-flagged.

---

## Finding 1 (Critical): Synchronous DB calls block the asyncio event loop on every request

**Evidence:**

`chatbot/db/pgvector_client.py` — every query method on `PgVectorCollection` is a plain synchronous `def`, not wrapped in a thread/executor:

```
212:    def count(self) -> int:
218:    def upsert(
270:    def query(
318:    def delete(self, where: Optional[dict] = None) -> None:
337:    def get(
360:    def fetch_context_chunks(
```

Each of these calls `self._conn.cursor()` / psycopg2 methods directly — a blocking network round-trip to Postgres — with no `asyncio.to_thread()` or `loop.run_in_executor()` wrapper anywhere in the file.

`chatbot/rag/retriever.py`'s `async def retrieve(...)` calls these methods directly, multiple times per request depending on which fast-path branch is taken (blog fast-path, service-overview fast-path, person-name fast-path, intent-filter fast-path, and the final unfiltered ANN fallback, plus `fetch_context_chunks()` for context expansion). None of these call sites wrap the collection call in an executor.

**Why this matters:** FastAPI/UvicornWorker runs one event loop per worker process. A synchronous call inside an `async def` handler does not yield to the loop — it blocks it completely for the duration of the call, for **every** in-flight request and **every** health-check ping on that worker, not just the request that issued the query. If Postgres has any latency (connection contention, autovacuum, a slow query, a brief network blip), the entire worker becomes unresponsive to everything, including Azure's liveness ping, for that duration. If the stall is long enough, Gunicorn's own `--timeout 120` (set in `startup.sh`) will SIGKILL the worker, which Azure/users observe as a sudden restart/interruption. This is the most direct, mechanistic explanation for both reported symptoms.

**Status vs. prior audit:** PERF-001 from `05-Performance-Audit.md` flagged this; it is **still valid today**. (Note: `REL-003`'s claim of "no reconnection logic" is now **fixed** — `_ensure_connected()` exists — but that fix did not address the blocking nature of the calls themselves.)

---

## Finding 2 (Critical): Two unbounded in-memory caches grow for the life of the worker — explains "degrades over time"

### 2a. Session history store has no eviction

`chatbot/memory/session_store.py`:
```python
class InMemorySessionStore:
    def __init__(self):
        self._store: dict[str, List[ConversationTurn]] = {}
    async def get(self, session_id): return list(self._store.get(session_id, []))
    async def set(self, session_id, turns): self._store[session_id] = list(turns)
    async def delete(self, session_id): self._store.pop(session_id, None)
```
There is no TTL, no max size, and no background sweep. An entry is only ever removed via an explicit `DELETE /session/{id}` call, which the chat widget has no reason to make for the vast majority of visitor sessions. Every new visitor session permanently grows this dict for the lifetime of the worker process.

**This matters specifically because Redis is very likely not actually active in production.** Confirmed:
- `chatbot/config.py` line 107 / `config/settings.yaml` line 153: default `backend = "in_memory"`.
- `MEMORY_BACKEND` / `REDIS_URL` are **not** among the app settings applied by either the Staging or Production stage of `azure-pipelines-cd.yml` (the only place these settings could be set declaratively in this repo — both stages list only `SCM_DO_BUILD_DURING_DEPLOYMENT`, `WEBSITES_CONTAINER_START_TIME_LIMIT`, `ENABLE_ORYX_BUILD`, `WEBSITES_PORT`, `WEBSITE_RUN_FROM_PACKAGE`, `APP_ENVIRONMENT`, `APP_LOG_LEVEL`, `PYTHONPATH`, `PLAYWRIGHT_BROWSERS_PATH`, `UPLOADS_DIR`, `CRAWLER_OUTPUT_DIR`, `GUNICORN_WORKERS`).
- `.env` is excluded from version control (`.gitignore` line 53 only allows `.env.example`) and `WEBSITE_RUN_FROM_PACKAGE=1` deploys a zip — so a local `.env` would not be deployed even if it existed in the working tree.

Unless `MEMORY_BACKEND=redis` was configured manually and out-of-band in the Azure Portal (this cannot be verified from the codebase — worth confirming directly in Portal App Settings), the production app is running with the in-memory backend, and this leak applies directly.

### 2b. Embedding cache has no eviction

`chatbot/ingestion/embedder.py`:
```python
class Embedder:
    def __init__(self, config):
        self._cache: dict = {}   # never evicted
    async def embed(self, text):
        if text in self._cache: return self._cache[text]
        ...
        self._cache[text] = results[0]
```
`Embedder` is instantiated exactly once in `main.py`'s lifespan (`app.state.embedder = Embedder(...)`) and lives for the entire worker process lifetime. Every distinct query string a user ever sends is cached forever with no bound.

**Why this matters:** Both caches produce monotonically increasing RSS for as long as a worker stays alive. This is precisely the "degrade over time" pattern in the report — a freshly restarted instance looks healthy, then becomes progressively slower/more memory-pressured the longer it runs, until the platform (App Service memory limits / Linux OOM killer) kills and restarts it. This also means restarts will tend to "fix" the symptom temporarily, which is consistent with intermittent/unexplained recurrence.

---

## Finding 3 (High): LLM client has no timeout, no retry, no circuit breaker

**Evidence:** `chatbot/rag/llm_client.py`:
```python
def _call_openai(...):
    client = AsyncOpenAI(api_key=config.openai_api_key)   # no timeout=, no max_retries=
def _call_azure(...):
    client = AsyncAzureOpenAI(api_key=..., azure_endpoint=..., api_version=...)  # same
...
response = await client.chat.completions.create(**kwargs)   # no try/except here either
```
No `timeout=` or `max_retries=` is passed to either client constructor, so the OpenAI SDK's default (~10 minutes) applies. There is no circuit breaker anywhere in the codebase (confirmed via search — no breaker/backoff library or hand-rolled state machine wraps these calls).

Each `/chat` request makes up to 3 LLM calls (intent classification, answer generation, next-question generation — the latter two run concurrently via `asyncio.gather` in `chat.py`, but intent classification precedes them sequentially). During any Azure OpenAI-side slowdown or throttling event, requests pile up holding async tasks open far longer than normal, and — because there is no fast-fail — every concurrent request repeats the same multi-minute hang rather than failing quickly. Combined with Finding 1 (a worker that's also intermittently frozen by DB calls), this increases the chance that a worker accumulates enough outstanding/stuck work to be killed by Gunicorn's `--timeout 120` or to appear unresponsive externally.

**Status vs. prior audit:** PERF-007 / REL-001 — confirmed **still valid**.

---

## Finding 4 (High): `/health/detailed` itself performs blocking synchronous I/O with no timeout

**Evidence:** `chatbot/api/endpoints/health.py`, lines 53–106 — inside `async def health_detailed`:
- `collection.count()` — synchronous pgvector call (same blocking issue as Finding 1).
- A **brand-new** synchronous Redis client created on every call: `r = redis.from_url(store._redis_url); r.ping()` (note also the fragile reliance on the private attribute `store._redis_url`).
- `ContentDBService().get_user_by_email(...)` — synchronous DB call.

None of these have a timeout, and all three run directly on the event loop. This endpoint is not used by the CD pipeline's smoke test (which only hits `/health` and `/health/ready`), but any external monitor or dashboard polling `/health/detailed` will block that worker for the combined duration of three sequential blocking I/O calls — i.e., this endpoint can itself trigger the exact freeze described in Finding 1 if anything monitors it on a tight interval.

**Status vs. prior audit:** REL-005 — confirmed **still valid**.

---

## Finding 5 (Medium): No graceful shutdown — connections abandoned on every restart

**Evidence:** `chatbot/main.py`, lifespan shutdown phase:
```python
yield
log.info("Techno-AI shutting down")
```
That is the entire shutdown sequence. `clear_collection_cache()` (which exists in `pgvector_client.py` and properly returns pooled connections via `pool.closeall()`) is never called here, and the Redis client opened by `RedisSessionStore._get_client()` is never closed. Every worker kill — whether from Gunicorn's `--timeout`, a deploy, or an Azure-initiated recycle — abandons open DB/Redis sockets rather than releasing them cleanly. This doesn't directly cause a restart, but it means each restart is "dirtier" than necessary and can leave stale connections on the Postgres/Redis side that contribute to connection-count pressure over time.

**Status vs. prior audit:** REL-007 — confirmed **still valid**.

---

## Finding 6 (Medium): In-process ingestion background task shares the event loop with live chat traffic

**Evidence:** `chatbot/api/endpoints/admin.py`. Note the contrast the code itself draws between the two background job types:

- **Crawling** (`POST /admin/crawl`) was already fixed to run as a fully separate OS process via `asyncio.create_subprocess_exec(sys.executable, "-m", "crawler.crawl_runner", ...)` (line 205) specifically so it can never block the API event loop — this is explicitly called out in the code's own comments (lines 33–37, 119–122).
- **Ingestion** (`POST /admin/ingest`) has not received the same treatment: `_run_ingest_safe()` (line 45) calls `await run_pipeline(mode=mode)` **in-process**, scheduled via FastAPI's `BackgroundTasks` — i.e., on the same worker, same event loop, that is simultaneously serving live `/chat` traffic.

`chatbot/ingestion/pipeline.py`'s `run_pipeline()` loop does insert `await asyncio.sleep(0)` between documents (line 96) and `index_chunks()` does the same between batches (`indexer.py` line 52) — a partial mitigation — but the blocking calls themselves (`collection.delete()`, `collection.get()`, `collection.upsert()` — all synchronous, same root cause as Finding 1) still freeze the loop for their own duration on every single batch. For any non-trivial `pages_enriched.jsonl`, an ingestion run triggered during business hours will intermittently stall whatever chat requests happen to land on that same worker for its entire duration.

**Status vs. prior audit:** Partially overlaps REL-006/REL-008; the crawl half of this finding is now fixed, the ingestion half is not.

---

## Finding 7 (Medium): No top-level error handling around the `/chat` pipeline

**Evidence:** `chatbot/api/endpoints/chat.py`, `async def chat(...)` (line 139) has no enclosing `try/except`. An unexpected exception from any pipeline stage (intent classification, retrieval, reranking, generation, memory save) propagates as an unhandled 500 with no controlled fallback response and no dedicated error-path logging. This does not itself cause hangs/restarts, but it removes a safety net that would otherwise let the app degrade gracefully (e.g., return a static fallback) instead of erroring out, and it reduces visibility into which stage is failing during an incident.

**Status vs. prior audit:** REL-002 — confirmed **still valid**.

---

## Finding 8 (Low-Medium): Rate limiter has no shared backend across workers

**Evidence:** `chatbot/api/middleware/rate_limiter.py`:
```python
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
```
No Redis/memcached storage backend is configured for `slowapi`, so each of the 4 Gunicorn worker processes (`GUNICORN_WORKERS=4`, confirmed in `startup.sh` and `azure-pipelines-cd.yml`) maintains its own independent counter. A client's effective limit is therefore up to ~4× the nominal 60/minute depending on load-balancer routing. This doesn't directly cause restarts, but it weakens the one mechanism that could otherwise absorb traffic spikes before they trigger Findings 1/3.

**Status vs. prior audit:** PERF-009 — confirmed **still valid**.

---

## Ruled Out — already fixed since the June 8 audits (verified against current code)

| Audit finding | Current status | Evidence |
|---|---|---|
| PERF-002: reranker CPU inference blocks event loop | **Fixed** | `chatbot/rag/reranker.py` — dedicated `ThreadPoolExecutor(max_workers=2)` + `loop.run_in_executor()`, with an explicit comment describing the original problem. |
| PERF-010: reranker model downloaded cold on first request | **Fixed** | `docker/Dockerfile.chatbot` pre-downloads the CrossEncoder model at build time. |
| REL-003 / DB-002: no DB connection pooling/reconnection | **Fixed** | `chatbot/db/pgvector_client.py` — `ThreadedConnectionPool` + `_ensure_connected()` health-check/reconnect logic. (Blocking-call issue remains — see Finding 1.) |
| PERF-004: only 2 Gunicorn workers | **Fixed** | `startup.sh` defaults to 4; CD pipeline explicitly sets `GUNICORN_WORKERS=4`. |
| PERF-005: no per-stage retrieval latency instrumentation | **Fixed** | `chatbot/rag/retriever.py` — `embed_ms`/`_ann_ms`/`_expand_ms`/`_total_ms` logged and exported to Prometheus. |
| Startup crash on missing `PGVECTOR_DSN`, wrong event-loop API, `--preload` incompatibility (June 11 503 incident) | **Fixed** | `chatbot/main.py` lifespan wraps all heavy init in try/except + `asyncio.wait_for`; `startup.sh` no longer passes `--preload`; CD smoke test now does a 90s wait + 6×15s liveness + 12×20s readiness with log streaming on failure. |
| Crawl jobs blocking the API process | **Fixed** | `admin.py` / `crawler/crawl_runner.py` — crawls run as an isolated OS subprocess; status is read from disk, independent of crawl activity. |
| Playwright/Chromium missing OS deps | **Mitigated** | `startup.sh` best-effort installs required libs; falls back gracefully to requests-only mode if it can't (per `crawler/main.py`'s outer try/except). |

---

## Recommended remediation priority

1. **Wrap every `PgVectorCollection` method call (or the methods themselves) in `asyncio.to_thread()` / `run_in_executor()`** — this is the highest-leverage fix; it directly addresses Finding 1 and the ingestion half of Finding 6, and removes the most plausible cause of full-worker freezes.
2. **Add a TTL/max-size eviction policy to `InMemorySessionStore` and `Embedder._cache`** (e.g., `cachetools.TTLCache`/`LRUCache`), or confirm and enforce `MEMORY_BACKEND=redis` in the actual Azure App Settings (this should be checked directly in the Portal, since it is not set anywhere in this repo's CD pipeline).
3. **Set explicit `timeout=` (e.g., 20–30s) and `max_retries=` on the `AsyncOpenAI`/`AsyncAzureOpenAI` clients** in both `llm_client.py` and `embedder.py`, and consider a simple circuit breaker around `llm_client.chat()`.
4. **Move `/admin/ingest` to the same out-of-process model already used for `/admin/crawl`**, or at minimum wrap its DB calls in an executor once Finding 1 is fixed.
5. **Add `clear_collection_cache()` and Redis client close to the lifespan shutdown handler** in `main.py`.
6. **Wrap the `/chat` handler body in a top-level try/except** with a logged, user-safe fallback response.
7. **Move `/health/detailed`'s checks off the event loop** (executor-wrap each one) and add per-check timeouts, or stop exposing it to external monitors until fixed.
8. Configure a shared (Redis) backend for the rate limiter, or accept the per-worker limit as intentional.
